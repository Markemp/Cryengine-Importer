"""Star Citizen ship import: the ship's model from DataForge, with its default loadout.

The ship comes in as an armature (its helpers are skeleton joints) in a collection named after
it. Each loadout item hangs on its hardpoint's bone, and an item's own items (a gimbal's gun, a
rack's missiles) on the item's bones, so moving a bone carries what it holds. Components inside
the hull (power plant, coolers...) go in a "<ship> Components" child collection. Its landing gear
legs (from its landing system record) hang on their bones in the ship's collection, each tagged with
LANDING_GEAR_PROPERTY. Animated parts (the ship, its legs, its loadout items: the exterior doors) get their clips as actions
(sc_animations), and the gear comes in down.

Its object containers (.socpak: interiors, lights) each get a "<ship> <container>" collection of
Geometry Nodes instances on the container's bone; their models' prototypes sit in an excluded
"<ship> Prototypes" collection. The entities a container places (doors, seats, props) go in its
"<ship> <container> Entities" child collection: instances too, except an entity whose class has
items of its own (a cabinet's extinguisher), which comes in as objects carrying them. Its lights
go in "<ship> <container> Lights" as real lights, its decals in "<ship> <container> Decals" (see sc_lights, sc_containers).
"""

import collections  # the standard library's: the add-on's own is .collections
import math
import os

import bpy
import mathutils

from . import material_sets, materials, sc_animations, sc_containers, sc_entities, sc_lights, sc_parts, utilities
from .character_import import CHR_PROPERTY
from .sc_animations import LANDING_GEAR_PROPERTY
from .sc_items import MODEL_PROPERTY, PORT_PROPERTY, attach, convert_models, hang, import_model  # noqa: F401 (PORT_PROPERTY: for callers)

COMPONENTS = "{} Components"


def import_ship(dcb, name, basedir, report, converter=None, interiors=True, lights=True, decals=True):
    """Import the ship called name (a short name, full record name or class id) from the
    DataForge database dcb, under the game folder basedir, with its object containers unless
    interiors is False, and their lights and decals unless those are False. converter (a command list) first
    converts the models whose .usda is missing or outdated. Returns the ship's name, or None after report.fail()."""
    record = sc_entities.find_entity(dcb, name)
    model = sc_entities.entity_model(dcb, name) if record else None
    if model is None:
        report.fail(f"{name}: no such ship, or it has no model")
        return None
    name = record.name[len(sc_entities.ENTITY_PREFIX):]
    loadout = sc_entities.default_loadout(dcb, name)
    containers = _read_containers(dcb, name, basedir, report, lights, decals) if interiors else []
    gears = sc_entities.landing_gears(dcb, name)
    models = sc_entities.ship_models(model, loadout) + [g.geometry for g in gears]
    models += sorted({m for _, container in containers for m in container.models()})
    mtls = {m: mtl for _, container in containers for m, mtl in container.materials().items()}
    convert_models(basedir, models, mtls | sc_entities.model_materials(model, loadout), converter, report)

    root = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(root)
    placed = import_model(basedir, model.geometry, name, root, report)
    ship = next((o for o in placed or () if o.type == 'ARMATURE'), None)
    if ship is None:
        for obj in placed or ():
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(root)
        report.fail(f"{model.geometry}: no skeleton in its .usda (or no .usda); convert it first")
        return None
    attach(dcb, loadout, ship, name, basedir, root, lambda: _components(root), report)
    legs = _attach_landing_gear(gears, ship, root, basedir, report)
    items = [(o, o[MODEL_PROPERTY]) for o in ship.children_recursive if o.type == 'ARMATURE' and MODEL_PROPERTY in o]
    for part, source in [(ship, model.geometry), *legs, *items]:
        sc_animations.import_clips(part, _clip_source(part, source, basedir), basedir, converter, report)
    sc_animations.set_parts(ship, True, sc_parts.LANDING_GEAR)
    if containers:
        _place_containers(dcb, containers, ship, root, basedir, report, converter)
    palette = sc_entities.tint_palette(dcb, model.tint_palette) if model.tint_palette else None
    if palette is not None:
        # The ship's materials share this group by the palette's name (their .mtl's DefaultPalette).
        materials.set_sc_palette(materials.sc_palette_group(palette.name.lower()), palette, model.wear)
    _store_paints(ship, sc_entities.ship_paints(dcb, name), placed, basedir)
    return name


def _clip_source(part, game_path, basedir):
    """The model file whose .chrparams lists the part's clips: a .cdf's is its .chr."""
    return part.get(CHR_PROPERTY) or os.path.join(basedir, game_path)


def _attach_landing_gear(gears, ship, root, basedir, report):
    """Each landing gear leg on its bone, in the ship's collection. Returns [(leg armature, model)]."""
    legs = []
    for gear in gears:
        bone = utilities.find_bone(ship, gear.bone)
        if bone is None:
            report.add_warning(f"{gear.geometry}: {ship.name} has no landing gear bone {gear.bone}")
            continue
        name = os.path.splitext(os.path.basename(gear.geometry))[0]
        placed = import_model(basedir, gear.geometry, name, root, report)
        if placed is None:
            report.add_skipped(name, f"no .usda for {gear.geometry}")
            continue
        hang(placed, ship, bone.name, ship.matrix_world @ bone.matrix_local, LANDING_GEAR_PROPERTY, gear.bone)
        report.add_imported(name)
        legs += [(o, gear.geometry) for o in placed if o.type == 'ARMATURE' and o.parent is ship]
    return legs


def _store_paints(ship, paints, placed, basedir):
    """The ship's paints as material sets: each puts its palette on the hull's .mtls (those its
    own meshes' slots come from), and its .mtl, if it has one, in place of the main one."""
    counts = collections.Counter(slot["mtl"] for obj in placed if obj.type == 'MESH'
                                 for slot in obj.get("cryengine_slots", ()) if slot.get("mtl"))
    if not paints or not counts:
        return
    main = counts.most_common(1)[0][0]
    sets = []
    for paint in paints:
        swaps = {mtl: paint.material if mtl == main and paint.material else mtl for mtl in counts}
        sets.append((paint.name, swaps, paint.palette, paint.wear) if paint.palette else (paint.name, swaps))
    material_sets.store(ship, sets, basedir, title=ship.name)


def _read_containers(dcb, name, basedir, report, lights=True, decals=True):
    """[(ObjectContainer, Container)] for the ship's containers that are there to read; no
    lights unless lights, no decals unless decals."""
    result, classes = [], {}
    for container in sc_entities.object_containers(dcb, name):
        path = os.path.join(basedir, container.file)
        if not os.path.isfile(path):
            report.add_warning(f"{container.file}: object container not found")
            continue
        result.append((container, sc_containers.read_container(dcb, path, container.file, lights, classes, decals)))
    return result


def _place_containers(dcb, containers, ship, root, basedir, report, converter=None):
    """Each container in a "<ship> <container>" collection of its own, parented to the
    container's bone at the container's offset (in the ship's model space)."""
    prototypes = sc_containers.Prototypes(root, basedir, report)
    placed_containers = []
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
                                                       report, converter=converter)
        if lights:
            ship[sc_lights.STATE_PROPERTY] = "default"
        report.add_imported(f"{stem} ({placed} objects, {lights} lights)")
        placed_containers.append((held, collection, where, parent))
    sc_containers.add_decals(placed_containers, set(root.all_objects), report)
    prototypes.report_missing()


def _components(root):
    """root's collection for the components inside the hull."""
    name = COMPONENTS.format(root.name)
    collection = root.children.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
        root.children.link(collection)
    return collection
