"""The Cast: a scene's characters, each parented to a scene-origin empty and placed, recorded in a
JSON recipe (a text block in the .blend) the scene can be rebuilt from. Plain-argument functions,
used by the Cast panel and by scripts (the Blender MCP) alike.

Recipe: {"version": 1, "characters": [{"name", "model" (game-relative), "game" (the game folder),
"location" [x, y, z], "rotation" [x, y, z] in degrees}]}."""

import json
import math
import os
import re

import bpy

from . import Cryengine_Importer, character_import, constants
from .import_report import ImportReport

ORIGIN = "Cast Origin"
RECIPE = "Cast Recipe"
CAST_PROPERTY = "cryengine_cast"  # On a character's armature: its name in the recipe
VERSION = 1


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


def rebuild(converter=None, report=None):
    """Bring the scene's cast back to what the recipe says: each character imported again, placed."""
    report = report or ImportReport()
    recipe = _load()
    for entry in recipe["characters"]:
        _delete(_armature(entry["name"]))
    kept = []
    for entry in recipe["characters"]:
        armature = _import(entry["game"], entry["model"], entry["location"], entry["rotation"], converter, report)
        if armature is not None:
            kept.append(dict(entry, name=armature.name))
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
