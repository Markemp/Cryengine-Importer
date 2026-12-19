"""Star Citizen items: models imported as objects, and loadout items hung on their hosts' hardpoints.

A host is an armature (a ship, an item, a container entity): its hardpoints are bones. No scene-wide state.
"""

import math
import os

from mathutils import Euler, Matrix

from . import constants, materials, sc_entities, utilities

PORT_PROPERTY = "sc_item_port"  # The port an item fills, on each object placed there


def attach(dcb, entries, host, entity, basedir, collection, components, report):
    """Hang each loadout entry's item on the bone of the host's helper for its port (the port's
    own name when DataForge doesn't say: ships define theirs in their vehicle XML), then the
    item's own items on it. entity is the host's entity name."""
    ports = {p.name.lower(): p for p in sc_entities.item_ports(dcb, entity)}
    for entry in entries:
        if not entry.geometry:
            continue
        port = ports.get(entry.port.lower())
        bone = utilities.find_bone(host, port.helper if port else entry.port)
        if bone is None:
            report.add_warning(f"{entry.item}: {host.name} has no hardpoint {entry.port}")
            continue
        target = components() if sc_entities.is_hull_internal(entry) else collection
        placed = import_model(basedir, entry.geometry, entry.item, target, entry.material)
        if placed is None:
            report.add_skipped(entry.item, f"no .usda for {entry.geometry}")
            continue
        where = host.matrix_world @ bone.matrix_local @ offset_matrix(port)
        for obj in (o for o in placed if o.parent is None):
            file_space = obj.matrix_world.copy()
            obj.parent, obj.parent_type, obj.parent_bone = host, 'BONE', bone.name
            obj.matrix_world = where @ file_space
            obj[PORT_PROPERTY] = entry.port
        report.add_imported(entry.item)
        item = next((o for o in placed if o.type == 'ARMATURE'), None)
        if item is not None:
            attach(dcb, entry.entries, item, entry.item, basedir, target, components, report)
        elif any(e.geometry for e in entry.entries):
            report.add_warning(f"{entry.item}: no hardpoints to hang its own items on")


def offset_matrix(port):
    """Where a port puts its item in its helper's frame (identity for no port)."""
    if port is None:
        return Matrix.Identity(4)
    rotation = Euler([math.radians(a) for a in port.rotation], 'XYZ').to_matrix().to_4x4()
    return Matrix.Translation(port.position) @ rotation


def import_model(basedir, game_path, name, collection, material=""):
    """The model's objects, named after name, in collection: its meshes bound to its skeleton
    if it has one. material (DataForge's .mtl) stands in for a .mtl the converter couldn't find.
    None if it has no .usda."""
    usda = usda_path(os.path.join(basedir, game_path))
    imported = utilities.import_usd_objects(usda)
    if imported is None:
        return None
    armature = next((o for o in imported if o.type == 'ARMATURE'), None)
    meshes = [o for o in imported if o.type == 'MESH']
    for mesh in meshes:
        mesh.name = name if armature is None and len(meshes) == 1 else f"{name}_{mesh.name}"
        if armature is not None:
            utilities.bind(mesh, armature)
    if armature is not None:
        armature.name = armature.data.name = name
        armature.data.display_type = 'STICK'
    for obj in imported:
        utilities.move_to(obj, collection)
    materials.rebuild_usd_materials(usda, meshes, constants.texture_extension)
    if material:
        materials.apply_mtl_to_placeholders(usda, meshes, material, constants.texture_extension)
    return imported


def usda_path(source):
    """The .usda the converter writes for a source model."""
    return os.path.splitext(source)[0] + ".usda"
