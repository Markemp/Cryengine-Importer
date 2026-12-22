"""Crysis 3 vehicles in Blender: the body model with each part on the body node named
after it (vehicles.py reads the script), all under one empty, at rest."""

import os
import re

import bpy

from . import conversion, converter as cry_converter, instancing, utilities, vehicles

_SUFFIX = re.compile(r"\.\d{3}$")


def catalogue(basedir):
    """(vehicle scripts by class, entity archetype properties) of the game, for placing vehicle entities."""
    scripts = vehicles.vehicle_scripts(basedir)
    archetypes = vehicles.archetype_properties(os.path.join(basedir, "Libs", "EntityArchetypes")) if scripts else {}
    return scripts, archetypes


def is_vehicle(parsed, scripts):
    """Whether a parsed entity is a vehicle: its class has a script."""
    return parsed.type == "Entity" and (parsed.entity_class or "").lower() in scripts


def entity_sources(entities, scripts, archetypes, basedir):
    """The source paths of the models the vehicle entities are built from."""
    sources = set()
    for parsed in entities:
        modification, _ = vehicles.vehicle_options(parsed.properties, parsed.archetype, archetypes)
        sources.update(s for s in vehicle_sources(scripts[parsed.entity_class.lower()], basedir, modification)
                       if os.path.isfile(s))  # The RHIB names a broken motor the game doesn't ship
    return sorted(sources)


def place_vehicle(parsed, matrix, scripts, archetypes, collection, basedir, report):
    """The vehicle entity built from its class's script with its modification, at matrix
    (world, row-major 3x4) in collection: its root empty, or None after reporting why."""
    modification, _ = vehicles.vehicle_options(parsed.properties, parsed.archetype, archetypes)
    root = import_vehicle(scripts[parsed.entity_class.lower()], parsed.name, collection, basedir, report, modification)
    if root is not None:
        root.matrix_world = instancing.to_matrix(matrix)
    return root


def import_vehicle_script(path, basedir, report, converter=None, minimum=cry_converter.MINIMUM_VERSION):
    """The Prefab importer's way in for a vehicle script: its vehicle alone, unmodified, in a
    collection named after it. Returns the vehicle's name, or None if it can't be built."""
    sources = vehicle_sources(path, basedir)
    conversion.convert_models([s for s in sources if os.path.isfile(s) and cry_converter.conversion_reason(
        s, cry_converter.usda_path(s), minimum)], basedir, converter, report, minimum)
    name = vehicles.read_vehicle(path).name or os.path.splitext(os.path.basename(path))[0]
    collection = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(collection)
    root = import_vehicle(path, name, collection, basedir, report)
    if root is None:
        return None
    report.add_imported(name)
    return name


def vehicle_sources(script, basedir, modification=None):
    """The source paths of the models the vehicle is built from, for converting."""
    vehicle = vehicles.read_vehicle(script, modification)
    paths = ([vehicle.body] if vehicle.body else []) + [part.model for part in vehicle.parts]
    return sorted({_source(basedir, path) for path in paths})


def import_vehicle(script, name, collection, basedir, report, modification=None):
    """The vehicle the script describes, with the modification applied, as an empty named
    name in collection with the vehicle's objects under it; None, after reporting why, if
    its body can't be read."""
    vehicle = vehicles.read_vehicle(script, modification)
    nodes = {}
    body = _import(basedir, vehicle.body, nodes) if vehicle.body else None
    if body is None:
        report.add_skipped(name, f"vehicle body model not found: {vehicle.body}")
        return None
    nodes = {_base(node): matrix for node, matrix in reversed(list(nodes.items()))}  # The first of a name wins
    root = bpy.data.objects.new(name, None)
    collection.objects.link(root)
    objects = [o for o in body if _base(o.name) not in vehicle.hidden]
    for obj in body:
        if obj not in objects:
            bpy.data.objects.remove(obj)
    for part in vehicle.parts:
        node = nodes.get(part.name)
        loaded = _import(basedir, part.model, {}) if node is not None else None
        if loaded is None:
            report.add_skipped(part.name, f"{name}: {'no body node for the part' if node is None else 'model not found: ' + part.model}")
            continue
        if part.geometry:
            kept = [o for o in loaded if _base(o.name) == part.geometry]
            for obj in loaded:
                if obj not in kept:
                    bpy.data.objects.remove(obj)
            for obj in kept:
                obj.matrix_world = node
        else:
            kept = loaded
            for obj in kept:
                if obj.parent is None:
                    obj.matrix_world = node @ obj.matrix_world
        objects += kept
    for obj in objects:
        utilities.move_to(obj, collection)
        if obj.parent is None:
            world = obj.matrix_world.copy()
            obj.parent = root
            obj.matrix_world = world
    return root


def _import(basedir, path, nodes):
    return utilities.import_usd_objects(cry_converter.existing_usda(_source(basedir, path)), nodes)


def _source(basedir, path):
    return cry_converter.model_file(os.path.normpath(os.path.join(basedir, path.replace("\\", "/"))))


def _base(name):
    return _SUFFIX.sub("", name)
