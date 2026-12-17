"""Instancing backend: turns placements (placements.py) into Blender objects.

Each distinct model is imported once as a prototype, kept in a hidden
collection; placements become copies sharing its mesh data.
"""

import os

import bpy
import mathutils

from . import constants, materials, utilities

HELPER_PREFIXES = ("_occlusion",)  # Meshes the converter exports that the game never draws


def load_prototype(usd_path, collection, cache, override=None, report=None):
    """The prototype for a .usda, optionally with a material override (.mtl path):
    imported on first use, then taken from cache. Returns its root object, or None
    if the file is missing or the import gave no mesh; failures are cached too.

    An override prototype is a copy of the model's own with copied mesh data, so
    copies of the model without the override keep their materials. If the
    override .mtl can't be read, the model's own prototype is used and reported."""
    key = (usd_path, override) if override else usd_path
    if key in cache:
        return cache[key]
    if override:
        base = load_prototype(usd_path, collection, cache)
        prototype = _with_override(base, usd_path, override, collection, report) if base else None
    else:
        prototype = _import(usd_path, collection)
    cache[key] = prototype
    return prototype


def _with_override(base, usd_path, override, collection, report):
    copy = _copy(base, collection)
    parts = [copy] if copy.type == 'MESH' else list(copy.children)
    if materials.apply_mtl_override(usd_path, parts, override, constants.texture_extension):
        return copy
    for obj in parts + ([] if copy in parts else [copy]):
        _remove(obj)
    if report is not None:
        report.add_warning(f"Material {override} not found for {os.path.basename(usd_path)}; kept the model's own")
    return base


def _copy(prototype, collection):
    """A copy of a prototype with its own mesh data."""
    copy = prototype.copy()
    if copy.data is not None:
        copy.data = prototype.data.copy()
    collection.objects.link(copy)
    for part in prototype.children:
        child = part.copy()
        child.data = part.data.copy()
        collection.objects.link(child)
        child.parent = copy
        child.matrix_local = part.matrix_local
    return copy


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
    multi_node = len(meshes) > 1  # Decided before helpers go: the game still sees those nodes
    for obj in [m for m in meshes if m.name.lower().startswith(HELPER_PREFIXES)]:
        meshes.remove(obj)
        _remove(obj)
    for obj in meshes:
        _move_to(obj, collection)
    if not meshes:
        return None
    if not multi_node:
        # A single-node .cgf's node transform is where the piece sat in the
        # artist's scene, which CryEngine ignores (see prefabs._handle_geometry).
        meshes[0].matrix_world.identity()
        return meshes[0]
    root = bpy.data.objects.new(os.path.splitext(os.path.basename(usd_path))[0], None)
    _move_to(root, collection)
    for mesh in meshes:
        local = mesh.matrix_world.copy()
        mesh.parent = root
        mesh.matrix_local = local
    return root


def place_objects(placements, collection, prototype_for):
    """One object per placement in collection, sharing its prototype's mesh data
    (a container Empty with shared parts for a multi-mesh prototype).
    prototype_for(placement) gives the prototype root or None.
    Returns ([(placement, object)], [placements with no prototype])."""
    placed, missing = [], []
    for placement in placements:
        prototype = prototype_for(placement)
        if prototype is None:
            missing.append(placement)
            continue
        obj = bpy.data.objects.new(placement.name, prototype.data)
        collection.objects.link(obj)
        obj.matrix_world = to_matrix(placement.matrix)
        for part in prototype.children:
            child = bpy.data.objects.new(part.name, part.data)
            collection.objects.link(child)
            child.parent = obj
            child.matrix_local = part.matrix_local
        placed.append((placement, obj))
    return placed, missing


def to_matrix(matrix):
    """A placement's row-major 3x4 tuple as a mathutils 4x4 Matrix."""
    return mathutils.Matrix((matrix[0:4], matrix[4:8], matrix[8:12], (0.0, 0.0, 0.0, 1.0)))


def _remove(obj):
    data = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if isinstance(data, bpy.types.Mesh) and data.users == 0:
        bpy.data.meshes.remove(data)


def _move_to(obj, collection):
    if obj.name not in collection.objects:
        collection.objects.link(obj)
    for other in list(obj.users_collection):
        if other != collection:
            other.objects.unlink(obj)
