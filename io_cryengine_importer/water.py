"""The ocean's material (CryEngine's Water shader): it mirrors the sky more the flatter you look at it,
over waves from the material's normal map at the game's own scales, and is the level's ocean colour
below. Left out: foam, the waves' movement, and the bottom showing through in the shallows.
"""

import os

import bpy

from . import unsplitter
from .materials import (_fix_textures, _math, _node, _read_mtl, load_texture, material_source_file, read_material,
                        unsplitter_command)

WAVE_TILES = 0.005        # Repeats a metre at a Tilling of 1 (the shader's "don't touch" scale)
REFLECTION_SCALE = 0.75   # The shader dims an ocean's reflections by this
BREAKUP = 0.65            # ... and by a noise from 0.3 to 1, averaged here
ROUGHNESS = 0.05
WAVE_FADE = 100           # Metres away at which waves are half as steep: far ones are smaller than a pixel


def build(name, mtl, basedir, report):
    """The water material of a level's ocean (mtl: its .mtl's path without the extension, or None), and the
    socket for its colour, the light it gives back: black until set."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    waves, params = _read_water(name, mtl, basedir, report)
    setting = lambda key, default: float(params.get(key, default))

    reflection = min(setting("ReflectionScale", 1) * REFLECTION_SCALE * BREAKUP, 1)
    mirror = _node(tree, 'ShaderNodeBsdfGlossy', {'Color': (reflection,) * 3 + (1.0,), 'Roughness': ROUGHNESS})
    facing = _node(tree, 'ShaderNodeLayerWeight', {'Blend': 0.5})
    if waves:
        slopes = _waves(tree, waves, setting)
        tree.links.new(_normal(tree, slopes, setting("ReflectionBumpScale", 0.1)), mirror.inputs['Normal'])
        tree.links.new(_normal(tree, slopes, 1), facing.inputs['Normal'])
    bias = setting("FresnelBias", 0.05)
    fresnel = _math(tree, 'MULTIPLY_ADD', _math(tree, 'POWER', facing.outputs['Facing'], 5), 1 - bias, bias)
    depths = _node(tree, 'ShaderNodeEmission', {'Color': (0.0, 0.0, 0.0, 1.0)})
    mix = _node(tree, 'ShaderNodeMixShader', {0: fresnel, 1: depths.outputs[0], 2: mirror.outputs[0]})
    _node(tree, 'ShaderNodeOutputMaterial', {0: mix.outputs[0]})
    return material, depths.inputs['Color']


def _read_water(name, mtl, basedir, report):
    """The wave texture's file, or None, and the .mtl's settings."""
    file = material_source_file(mtl + ".mtl", basedir) if mtl else None
    root = _read_mtl(file) if file and os.path.isfile(file) else None
    if root is None:
        return None, {}
    params = root.find("PublicParams")
    texture = read_material(root, mtl + ".mtl").textures.get("Bumpmap")
    waves = os.path.normpath(os.path.join(basedir, os.path.splitext(texture)[0] + ".dds")) if texture else None
    if waves and not (os.path.isfile(waves) or os.path.isfile(waves + ".0")):
        waves = None
    if waves and _fix_textures({waves}, unsplitter_command()):
        report.add_warning(f"{name}: Blender can't read the wave texture (split or SNORM); install DDS-Unsplitter "
                           f"({unsplitter.DOWNLOAD_URL}) and set it in the add-on preferences")
        waves = None
    return waves, params.attrib if params is not None else {}


def _waves(tree, file, setting):
    """The water's slope in x and y: the map laid three times over, large, medium and (DetailTilling) small."""
    image = load_texture(file)
    image.colorspace_settings.name = 'Non-Color'
    position = _node(tree, 'ShaderNodeNewGeometry').outputs['Position']
    tiles = WAVE_TILES * setting("Tilling", 10)
    x = y = 0.0
    for scale, strength in ((tiles / 4, 1.0), (tiles, 1.0),
                            (2 * tiles * setting("DetailTilling", 2.5), setting("DetailNormalsScale", 0.5))):
        uv = _node(tree, 'ShaderNodeMapping', {'Vector': position, 'Scale': (scale,) * 3})
        colour = _node(tree, 'ShaderNodeTexImage', {0: uv.outputs[0]}, image=image).outputs['Color']
        slope = _node(tree, 'ShaderNodeSeparateColor', {0: colour}).outputs
        weight = strength * setting("NormalsScale", 1.25) / 2  # Slopes are 2 x colour - 1
        x = _math(tree, 'ADD', x, _math(tree, 'MULTIPLY_ADD', slope[0], 2 * weight, -weight))
        y = _math(tree, 'ADD', y, _math(tree, 'MULTIPLY_ADD', slope[1], 2 * weight, -weight))
    distance = _node(tree, 'ShaderNodeCameraData').outputs['View Distance']
    fade = _math(tree, 'DIVIDE', WAVE_FADE, _math(tree, 'ADD', distance, WAVE_FADE))
    return _math(tree, 'MULTIPLY', x, fade), _math(tree, 'MULTIPLY', y, fade)


def _normal(tree, slopes, steepness):
    x, y = (_math(tree, 'MULTIPLY', slope, steepness) for slope in slopes)
    bumped = _node(tree, 'ShaderNodeCombineXYZ', {0: x, 1: y, 2: 1.0}).outputs[0]
    return _node(tree, 'ShaderNodeVectorMath', {0: bumped}, operation='NORMALIZE').outputs[0]
