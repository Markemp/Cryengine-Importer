"""Material sets: alternative .mtl files for a host's meshes (MWO camos; Star Citizen paints and
.mtl variants to come).

A host (a mech's armature) stores its sets as JSON: each has a name and swaps, {base .mtl: its
variant .mtl}, game-relative. Its meshes record where each slot's material comes from
(cryengine_slots: .mtl, index, name). Applying a set puts in each slot whose .mtl it swaps the
variant's submaterial at that index (or of that name), built once and kept; "Default" puts back
the model's own materials, which are kept too (fake user)."""

import json

import bpy

from . import constants, materials, utilities

SETS = "cryengine_material_sets"
CURRENT = "cryengine_material_set"
BASEDIR = "cryengine_basedir"  # The game folder, where a set's .mtl and textures are
PAINT = "cryengine_paint_group"  # The paint group (materials.paint_group) its painted materials share
PRESETS = "cryengine_paint_presets"  # [[name, sRGB]] of the colours the game offers
DEFAULT = "Default"
ZONES = ("Primary", "Secondary", "Tertiary")  # The paint group's colour nodes, by _rgb mask channel


def record_slots(obj, mtl, built):
    """Record obj's slots holding materials built from mtl (game-relative; built: {submaterial
    name: material}, in .mtl order) as cryengine_slots, as the USD path does."""
    names = list(built)
    by_material = {material: name for name, material in built.items()}
    obj["cryengine_slots"] = [{"mtl": mtl, "index": names.index(by_material[m]), "name": by_material[m]}
                              if m in by_material else {} for m in obj.data.materials]


def store(host, sets, basedir):
    """Give host its sets ([(name, {base .mtl: variant .mtl})]) and the game folder basedir;
    keep its meshes' own materials so Default can bring them back."""
    host[SETS] = json.dumps([{"name": name, "swaps": swaps} for name, swaps in sets])
    host[CURRENT] = DEFAULT
    host[BASEDIR] = basedir
    for mesh in _meshes(host):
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


def host_of(obj):
    """The object holding obj's material sets: obj or its nearest parent with some; None if none."""
    while obj is not None and SETS not in obj:
        obj = obj.parent
    return obj


def names(host):
    """Default, then host's sets, in order."""
    return [DEFAULT] + [s["name"] for s in json.loads(host[SETS])]


def current(host):
    return host.get(CURRENT, DEFAULT)


def apply(host, name):
    """Put host's set name (or Default) on every mesh under it."""
    swaps = next((s["swaps"] for s in json.loads(host[SETS]) if s["name"] == name), {})
    swaps = {_key(base): variant for base, variant in swaps.items()}
    constants.basedir = host[BASEDIR]  # Where materials resolve their .mtl and textures
    loaded = {}
    for mesh in _meshes(host):
        for i, source in enumerate(mesh.get("cryengine_slots", ())):
            mtl = source.get("mtl") if source else None
            if not mtl or i >= len(mesh.data.materials):
                continue
            material = _material(swaps.get(_key(mtl), mtl), source, f"{materials.mech_name(mtl)} Paint", loaded)
            if material is not None:
                mesh.data.materials[i] = material
    host[CURRENT] = name


def _material(mtl, source, paint_name, loaded):
    """The material for source's submaterial (its index, else its name) in mtl, built once and
    kept; None if mtl can't be read or has no such submaterial."""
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
    material = bpy.data.materials.get(name)
    if material is None:
        material = bpy.data.materials.new(name)
        materials._build_from_mtl(material, submaterial, mtl, constants.texture_extension, paint_name)
    material.use_fake_user = True
    return material


def _meshes(host):
    return [o for o in host.children_recursive if o.type == 'MESH']


def _key(mtl):
    return mtl.replace("\\", "/").lower()
