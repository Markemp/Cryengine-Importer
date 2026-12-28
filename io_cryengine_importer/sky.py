"""A level's sun and sky in Blender: a Sun light and a world, at the hour the level starts (time_of_day.py has the maths).

The world shows the level's own sky to the camera and lights the scene with the game's ambient
light: its sky colour from above, its ground colour from below.
"""

import math

import bpy
import numpy as np

SHADOW_SCALE = 0.5  # EEVEE's shadow memory overflows with a level's sun at 1: shadows go missing, renders take 13x longer
SKY_SIZE = (512, 256)             # Pixels: a smooth gradient, with room for the glow around the sun
DEFAULT_WORLD = (0.0509, 0.0509, 0.0509)  # Blender's own grey
SKY_FOLDERS = ("/skyboxes/", "/sky/")     # Where MWO and Crysis 3 keep their domes, clouds and distant mountains


def is_sky_model(placement):
    """Whether the placement is a backdrop (a sky dome, clouds, distant mountains), which shadows nothing."""
    return any(folder in (placement.mesh or "").replace("\\", "/").lower() for folder in SKY_FOLDERS)


def add_sky(level, tod, collection):
    """The level's sun (or its moon, at night) in collection and its sky as the scene's world. A
    scene whose world the user has set up is left as it is, with no sun added. Returns whether they came in."""
    scene = bpy.context.scene
    if not _is_default(scene.world):
        return False
    _add_sun(f"{level} Sun", tod, collection)
    scene.world = _make_world(f"{level} Sky", tod)
    if scene.eevee.shadow_resolution_scale == 1:
        scene.eevee.shadow_resolution_scale = SHADOW_SCALE
    return True


def _is_default(world):
    if world is None:
        return True
    background = next((n for n in world.node_tree.nodes if n.type == 'BACKGROUND'), None) if world.node_tree else None
    if background is None:
        return False
    colour, strength = background.inputs['Color'], background.inputs['Strength']
    return (not colour.is_linked and not strength.is_linked and strength.default_value == 1
            and all(abs(a - b) < 1e-3 for a, b in zip(colour.default_value, DEFAULT_WORLD)))


def _add_sun(name, tod, collection):
    from mathutils import Vector
    colour = tod.light_colour(tod.start)
    strength = max(colour)
    light = bpy.data.lights.new(name, 'SUN')
    light.color = [c / strength for c in colour] if strength else (1, 1, 1)
    light.energy = math.pi * strength * tod.exposure(tod.start)  # Blender divides a surface's light by pi; the game doesn't
    sun = bpy.data.objects.new(name, light)
    sun.rotation_euler = Vector(tod.light_direction(tod.start)).to_track_quat('Z', 'Y').to_euler()  # Lights shine down -Z
    collection.objects.link(sun)


def _make_world(name, tod):
    world = bpy.data.worlds.new(name)
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    nodes.clear()
    output = nodes.new('ShaderNodeOutputWorld')
    background = nodes.new('ShaderNodeBackground')
    background.inputs['Strength'].default_value = tod.exposure(tod.start)
    links.new(background.outputs[0], output.inputs[0])
    image = nodes.new('ShaderNodeTexEnvironment')
    image.image = _sky_image(name, tod)
    ambient, ground = (tod.colour(variable, tod.start) for variable in ("Sky color", "Ambient ground color"))
    if ambient is None or ground is None:  # KCD2 lights its levels with the sky itself
        links.new(image.outputs['Color'], background.inputs['Color'])
        return world

    def mix(factor, a, b):
        node = nodes.new('ShaderNodeMix')
        node.data_type = 'RGBA'
        links.new(factor, node.inputs[0])
        for value, socket in ((a, node.inputs[6]), (b, node.inputs[7])):
            if isinstance(value, tuple):
                socket.default_value = value + (1.0,)
            else:
                links.new(value, socket)
        return node.outputs[2]

    split = nodes.new('ShaderNodeSeparateXYZ')
    links.new(nodes.new('ShaderNodeTexCoord').outputs['Generated'], split.inputs[0])
    above = nodes.new('ShaderNodeMath')
    above.operation = 'GREATER_THAN'
    links.new(split.outputs['Z'], above.inputs[0])
    above.inputs[1].default_value = 0
    light = mix(above.outputs[0], ground, ambient)
    path = nodes.new('ShaderNodeLightPath')
    seen = nodes.new('ShaderNodeMath')
    seen.operation = 'MAXIMUM'  # The camera and mirrors (water) see the sky itself
    links.new(path.outputs['Is Camera Ray'], seen.inputs[0])
    links.new(path.outputs['Is Glossy Ray'], seen.inputs[1])
    links.new(mix(seen.outputs[0], light, image.outputs['Color']),
              background.inputs['Color'])
    return world


def _sky_image(name, tod):
    """The sky in every direction as a packed equirectangular image, laid out as Blender's world textures are."""
    width, height = SKY_SIZE
    angle, rise = np.meshgrid(-2 * np.pi * ((np.arange(width) + 0.5) / width - 0.5),
                              np.pi * ((np.arange(height) + 0.5) / height - 0.5))
    directions = np.stack((np.cos(angle) * np.cos(rise), np.sin(angle) * np.cos(rise), np.sin(rise)), axis=-1)
    pixels = np.ones((height, width, 4), dtype=np.float32)
    pixels[..., :3] = tod.sky(directions.reshape(-1, 3), tod.start).reshape(height, width, 3)
    image = bpy.data.images.new(name, width, height, float_buffer=True)
    image.colorspace_settings.name = 'Linear Rec.709'
    image.pixels.foreach_set(pixels.ravel())
    image.pack()
    return image
