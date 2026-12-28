"""The ground's material: a level's colour map (terrain_cover.py) laid over its terrain meshes."""

import bpy
import numpy as np

from .materials import _multiply, _node

EARTH = (0.09, 0.07, 0.05)  # Linear; a level without a colour map


def build(name, cover, extent):
    """A material for terrain meshes in world coordinates. cover: a terrain_cover.Cover over
    extent metres from the origin, or None for plain earth."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    colour = EARTH + (1.0,)
    if cover is not None:
        position = _node(tree, 'ShaderNodeTexCoord', location=(-1000, 0)).outputs['Object']
        uv = _node(tree, 'ShaderNodeMapping', {'Vector': position, 'Scale': (1 / extent, 1 / extent, 1.0)},
                   location=(-800, 0)).outputs[0]
        image = _node(tree, 'ShaderNodeTexImage', {0: uv}, image=_image(name, cover.pixels), extension='EXTEND',
                      location=(-600, 0))
        colour = _multiply(tree, image.outputs['Color'], (cover.multiplier,) * 3, (-300, 0))
    shader = _node(tree, 'ShaderNodeBsdfPrincipled', {'Base Color': colour, 'Roughness': 1.0, 'Specular IOR Level': 0.0})
    _node(tree, 'ShaderNodeOutputMaterial', {'Surface': shader.outputs[0]}, location=(300, 0))
    return material


def _image(name, pixels):
    """The pixels ([y][x] RGB bytes, sRGB) as an image packed into the .blend: it's in no file of its own."""
    height, width = pixels.shape[:2]
    image = bpy.data.images.new(name, width, height, alpha=False)
    rgba = np.ones((height, width, 4), np.float32)
    rgba[..., :3] = pixels / np.float32(255)
    image.pixels.foreach_set(rgba.ravel())
    image.pack()
    return image
