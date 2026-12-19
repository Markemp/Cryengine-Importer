"""Star Citizen ship import: the ship's model from DataForge, with its default loadout.

The ship comes in as an armature (its helpers are skeleton joints) in a collection named after
it. Each loadout item hangs on its hardpoint's bone, and an item's own items (a gimbal's gun, a
rack's missiles) on the item's bones, so moving a bone carries what it holds. Components inside
the hull (power plant, coolers...) go in a "<ship> Components" child collection.

Its object containers (.socpak: interiors, lights) each get a "<ship> <container>" collection of
Geometry Nodes instances on the container's bone; their models' prototypes sit in an excluded
"<ship> Prototypes" collection. The entities a container places (doors, seats, props) go in its
"<ship> <container> Entities" child collection: instances too, except an entity whose class has
items of its own (a cabinet's extinguisher), which comes in as objects carrying them. Its lights
go in "<ship> <container> Lights" as real lights (see sc_lights).
"""

import math
import os

import bpy
import mathutils

from . import (constants, conversion, converter as cry_converter, instancing, materials, sc_entities, sc_lights,
               socpak, utilities)
from .collections import _find_layer_collection
from .placements import Placement
from .prefabs import override_mtl_path

PORT_PROPERTY = "sc_item_port"  # The port an item fills, on each object placed there
COMPONENTS = "{} Components"


def import_ship(dcb, name, basedir, report, converter=None, interiors=True, lights=True):
    """Import the ship called name (a short name, full record name or class id) from the
    DataForge database dcb, under the game folder basedir, with its object containers unless
    interiors is False, and their lights unless lights is False. converter (a command list) first converts, in one run, the models whose
    .usda is missing or outdated. Returns the ship's name, or None after report.fail()."""
    record = sc_entities.find_entity(dcb, name)
    model = sc_entities.entity_model(dcb, name) if record else None
    if model is None:
        report.fail(f"{name}: no such ship, or it has no model")
        return None
    name = record.name[len(sc_entities.ENTITY_PREFIX):]
    loadout = sc_entities.default_loadout(dcb, name)
    containers = _read_containers(dcb, name, basedir, report, lights) if interiors else []
    models = sc_entities.ship_models(model, loadout)
    models += sorted({b.model for _, brushes, _, _ in containers for b in brushes})
    models += sorted({m for _, _, entities, _ in containers for e in entities
                      for m in sc_entities.ship_models(sc_entities.EntityModel(e.geometry, "", ""), e.items)})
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
        _place_containers(dcb, containers, ship, root, basedir, report)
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


class _Entity:
    """A container's entity with what it shows: its model (its own, else its class's), the
    class's .mtl and the class's default loadout items that have models."""
    def __init__(self, entity, geometry, material, items):
        self.entity, self.geometry, self.material, self.items = entity, geometry, material, items


def _read_containers(dcb, name, basedir, report, lights=True):
    """[(ObjectContainer, [Brush], [_Entity], [SocLight])] for the ship's containers that are there
    to read; no lights unless lights. Entities with no model (sounds, rooms, shapes: most of them) are left out."""
    result, classes = [], {}
    for container in sc_entities.object_containers(dcb, name):
        path = os.path.join(basedir, container.file)
        if not os.path.isfile(path):
            report.add_warning(f"{container.file}: object container not found")
            continue
        files = socpak.read_socpak(path, (".soc",))
        brushes = [b for data in files.values() for b in socpak.soc_brushes(data)]
        entities = []
        for entity in (e for data in files.values() for e in socpak.soc_entities(data)):
            if entity.class_id not in classes:
                model = sc_entities.entity_model(dcb, entity.class_id) if entity.class_id else None
                items = [i for i in sc_entities.default_loadout(dcb, entity.class_id) if i.geometry] if model else []
                classes[entity.class_id] = (model, items)
            model, items = classes[entity.class_id]
            geometry = entity.geometry or (model.geometry if model else "")
            if geometry:
                entities.append(_Entity(entity, geometry, model.material if model else "", items))
        found = [light for data in files.values() for light in socpak.soc_lights(data)] if lights else []
        result.append((container, brushes, entities, found))
    return result


def _place_containers(dcb, containers, ship, root, basedir, report):
    """Each container's brushes as instances in a collection of its own, the points object
    parented to the container's bone at the container's offset (in the ship's model space);
    its entities in an Entities child collection."""
    prototypes = bpy.data.collections.new(f"{root.name} Prototypes")
    root.children.link(prototypes)
    layer = _find_layer_collection(bpy.context.view_layer.layer_collection, prototypes.name)
    if layer is not None:
        layer.exclude = True
    cache, missing = {}, set()

    def prototype_for(placement):
        return instancing.load_prototype(_usda(os.path.join(basedir, placement.mesh)), prototypes, cache,
                                         override=override_mtl_path(placement.material), report=report)

    for container, brushes, entities, lights in containers:
        stem = os.path.splitext(os.path.basename(container.file))[0]
        collection = bpy.data.collections.new(f"{root.name} {stem}")
        root.children.link(collection)
        bone = utilities.find_bone(ship, container.bone) if container.bone else None
        if container.bone and bone is None:
            report.add_warning(f"{container.file}: {ship.name} has no bone {container.bone}")
        # Ang3 is degrees, applied about x, then y, then z
        rotation = mathutils.Euler([math.radians(a) for a in container.rotation], 'XYZ')
        where = ship.matrix_world @ mathutils.Matrix.LocRotScale(container.position, rotation, None)

        def hang(obj, matrix_world):
            obj.parent = ship
            if bone is not None:
                obj.parent_type, obj.parent_bone = 'BONE', bone.name
            obj.matrix_world = matrix_world

        placements = [Placement(b.model, b.matrix, "brush", os.path.splitext(os.path.basename(b.model))[0])
                      for b in brushes]
        points, lost = instancing.place_instances(placements, collection, prototype_for)
        missing.update(p.mesh for p in lost)
        for obj in points:
            hang(obj, where)
        placed = len(brushes) - len(lost)
        if entities:
            target = bpy.data.collections.new(f"{collection.name} Entities")
            collection.children.link(target)
            instanced = [e for e in entities if not e.items]
            placements = [Placement(e.geometry, e.entity.matrix, "entity", e.entity.name,
                                    material=e.entity.material or None) for e in instanced]
            points, lost = instancing.place_instances(placements, target, prototype_for)
            missing.update(p.mesh for p in lost)
            for obj in points:
                hang(obj, where)
            placed += len(instanced) - len(lost)
            for e in (e for e in entities if e.items):
                objects = _import_model(basedir, e.geometry, e.entity.name, target, e.material)
                if objects is None:
                    missing.add(e.geometry)
                    continue
                matrix = where @ instancing.to_matrix(e.entity.matrix)
                for obj in (o for o in objects if o.parent is None):
                    hang(obj, matrix @ obj.matrix_world)
                host = next((o for o in objects if o.type == 'ARMATURE'), None)
                if host is not None:
                    _attach(dcb, e.items, host, e.entity.class_id, basedir, target, lambda: target, report)
                else:
                    report.add_warning(f"{e.entity.name}: no hardpoints to hang its own items on")
                placed += 1
        if lights:
            target = bpy.data.collections.new(f"{collection.name} Lights")
            collection.children.link(target)
            for light in lights:
                hang(sc_lights.make_light(light, target), where @ instancing.to_matrix(light.matrix) @ sc_lights.AIM)
            ship[sc_lights.STATE_PROPERTY] = "default"
        report.add_imported(f"{stem} ({placed} objects, {len(lights)} lights)")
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
