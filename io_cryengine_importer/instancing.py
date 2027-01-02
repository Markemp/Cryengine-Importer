"""Instancing backend: turns placements (placements.py) into Blender objects.

Each distinct model is imported once as a prototype, kept in a hidden
collection; placements become copies sharing its mesh data.
"""

import os
import re

import bpy
import mathutils

from . import constants, materials, utilities, weapons

HELPER_PREFIXES = ("_occlusion", "shadowproxy")  # Meshes the converter exports that the game never draws
PROTOTYPE_SUFFIX = " (prototype)"   # Keeps the plain names free for the placed objects
MODEL = "cryengine_model"           # On a prototype: its .usda and material override
_BLENDER_SUFFIX = re.compile(r"\.\d{3}$")  # Blender's name-collision suffix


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
    if prototype is not None and MODEL not in prototype:
        prototype[MODEL] = [usd_path, override or ""]
    return prototype


def known_prototypes(collection):
    """load_prototype's cache of what an earlier import left in collection."""
    models = [(tuple(obj[MODEL]), obj) for obj in collection.all_objects if MODEL in obj]
    return {(path, override) if override else path: obj for (path, override), obj in models}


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
    kept = utilities.cleanup_usd_import(new_objects)
    meshes = [o for o in kept if o.type == 'MESH']
    _drop_armatures(meshes, [o for o in kept if o.type == 'ARMATURE'])
    multi_node = len(meshes) > 1  # Decided before helpers go: the game still sees those nodes
    for obj in [m for m in meshes if m.name.lower().startswith(HELPER_PREFIXES)]:
        meshes.remove(obj)
        _remove(obj)
    for obj in meshes:
        _move_to(obj, collection)
    if not meshes:
        return None
    for obj in meshes:
        _rename_prototype(obj, obj.name)
    if not multi_node:
        # A single-node .cgf's node transform is where the piece sat in the
        # artist's scene, which CryEngine ignores.
        meshes[0].matrix_world.identity()
        return meshes[0]
    root = bpy.data.objects.new("", None)
    _rename_prototype(root, os.path.splitext(os.path.basename(usd_path))[0])
    _move_to(root, collection)
    for mesh in meshes:
        local = mesh.matrix_world.copy()
        mesh.parent = root
        mesh.matrix_local = local
    return root


def _drop_armatures(meshes, armatures):
    """A prototype is shared by every copy, so a skeleton (a door's joints) could only move them all:
    its meshes keep the rest pose where they are, and the armature goes."""
    for mesh in meshes:
        world = mesh.matrix_world.copy()
        for modifier in [m for m in mesh.modifiers if m.type == 'ARMATURE']:
            mesh.modifiers.remove(modifier)
        if mesh.parent in armatures:
            mesh.parent = None
            mesh.matrix_world = world
    for armature in armatures:
        data = armature.data
        bpy.data.objects.remove(armature)
        bpy.data.armatures.remove(data)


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
            child = bpy.data.objects.new(base_name(part), part.data)
            collection.objects.link(child)
            child.parent = obj
            child.matrix_local = part.matrix_local
        placed.append((placement, obj))
    return placed, missing


def is_character(placement):
    """Whether the placement's model is a .cdf: a skeleton and its skins, which the converter
    can't take whole and which are built as a character (never instanced: armatures can't be)."""
    return (placement.mesh or "").lower().endswith(".cdf")


def place_characters(placements, collection, basedir, report, items=None):
    """One character per placement in collection, built from its .cdf (the game path placement.mesh)
    by character_import: an armature named after the placement, its skins bound to it, at the
    placement's matrix, its equipment pack's weapon in hand (items: weapons.item_models).
    Returns ([(placement, armature)], [placements that couldn't be built])."""
    from . import character_import  # It imports much of the add-on
    placed, missing = [], []
    for placement in placements:
        objects = character_import.import_cdf(placement.mesh.replace("\\", "/"), placement.name, collection,
                                              basedir, report, character_bindings(placement, basedir, items or {}))
        if objects is None:
            missing.append(placement)
            continue
        objects[0].matrix_world = to_matrix(placement.matrix) @ objects[0].matrix_world
        placed.append((placement, objects[0]))
    return placed, missing


def character_sources(game_path, basedir, bindings=None):
    """The source files (full paths) to convert for a .cdf: the models it's built from (bindings:
    character_bindings)."""
    from . import character_import
    return [os.path.normpath(os.path.join(basedir, p)) for p in character_import.cdf_sources(game_path, basedir, bindings)]


def character_bindings(placement, basedir, items):
    """The attachments the game fills at run time for a placed character: its equipment pack's
    weapon in hand (Crysis 3), as characters.load_character's bindings."""
    weapon = weapons.primary_weapon(placement.equipment, basedir, items)
    return {weapons.HAND: weapon} if weapon else {}


NODE_GROUP = "CryEngine Instances"
TRANSFORM_ATTRIBUTE = "transform"


def place_instances(placements, collection, prototype_for):
    """Geometry Nodes instances: one point object per prototype in collection, named
    after its first placement, one point per placement carrying its world matrix,
    instanced through one shared node group. Returns ([point objects], [placements
    with no prototype])."""
    by_prototype, missing = {}, []
    for placement in placements:
        prototype = prototype_for(placement)
        if prototype is None:
            missing.append(placement)
        else:
            by_prototype.setdefault(prototype, []).append(placement)
    points = [place_matrices(group_placements[0].name, [v for p in group_placements for v in p.matrix[3::4]],
                             [v for p in group_placements for v in _column_major(p.matrix)], collection, prototype)
              for prototype, group_placements in by_prototype.items()]
    return points, missing


def place_matrices(name, positions, matrices, collection, prototype):
    """Geometry Nodes instances of prototype from flat sequences: positions xyz and
    world matrices (16 floats, column-major) per instance. Returns the point object
    ("<name> instances") in collection."""
    group = _instances_node_group()
    mesh = bpy.data.meshes.new(f"{name} instances")
    mesh.vertices.add(len(positions) // 3)
    mesh.vertices.foreach_set("co", positions)
    attribute = mesh.attributes.new(TRANSFORM_ATTRIBUTE, 'FLOAT4X4', 'POINT')
    attribute.data.foreach_set("value", matrices)
    obj = bpy.data.objects.new(mesh.name, mesh)
    collection.objects.link(obj)
    modifier = obj.modifiers.new("Instances", 'NODES')
    modifier.node_group = group
    modifier[group.interface.items_tree["Prototype"].identifier] = _prototype_collection(prototype)
    return obj


def _column_major(matrix):
    rows = (matrix[0:4], matrix[4:8], matrix[8:12], (0.0, 0.0, 0.0, 1.0))
    return [rows[r][c] for c in range(4) for r in range(4)]


def _prototype_collection(prototype):
    """A collection holding just this prototype (and its parts), for Collection Info.
    Made on first use inside the prototype's own collection."""
    collection = prototype.get("cryengine_instance_collection")
    if collection is None:
        parent = prototype.users_collection[0]
        collection = bpy.data.collections.new(prototype.name)
        parent.children.link(collection)
        for obj in [prototype, *prototype.children]:
            _move_to(obj, collection)
        prototype["cryengine_instance_collection"] = collection
    return collection


def _instances_node_group():
    group = bpy.data.node_groups.get(NODE_GROUP)
    if group is not None:
        return group
    group = bpy.data.node_groups.new(NODE_GROUP, "GeometryNodeTree")
    group.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    group.interface.new_socket("Prototype", in_out='INPUT', socket_type='NodeSocketCollection')
    group.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    nodes, links = group.nodes, group.links
    inputs = nodes.new("NodeGroupInput")
    outputs = nodes.new("NodeGroupOutput")
    info = nodes.new("GeometryNodeCollectionInfo")
    on_points = nodes.new("GeometryNodeInstanceOnPoints")
    transform = nodes.new("GeometryNodeInputNamedAttribute")
    transform.data_type = 'FLOAT4X4'
    transform.inputs["Name"].default_value = TRANSFORM_ATTRIBUTE
    set_transform = nodes.new("GeometryNodeSetInstanceTransform")
    links.new(inputs.outputs["Prototype"], info.inputs["Collection"])
    links.new(inputs.outputs["Geometry"], on_points.inputs["Points"])
    links.new(info.outputs["Instances"], on_points.inputs["Instance"])
    links.new(on_points.outputs["Instances"], set_transform.inputs["Instances"])
    links.new(transform.outputs["Attribute"], set_transform.inputs["Transform"])
    links.new(set_transform.outputs["Instances"], outputs.inputs["Geometry"])
    return group


def to_matrix(matrix):
    """A placement's row-major 3x4 tuple as a mathutils 4x4 Matrix."""
    return mathutils.Matrix((matrix[0:4], matrix[4:8], matrix[8:12], (0.0, 0.0, 0.0, 1.0)))


def _rename_prototype(obj, name):
    """Name a prototype "<name> (prototype)", keeping <name> as cryengine_name. Blender's
    ".001" suffix is dropped: the converter names a model's root Xform like its mesh,
    and the root empty (removed on cleanup) takes the plain name first."""
    name = _BLENDER_SUFFIX.sub("", name)
    obj["cryengine_name"] = name
    obj.name = name + PROTOTYPE_SUFFIX


def base_name(obj):
    """A prototype's own name, without PROTOTYPE_SUFFIX."""
    return obj.get("cryengine_name", obj.name)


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
