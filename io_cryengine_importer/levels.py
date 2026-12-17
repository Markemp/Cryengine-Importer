"""Import a CryEngine level (level.pak + terrain.dat + mission) into Blender.

Reads the level straight from its pak (level_pak.py), turns terrain.dat's
brushes and vegetation and the mission's entities into placements
(terrain_dat.py, mission.py, placements.py) and places them through the
shared instancing backend (instancing.py).

<level>
  <level> Prototypes  (excluded)
  Brushes
  Hidden In Game      (excluded: collision proxies, HiddenInGame / nodraw entities)
  Vegetation          (excluded)
  Entities
    <layer>           (all but "main" excluded; lights go in their layer too)
  Destroyed           (excluded: destructibles' destroyed models)
  <level> Missing     (boxes for models with no .usda)
"""

import collections
import os

import bpy

from . import instancing, level_pak, mission, terrain_dat
from .collections import _find_layer_collection
from .placements import flatten, placements_from_terrain, use_instances
from .prefabs import _make_light, override_mtl_path

LEVEL_PREFIX = "%level%/"
COLLISION_PROXY = "collision_proxy"  # Designer collision volumes' .mtl (Materials/designtools/collision_proxy_*.mtl)
NODRAW = "nodraw"                    # The editor's invisible material (Objects/editor/nodraw)
MAIN_LAYER = "main"                  # The base map; other layers are game modes
NO_LAYER = "No Layer"
PLACEHOLDER_MESH = "CryEngine placeholder"


def import_level(level_pak_path, basedir, report, mode='AUTO', vegetation=True, entities=True):
    """Import a level's terrain.dat brushes and vegetation and its mission entities
    under a collection named after the level. mode: 'AUTO' / 'OBJECTS' / 'INSTANCES'.
    Returns the level name, or None after report.fail()."""
    level_dir = os.path.dirname(level_pak_path)
    level = os.path.basename(level_dir)
    try:
        files = level_pak.open_level(level_pak_path)
        if files.terrain is None:
            report.fail(f"{level}: no terrain/terrain.dat in level.pak or terrain.pak")
            return None
        data = files.terrain
        header = terrain_dat.read_header(data)
        tables = terrain_dat.read_tables(data)
        records = terrain_dat.read_objects(data, terrain_dat.skip_terrain(data, tables.end, header))
        placements = placements_from_terrain(tables, records, level_pak.layer_names(files.leveldata))
        others = []
        if entities:
            entity_placements, others = flatten(mission.parse_mission(files.mission))
            placements += entity_placements
    except ValueError as e:
        report.fail(f"{level}: {e}")
        return None
    if not vegetation:
        placements = [p for p in placements if p.kind != "vegetation"]

    root = _new_collection(level, bpy.context.scene.collection)
    prototypes = _new_collection(f"{level} Prototypes", root, exclude=True)
    cache = {}

    def usd_path(placement):
        mesh = placement.mesh.replace("\\", "/")
        if mesh.lower().startswith(LEVEL_PREFIX):
            folder, mesh = level_dir, mesh[len(LEVEL_PREFIX):]
        else:
            folder = basedir
        return os.path.normpath(os.path.join(folder, os.path.splitext(mesh)[0] + ".usda"))

    def prototype_for(placement):
        return instancing.load_prototype(usd_path(placement), prototypes, cache,
                                         override=override_mtl_path(placement.material), report=report)

    place = instancing.place_instances if use_instances(mode, len(placements)) else instancing.place_objects
    targets = {}  # collection -> placements, in creation order

    def target(name, parent=root, exclude=False):
        if name not in targets:
            targets[name] = (_new_collection(name, parent, exclude=exclude), [])
        return targets[name]

    target("Brushes")
    for placement in placements:
        if placement.kind == "vegetation":
            target("Vegetation", exclude=True)[1].append(placement)
        elif _hidden_in_game(placement, prototype_for):
            target("Hidden In Game", exclude=True)[1].append(placement)
        elif placement.kind == "brush":
            target("Brushes")[1].append(placement)
        elif placement.kind == "destroyed":
            target("Destroyed", exclude=True)[1].append(placement)
        else:
            _layer_collection(target, placement.layer)[1].append(placement)
    if others:
        _add_lights_and_report_others(others, target, report)

    missing = []
    for collection, kind_placements in targets.values():
        if not kind_placements:
            continue
        _, kind_missing = place(kind_placements, collection, prototype_for)
        missing += kind_missing
        skipped = set(map(id, kind_missing))
        for placement in kind_placements:
            if id(placement) not in skipped:
                report.add_imported(placement.name)
    _add_placeholders(missing, root, level, usd_path, report)
    return level


def _layer_collection(target, layer):
    entities = target("Entities")[0]
    name = layer or NO_LAYER
    return target(name, entities, exclude=name.lower() != MAIN_LAYER)


def _hidden_in_game(placement, prototype_for):
    """Editor helpers and invisible volumes: HiddenInGame entities, models drawn with
    the editor's nodraw material, and collision proxies."""
    if placement.hidden:
        return True
    material = (placement.material or "").replace("\\", "/")
    if material.rsplit("/", 1)[-1].lower() == NODRAW:
        return True
    return placement.kind != "vegetation" and _is_collision_proxy(prototype_for(placement))


def _add_lights_and_report_others(others, target, report):
    """Lights (not ambient ones) into their layer's collection; one report line per
    class of entity without a model."""
    skipped = collections.Counter()
    ambient = 0
    for obj, world, _ in others:
        if obj.type != "Entity":
            continue
        if obj.entity_class != "Light" or obj.hidden_in_game:
            skipped[obj.entity_class] += 1
            continue
        options = obj.properties.get("Options")
        if isinstance(options, dict) and options.get("bAmbientLight") == "1":
            ambient += 1
            continue
        light = _make_light(obj, _layer_collection(target, obj.layer)[0], report)
        light.matrix_world = instancing.to_matrix(world)
    if ambient:
        report.add_skipped("Light", f"{ambient} ambient light{'s' if ambient != 1 else ''} (bAmbientLight) "
                                    f"not imported: CryEngine's stand-in for bounce lighting")
    for entity_class, count in sorted(skipped.items(), key=lambda item: str(item[0])):
        report.add_skipped(entity_class, f"{count} entit{'ies' if count != 1 else 'y'} without a model")


def _is_collision_proxy(prototype):
    """True if every material the converter tagged on the prototype's meshes comes
    from a collision_proxy .mtl: invisible in game, so imported hidden."""
    if prototype is None:
        return False
    meshes = [o for o in (prototype, *prototype.children_recursive) if o.type == 'MESH']
    mtls = [slot.get("mtl", "") for o in meshes for slot in o.get("cryengine_slots", ())]
    return bool(mtls) and all(COLLISION_PROXY in mtl.lower() for mtl in mtls)


def _add_placeholders(missing, root, level, usd_path, report):
    """A wireframe box per placement whose model has no .usda (from its world AABB),
    and one report line per model."""
    if not missing:
        return
    collection = _new_collection(f"{level} Missing", root)
    mesh = bpy.data.meshes.get(PLACEHOLDER_MESH) or _unit_cube()
    for placement in missing:
        if placement.bounds is None:
            continue
        low, high = placement.bounds[:3], placement.bounds[3:]
        box = bpy.data.objects.new(placement.name, mesh)
        box.display_type = 'WIRE'
        box.location = [(a + b) / 2 for a, b in zip(low, high)]
        box.scale = [max(b - a, 0.01) for a, b in zip(low, high)]
        collection.objects.link(box)
    by_mesh = collections.defaultdict(list)
    for placement in missing:
        by_mesh[placement.mesh].append(placement)
    for mesh_path, group in by_mesh.items():
        count = len(group)
        report.add_skipped(group[0].name, f"no .usda for {mesh_path} ({usd_path(group[0])}); "
                                          f"{count} placement{'s' if count != 1 else ''} shown as boxes")


def _unit_cube():
    mesh = bpy.data.meshes.new(PLACEHOLDER_MESH)
    corners = [(x, y, z) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    mesh.from_pydata(corners, [], faces)
    return mesh


def _new_collection(name, parent, exclude=False):
    collection = bpy.data.collections.new(name)
    parent.children.link(collection)
    if exclude:
        layer = _find_layer_collection(bpy.context.view_layer.layer_collection, collection.name)
        if layer is not None:
            layer.exclude = True
    return collection
