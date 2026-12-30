"""Star Citizen object containers (.socpak): what one holds, and placing it in the scene.

A container's brushes go in its collection, as Geometry Nodes instances or as objects; the
entities it places (doors, seats, props) in an "Entities" child collection, as instances too
except an entity whose class has items of its own (a cabinet's extinguisher), which comes in as
objects carrying them; its lights in a "Lights" child collection (see sc_lights); its decals
(rust, puddles, markings) in a "Decals" one, once everything they can land on is there (see decals).

A .socpak imported on its own (import_socpak) comes in under an empty named after it, with its
child containers in nested collections, as objects or, past placements.INSTANCES_THRESHOLD, instances.
"""

import collections  # the standard library's: the add-on's own is .collections
import os
from dataclasses import dataclass, replace

import bpy
import mathutils
import numpy as np

from . import decals as image_decals, instancing, placements, sc_animations, sc_entities, sc_items, sc_lights, socpak, utilities
from .collections import _find_layer_collection
from .placements import Placement
from .prefabs import override_mtl_path


@dataclass
class Entity:
    """A container's entity with what it shows: its model (its own, else its class's), the
    class's .mtl and the class's default loadout items that have models."""
    entity: socpak.SocEntity
    geometry: str
    material: str
    items: list

    def is_object(self):
        """Whether it comes in as an object, never an instance: it carries items, or its model is
        a character definition (an armature)."""
        return bool(self.items) or self.geometry.lower().endswith(".cdf")


@dataclass
class Container:
    """What a .socpak holds: brushes, entities that show a model, lights, child containers and decals."""
    file: str
    brushes: list
    entities: list
    lights: list
    children: list
    decals: list

    def models(self):
        """The game paths of every model it places, its entities' items' included."""
        return ([b.model for b in self.brushes]
                + [m for e in self.entities
                   for m in sc_entities.ship_models(sc_entities.EntityModel(e.geometry, "", ""), e.items)])

    def materials(self):
        """{model: the .mtl DataForge names for it} for its entities and their items."""
        return {m: mtl for e in self.entities
                for m, mtl in sc_entities.model_materials(sc_entities.EntityModel(e.geometry, e.material, ""),
                                                           e.items).items()}


def read_container(dcb, path, file, lights=True, classes=None, decals=True):
    """The Container at path (file: its game path). Entity classes come from the DataForge
    database dcb (None: only entities naming their own model, without items); classes caches
    them across calls. Entities with no model (sounds, rooms, shapes: most of them) are left out.
    The meshes the .socpak holds itself (Designer brushes) are unpacked beside it for converting."""
    classes = {} if classes is None else classes
    socpak.extract_meshes(path)
    files = socpak.read_socpak(path)
    socs = [data for name, data in files.items() if name.lower().endswith(".soc")]
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    own_xml = next((data for name, data in files.items() if name.lower() == stem + ".xml"), None)
    entities = []
    for entity in (e for data in socs for e in socpak.soc_entities(data)):
        if entity.class_id not in classes:
            model = sc_entities.entity_model(dcb, entity.class_id) if dcb and entity.class_id else None
            items = [i for i in sc_entities.default_loadout(dcb, entity.class_id) if i.geometry] if model else []
            classes[entity.class_id] = (model, items)
        model, items = classes[entity.class_id]
        geometry = entity.geometry or (model.geometry if model else "")
        if geometry:
            entities.append(Entity(entity, geometry, model.material if model else "", items))
    objects = [socpak.soc_objects(data) for data in socs]
    return Container(file, [b for brushes, _ in objects for b in brushes], entities,
                     [light for data in socs for light in socpak.soc_lights(data)] if lights else [],
                     socpak.container_children(own_xml) if own_xml else [],
                     [d for _, found in objects for d in found] if decals else [])


class Prototypes:
    """Models loaded once into an excluded "<root> Prototypes" collection under root, for
    placements to share; remembers the models that have no .usda."""
    def __init__(self, root, basedir, report):
        self.collection = bpy.data.collections.new(f"{root.name} Prototypes")
        root.children.link(self.collection)
        layer = _find_layer_collection(bpy.context.view_layer.layer_collection, self.collection.name)
        if layer is not None:
            layer.exclude = True
        self.basedir, self.report, self.cache, self.missing = basedir, report, {}, set()
        self._animated = {}

    def animated(self, model):
        """Whether the model has clips, so its copies come in as objects of their own (asked once per model)."""
        if model not in self._animated:
            self._animated[model] = sc_animations.animated(os.path.join(self.basedir, model), self.basedir)
        return self._animated[model]

    def __call__(self, placement):
        return instancing.load_prototype(sc_items.usda_path(os.path.join(self.basedir, placement.mesh)),
                                         self.collection, self.cache,
                                         override=override_mtl_path(placement.material), report=self.report)

    def report_missing(self):
        for model in sorted(self.missing):
            self.report.add_skipped(model, "no .usda")


def place_container(dcb, container, collection, where, parent, prototypes, basedir, report, instances=True,
                    converter=None):
    """Place what container holds in collection (and its Entities and Lights children) at the
    world matrix where; parent(obj) parents each top-level object. Brushes and entities are
    Geometry Nodes instances, or objects unless instances. Animated models (doors, elevators: clips
    beside them) are objects of their own, each with its armature and clips (converted with converter
    if they aren't yet), to open and close as parts. Returns (objects placed, lights placed)."""
    def hang(obj, matrix_world):
        parent(obj)
        obj.matrix_world = matrix_world

    def place(placements, target):
        if instances:
            points, lost = instancing.place_instances(placements, target, prototypes)
            for obj in points:
                hang(obj, where)
        else:
            placed, lost = instancing.place_objects(placements, target, prototypes)
            for _, obj in placed:
                hang(obj, where @ obj.matrix_world)
        prototypes.missing.update(p.mesh for p in lost)
        return len(placements) - len(lost)

    def animate(placement, target):
        objects = sc_items.import_model(basedir, placement.mesh, placement.name, target, report,
                                        placement.material or "")
        if objects is None:
            prototypes.missing.add(placement.mesh)
            return 0
        matrix = where @ instancing.to_matrix(placement.matrix)
        for obj in (o for o in objects if o.parent is None):
            hang(obj, matrix @ obj.matrix_world)
        armature = next((o for o in objects if o.type == 'ARMATURE'), None)
        if armature is not None:
            sc_animations.import_clips(armature, os.path.join(basedir, placement.mesh), basedir, converter, report)
        return 1

    def place_all(placements, target):
        moving = [p for p in placements if prototypes.animated(p.mesh)]
        return (place([p for p in placements if p not in moving], target)
                + sum(animate(p, target) for p in moving))

    count = place_all([Placement(b.model, b.matrix, "brush", os.path.splitext(os.path.basename(b.model))[0])
                       for b in container.brushes], collection)
    if container.entities:
        target = bpy.data.collections.new(f"{collection.name} Entities")
        collection.children.link(target)
        count += place_all([Placement(e.geometry, e.entity.matrix, "entity", e.entity.name,
                                      material=e.entity.material or None)
                            for e in container.entities if not e.is_object()], target)
        for e in (e for e in container.entities if e.is_object()):
            helpers = {}
            objects = sc_items.import_model(basedir, e.geometry, e.entity.name, target, report, e.material, helpers)
            if objects is None:
                prototypes.missing.add(e.geometry)
                continue
            matrix = where @ instancing.to_matrix(e.entity.matrix)
            for obj in (o for o in objects if o.parent is None):
                hang(obj, matrix @ obj.matrix_world)
            host = sc_items.host_of(objects)
            if host is not None:
                sc_items.attach(dcb, e.items, host, e.entity.class_id, basedir, target, lambda: target, report, helpers)
            count += 1
    if container.lights:
        target = bpy.data.collections.new(f"{collection.name} Lights")
        collection.children.link(target)
        for light in container.lights:
            hang(sc_lights.make_light(light, target), where @ instancing.to_matrix(light.matrix) @ sc_lights.AIM)
    return count, len(container.lights)


def add_decals(placed, objects, report):
    """The decals of placed, [(Container, its collection, its world matrix, parent(obj))], each container's in a
    "Decals" child collection: copies of what they cover among objects, whichever container that is in. They
    stay off what moves (doors, elevators)."""
    found = [(at, decal) for at, (container, *_) in enumerate(placed) for decal in container.decals]
    groups = collections.defaultdict(list)
    for (at, decal), lift in zip(found, image_decals.stacked([d.priority for _, d in found])):
        where = np.array(placed[at][2])
        axes = where[:3, :3] @ np.reshape(decal.axes, (3, 3))
        moved = replace(decal, position=tuple(where[:3, :3] @ decal.position + where[:3, 3]), axes=tuple(axes.ravel()))
        groups[at, decal.material, True].append((moved, lift))
    targets = {}

    def collection_for(at):
        if at not in targets:
            targets[at] = bpy.data.collections.new(f"{placed[at][1].name} Decals")
            placed[at][1].children.link(targets[at])
        return targets[at]

    if groups:
        bpy.context.view_layer.update()
        # A door's armature hangs on something; a ship's own doesn't, and its hull takes decals
        still = {o for o in objects if o.parent is None or o.parent.parent is None or sc_animations.CLIPS_PROPERTY not in o.parent}
        for at, obj in image_decals.add_decals(groups, [], still, collection_for, report):
            placed[at][3](obj)
            obj.matrix_world = mathutils.Matrix()


def import_socpak(path, basedir, report, dcb=None, converter=None, children=True, lights=True, decals=True):
    """Import the .socpak at path (under the game folder basedir) and, if children, the containers
    it places, recursively. dcb (the DataForge database, or None) gives entities their class's model
    and items. converter (a command list) first converts the models whose .usda is missing or
    outdated. Returns the root empty's name."""
    tree = _read_tree(dcb, path, os.path.relpath(path, basedir).replace("\\", "/"), basedir, report, children,
                      lights, decals)
    models = {m for container, _, _ in tree for m in container.models()}
    mtls = {m: mtl for container, _, _ in tree for m, mtl in container.materials().items()}
    sc_items.convert_models(basedir, sorted(models), mtls, converter, report)

    stem = os.path.splitext(os.path.basename(path))[0]
    root = bpy.data.collections.new(stem)
    bpy.context.scene.collection.children.link(root)
    host = bpy.data.objects.new(stem, None)
    root.objects.link(host)
    count = sum(len(c.brushes) + sum(not e.is_object() for e in c.entities) for c, _, _ in tree)
    instances = placements.use_instances('AUTO', count)
    prototypes = Prototypes(root, basedir, report)
    made, placed_containers = {-1: None}, []
    for index, (container, matrix, parent_index) in enumerate(tree):
        if parent_index < 0:
            collection = root
        else:
            collection = bpy.data.collections.new(os.path.splitext(os.path.basename(container.file))[0])
            made[parent_index].children.link(collection)
        made[index] = collection
        placed_containers.append((container, collection, instancing.to_matrix(matrix), lambda obj: setattr(obj, "parent", host)))
        placed, lit = place_container(dcb, container, collection, instancing.to_matrix(matrix),
                                      lambda obj: setattr(obj, "parent", host), prototypes, basedir, report, instances,
                                      converter)
        if lit:
            host[sc_lights.STATE_PROPERTY] = "default"
        report.add_imported(f"{collection.name} ({placed} objects, {lit} lights)")
    add_decals(placed_containers, set(root.all_objects), report)
    prototypes.report_missing()
    if any(sc_animations.CLIPS_PROPERTY in o for o in host.children_recursive):
        host[sc_animations.CLIPS_PROPERTY] = []  # Its parts are its animated models' (the ship panel lists them)
    return host.name


def _read_tree(dcb, path, file, basedir, report, children, lights, decals):
    """[(Container, 3x4 matrix in the root's space, parent's index or -1)], parents first."""
    tree, classes, pending = [], {}, [(path, file, placements.IDENTITY, -1)]
    while pending:
        path, file, matrix, parent = pending.pop(0)
        container = read_container(dcb, path, file, lights, classes, decals)
        tree.append((container, matrix, parent))
        for child in container.children if children else ():
            child_path = utilities.find_file(basedir, child.file)
            if child_path is None:
                report.add_warning(f"{child.file}: child container not found")
            else:
                pending.append((child_path, child.file, placements.multiply(matrix, child.matrix), len(tree) - 1))
    return tree
