"""A level's sun and sky in Blender: a Sun light and a world, by the hour (time_of_day.py has the maths).

The world shows the level's own sky to the camera and lights the scene with the game's ambient
light: its sky colour from above, its ground colour from below. The Sun's "hour" property sets the
time for everything, and can be keyframed. The whole day is in the file, as small pictures of the
sky and as drivers whose curves are tables over the hour, so no Python runs and it renders anywhere.
"""

import math

import bpy
import numpy as np
from mathutils import Vector

from .materials import _math, _node

HOUR = "hour"               # The Sun's property; past 24 is the next day
SUN = "cryengine_sun"       # The world's property pointing at its Sun
TABLE_STEP = 1 / 6          # Hours between the drivers' keys
KEY_GAP = 0.011             # Hours: Blender merges a curve's keys closer than 0.01
SKIES = 48                  # Pictures of the sky in a day
SKY_SIZE = 48               # Pixels across each: the dome from above, the zenith in the middle
SKY_EDGE = 1 - 2 / SKY_SIZE  # How far out the horizon is, keeping clear of the next picture
SHADOW_SCALE = 0.5  # EEVEE's shadow memory overflows with a level's sun at 1: shadows go missing, renders take 13x longer
DEFAULT_WORLD = (0.0509, 0.0509, 0.0509)  # Blender's own grey
SKY_FOLDERS = ("/skyboxes/", "/sky/")     # Where MWO and Crysis 3 keep their domes, clouds and distant mountains


def is_sky_model(placement):
    """Whether the placement is a backdrop (a sky dome, clouds, distant mountains), which shadows nothing."""
    return any(folder in (placement.mesh or "").replace("\\", "/").lower() for folder in SKY_FOLDERS)


def add_sky(level, tod, collection):
    """The level's sun (or its moon, at night) in collection and its sky as the scene's world. A
    scene whose world the user has set up is left as it is, with no sun added. Returns the sun, or None."""
    scene = bpy.context.scene
    if not _is_default(scene.world):
        return None
    sun = _add_sun(f"{level} Sun", tod, collection)
    scene.world = _make_world(f"{level} Sky", tod, sun)
    if scene.eevee.shadow_resolution_scale == 1:
        scene.eevee.shadow_resolution_scale = SHADOW_SCALE
    return sun


def _is_default(world):
    if world is None:
        return True
    background = next((n for n in world.node_tree.nodes if n.type == 'BACKGROUND'), None) if world.node_tree else None
    if background is None:
        return False
    colour, strength = background.inputs['Color'], background.inputs['Strength']
    return (not colour.is_linked and not strength.is_linked and strength.default_value == 1
            and all(abs(a - b) < 1e-3 for a, b in zip(colour.default_value, DEFAULT_WORLD)))


def sun_of(world):
    """The Sun whose hour this world follows, or None (it isn't a level's, or its Sun was deleted)."""
    sun = world.get(SUN) if world is not None else None
    return sun if sun is not None and HOUR in sun else None


def follow_hour(owner, path, values, tod, sun):
    """Drive owner's property (all its channels if values(hour) gives several) from the sun's hour,
    by a table of values over the day. A value that never changes is just set."""
    hours = _table_hours(tod)
    table = np.array([np.atleast_1d(values(hour)) for hour in hours], dtype=float)
    single = np.ndim(values(hours[0])) == 0
    for index, column in enumerate(table.T):
        if np.ptp(column) < 1e-9:
            if single:
                setattr(owner, path, column[0])
            else:
                getattr(owner, path)[index] = column[0]
            continue
        curve = owner.driver_add(path) if single else owner.driver_add(path, index)
        curve.driver.type = 'AVERAGE'
        variable = curve.driver.variables.new()
        variable.targets[0].id = sun
        variable.targets[0].data_path = f'["{HOUR}"]'
        curve.keyframe_points.clear()
        curve.keyframe_points.add(len(hours))
        curve.keyframe_points.foreach_set('co', np.stack((hours, column), axis=1).ravel())
        for key in curve.keyframe_points:
            key.interpolation = 'LINEAR'
        curve.modifiers.new('CYCLES')  # The next day is the same
        curve.update()


def shade(socket, colour, tod, sun):
    """Give a colour socket colour(hour), following the sun if the level's came in."""
    if sun is not None:
        follow_hour(socket, "default_value", colour, tod, sun)
    else:
        socket.default_value = (*colour(tod.start), 1.0)


def _table_hours(tod):
    """The hours to look the day up at: evenly, and where the sun and moon change over (all at once, in the dark)."""
    changes = np.array([hour for first, last in (tod.dawn, tod.dusk)
                        for hour in (first, (first + last) / 2 - KEY_GAP, (first + last) / 2, last) if 0 <= hour <= 24])
    even = [hour for hour in np.arange(0, 24 + TABLE_STEP / 2, TABLE_STEP) if np.abs(changes - hour).min(initial=1) > KEY_GAP]
    return np.unique(np.concatenate((even, changes)))


def _add_sun(name, tod, collection):
    light = bpy.data.lights.new(name, 'SUN')
    sun = bpy.data.objects.new(name, light)
    sun[HOUR] = float(tod.start)
    sun.id_properties_ui(HOUR).update(min=0.0, soft_max=24.0, step=10, precision=2,
                                      description="The time of day: moves the sun and changes the light and the sky")
    collection.objects.link(sun)

    def tint(hour):
        colour = tod.light_colour(hour)
        return [c / max(colour) for c in colour] if max(colour) else (1, 1, 1)

    turns = []

    def turn(hour):
        """Lights shine down their -Z. Each turn is given the sign nearest the last, to blend the short way."""
        quaternion = Vector(tod.light_direction(hour)).to_track_quat('Z', 'Y')
        if turns and turns[-1].dot(quaternion) < 0:
            quaternion.negate()
        turns.append(quaternion)
        return tuple(quaternion)

    sun.rotation_mode = 'QUATERNION'
    follow_hour(sun, "rotation_quaternion", turn, tod, sun)
    follow_hour(light, "color", tint, tod, sun)
    # Blender divides a surface's light by pi; the game doesn't
    follow_hour(light, "energy", lambda hour: math.pi * max(tod.light_colour(hour)) * tod.exposure(hour), tod, sun)
    return sun


def _make_world(name, tod, sun):
    world = bpy.data.worlds.new(name)
    world[SUN] = sun
    world.use_nodes = True
    tree = world.node_tree
    tree.nodes.clear()
    direction = _node(tree, 'ShaderNodeTexCoord').outputs['Generated']
    colour = _sky(tree, name, direction, tod, sun)
    if all(tod.colour(variable, tod.start) for variable in ("Sky color", "Ambient ground color")):  # Else (KCD2) by the sky itself
        height = _node(tree, 'ShaderNodeSeparateXYZ', {0: direction}).outputs['Z']
        ambient = _node(tree, 'ShaderNodeMix', {0: _math(tree, 'GREATER_THAN', height)}, data_type='RGBA')
        follow_hour(ambient.inputs[6], "default_value", lambda hour: tod.colour("Ambient ground color", hour), tod, sun)
        follow_hour(ambient.inputs[7], "default_value", lambda hour: tod.colour("Sky color", hour), tod, sun)
        path = _node(tree, 'ShaderNodeLightPath').outputs
        seen = _math(tree, 'MAXIMUM', path['Is Camera Ray'], path['Is Glossy Ray'])  # Mirrors (water) see the sky itself
        colour = _node(tree, 'ShaderNodeMix', {0: seen, 6: ambient.outputs[2], 7: colour}, data_type='RGBA').outputs[2]
    background = _node(tree, 'ShaderNodeBackground', {'Color': colour})
    follow_hour(background.inputs['Strength'], "default_value", tod.exposure, tod, sun)
    _node(tree, 'ShaderNodeOutputWorld', {0: background.outputs[0]})
    return world


def _sky(tree, name, direction, tod, sun):
    """The sky's colour by direction: its two layers blended between the pictures either side of the
    hour, the haze times the sun's glow."""
    hour = _node(tree, 'ShaderNodeValue', label="Hour").outputs[0]
    follow_hour(hour, "default_value", lambda h: h, tod, sun)
    split = _node(tree, 'ShaderNodeSeparateXYZ', {0: direction}).outputs
    rise = _math(tree, 'ARCSINE', _math(tree, 'MAXIMUM', split['Z']))
    out = _math(tree, 'SUBTRACT', 1.0, _math(tree, 'SQRT', _math(tree, 'DIVIDE', rise, math.pi / 2)))
    flat = _node(tree, 'ShaderNodeVectorMath', {0: _node(tree, 'ShaderNodeCombineXYZ', {0: split['X'], 1: split['Y']}).outputs[0]},
                 operation='NORMALIZE').outputs[0]
    place = _node(tree, 'ShaderNodeSeparateXYZ', {0: _node(tree, 'ShaderNodeVectorMath', {
        0: flat, 'Scale': _math(tree, 'MULTIPLY', out, SKY_EDGE / 2)}, operation='SCALE').outputs[0]}).outputs
    at = _math(tree, 'MULTIPLY', hour, SKIES / 24)
    picture = _math(tree, 'MINIMUM', _math(tree, 'FLOOR', at), SKIES - 1)
    between = _math(tree, 'SUBTRACT', at, picture)

    def layer(image):
        samples = []
        for later in (0, 1):
            row = _math(tree, 'DIVIDE', _math(tree, 'ADD', _math(tree, 'ADD', picture, later + 0.5), place['Y']), SKIES + 1)
            uv = _node(tree, 'ShaderNodeCombineXYZ', {0: _math(tree, 'ADD', place['X'], 0.5), 1: row}).outputs[0]
            samples.append(_node(tree, 'ShaderNodeTexImage', {0: uv}, image=image).outputs['Color'])
        return _node(tree, 'ShaderNodeMix', {0: between, 6: samples[0], 7: samples[1]}, data_type='RGBA').outputs[2]

    steady, haze = (layer(image) for image in _sky_images(name, tod))
    to_sun = _node(tree, 'ShaderNodeCombineXYZ', label="To the sun")
    for axis in range(3):
        follow_hour(to_sun.inputs[axis], "default_value", lambda h: tod.sun_direction(h)[axis], tod, sun)
    cosine = _node(tree, 'ShaderNodeVectorMath', {0: direction, 1: to_sun.outputs[0]}, operation='DOT_PRODUCT').outputs['Value']
    g = _node(tree, 'ShaderNodeValue', label="Glow sharpness").outputs[0]
    follow_hour(g, "default_value", tod.sharpness, tod, sun)
    squared = _math(tree, 'MULTIPLY', g, g)  # time_of_day.glow
    scale = _math(tree, 'DIVIDE', _math(tree, 'MULTIPLY_ADD', squared, -1.5, 1.5), _math(tree, 'ADD', squared, 2.0))
    spread = _math(tree, 'MULTIPLY_ADD', _math(tree, 'MULTIPLY', g, 2.0), cosine, _math(tree, 'ADD', squared, 1.0))
    glow = _math(tree, 'DIVIDE', _math(tree, 'MULTIPLY', scale, _math(tree, 'MULTIPLY_ADD', cosine, cosine, 1.0)),
                 _math(tree, 'POWER', spread, 1.5))
    lit = _node(tree, 'ShaderNodeVectorMath', {0: haze, 'Scale': glow}, operation='SCALE').outputs[0]
    return _node(tree, 'ShaderNodeVectorMath', {0: steady, 1: lit}, operation='ADD').outputs[0]


def _sky_images(name, tod):
    """The sky's two layers through the day, each a packed column of pictures from 0:00 up to 24:00. A
    picture is the dome from above; the horizon, where the sky changes most, gets the most room."""
    across = ((np.arange(SKY_SIZE) + 0.5) / SKY_SIZE * 2 - 1) / SKY_EDGE
    x, y = np.meshgrid(across, across)
    out = np.hypot(x, y)
    rise = (1 - np.minimum(out, 1)) ** 2 * np.pi / 2
    directions = np.stack((x / out * np.cos(rise), y / out * np.cos(rise), np.sin(rise)), axis=-1).reshape(-1, 3)
    skies = [tod.sky_layers(directions, 24 * i / SKIES) for i in range(SKIES + 1)]
    images = []
    for part, layers in zip(("Air", "Haze"), zip(*skies)):
        pixels = np.ones((len(layers) * SKY_SIZE ** 2, 4), dtype=np.float32)
        pixels[:, :3] = np.concatenate(layers)
        image = bpy.data.images.new(f"{name} {part}", SKY_SIZE, SKY_SIZE * len(layers), float_buffer=True)
        image.colorspace_settings.name = 'Linear Rec.709'
        image.pixels.foreach_set(pixels.ravel())
        image.pack()
        images.append(image)
    return images
