"""Star Citizen object containers (.socpak): what one holds, and placing it in the scene.

A container's brushes go in its collection, as Geometry Nodes instances or as objects; the
entities it places (doors, seats, props) in an "Entities" child collection, as instances too
except an entity whose class has items of its own (a cabinet's extinguisher), which comes in as
objects carrying them; its lights in a "Lights" child collection (see sc_lights).

A .socpak imported on its own (import_socpak) comes in under an empty named after it, with its
child containers in nested collections, as objects or, past placements.INSTANCES_THRESHOLD, instances.
"""

import os
from dataclasses import dataclass

import bpy

from . import conversion, converter as cry_converter, instancing, placements, sc_entities, sc_items, sc_lights, socpak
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


@dataclass
class Container:
    """What a .socpak holds: brushes, entities that show a model, lights and child containers."""
    file: str
    brushes: list
    entities: list
    lights: list
    children: list

    def models(self):
        """The game paths of every model it places, its entities' items' included."""
        return ([b.model for b in self.brushes]
                + [m for e in self.entities
                   for m in sc_entities.ship_models(sc_entities.EntityModel(e.geometry, "", ""), e.items)])


def read_container(dcb, path, file, lights=True, classes=None):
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
    return Container(file, [b for data in socs for b in socpak.soc_brushes(data)], entities,
                     [light for data in socs for light in socpak.soc_lights(data)] if lights else [],
                     socpak.container_children(own_xml) if own_xml else [])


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

    def __call__(self, placement):
        return instancing.load_prototype(sc_items.usda_path(os.path.join(self.basedir, placement.mesh)),
                                         self.collection, self.cache,
                                         override=override_mtl_path(placement.material), report=self.report)

    def report_missing(self):
        for model in sorted(self.missing):
            self.report.add_skipped(model, "no .usda")


def place_container(dcb, container, collection, where, parent, prototypes, basedir, report, instances=True):
    """Place what container holds in collection (and its Entities and Lights children) at the
    world matrix where; parent(obj) parents each top-level object. Brushes and entities are
    Geometry Nodes instances, or objects unless instances. Returns (objects placed, lights placed)."""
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

    count = place([Placement(b.model, b.matrix, "brush", os.path.splitext(os.path.basename(b.model))[0])
                   for b in container.brushes], collection)
    if container.entities:
        target = bpy.data.collections.new(f"{collection.name} Entities")
        collection.children.link(target)
        count += place([Placement(e.geometry, e.entity.matrix, "entity", e.entity.name,
                                  material=e.entity.material or None) for e in container.entities if not e.items],
                       target)
        for e in (e for e in container.entities if e.items):
            objects = sc_items.import_model(basedir, e.geometry, e.entity.name, target, e.material)
            if objects is None:
                prototypes.missing.add(e.geometry)
                continue
            matrix = where @ instancing.to_matrix(e.entity.matrix)
            for obj in (o for o in objects if o.parent is None):
                hang(obj, matrix @ obj.matrix_world)
            host = next((o for o in objects if o.type == 'ARMATURE'), None)
            if host is not None:
                sc_items.attach(dcb, e.items, host, e.entity.class_id, basedir, target, lambda: target, report)
            else:
                report.add_warning(f"{e.entity.name}: no hardpoints to hang its own items on")
            count += 1
    if container.lights:
        target = bpy.data.collections.new(f"{collection.name} Lights")
        collection.children.link(target)
        for light in container.lights:
            hang(sc_lights.make_light(light, target), where @ instancing.to_matrix(light.matrix) @ sc_lights.AIM)
    return count, len(container.lights)


def import_socpak(path, basedir, report, dcb=None, converter=None, children=True, lights=True):
    """Import the .socpak at path (under the game folder basedir) and, if children, the containers
    it places, recursively. dcb (the DataForge database, or None) gives entities their class's model
    and items. converter (a command list) first converts the models whose .usda is missing or
    outdated. Returns the root empty's name."""
    tree = _read_tree(dcb, path, os.path.relpath(path, basedir).replace("\\", "/"), basedir, report, children,
                      lights)
    models = {m for container, _, _ in tree for m in container.models()}
    sources = sorted({os.path.normpath(os.path.join(basedir, m)) for m in models})
    minimum = cry_converter.SC_MINIMUM_VERSION
    conversion.convert_models([s for s in sources if cry_converter.conversion_reason(s, sc_items.usda_path(s), minimum)],
                              basedir, converter, report, minimum)

    stem = os.path.splitext(os.path.basename(path))[0]
    root = bpy.data.collections.new(stem)
    bpy.context.scene.collection.children.link(root)
    host = bpy.data.objects.new(stem, None)
    root.objects.link(host)
    count = sum(len(c.brushes) + sum(not e.items for e in c.entities) for c, _, _ in tree)
    instances = placements.use_instances('AUTO', count)
    prototypes = Prototypes(root, basedir, report)
    collections = {-1: None}
    for index, (container, matrix, parent_index) in enumerate(tree):
        if parent_index < 0:
            collection = root
        else:
            collection = bpy.data.collections.new(os.path.splitext(os.path.basename(container.file))[0])
            collections[parent_index].children.link(collection)
        collections[index] = collection
        placed, lit = place_container(dcb, container, collection, instancing.to_matrix(matrix),
                                      lambda obj: setattr(obj, "parent", host), prototypes, basedir, report, instances)
        if lit:
            host[sc_lights.STATE_PROPERTY] = "default"
        report.add_imported(f"{collection.name} ({placed} objects, {lit} lights)")
    prototypes.report_missing()
    return host.name


def _read_tree(dcb, path, file, basedir, report, children, lights):
    """[(Container, 3x4 matrix in the root's space, parent's index or -1)], parents first."""
    tree, classes, pending = [], {}, [(path, file, placements.IDENTITY, -1)]
    while pending:
        path, file, matrix, parent = pending.pop(0)
        container = read_container(dcb, path, file, lights, classes)
        tree.append((container, matrix, parent))
        for child in container.children if children else ():
            child_path = _find_file(basedir, child.file)
            if child_path is None:
                report.add_warning(f"{child.file}: child container not found")
            else:
                pending.append((child_path, child.file, placements.multiply(matrix, child.matrix), len(tree) - 1))
    return tree


def _find_file(basedir, game_path):
    """game_path under basedir, matching case as the game does not; None if it isn't there."""
    path = basedir
    for part in game_path.split("/"):
        exact = os.path.join(path, part)
        if os.path.exists(exact):
            path = exact
            continue
        found = next((e for e in os.listdir(path) if e.lower() == part.lower()), None) if os.path.isdir(path) else None
        if found is None:
            return None
        path = os.path.join(path, found)
    return path
