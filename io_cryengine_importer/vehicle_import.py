"""Crysis 3 vehicles in Blender: the body model with each part on the body node named
after it (vehicles.py reads the script), all under one empty, at rest."""

import os
import re

import bpy

from . import converter as cry_converter, utilities, vehicles

_SUFFIX = re.compile(r"\.\d{3}$")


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
