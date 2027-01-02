"""Hides what a dressed Star Citizen character's clothes cover (sc_clothing), by masks that come off
with the clothes: nothing is deleted."""

import json
import os
from collections import Counter

import bpy
import numpy as np
from mathutils import kdtree

from . import dataforge, sc_clothing, sc_entities

CLOTHING = "cryengine_clothing"  # On a worn mesh: its Clothing, as JSON
ZONE = "zone"  # The converter's face attribute: a number for each body zone the mesh is cut into
MASK = "Covered by Clothes"  # The vertex group and its Mask modifier


def remember(mesh, clothing):
    mesh[CLOTHING] = json.dumps(clothing)


def remembered(mesh):
    if CLOTHING not in mesh:
        return None
    port, zones, hides = json.loads(mesh[CLOTHING])
    return sc_clothing.Clothing(port, zones, tuple(hides))


def look_up(basedir, model):
    """The Clothing of the game item whose model is model (game-relative), or None: another game, or none found."""
    try:
        with dataforge.open_dataforge(os.path.join(basedir, "Game2.dcb")) as dcb:
            return sc_entities.clothing_of(dcb, model)
    except (OSError, ValueError):
        return None


def cover(armature):
    """Hide what doesn't show of what armature wears, and show again what does. An item's own zones are told by
    the body's nearest to each, so without a body (one cut into zones) nothing is hidden."""
    worn = {o: remembered(o) for o in armature.children if o.type == 'MESH' and CLOTHING in o}
    numbers = {o: _values(o.data, ZONE) for o in worn if ZONE in o.data.attributes}
    body, names = next(((o, names) for o in numbers if worn[o].port == "Body"
                        and (names := sc_clothing.zone_names(numbers[o]))), (None, {}))
    hidden, covered = set(), {}
    pieces = {o: {} for o in worn}
    if body is not None:
        pieces[body] = names
        pieces.update({o: _nearest_zones(o, numbers[o], body, numbers[body], names, worn[o].zones) for o in numbers if o != body})
        whole, covered = sc_clothing.covered({o.name: (worn[o], set(pieces[o].values())) for o in worn})
        hidden = {o for o in worn if o.name in whole}
    for o in worn:
        zones = covered.get(o.name, set())
        faces = (np.ones(len(o.data.polygons), bool) if o in hidden
                 else np.isin(numbers[o], [n for n, zone in pieces[o].items() if zone in zones]) if zones else None)
        _mask(o, faces)


def _nearest_zones(mesh, numbers, body, body_numbers, names, zones):
    """{mesh's zone number: the body zone most of its faces are nearest to}, of the zones the item has."""
    own = {zone.removesuffix("_torso0") for zone in zones}
    own = own & set(names.values()) or set(names.values())
    tree = kdtree.KDTree(len(body_numbers))
    for i, (number, centre) in enumerate(zip(body_numbers.tolist(), _centres(body))):
        if names[number] in own:
            tree.insert(centre, i)
    tree.balance()
    votes = {}
    for number, centre in zip(numbers.tolist(), _centres(mesh)):
        votes.setdefault(number, Counter())[names[int(body_numbers[tree.find(centre)[1]])]] += 1
    return {number: count.most_common(1)[0][0] for number, count in votes.items()}


def _centres(obj):
    centres = np.empty(len(obj.data.polygons) * 3, np.float32)
    obj.data.polygons.foreach_get("center", centres)
    return centres.reshape(-1, 3)


def _values(mesh, name):
    values = np.empty(len(mesh.polygons), np.int32)
    mesh.attributes[name].data.foreach_get("value", values)
    return values


def _mask(obj, faces):
    """Mask obj's faces that are set in faces; None: take the mask off."""
    for holder in (obj.modifiers, obj.vertex_groups):
        if MASK in holder:
            holder.remove(holder[MASK])
    if faces is None:
        return
    corners = np.empty(len(obj.data.loops), np.int32)
    obj.data.loops.foreach_get("vertex_index", corners)
    per_corner = np.repeat(faces, [p.loop_total for p in obj.data.polygons])
    vertices = np.setdiff1d(corners[per_corner], corners[~per_corner])
    obj.vertex_groups.new(name=MASK).add(vertices.tolist(), 1.0, 'REPLACE')
    modifier = obj.modifiers.new(MASK, 'MASK')
    modifier.vertex_group, modifier.invert_vertex_group = MASK, True
