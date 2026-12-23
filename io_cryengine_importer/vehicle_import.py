"""Crysis 3 vehicles in Blender: the body model with each part on the body node named
after it (vehicles.py reads the script), on an armature with a bone per moving part, at rest;
turrets turned, wheels rolled, travelling and the front axle steered by sliders on it (limits the game's),
wishbones aiming at their wheels and dampers stretching; the body's .anm clips as its actions; their lights,
off, switched by group (Headlights, Brake, Reverse, Warning); their paints as material sets."""

import collections
import json
import math
import os
import re

import bpy
import mathutils

from . import (animations, constants, conversion, converter as cry_converter, instancing, material_sets, materials,
               mtl_variants,
               utilities, vehicles)

_SUFFIX = re.compile(r"\.\d{3}$")
VEHICLE_PROPERTY = "cryengine_vehicle"  # On the root: its script
GROUP_PROPERTY = "cryengine_light_group"  # On each light: its group
ENERGY_SCALE = 10.0  # Blender watts per unit of a light's strength × its reach² (judged by eye)
SPOT_REACH = 1.0  # Lights reaching less (lens glows, tail lights) are points, cone or not
TURRETS_PROPERTY = "cryengine_turrets"  # On the root: [[label, yaw slider or None, pitch slider or None]]
BONE_LENGTH = 0.25
WHEEL_RADIUS = 0.5  # Metres, for a wheel with no mesh height and no rimRadius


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
    modification, paint = vehicles.vehicle_options(parsed.properties, parsed.archetype, archetypes)
    root = import_vehicle(scripts[parsed.entity_class.lower()], parsed.name, collection, basedir, report,
                          modification, paint)
    if root is not None:
        root.matrix_world = instancing.to_matrix(matrix)
    return root


def import_vehicle_script(path, basedir, report, converter=None, minimum=cry_converter.MINIMUM_VERSION):
    """The Prefab importer's way in for a vehicle script: its vehicle alone, unmodified, in a
    collection named after it. Returns the vehicle's name, or None if it can't be built."""
    sources = vehicle_sources(path, basedir)
    conversion.convert_models([s for s in sources if os.path.isfile(s) and cry_converter.conversion_reason(
        s, cry_converter.usda_path(s), minimum)], basedir, converter, report, minimum)
    convert_clips(sources, basedir, converter, report)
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
    if _is_character(vehicle.body):
        return sorted(instancing.character_sources(vehicle.body, basedir))
    paths = ([vehicle.body] if vehicle.body else []) + [part.model for part in vehicle.parts]
    return sorted({_source(basedir, path) for path in paths})


def _is_character(body):
    return bool(body) and body.lower().endswith(".cdf")


def _import_character(vehicle, script, name, collection, basedir, report):
    """A vehicle whose body is a character (PingerMP's .cdf): the character's armature is the
    vehicle, its lights on it; None, after reporting why, if it can't be built."""
    from . import character_import  # It imports much of the add-on
    objects = character_import.import_cdf(vehicle.body.replace("\\", "/"), name, collection, basedir, report)
    if objects is None:
        return None
    root = objects[0]
    root[VEHICLE_PROPERTY] = os.path.relpath(script, basedir).replace("\\", "/")
    for light in vehicle.lights:
        _make_light(light, name, root, collection)
    return root


def import_vehicle(script, name, collection, basedir, report, modification=None, paint=None):
    """The vehicle the script describes, with the modification applied, as an empty named
    name in collection with the vehicle's objects under it, its paints as material sets (the
    named one applied); None, after reporting why, if its body can't be read."""
    vehicle = vehicles.read_vehicle(script, modification, vehicles.light_defaults(basedir))
    if _is_character(vehicle.body):
        return _import_character(vehicle, script, name, collection, basedir, report)
    nodes, parents = {}, {}
    body = _import(basedir, vehicle.body, nodes, parents) if vehicle.body else None
    if body is None:
        report.add_skipped(name, f"vehicle body model not found: {vehicle.body}")
        return None
    nodes = {_base(node): matrix for node, matrix in reversed(list(nodes.items()))}  # The first of a name wins
    root = bpy.data.objects.new(name, bpy.data.armatures.new(name))
    root[VEHICLE_PROPERTY] = os.path.relpath(script, basedir).replace("\\", "/")
    collection.objects.link(root)
    suspension = [s for s in vehicle.suspension if s.part in nodes and s.helper in nodes and s.target in vehicle.joints]
    helpers = {s.helper: _moving_parent(s.target, vehicle.joints) if s.ignore_rotation else s.target for s in suspension}
    clips = cry_converter.clip_files(_source(basedir, vehicle.body))
    keyed = set()
    for clip in clips:
        with open(clip, encoding="utf-8", errors="replace") as f:
            keyed |= vehicles.clip_joints(f.read())
    joints = dict(vehicle.joints)
    node_parents = _node_parents(parents)
    for node in sorted(keyed - set(joints)):
        if node in nodes:  # A node only a clip moves (the helicopter's rotors, its body hovering)
            joints[node] = None
    for node in joints:  # Nest bones as the model nests its nodes, as the clips' keys expect
        parent = node_parents.get(node, joints[node])
        while parent is not None and parent not in joints:
            parent = node_parents.get(parent)
        joints[node] = parent if node in node_parents else joints[node]
    bones = _add_bones(root, joints, nodes, {s.part: s.helper for s in suspension}, helpers)
    objects = [o for o in body if _base(o.name) not in vehicle.hidden]
    own = list(objects)
    owners = {o: _owner(o.name, parents, bones) for o in objects}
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
        owners.update((o, part.name if part.name in bones else _owner(part.name, {}, bones)) for o in kept)
    for obj in objects:
        utilities.move_to(obj, collection)
        if obj.parent is None or obj.parent not in objects:
            world = obj.matrix_world.copy()
            obj.parent = root
            if owners.get(obj):
                obj.parent_type, obj.parent_bone = 'BONE', owners[obj]
            obj.matrix_world = world
    _add_turrets(root, vehicle.turrets, bones)
    _add_wheels(root, vehicle, bones, owners)
    _add_suspension(root, suspension, bones)
    _add_clips(root, clips, vehicle.body)
    for light in vehicle.lights:
        _make_light(light, name, root, collection, bones.get(light.part))
    mtls = collections.Counter(slot.get("mtl") for o in own if o.type == 'MESH'
                               for slot in o.get("cryengine_slots", ()) if slot.get("mtl"))
    sets = _paint_sets(vehicle.paints, mtls.most_common(1)[0][0], basedir) if mtls else []
    if sets:
        material_sets.store(root, sets, basedir, title=name, by_index=True)
    if paint and paint in [n for n, _ in sets]:
        material_sets.apply(root, paint)
    elif paint:
        report.add_skipped(name, f"paint not found: {paint}")
    return root


def _node_parents(parents):
    """{node: its parent node} by base name, from import_usd_objects' record (a node holding a
    lone mesh comes in as that mesh, its own empty otherwise, the mesh then a child of it)."""
    nested = {}
    for name, parent in parents.items():
        node, above = _base(name), _base(parent) if parent else None
        if above != node:
            nested.setdefault(node, above)
    return nested


def _add_clips(root, clips, body):
    """The clips as actions of root named after the clip, kept and left unassigned (the vehicle stays at rest)."""
    stem = os.path.splitext(os.path.basename(body.replace("\\", "/")))[0]
    for clip in clips:
        animations.import_animation(clip, root, name=animations.clip_name(clip, stem))
    if clips and root.animation_data:
        root.animation_data.action = None


def convert_clips(sources, basedir, converter, report):
    """Convert the .anm clips of the models among sources that have some and none converted yet."""
    for model in cry_converter.clips_to_convert(sources) if converter else ():
        try:
            cry_converter.convert_clips(converter, model, basedir)
        except OSError as e:
            report.add_warning(f"{os.path.basename(model)}: clips not converted: {e}")
            return


def _moving_parent(part, joints):
    """The part's parent moving part, None for the body."""
    return joints.get(part)


def _add_bones(root, joints, nodes, aims=None, helpers=None):
    """A bone for each moving part that has a body node, its rest the node's, under its nearest
    moving ancestor's: {part: bone name}. A part in aims rests pointing at that helper node (a
    wishbone at its wheel, so tracking it starts from rest); helpers ({node: part it rides, or None})
    get bones too. Edit mode needs the armature in the view layer, which an excluded level layer
    isn't, so it's linked to the scene meanwhile."""
    aims, helpers = aims or {}, helpers or {}
    placed = [part for part in joints if part in nodes]
    if not placed:
        return {}
    scene = bpy.context.scene.collection
    scene.objects.link(root)
    previous = bpy.context.view_layer.objects.active
    bpy.context.view_layer.objects.active = root
    bpy.ops.object.mode_set(mode='EDIT')
    edit_bones = root.data.edit_bones
    for part in placed:
        bone = edit_bones.new(part)
        bone.head, bone.tail = (0, 0, 0), (0, BONE_LENGTH, 0)
        bone.matrix = nodes[part].normalized()
        parent = joints[part]
        while parent is not None and parent not in edit_bones:
            parent = joints.get(parent)
        bone.parent = edit_bones[parent] if parent else None
        target = nodes[aims[part]].translation if part in aims else None
        if target is not None and (target - bone.head).length > 1e-4:
            up = nodes[part].to_3x3().normalized().col[2]
            bone.tail = target
            bone.align_roll(up)
    for helper, part in helpers.items():
        if helper in edit_bones:
            continue
        bone = edit_bones.new(helper)
        bone.head, bone.tail = (0, 0, 0), (0, BONE_LENGTH / 2, 0)
        bone.matrix = nodes[helper].normalized()
        while part is not None and part not in edit_bones:
            part = joints.get(part)
        bone.parent = edit_bones[part] if part else None
    bones = {part: edit_bones[part].name for part in placed}
    bones.update((helper, edit_bones[helper].name) for helper in helpers)
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.objects.active = previous
    scene.objects.unlink(root)
    return bones


def _owner(name, parents, bones):
    """The bone an object of the body rides: its node's, or its nearest moving ancestor node's; None for the body."""
    while name is not None:
        if _base(name) in bones:
            return bones[_base(name)]
        name = parents.get(name)
    return None


def _add_turrets(root, turrets, bones):
    """Yaw (about the part's z) and pitch (its x) sliders on root, in degrees within the game's
    limits, driving the turret's bones; recorded for the Vehicle panel. A fixed axis gets none."""
    listed = []
    for turret in turrets:
        keys = []
        for axis, part, (low, high), index in (("yaw", turret.yaw, turret.yaw_limits, 2),
                                               ("pitch", turret.pitch, turret.pitch_limits, 0)):
            if part not in bones or low == high:
                keys.append(None)
                continue
            key = f"{axis}:{part}"
            root[key] = 0.0  # As modelled, even where the limits leave it out (the VTOL's side guns)
            root.id_properties_ui(key).update(min=low, max=high, soft_min=low, soft_max=high, step=100)
            bone = root.pose.bones[bones[part]]
            bone.rotation_mode = 'XYZ'
            _drive(bone, index, root, key, f"{math.pi / 180}")
            keys.append(key)
        if any(keys):
            listed.append([turret.yaw or turret.pitch, *keys])
    if listed:
        root[TURRETS_PROPERTY] = json.dumps(listed)


def _add_wheels(root, vehicle, bones, owners):
    """Distance (metres travelled) and steer (degrees, within the game's v0SteerMax) sliders on
    root: every wheel rolls by distance over its radius about its x, the lowest axle's turn about
    their z (which wheels steer isn't in the scripts). A wheel's radius is its meshes' half height,
    else its rimRadius (the rim's, smaller than the tyre), else WHEEL_RADIUS."""
    wheels = [w for w in vehicle.wheels if w.name in bones]
    if not wheels:
        return
    root["distance"] = 0.0
    root.id_properties_ui("distance").update(subtype='DISTANCE', step=10)
    root["steer"] = 0.0
    root.id_properties_ui("steer").update(min=-vehicle.steer_max, max=vehicle.steer_max, step=100)
    front = min(w.axle for w in wheels)
    for wheel in wheels:
        bone = bones[wheel.name]
        heights = [(o.matrix_world @ mathutils.Vector(c)).z for o, b in owners.items()
                   if b == bone and o.type == 'MESH' for c in o.bound_box]
        radius = (max(heights) - min(heights)) / 2 if heights and max(heights) - min(heights) > 0.02 else None
        radius = radius or wheel.rim_radius or WHEEL_RADIUS
        axes = root.data.bones[bone].matrix_local
        roll = -1 if axes.col[0].x >= 0 else 1  # Forward (+y) turns a wheel's top towards +y: back about +x
        pose = root.pose.bones[bone]
        pose.rotation_mode = 'XYZ'
        _drive(pose, 0, root, "distance", f"{roll / radius}")
        if wheel.axle == front:
            _drive(pose, 2, root, "steer", f"{(1 if axes.col[2].z >= 0 else -1) * math.pi / 180}")
        if wheel.suspension > 0:
            key = f"suspension:{wheel.name}"
            root[key] = 0.0
            root.id_properties_ui(key).update(min=-wheel.suspension, max=wheel.suspension, subtype='DISTANCE', step=1)
            _travel(root, bone, key)


def _travel(root, bone, key):
    """Move bone up (+z in the vehicle) by root's slider key."""
    _drive(root.pose.bones[bone], 2, root, key, "1" if root.data.bones[bone].matrix_local.col[2].z >= 0 else "-1",
           "location")


def _add_suspension(root, suspension, bones):
    """Wishbones (rotate) track their helper, dampers (stretch) stretch to it. A helper that
    ignores its target's rotation rides the target's parent and travels with the target's
    suspension slider: steering and rolling don't swing the arms."""
    for item in suspension:
        if item.ignore_rotation and f"suspension:{item.target}" in root:
            _travel(root, bones[item.helper], f"suspension:{item.target}")
        pose = root.pose.bones[bones[item.part]]
        if item.mode == "stretch":
            constraint = pose.constraints.new('STRETCH_TO')
            constraint.volume = 'NO_VOLUME'
            constraint.rest_length = root.data.bones[bones[item.part]].length
        else:
            constraint = pose.constraints.new('DAMPED_TRACK')
            constraint.track_axis = 'TRACK_Y'
        constraint.target, constraint.subtarget = root, bones[item.helper]


def _drive(pose_bone, index, root, key, factor, path="rotation_euler"):
    """Drive pose_bone's path (Euler rotation) index by root's slider key times factor."""
    driver = pose_bone.driver_add(path, index).driver
    variable = driver.variables.new()
    variable.targets[0].id, variable.targets[0].data_path = root, f'["{key}"]'
    driver.expression = f"{variable.name} * {factor}"


def turrets(root):
    """[(label, yaw slider or None, pitch slider or None)] of the vehicle's turrets."""
    return [tuple(t) for t in json.loads(root.get(TURRETS_PROPERTY, "[]"))]


def _paint_sets(paints, body_mtl, basedir):
    """[(paint, {body .mtl: its .mtl})] of the paints that fit the body's .mtl: the game puts a
    paint's submaterials on the body's by index (their names drift: icv_rebels' attachements
    for icv's shadowproxy), so one with as many fits; one whose .mtl is gone doesn't (46 of
    Civ_Car's 50 are Crysis 2's)."""
    def count(mtl):
        path = utilities.find_file(basedir, mtl.replace("\\", "/"))
        names = mtl_variants._submaterials(path) if path else None
        return None if names is None else len(names)
    wanted = count(body_mtl)
    return [(name, {body_mtl: mtl}) for name, mtl in paints.items() if wanted is not None and count(mtl) == wanted]


def _make_light(light, name, root, collection, bone=None):
    """A vehicle light at its helper (vehicle space), parented to root (on bone, its helper's part's), off."""
    spot = light.angle is not None and light.radius >= SPOT_REACH
    data = bpy.data.lights.new(f"{name} {light.name}", 'SPOT' if spot else 'POINT')
    data.color = light.colour
    data.energy = ENERGY_SCALE * light.strength * light.radius ** 2
    data.shadow_soft_size = 0.05
    data.use_shadow = False  # They sit inside their lamps, whose lenses would block them, as Cryengine's cast none
    data.use_custom_distance, data.cutoff_distance = True, light.radius
    if spot:
        data.spot_size, data.spot_blend = math.radians(light.angle), 0.5  # The projector textures fade out
    obj = bpy.data.objects.new(data.name, data)
    obj[GROUP_PROPERTY] = light.group
    collection.objects.link(obj)
    obj.parent = root
    rotation = mathutils.Vector(light.direction).to_track_quat('-Z', 'Y')  # Blender's lights shine down their -z
    world = root.matrix_world @ mathutils.Matrix.LocRotScale(light.position, rotation, None)
    if bone:
        obj.parent_type, obj.parent_bone = 'BONE', bone
        rest = root.data.bones[bone]
        tail = rest.matrix_local @ mathutils.Matrix.Translation((0, rest.length, 0))  # Bone children hang from its tail
        obj.matrix_parent_inverse = tail.inverted()
    else:
        obj.matrix_parent_inverse.identity()
    obj.matrix_basis = root.matrix_world.inverted() @ world
    obj.hide_render = obj.hide_viewport = True


def vehicle_of(obj):
    """The vehicle root obj is (or is part of), or None."""
    while obj is not None and VEHICLE_PROPERTY not in obj:
        obj = obj.parent
    return obj


def light_groups(root):
    """The names of the vehicle's light groups, sorted."""
    return sorted({o[GROUP_PROPERTY] for o in root.children if GROUP_PROPERTY in o})


def group_on(root, group):
    return any(not o.hide_render for o in root.children if o.get(GROUP_PROPERTY) == group)


def set_group(root, group, on):
    """Switch one of the vehicle's light groups on or off, in the viewport and renders."""
    for obj in root.children:
        if obj.get(GROUP_PROPERTY) == group:
            obj.hide_render = obj.hide_viewport = not on


def _import(basedir, path, nodes, parents=None):
    usda = cry_converter.existing_usda(_source(basedir, path))
    objects = utilities.import_usd_objects(usda, nodes, parents)
    for obj in objects or ():  # The USD import makes a node holding a lone mesh that mesh
        nodes.setdefault(obj.name, obj.matrix_world.copy())
    if objects:
        materials.rebuild_usd_materials(usda, objects, constants.texture_extension)
    return objects


def _source(basedir, path):
    return cry_converter.model_file(os.path.normpath(os.path.join(basedir, path.replace("\\", "/"))))


def _base(name):
    return _SUFFIX.sub("", name)
