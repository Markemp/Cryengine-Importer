"""The Cast: a scene's characters, each parented to a scene-origin empty and placed, recorded in a
JSON recipe (a text block in the .blend) the scene can be rebuilt from. Plain-argument functions,
used by the Cast panel and by scripts (the Blender MCP) alike.

Recipe: {"version": 1, "characters": [{"name", "model" (game-relative), "game" (the game folder),
"location" [x, y, z], "rotation" [x, y, z] in degrees, "outfit" {slot: item}}]}.

The Wardrobe dresses a character, one item per slot. An item is a KCD2 clothing name
(CharacterComponent.xml: all its skins, the slot from equipment_slot.xml) or a .skin/.cdf file
(game-relative in the recipe; the slot named, else the model's name)."""

import json
import math
import os
import re

import bpy

from . import Cryengine_Importer, character_import, characters as cdfs, clothing_materials, constants, materials, wardrobe
from .import_report import ImportReport

ORIGIN = "Cast Origin"
RECIPE = "Cast Recipe"
CAST_PROPERTY = "cryengine_cast"  # On a character's armature: its name in the recipe
VERSION = 1
SLOT_PROPERTY = character_import.SLOT_PROPERTY
SKIN_FILES = (".skin", ".cdf")
_tables = {}  # Game folder -> (clothing catalogue, slot rules, clothing tints); Nones for a game without them


def characters():
    """The cast's names, in the order they were added."""
    return [c["name"] for c in _load()["characters"]]


def add_character(path, location=(0, 0, 0), rotation=(0, 0, 0), converter=None, report=None):
    """Import the character at path (.cdf, .skin or .chr in an extracted game), place it (rotation
    in degrees) and add it to the recipe. converter (a command list) converts its models first.
    Returns its name, or None after report.fail()."""
    report = report or ImportReport()
    basedir = Cryengine_Importer.get_base_dir(path)
    if basedir is None or not os.path.isfile(path):
        report.fail(f"{path}: not a character file in an extracted game")
        return None
    model = os.path.relpath(path, basedir).replace("\\", "/")
    armature = _import(basedir, model, location, rotation, converter, report)
    if armature is None:
        return None
    recipe = _load()
    recipe["characters"].append({"name": armature.name, "model": model, "game": basedir,
                                 "location": list(location), "rotation": list(rotation)})
    _save(recipe)
    return armature.name


def place(name, location=None, rotation=None):
    """Move the character called name (rotation in degrees, about the scene origin)."""
    recipe = _load()
    entry = next(c for c in recipe["characters"] if c["name"] == name)
    entry["location"] = list(location) if location is not None else entry["location"]
    entry["rotation"] = list(rotation) if rotation is not None else entry["rotation"]
    _transform(_armature(name), entry["location"], entry["rotation"])
    _save(recipe)


def remove(name):
    """Delete the character called name from the scene and the recipe."""
    _delete(_armature(name))
    recipe = _load()
    recipe["characters"] = [c for c in recipe["characters"] if c["name"] != name]
    _save(recipe)


def wearable(name):
    """The clothing names the character called name can wear (KCD2's, of its race and gender)."""
    armature = _armature(name)
    clothes = _wardrobe(_entry(_load(), name)["game"])[0]
    return wardrobe.names(clothes, armature.get(character_import.CHR_PROPERTY, "")) if clothes else []


def outfit(name):
    """What the character called name wears: {slot: item}."""
    return dict(_entry(_load(), name).get("outfit", {}))


def wear(name, item, slot=None, converter=None, unsplitter=None, report=None):
    """Dress the character called name in item (a KCD2 clothing name or a .skin/.cdf path) in slot
    (by default the game's slot for a clothing name, else the model's name), replacing what's in it.
    A clothing name also brings its look (clothing_materials); unsplitter (DDS-Unsplitter's command)
    fixes the textures Blender can't read. The game's slot rules are reported, not enforced.
    False (with a warning) if nothing was worn."""
    report = report or ImportReport()
    recipe = _load()
    entry = _entry(recipe, name)
    worn = _wear(_armature(name), entry, item, slot, converter, unsplitter, report)
    if worn:
        entry.setdefault("outfit", {})[worn] = _recorded(item, entry["game"])
        _report_rules(entry, report)
        _save(recipe)
    return bool(worn)


def take_off(name, slot):
    """Take off what the character called name wears in slot."""
    character_import.take_off(_armature(name), slot)
    recipe = _load()
    _entry(recipe, name).get("outfit", {}).pop(slot, None)
    _save(recipe)


def _wear(armature, entry, item, slot, converter, unsplitter, report):
    """Wear item; returns its slot, or None after a warning."""
    basedir = entry["game"]
    clothing = None
    if item.lower().endswith(SKIN_FILES):
        relative = _recorded(item, basedir)
        elements = _file_elements(basedir, relative)
        slot = slot or os.path.splitext(os.path.basename(relative))[0]
        label = os.path.splitext(os.path.basename(relative))[0]
    else:
        clothes, rules, _ = _wardrobe(basedir)
        clothing = wardrobe.find(clothes or [], item, armature.get(character_import.CHR_PROPERTY, ""))
        if clothing is None:
            report.add_warning(f"{item}: no such clothing for {entry['name']}")
            return None
        elements, slot, label = clothing.elements, slot or wardrobe.slot_for(item, rules), item
    constants.basedir, constants.texture_extension = basedir, ".dds"
    meshes = character_import.wear(armature, elements, slot, label, basedir, converter, report)
    if not meshes:
        report.add_warning(f"{item}: nothing to wear (its models aren't converted or are missing)")
        entry.get("outfit", {}).pop(slot, None)
        return None
    tints = _wardrobe(basedir)[2]
    if clothing is not None and tints:
        materials.dress(meshes, item, clothing.features, tints, basedir, unsplitter, report)
    return slot


def _file_elements(basedir, relative):
    """A .skin is one element; a .cdf wears its skin attachments."""
    if not relative.lower().endswith(".cdf"):
        return ((relative, None),)
    character, _ = cdfs.load_character(relative, lambda path: character_import._read_xml(basedir, path))
    return tuple((a.binding, a.material) for a in character.attachments if a.group == "skin") if character else ()


def _recorded(item, basedir):
    """item as the recipe keeps it: a file game-relative, a clothing name as it is."""
    if not item.lower().endswith(SKIN_FILES) or not os.path.isabs(item):
        return item
    return os.path.relpath(item, basedir).replace("\\", "/")


def _report_rules(entry, report):
    rules = _wardrobe(entry["game"])[1]
    for problem in wardrobe.broken_rules(set(entry.get("outfit", {})), rules) if rules else ():
        report.add_warning(problem)


def _wardrobe(basedir):
    """The game's clothing catalogue, slot rules and clothing tints, read once; None for those it hasn't."""
    if basedir not in _tables:
        clothes = _read_table(basedir, wardrobe.COMPONENTS, wardrobe.catalogue)
        rules = _read_table(basedir, wardrobe.EQUIPMENT_SLOTS, wardrobe.slot_rules) if clothes is not None else None
        _tables[basedir] = clothes, rules, _read_table(basedir, clothing_materials.MATERIALS, clothing_materials.tints)
    return _tables[basedir]


def _read_table(basedir, path, parse):
    """A game table parsed, or None if the game hasn't it."""
    try:
        with open(os.path.join(basedir, path), encoding="utf-8-sig") as f:
            return parse(f.read())
    except OSError:
        return None


def _entry(recipe, name):
    return next(c for c in recipe["characters"] if c["name"] == name)


def rebuild(converter=None, unsplitter=None, report=None):
    """Bring the scene's cast back to what the recipe says: each character imported again, placed."""
    report = report or ImportReport()
    recipe = _load()
    for entry in recipe["characters"]:
        _delete(_armature(entry["name"]))
    kept = []
    for entry in recipe["characters"]:
        armature = _import(entry["game"], entry["model"], entry["location"], entry["rotation"], converter, report)
        if armature is None:
            continue
        entry = dict(entry, name=armature.name)
        for slot, item in list(entry.get("outfit", {}).items()):
            path = os.path.join(entry["game"], item) if item.lower().endswith(SKIN_FILES) else item
            _wear(armature, entry, path, slot, converter, unsplitter, report)
        kept.append(entry)
    recipe["characters"] = kept
    _save(recipe)


def _import(basedir, model, location, rotation, converter, report):
    constants.basedir, constants.texture_extension = basedir, ".dds"  # Where its materials resolve
    armature = character_import.add_character(os.path.join(basedir, model), basedir, report, converter)
    if armature is None:
        return None
    armature.parent = _origin()
    armature[CAST_PROPERTY] = armature.name
    _transform(armature, location, rotation)
    return armature


def _transform(armature, location, rotation):
    armature.location = location
    armature.rotation_euler = [math.radians(a) for a in rotation]


def _origin():
    origin = bpy.data.objects.get(ORIGIN)
    if origin is None:
        origin = bpy.data.objects.new(ORIGIN, None)
        bpy.context.scene.collection.objects.link(origin)
    return origin


def _armature(name):
    return next((o for o in bpy.data.objects if o.get(CAST_PROPERTY) == name), None)


def _delete(armature):
    """Remove a character: its armature and everything in the collections it's in."""
    if armature is None:
        return
    name = armature.name
    for collection in [c for c in armature.users_collection if isinstance(c, bpy.types.Collection)
                       and c is not bpy.context.scene.collection]:
        for obj in list(collection.all_objects):
            bpy.data.objects.remove(obj)
        for child in list(collection.children_recursive):
            bpy.data.collections.remove(child)
        bpy.data.collections.remove(collection)
    if name in bpy.data.objects:  # It wasn't in a collection of its own
        bpy.data.objects.remove(bpy.data.objects[name])


def _load():
    text = bpy.data.texts.get(RECIPE)
    return json.loads(text.as_string()) if text and text.as_string().strip() else {"version": VERSION, "characters": []}


def _save(recipe):
    text = bpy.data.texts.get(RECIPE) or bpy.data.texts.new(RECIPE)
    # Number lists on one line, so a person or a script can read and edit it
    text.from_string(re.sub(r"\[\s+([-\d.e,\s]*?)\s+\]", lambda m: "[" + ", ".join(m.group(1).split()).replace(",,", ",") + "]",
                            json.dumps(recipe, indent=1)))
