"""Material sets: alternative .mtl files for a host's meshes (MWO camos; Star Citizen paints and
.mtl variants to come).

A host (a mech's armature) stores its sets as JSON: each has a name and swaps, {base .mtl: its
variant .mtl}, game-relative. Its meshes record where each slot's material comes from
(cryengine_slots: .mtl, index, name). Applying a set puts in each slot whose .mtl it swaps the
variant's submaterial at that index (or of that name), built once and kept; "Default" puts back
the model's own materials, which are kept too (fake user)."""

import json

import bpy

from . import constants, materials, mtl_variants, utilities
from .sc_entities import TintEntry, TintPalette

SETS = "cryengine_material_sets"
CURRENT = "cryengine_material_set"
TITLE = "cryengine_material_sets_title"  # What the panel calls the host
BASEDIR = "cryengine_basedir"  # The game folder, where a set's .mtl and textures are
PAINT = "cryengine_paint_group"  # The paint group (materials.paint_group) its painted materials share
DEFAULTS = "cryengine_default_materials"  # A mesh's own materials' names, by slot: what Default puts back
PRESETS = "cryengine_paint_presets"  # [[name, sRGB]] of the colours the game offers
BY_INDEX = "cryengine_sets_by_index"  # A set's submaterials replace a slot's by index alone (Crysis 3's vehicle paints)
DEFAULT = "Default"
ZONES = ("Primary", "Secondary", "Tertiary")  # The paint group's colour nodes, by _rgb mask channel


def record_slots(obj, mtl, built):
    """Record obj's slots holding materials built from mtl (game-relative; built: {submaterial
    name: material}, in .mtl order) as cryengine_slots, as the USD path does."""
    names = list(built)
    by_material = {material: name for name, material in built.items()}
    obj["cryengine_slots"] = [{"mtl": mtl, "index": names.index(by_material[m]), "name": by_material[m]}
                              if m in by_material else {} for m in obj.data.materials]


def store(host, sets, basedir, title=None, by_index=False):
    """Give host its sets and the game folder basedir; keep its meshes' own materials so Default
    can bring them back. A set is (name, {base .mtl: variant .mtl}), or for a Star Citizen paint
    (name, swaps, its sc_entities.TintPalette, wear): the swapped slots then use that palette.
    by_index: a set's submaterial replaces a slot's by index, whatever its name."""
    host[SETS] = json.dumps([_set(*s) for s in sets])
    host[TITLE] = title or host.name
    host[CURRENT] = DEFAULT
    host[BASEDIR] = basedir
    host[BY_INDEX] = by_index
    for mesh in _meshes(host):
        mesh[DEFAULTS] = [m.name if m else "" for m in mesh.data.materials]
        for material in mesh.data.materials:
            if material is not None:
                material.use_fake_user = True


def store_paint(host, group, presets):
    """Give host its paint group's name and the preset colours the game offers ([(name, sRGB)])."""
    host[PAINT] = group
    host[PRESETS] = json.dumps(presets)


def paint_zones(host):
    """[(zone, its colour socket)] of host's paint group, empty if it has none."""
    group = bpy.data.node_groups.get(host.get(PAINT, ""))
    return [(zone, group.nodes[zone].outputs[0]) for zone in ZONES] if group else []


def presets(host):
    """The names of the preset colours host's game offers."""
    return [name for name, _ in json.loads(host.get(PRESETS, "[]"))]


def set_paint(host, zone, preset):
    """Colour host's paint zone (Primary, Secondary, Tertiary) with a preset."""
    srgb = next(color for name, color in json.loads(host[PRESETS]) if name == preset)
    dict(paint_zones(host))[zone].default_value = tuple(map(materials._srgb_to_linear, srgb)) + (1.0,)


def variants(host, basedir):
    """The sibling .mtl variants of the .mtls host's meshes use, as sets (mtl_variants.variant_sets)."""
    mtls = [slot["mtl"] for mesh in _meshes(host) for slot in mesh.get("cryengine_slots", ()) if slot.get("mtl")]
    return mtl_variants.variant_sets(basedir, mtls)


def _set(name, swaps, palette=None, wear=0.0):
    if palette is None:
        return {"name": name, "swaps": swaps}
    return {"name": name, "swaps": swaps, "wear": wear,
            "palette": {"name": palette.name, "glass": palette.glass,
                        "entries": [[e.tint, e.spec, e.gloss] for e in palette.entries]}}


def host_of(obj):
    """The object holding obj's material sets: obj or its nearest parent with some; None if none."""
    while obj is not None and SETS not in obj:
        obj = obj.parent
    return obj


def title(host):
    return host.get(TITLE, host.name)


def names(host):
    """Default, then host's sets, in order."""
    return [DEFAULT] + [s["name"] for s in json.loads(host[SETS])]


def current(host):
    return host.get(CURRENT, DEFAULT)


def apply(host, name):
    """Put host's set name (or Default) on every mesh under it. A slot the set doesn't swap gets
    the mesh's own material back. A host with its own paint group (a mech: two Adders are painted
    apart) gets its own copies of a set's materials, named after that group."""
    sets = json.loads(host[SETS])
    chosen = next((s for s in sets if s["name"] == name), {})
    touched = {_key(base) for s in sets for base in s["swaps"]}  # Slots no set swaps keep their material
    swaps = {_key(base): variant for base, variant in chosen.get("swaps", {}).items()}
    constants.basedir = host[BASEDIR]  # Where materials resolve their .mtl and textures
    palette = _palette_group(chosen["palette"], chosen["wear"]) if "palette" in chosen else None
    loaded = {}
    for mesh in _meshes(host):
        for i, source in enumerate(mesh.get("cryengine_slots", ())):
            mtl = source.get("mtl") if source else None
            if not mtl or _key(mtl) not in touched or i >= len(mesh.data.materials):
                continue
            swapped = _key(mtl) in swaps
            own = mesh.get(DEFAULTS, ())
            material = None if swapped or i >= len(own) else bpy.data.materials.get(own[i])
            if material is None:
                variant = {**source, "name": None} if swapped and host.get(BY_INDEX) else source
                material = _material(swaps[_key(mtl)] if swapped else mtl, variant,
                                     host.get(PAINT) or f"{materials.mech_name(mtl)} Paint", loaded,
                                     palette if swapped else None, host.get(PAINT) if swapped else None)
            if material is not None:
                mesh.data.materials[i] = material
    host[CURRENT] = name


def _palette_group(palette, wear):
    """The name of the "SC Palette" group for a stored palette, filled if it's new: one already in
    the file (the ship's own, another ship's) is left as it is."""
    name = palette["name"].lower()
    if bpy.data.node_groups.get(f"SC Palette {name}") is None:
        entries = tuple(TintEntry(tuple(tint), tuple(spec), gloss) for tint, spec, gloss in palette["entries"])
        materials.set_sc_palette(materials.sc_palette_group(name),
                                 TintPalette(palette["name"], entries, tuple(palette["glass"])), wear)
    return name


def _material(mtl, source, paint_name, loaded, palette=None, own_paint=None):
    """The material for source's submaterial (its index, else its name) in mtl, built once and
    kept; None if mtl can't be read or has no such submaterial. With a palette (a Star Citizen
    paint's) it's a copy of its own, named after the palette, using that palette; with own_paint
    (a mech's paint group) a copy named after that group."""
    if mtl not in loaded:
        path = utilities.find_file(constants.basedir, mtl.replace("\\", "/"))
        loaded[mtl] = materials._read_mtl(path) if path else None
    if loaded[mtl] is None:
        return None
    index = source.get("index", -1)
    submaterial = materials.find_submaterial(loaded[mtl], None if index < 0 else index, source.get("name") or None)
    if submaterial is None:
        return None
    name = materials.blender_material_name(mtl, submaterial.get("Name") or "")
    name = f"{name} ({palette or own_paint})" if palette or own_paint else name
    material = bpy.data.materials.get(name)
    if material is None:
        material = bpy.data.materials.new(name)
        materials._build_from_mtl(material, submaterial, mtl, constants.texture_extension, paint_name, palette)
    material.use_fake_user = True
    return material


def _meshes(host):
    return [o for o in (host, *host.children_recursive) if o.type == 'MESH']


def _key(mtl):
    return mtl.replace("\\", "/").lower()
