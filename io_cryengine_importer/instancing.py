"""Instancing backend: turns placements (placements.py) into Blender objects.

Each distinct model is imported once as a prototype, kept in a hidden
collection; placements become copies sharing its mesh data.
"""

import os

import bpy

from . import constants, materials, utilities


def load_prototype(usd_path, collection, cache):
    """The prototype for a .usda: imported on first use, then taken from cache
    (keyed by path). Returns its root object, or None if the file is missing or
    the import gave no mesh; failures are cached too."""
    if usd_path in cache:
        return cache[usd_path]
    cache[usd_path] = prototype = _import(usd_path, collection)
    return prototype


def _import(usd_path, collection):
    if not os.path.isfile(usd_path):
        return None
    before = set(bpy.data.objects)
    try:
        utilities.import_usd(usd_path, import_meshes=True, import_materials=True, import_usd_preview=True,
                             mtl_name_collision_mode='REFERENCE_EXISTING')
    except RuntimeError as e:
        print(f"  USD import failed: {usd_path} ({e})")
        return None
    new_objects = list(set(bpy.data.objects) - before)
    materials.rebuild_usd_materials(usd_path, new_objects, constants.texture_extension)
    meshes = [o for o in utilities.cleanup_usd_import(new_objects) if o.type == 'MESH']
    for obj in meshes:
        _move_to(obj, collection)
    if not meshes:
        return None
    if len(meshes) == 1:
        return meshes[0]
    root = bpy.data.objects.new(os.path.splitext(os.path.basename(usd_path))[0], None)
    _move_to(root, collection)
    for mesh in meshes:
        local = mesh.matrix_world.copy()
        mesh.parent = root
        mesh.matrix_local = local
    return root


def _move_to(obj, collection):
    if obj.name not in collection.objects:
        collection.objects.link(obj)
    for other in list(obj.users_collection):
        if other != collection:
            other.objects.unlink(obj)
