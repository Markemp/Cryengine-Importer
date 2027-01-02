"""The Cast: a scene's characters, each parented to a scene-origin empty and placed, recorded in a
JSON recipe (a text block in the .blend) the scene can be rebuilt from. Plain-argument functions,
used by the Cast panel and by scripts (the Blender MCP) alike.

Recipe: {"version": 1, "characters": [{"name", "model" (game-relative), "game" (the game folder),
"location" [x, y, z], "rotation" [x, y, z] in degrees, "outfit" {slot: item}, "soul" (a KCD2 NPC's), "rig" (true: it has the IK rig)}],
"cutscenes": [{"level" (its level.pak), "name", "actors" {actor: character}, "start" (frame)}]}.

The Wardrobe dresses a character, one item per slot. An item is a KCD2 clothing name
(CharacterComponent.xml: all its skins, the slot from equipment_slot.xml) or a .skin/.cdf file
(game-relative in the recipe; the slot named, else the model's name). A KCD2 head, hair, beard or body
(CharacterComponent.xml) is worn in the slot head, hair, beard or body.

A KCD2 NPC is built from its soul (npcs.py): the gender's skeleton wearing the soul's looks and outfit.
Auto-casting builds the NPCs a cutscene's unmapped actors' souls give.

A KCD2 cutscene is played by the cast: each actor mapped to a character stands where the cutscene puts
it (level coordinates: the scene origin is the level's) and plays its clip keys as NLA strips; its
cameras are placed with their field of view keyed, and the Director's cuts are camera markers."""

import contextlib
import json
import math
import os
import re

import bpy
from mathutils import Quaternion

from . import (Cryengine_Importer, character_import, characters as cdfs, clothing_materials, constants, converter as
               cry_converter, cutscenes, human_rig, materials, npcs,
               sc_cover, sc_entities, sc_npcs, sc_scalp, dataforge, utilities, wardrobe)
from .import_report import ImportReport

ORIGIN = "Cast Origin"
RECIPE = "Cast Recipe"
CAST_PROPERTY = "cryengine_cast"  # On a character's armature: its name in the recipe
VERSION = 1
SLOT_PROPERTY = character_import.SLOT_PROPERTY
SKIN_FILES = (".skin", ".cdf")
_tables = {}  # Game folder -> (clothing catalogue, slot rules, clothing tints); Nones for a game without them
_souls = {}  # Game folder -> npcs.Data
PLACEHOLDER = re.compile(r"_mtl_material\d+(\.\d+)?$")
_people = {}  # Game folder -> souls() of a Star Citizen one, None for others
_databases = {}  # Game folder -> its open DataForge, while something is being built from it
LOOK_ORDER = ("Body", "Head", "Hair", "Beard")  # A beard is fitted to its head


def characters():
    """The cast's names, in the order they were added."""
    return [c["name"] for c in _load()["characters"]]


def add_character(path, location=(0, 0, 0), rotation=(0, 0, 0), converter=None, report=None, name=None):
    """Import the character at path (.cdf, .skin or .chr in an extracted game), place it (rotation
    in degrees) and add it to the recipe, named name (by default its file's). converter (a command list)
    converts its models first. Returns its name, or None after report.fail()."""
    report = report or ImportReport()
    basedir = Cryengine_Importer.get_base_dir(path)
    if basedir is None or not os.path.isfile(path):
        report.fail(f"{path}: not a character file in an extracted game")
        return None
    model = os.path.relpath(path, basedir).replace("\\", "/")
    armature = _import(basedir, model, location, rotation, converter, report, name)
    if armature is None:
        return None
    recipe = _load()
    recipe["characters"].append({"name": armature.name, "model": model, "game": basedir,
                                 "location": list(location), "rotation": list(rotation)})
    _save(recipe)
    return armature.name


def add_npc(game, soul, location=(0, 0, 0), rotation=(0, 0, 0), converter=None, unsplitter=None, report=None):
    """Build the KCD2 NPC whose soul (name or id) is in the extracted game at game: its gender's skeleton
    wearing the looks and outfit Storm's rules give it (npcs.py), named after the soul. What the game
    picks at random or the tables lack is reported. In Star Citizen's folder soul is one of souls(), or an
    actor's record. Returns its name, or None after report.fail()."""
    report = report or ImportReport()
    with _database(game) as dcb:
        if dcb is not None:
            return _add_person(dcb, game, soul, location, rotation, converter, unsplitter, report)
    data = _soul_data(game)
    name = _free_name(data.ids.get(soul, soul))  # What the game draws at random is drawn from it: a second NPC differs
    preset = npcs.preset(data, soul, seed=name)
    if preset is None:
        report.fail(f"{soul}: no human soul of that name or id in {game}")
        return None
    name = add_character(os.path.join(game, npcs.skeleton(preset.gender)), location, rotation, converter, report, name)
    if name is None:
        return None
    recipe = _load()
    _entry(recipe, name)["soul"] = preset.soul
    _save(recipe)
    for problem in [f"unreadable table {p}" for p in data.unreadable] + preset.notes:
        if problem not in report.warnings:  # Auto-casting builds several NPCs on one report
            report.add_warning(problem)
    clothes = _wardrobe(game)[0] or []
    looks = [preset.looks[k] for k in LOOK_ORDER if k in preset.looks]
    for item in looks + preset.clothes:
        if not any(c.name == item and not c.elements for c in clothes):  # Clean-shaven: a beard of no model
            wear(name, item, converter=converter, unsplitter=unsplitter, report=report)
    return name


def _add_person(dcb, game, person, location, rotation, converter, unsplitter, report):
    """add_npc for Star Citizen (sc_npcs): person is a name souls() gives, or a record's."""
    record = sc_npcs.people(dcb).get(person, person)
    preset = sc_npcs.preset(dcb, record, lambda path: character_import._read_xml(game, path))
    if preset is None or not preset.items:
        report.fail(f"{person}: nobody the game gives fixed looks in {game}")
        return None
    name = add_character(os.path.join(game, sc_npcs.SKELETONS[preset.gender]), location, rotation, converter, report, _free_name(person))
    if name is None:
        return None
    recipe = _load()
    _entry(recipe, name)["soul"] = record
    _save(recipe)
    for note in preset.notes:
        report.add_warning(note)
    for slot, item in preset.items.items():
        wear(name, item, slot, converter=converter, unsplitter=unsplitter, report=report)
    return name


@contextlib.contextmanager
def _database(game):
    """The game's DataForge if it's Star Citizen, else None; opened once for all that's done inside."""
    if game in _databases:
        yield _databases[game]
        return
    try:
        dcb = dataforge.open_dataforge(os.path.join(game, "Game2.dcb"))
    except (OSError, ValueError):
        yield None
        return
    _databases[game] = dcb
    try:
        yield dcb
    finally:
        del _databases[game]
        dcb.close()


def _free_name(name):
    """name, or the first of name.001, name.002... no object has."""
    numbered = (f"{name}.{i:03}" for i in range(1, 1000))
    return name if name not in bpy.data.objects else next(n for n in numbered if n not in bpy.data.objects)


def souls(game):
    """The souls an NPC can be built from in the extracted game at game: KCD2's, or Star Citizen's people,
    those with a name of their own first."""
    if game not in _people:
        with _database(game) as dcb:
            _people[game] = list(sc_npcs.people(dcb)) if dcb is not None else None
    return npcs.names(_soul_data(game)) if _people[game] is None else _people[game]


def _soul_data(game):
    """The game's souls, rules and tables, read once."""
    if game not in _souls:
        _souls[game] = npcs.read(game)
    return _souls[game]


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
        _forget_taken_off(entry, worn)
        _report_rules(entry, report)
        _save(recipe)
    return bool(worn)


def take_off(name, slot):
    """Take off what the character called name wears in slot: worn through the Cast, or one of its model's
    own pieces (an NPC's shirt: slots named after their attachment), which the recipe remembers."""
    character_import.take_off(_armature(name), slot)
    recipe = _load()
    entry = _entry(recipe, name)
    sc_cover.cover(_armature(name))
    sc_scalp.paint(_armature(name), entry["game"], _gender(_armature(name)))
    if entry.get("outfit", {}).pop(slot, None) is None and slot not in entry.get("taken_off", []):
        entry.setdefault("taken_off", []).append(slot)
    _save(recipe)


def _forget_taken_off(entry, slot):
    if slot in entry.get("taken_off", []):
        entry["taken_off"].remove(slot)
        if not entry["taken_off"]:
            del entry["taken_off"]


def add_rig(name, report=None):
    """Add the IK rig (human_rig) to the character called name, recorded so rebuild adds it again.
    False (with report failed) if its skeleton isn't a human's."""
    report = report or ImportReport()
    if not human_rig.add(_armature(name), report):
        return False
    recipe = _load()
    _entry(recipe, name)["rig"] = True
    _save(recipe)
    return True


def rigged(name):
    armature = _armature(name)
    return armature is not None and human_rig.has_rig(armature)


def _wear(armature, entry, item, slot, converter, unsplitter, report):
    """Wear item; returns its slot, or None after a warning."""
    with _database(entry["game"]) as dcb:
        return _put_on(dcb, armature, entry, item, slot, converter, unsplitter, report)


def _put_on(dcb, armature, entry, item, slot, converter, unsplitter, report):
    basedir = entry["game"]
    clothing = covers = None
    if item.lower().endswith(SKIN_FILES):
        relative = _recorded(item, basedir)
        elements = _file_elements(basedir, relative)
        slot = slot or os.path.splitext(os.path.basename(relative))[0]
        label = os.path.splitext(os.path.basename(relative))[0]
        covers = sc_entities.clothing_of(dcb, elements[0][0]) if dcb is not None and elements else None
    elif dcb is not None:
        label = item.split(" ")[0]
        elements = sc_npcs.elements(dcb, item, _gender(armature), lambda folder: _files(basedir, folder))
        covers = sc_entities.clothing(dcb, label)
        slot = slot or (covers.port if covers else label)
        if not elements:
            report.add_warning(f"{label}: no model to wear in the game's database")
            return None
    else:
        clothes, rules, _ = _wardrobe(basedir)
        clothing = wardrobe.find(clothes or [], item, armature.get(character_import.CHR_PROPERTY, ""))
        if clothing is None:
            report.add_warning(f"{item}: no such clothing for {entry['name']}")
            return None
        default = wardrobe.slot_for(item, rules) if clothing.kind == "Clothing" else clothing.kind.lower()
        elements, slot, label = clothing.elements, slot or default, item
        head = wardrobe.find(clothes, entry.get("outfit", {}).get("head", ""), armature.get(character_import.CHR_PROPERTY, ""))
        if clothing.kind == "Beard" and head is not None:
            elements = wardrobe.fitted(clothing, head)
    constants.basedir, constants.texture_extension = basedir, ".dds"
    meshes = character_import.wear(armature, elements, slot, label, basedir, converter, report)
    if not meshes:
        report.add_warning(f"{item}: nothing to wear (its models aren't converted or are missing)")
        entry.get("outfit", {}).pop(slot, None)
        return None
    if dcb is not None:
        for mesh in [m for m in meshes if _unpainted(m)]:  # Lashes naming a .mtl the game hasn't
            bpy.data.objects.remove(mesh)
            meshes.remove(mesh)
        for mesh in meshes if covers else ():
            sc_cover.remember(mesh, covers)
        sc_cover.cover(armature)
        sc_scalp.paint(armature, basedir, _gender(armature), converter, report)
    tints = _wardrobe(basedir)[2]
    if clothing is not None and clothing.kind == "Clothing" and tints:
        materials.dress(meshes, item, clothing.features, tints, basedir, unsplitter, report)
    if clothing is not None and clothing.kind == "Hair" and clothing.tint:
        materials.tint(meshes, clothing.tint)
    if clothing is not None and clothing.kind in ("Hair", "Beard") and head is not None:
        character_import.bake_poses(armature, head.elements[0][0], basedir)  # They follow the face
    return slot


def _gender(armature):
    return "female" if "female" in armature.get(character_import.CHR_PROPERTY, "").lower() else "male"


def _files(basedir, folder):
    path = utilities.find_file(basedir, folder)
    return os.listdir(path) if path and os.path.isdir(path) else []


def _unpainted(mesh):
    """Whether all mesh has are the materials the converter makes up for a missing .mtl."""
    return bool(mesh.data.materials) and all(m and PLACEHOLDER.search(m.name) for m in mesh.data.materials)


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
        armature = _import(entry["game"], entry["model"], entry["location"], entry["rotation"], converter, report,
                           entry["name"])
        if armature is None:
            continue
        entry = dict(entry, name=armature.name)
        for slot in entry.get("taken_off", []):
            character_import.take_off(armature, slot)
        with _database(entry["game"]):
            for slot, item in list(entry.get("outfit", {}).items()):
                path = os.path.join(entry["game"], item) if item.lower().endswith(SKIN_FILES) else item
                _wear(armature, entry, path, slot, converter, unsplitter, report)
        if entry.get("rig"):
            human_rig.add(armature, report)
        kept.append(entry)
    recipe["characters"] = kept
    _save(recipe)
    _clear_cutscenes()
    for entry in recipe.get("cutscenes", []):
        _play(entry["level"], entry["name"], entry["actors"], entry["start"], converter, report)


def add_cutscene(level_pak, name, actors, start=1, converter=None, report=None):
    """Play the level.pak's cutscene called name from frame start: actors maps its actors to the
    cast's characters (an actor left out isn't played). converter converts the clips. Recorded in the recipe."""
    report = report or ImportReport()
    if _play(level_pak, name, actors, start, converter, report):
        recipe = _load()
        recipe.setdefault("cutscenes", []).append({"level": level_pak, "name": name, "actors": dict(actors), "start": start})
        _save(recipe)


def auto_cast(level_pak, name, actors, named_only=True, converter=None, unsplitter=None, report=None):
    """Fill the level.pak's cutscene's actors that actors (actor -> character) leaves out with KCD2 NPCs
    built from their souls, reusing the cast's NPCs of that soul not playing another actor. named_only leaves
    out generic souls (no rule names them: the game picks their looks at random). Returns actors so filled."""
    report = report or ImportReport()
    filled = dict(actors)
    cutscene = cutscenes.read_cutscene(level_pak, name)
    game = _level_game(level_pak)
    if cutscene is None or game is None:
        report.fail(f"{level_pak}: no cutscene {name} in a game's Levels folder")
        return filled
    data = _soul_data(game)
    spare = [(c["soul"], c["name"]) for c in _load()["characters"] if "soul" in c and c["name"] not in filled.values()]
    for actor in cutscene.actors:
        if filled.get(actor.name):
            continue
        preset = npcs.preset(data, actor.soul)
        if preset is None or (named_only and not npcs.named(data, preset.soul)):
            reason = "no human soul" if preset is None else f"{preset.soul} is generic (named souls only)"
            report.add_warning(f"{actor.name}: {reason}, left out")
            continue
        reused = next((s for s in spare if s[0] == preset.soul), None)
        if reused:
            spare.remove(reused)
        character = reused[1] if reused else add_npc(game, preset.soul, converter=converter, unsplitter=unsplitter, report=report)
        if character:
            filled[actor.name] = character
    return filled


def _level_game(level_pak):
    """The game folder holding the level.pak: the parent of its Levels folder, or None."""
    parts = os.path.abspath(level_pak).split(os.sep)
    found = [i for i, p in enumerate(parts) if p.lower() == "levels"]
    return os.sep.join(parts[:found[-1]]) if found else None


CLIP_FPS = 30  # KCD2's clips; the converter writes one frame per key
CUTSCENE_PROPERTY = "cryengine_cutscene"  # Marks a camera a cutscene made


def _clear_cutscenes():
    """Remove the cameras and cut markers playing cutscenes made (strips go with their characters)."""
    scene = bpy.context.scene
    for marker in [m for m in scene.timeline_markers if m.camera and CUTSCENE_PROPERTY in m.camera]:
        scene.timeline_markers.remove(marker)
    for obj in [o for o in bpy.data.objects if CUTSCENE_PROPERTY in o]:
        bpy.data.objects.remove(obj)


def _play(level_pak, name, actors, start, converter, report):
    cutscene = cutscenes.read_cutscene(level_pak, name)
    if cutscene is None:
        report.fail(f"{level_pak} has no cutscene {name}")
        return False
    scene = bpy.context.scene
    fps = scene.render.fps / scene.render.fps_base
    for actor in cutscene.actors:
        armature = _armature(actors[actor.name]) if actor.name in actors else None
        if armature is None:
            continue
        place(armature[CAST_PROPERTY], actor.position,
              [math.degrees(a) for a in Quaternion(actor.rotation).to_euler()])
        _key_transform(armature, actor, start, fps)
        clips = _cutscene_clips(armature, [k.clip for k in actor.keys if k.clip], converter, report)
        keys = {o.data.shape_keys for o in armature.children_recursive if o.type == 'MESH' and o.data.shape_keys}
        for key in actor.keys:
            action = clips.get((key.clip or "").lower())
            if action is None:
                continue
            _strip(armature, name, key, action, start + key.time * fps, fps)
            face = character_import.clip_action(action.get(character_import.CLIP_FILE_PROPERTY, action.name) + character_import.FACE_SUFFIX)
            for shape_keys in keys if face else ():
                slot = next((s for s in face.slots if s.identifier == "KE" + shape_keys.name), None)
                if slot is not None:
                    _strip(shape_keys, name, key, face, start + key.time * fps, fps).action_slot = slot
    cameras = {c.name: _camera(c, start, fps) for c in cutscene.cameras}
    for time, camera in cutscene.cuts:
        scene.timeline_markers.new(camera, frame=round(start + time * fps)).camera = cameras.get(camera)
    scene.frame_end = max(scene.frame_end, math.ceil(start + cutscene.length * fps))
    return True


def _cutscene_clips(armature, names, converter, report):
    """{clip name (lower case): action} for the armature's clips of these names, converting those
    not imported before (the loose .caf clips its .chrparams takes)."""
    stem = os.path.basename(os.path.splitext(cry_converter.usda_path(armature[character_import.CHR_PROPERTY]))[0])
    action = lambda clip: character_import.clip_action(f"{stem}_anim_{clip}")
    missing = {n.lower() for n in names if action(n.lower()) is None}
    if missing:
        root, basedir = Cryengine_Importer._chrparams(armature)
        files = cdfs.loose_clips(root, basedir) if root is not None else {}
        for clip in sorted(missing - files.keys()):
            report.add_skipped(clip, f"no clip of that name for {armature.name}")
        found = [files[n] for n in sorted(missing & files.keys())]
        if found and converter:
            character_import.import_animations(armature, found, basedir, converter, report)
        elif found:
            report.add_warning(f"{armature.name}'s clips {', '.join(sorted(missing & files.keys()))} need converting: "
                               f"set up Cryengine Converter 2.2.0 or newer in the add-on preferences")
    return {n.lower(): action(n.lower()) for n in names if action(n.lower()) is not None}


def _strip(owner, track_name, key, action, frame, fps):
    """A strip playing the key's piece of the clip from frame, on the first of the owner's
    (armature's or shape keys') tracks named track_name it fits on."""
    animation = owner.animation_data or owner.animation_data_create()
    tracks = [t for t in animation.nla_tracks if t.name == track_name]
    for track in tracks + [None]:
        if track is None:
            track = animation.nla_tracks.new()
            track.name = track_name
        try:
            strip = track.strips.new(key.clip, round(frame), action)
            break
        except RuntimeError:  # It overlaps a strip on this track
            continue
    strip.action_frame_start = key.start * CLIP_FPS
    strip.action_frame_end = max(key.end * CLIP_FPS, strip.action_frame_start + 1)
    strip.scale = fps / CLIP_FPS / (key.speed or 1)
    return strip


def _key_transform(obj, keyed, start, fps, pitch=0):
    """Key the object's location and rotation by a cutscene actor's or camera's keys, each axis on
    its own (rotations Euler XYZ in degrees, pitch added to x)."""
    for i, keys in enumerate(keyed.position_keys):
        for time, value in keys:
            obj.location[i] = value
            obj.keyframe_insert("location", index=i, frame=start + time * fps)
    for i, keys in enumerate(keyed.rotation_keys):
        for time, value in keys:
            obj.rotation_euler[i] = math.radians(value + (pitch if i == 0 else 0))
            obj.keyframe_insert("rotation_euler", index=i, frame=start + time * fps)


def _camera(camera, start, fps):
    """A Blender camera where the cutscene's is, its vertical field of view keyed."""
    data = bpy.data.cameras.new(camera.name)
    data.sensor_fit = 'VERTICAL'  # Cryengine's field of view is vertical
    obj = bpy.data.objects.new(camera.name, data)
    obj[CUTSCENE_PROPERTY] = camera.name
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = _origin()
    obj.location = camera.position
    # Cryengine cameras look along y, z up; Blender's along -z, y up: 90 degrees more about x (Euler XYZ turns x first)
    obj.rotation_euler = (Quaternion(camera.rotation) @ Quaternion((1, 0, 0), math.radians(90))).to_euler('XYZ')
    _key_transform(obj, camera, start, fps, pitch=90)
    data.angle_y = math.radians(camera.fov)
    for time, fov in camera.fov_keys:
        data.angle_y = math.radians(fov)
        data.keyframe_insert("lens", frame=start + time * fps)
    return obj


def _import(basedir, model, location, rotation, converter, report, name=None):
    constants.basedir, constants.texture_extension = basedir, ".dds"  # Where its materials resolve
    armature = character_import.add_character(os.path.join(basedir, model), basedir, report, converter, name=name)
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
    for widget in {b.custom_shape for b in armature.pose.bones if b.custom_shape}:
        bpy.data.objects.remove(widget)
    for action in {c.action for b in armature.pose.bones for c in b.constraints if c.type == 'ACTION' and c.action}:
        bpy.data.actions.remove(action)  # The rig's finger curls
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
