"""Star Citizen ship import: the ship's model from DataForge, with its default loadout.

The ship comes in as an armature (its helpers are skeleton joints) in a collection named after
it. Each loadout item hangs on its hardpoint's bone, and an item's own items (a gimbal's gun, a
rack's missiles) on the item's bones, so moving a bone carries what it holds. Components inside
the hull (power plant, coolers...) go in a "<ship> Components" child collection.

Its object containers (.socpak: interiors, lights) each get a "<ship> <container>" collection of
Geometry Nodes instances on the container's bone; their models' prototypes sit in an excluded
"<ship> Prototypes" collection.
"""

import math
import os

import bpy
import mathutils

from . import (constants, conversion, converter as cry_converter, instancing, materials, sc_entities, socpak,
               utilities)
from .collections import _find_layer_collection
from .placements import Placement

PORT_PROPERTY = "sc_item_port"  # The port an item fills, on each object placed there
COMPONENTS = "{} Components"


def import_ship(dcb, name, basedir, report, converter=None, interiors=True):
    """Import the ship called name (a short name, full record name or class id) from the
    DataForge database dcb, under the game folder basedir, with its object containers unless
    interiors is False. converter (a command list) first converts, in one run, the models whose
    .usda is missing or outdated. Returns the ship's name, or None after report.fail()."""
    record = sc_entities.find_entity(dcb, name)
    model = sc_entities.entity_model(dcb, name) if record else None
    if model is None:
        report.fail(f"{name}: no such ship, or it has no model")
        return None
    name = record.name[len(sc_entities.ENTITY_PREFIX):]
    loadout = sc_entities.default_loadout(dcb, name)
    containers = _read_containers(dcb, name, basedir, report) if interiors else []
    models = sc_entities.ship_models(model, loadout)
    models += sorted({b.model for _, brushes in containers for b in brushes})
    sources = list(dict.fromkeys(os.path.normpath(os.path.join(basedir, p)) for p in models))
    minimum = cry_converter.SC_MINIMUM_VERSION
    conversion.convert_models([s for s in sources if cry_converter.conversion_reason(s, _usda(s), minimum)],
                              basedir, converter, report, minimum)

    root = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(root)
    placed = _import_model(basedir, model.geometry, name, root)
    ship = next((o for o in placed or () if o.type == 'ARMATURE'), None)
    if ship is None:
        for obj in placed or ():
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(root)
        report.fail(f"{model.geometry}: no skeleton in its .usda (or no .usda); convert it first")
        return None
    _attach(dcb, loadout, ship, name, basedir, root, lambda: _components(root), report)
    if containers:
        _place_containers(containers, ship, root, basedir, report)
    palette = sc_entities.tint_palette(dcb, model.tint_palette) if model.tint_palette else None
    if palette is not None:
        # The ship's materials share this group by the palette's name (their .mtl's DefaultPalette).
        materials.set_sc_palette(materials.sc_palette_group(palette.name.lower()), palette, model.wear)
    return name


def _attach(dcb, entries, host, entity, basedir, collection, components, report):
    """Hang each loadout entry's item on the bone of the host's helper for its port (the port's
    own name when DataForge doesn't say: ships define theirs in their vehicle XML), then the
    item's own items on it. entity is the host's entity name."""
    helpers = {p.name.lower(): p.helper for p in sc_entities.item_ports(dcb, entity)}
    for entry in entries:
        if not entry.geometry:
            continue
        bone = utilities.find_bone(host, helpers.get(entry.port.lower(), entry.port))
        if bone is None:
            report.add_warning(f"{entry.item}: {host.name} has no hardpoint {entry.port}")
            continue
        target = components() if sc_entities.is_hull_internal(entry) else collection
        placed = _import_model(basedir, entry.geometry, entry.item, target, entry.material)
        if placed is None:
            report.add_skipped(entry.item, f"no .usda for {entry.geometry}")
            continue
        where = host.matrix_world @ bone.matrix_local
        for obj in (o for o in placed if o.parent is None):
            file_space = obj.matrix_world.copy()
            obj.parent, obj.parent_type, obj.parent_bone = host, 'BONE', bone.name
            obj.matrix_world = where @ file_space
            obj[PORT_PROPERTY] = entry.port
        report.add_imported(entry.item)
        item = next((o for o in placed if o.type == 'ARMATURE'), None)
        if item is not None:
            _attach(dcb, entry.entries, item, entry.item, basedir, target, components, report)
        elif any(e.geometry for e in entry.entries):
            report.add_warning(f"{entry.item}: no hardpoints to hang its own items on")


def _import_model(basedir, game_path, name, collection, material=""):
    """The model's objects, named after name, in collection: its meshes bound to its skeleton
    if it has one. material (DataForge's .mtl) stands in for a .mtl the converter couldn't find.
    None if it has no .usda."""
    usda = _usda(os.path.join(basedir, game_path))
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


def _read_containers(dcb, name, basedir, report):
    """[(ObjectContainer, [Brush])] for the ship's containers that are there to read."""
    result = []
    for container in sc_entities.object_containers(dcb, name):
        path = os.path.join(basedir, container.file)
        if not os.path.isfile(path):
            report.add_warning(f"{container.file}: object container not found")
            continue
        files = socpak.read_socpak(path, (".soc",))
        result.append((container, [b for data in files.values() for b in socpak.soc_brushes(data)]))
    return result


def _place_containers(containers, ship, root, basedir, report):
    """Each container's brushes as instances in a collection of its own, the points object
    parented to the container's bone at the container's offset (in the ship's model space)."""
    prototypes = bpy.data.collections.new(f"{root.name} Prototypes")
    root.children.link(prototypes)
    layer = _find_layer_collection(bpy.context.view_layer.layer_collection, prototypes.name)
    if layer is not None:
        layer.exclude = True
    cache, missing = {}, set()

    def prototype_for(placement):
        return instancing.load_prototype(_usda(os.path.join(basedir, placement.mesh)), prototypes, cache)

    for container, brushes in containers:
        stem = os.path.splitext(os.path.basename(container.file))[0]
        collection = bpy.data.collections.new(f"{root.name} {stem}")
        root.children.link(collection)
        placements = [Placement(b.model, b.matrix, "brush", os.path.splitext(os.path.basename(b.model))[0])
                      for b in brushes]
        points, lost = instancing.place_instances(placements, collection, prototype_for)
        missing.update(p.mesh for p in lost)
        bone = utilities.find_bone(ship, container.bone) if container.bone else None
        if container.bone and bone is None:
            report.add_warning(f"{container.file}: {ship.name} has no bone {container.bone}")
        # Ang3 is degrees, applied about x, then y, then z
        rotation = mathutils.Euler([math.radians(a) for a in container.rotation], 'XYZ')
        where = ship.matrix_world @ mathutils.Matrix.LocRotScale(container.position, rotation, None)
        for obj in points:
            obj.parent = ship
            if bone is not None:
                obj.parent_type, obj.parent_bone = 'BONE', bone.name
            obj.matrix_world = where
        report.add_imported(f"{stem} ({len(brushes) - len(lost)} objects)")
    for model in sorted(missing):
        report.add_skipped(model, "no .usda")


def _components(root):
    """root's collection for the components inside the hull."""
    name = COMPONENTS.format(root.name)
    collection = root.children.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
        root.children.link(collection)
    return collection


def _usda(source):
    return os.path.splitext(source)[0] + ".usda"
