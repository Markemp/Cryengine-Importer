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
go in "<ship> <container> Lights" as real lights (see sc_lights, sc_containers).
"""

import math
import os

import bpy
import mathutils

from . import conversion, converter as cry_converter, materials, sc_containers, sc_entities, sc_lights, utilities
from .sc_items import PORT_PROPERTY, attach, import_model, usda_path  # noqa: F401 (PORT_PROPERTY: for callers)

COMPONENTS = "{} Components"


def import_ship(dcb, name, basedir, report, converter=None, interiors=True, lights=True):
    """Import the ship called name (a short name, full record name or class id) from the
    DataForge database dcb, under the game folder basedir, with its object containers unless
    interiors is False, and their lights unless lights is False. converter (a command list) first
    converts the models whose .usda is missing or outdated. Returns the ship's name, or None after report.fail()."""
    record = sc_entities.find_entity(dcb, name)
    model = sc_entities.entity_model(dcb, name) if record else None
    if model is None:
        report.fail(f"{name}: no such ship, or it has no model")
        return None
    name = record.name[len(sc_entities.ENTITY_PREFIX):]
    loadout = sc_entities.default_loadout(dcb, name)
    containers = _read_containers(dcb, name, basedir, report, lights) if interiors else []
    models = sc_entities.ship_models(model, loadout)
    models += sorted({m for _, container in containers for m in container.models()})
    sources = list(dict.fromkeys(os.path.normpath(os.path.join(basedir, p)) for p in models))
    minimum = cry_converter.SC_MINIMUM_VERSION
    conversion.convert_models([s for s in sources if cry_converter.conversion_reason(s, usda_path(s), minimum)],
                              basedir, converter, report, minimum)

    root = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(root)
    placed = import_model(basedir, model.geometry, name, root)
    ship = next((o for o in placed or () if o.type == 'ARMATURE'), None)
    if ship is None:
        for obj in placed or ():
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(root)
        report.fail(f"{model.geometry}: no skeleton in its .usda (or no .usda); convert it first")
        return None
    attach(dcb, loadout, ship, name, basedir, root, lambda: _components(root), report)
    if containers:
        _place_containers(dcb, containers, ship, root, basedir, report)
    palette = sc_entities.tint_palette(dcb, model.tint_palette) if model.tint_palette else None
    if palette is not None:
        # The ship's materials share this group by the palette's name (their .mtl's DefaultPalette).
        materials.set_sc_palette(materials.sc_palette_group(palette.name.lower()), palette, model.wear)
    return name


def _read_containers(dcb, name, basedir, report, lights=True):
    """[(ObjectContainer, Container)] for the ship's containers that are there to read; no
    lights unless lights."""
    result, classes = [], {}
    for container in sc_entities.object_containers(dcb, name):
        path = os.path.join(basedir, container.file)
        if not os.path.isfile(path):
            report.add_warning(f"{container.file}: object container not found")
            continue
        result.append((container, sc_containers.read_container(dcb, path, container.file, lights, classes)))
    return result


def _place_containers(dcb, containers, ship, root, basedir, report):
    """Each container in a "<ship> <container>" collection of its own, parented to the
    container's bone at the container's offset (in the ship's model space)."""
    prototypes = sc_containers.Prototypes(root, basedir, report)
    for container, held in containers:
        stem = os.path.splitext(os.path.basename(container.file))[0]
        collection = bpy.data.collections.new(f"{root.name} {stem}")
        root.children.link(collection)
        bone = utilities.find_bone(ship, container.bone) if container.bone else None
        if container.bone and bone is None:
            report.add_warning(f"{container.file}: {ship.name} has no bone {container.bone}")
        # Ang3 is degrees, applied about x, then y, then z
        rotation = mathutils.Euler([math.radians(a) for a in container.rotation], 'XYZ')
        where = ship.matrix_world @ mathutils.Matrix.LocRotScale(container.position, rotation, None)

        def parent(obj, bone=bone):
            obj.parent = ship
            if bone is not None:
                obj.parent_type, obj.parent_bone = 'BONE', bone.name

        placed, lights = sc_containers.place_container(dcb, held, collection, where, parent, prototypes, basedir,
                                                       report)
        if lights:
            ship[sc_lights.STATE_PROPERTY] = "default"
        report.add_imported(f"{stem} ({placed} objects, {lights} lights)")
    prototypes.report_missing()


def _components(root):
    """root's collection for the components inside the hull."""
    name = COMPONENTS.format(root.name)
    collection = root.children.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
        root.children.link(collection)
    return collection
