"""Import a CryEngine level (level.pak + terrain.dat) into Blender.

Reads the level straight from its pak (level_pak.py), turns terrain.dat's
brushes and vegetation into placements (terrain_dat.py, placements.py) and
places them through the shared instancing backend (instancing.py).
"""

import collections
import os

import bpy

from . import constants, instancing, level_pak, terrain_dat
from .collections import _find_layer_collection
from .placements import placements_from_terrain, use_instances
from .prefabs import override_mtl_path

LEVEL_PREFIX = "%level%/"
COLLISION_PROXY = "collision_proxy"  # Designer collision volumes' .mtl (Materials/designtools/collision_proxy_*.mtl)
PLACEHOLDER_MESH = "CryEngine placeholder"


def import_level(level_pak_path, basedir, report, mode='AUTO', vegetation=True):
    """Import a level's terrain.dat brushes (and vegetation) under a collection named
    after the level. mode: 'AUTO' / 'OBJECTS' / 'INSTANCES'. Returns the level name,
    or None after report.fail()."""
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
    missing = []
    brushes, proxies = [], []
    for placement in placements:
        if placement.kind == "brush":
            (proxies if _is_collision_proxy(prototype_for(placement)) else brushes).append(placement)
    groups = (("Brushes", brushes, False),
              ("Collision Proxies", proxies, True),
              ("Vegetation", [p for p in placements if p.kind == "vegetation"], True))
    for name, kind_placements, exclude in groups:
        if not kind_placements:
            continue
        collection = _new_collection(name, root, exclude=exclude)
        _, kind_missing = place(kind_placements, collection, prototype_for)
        missing += kind_missing
        skipped = set(map(id, kind_missing))
        for placement in kind_placements:
            if id(placement) not in skipped:
                report.add_imported(placement.name)
    _add_placeholders(missing, root, level, usd_path, report)
    return level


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
