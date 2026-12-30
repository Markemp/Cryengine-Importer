"""Water's material (CryEngine's Water and Watervolume shaders): it mirrors the sky more the flatter you
look at it, over waves from the material's normal map at the game's own scales. Below, the ocean is the
level's ocean colour; lakes and rivers show their bottom, fading to their own colour the more water
lies in between. Left out: foam, the waves' movement, and the bottom showing through the ocean.
"""

from dataclasses import dataclass
import os

import bpy

from . import unsplitter
from .materials import (_fix_textures, _math, _node, _read_mtl, load_texture, material_source_file, read_material,
                        unsplitter_command)

WAVE_TILES = 0.005        # Repeats a metre at a Tilling of 1 (the shader's "don't touch" scale)
REFLECTION_SCALE = 0.75   # The shader dims an ocean's reflections by this
BREAKUP = 0.65            # ... and by a noise from 0.3 to 1, averaged here
ROUGHNESS = 0.05
DEFAULT_WAVES = "textures/defaults/oceanwaves_ddn.dds"  # Stands in for waves the game makes as it runs
VOLUME_BUMP_SCALE = 0.3   # The Watervolume shader's ReflectionBumpScale, fixed
WAVE_FADE = 100           # Metres away at which waves are half as steep: far ones are smaller than a pixel


@dataclass(frozen=True)
class Bottom:
    """What a lake's or river's water needs to show its bottom."""
    density: float       # 2 ** -(density * metres) of what lies behind is seen
    ground: object       # A float image of the level's ground: height in red, 1 in green where it has a hole; or None
    extent: float        # Metres the image covers from the origin
    unknown: float       # The depth to take where the ground isn't known


def build(name, mtl, basedir, report, bottom=None):
    """The water material of a level's ocean, or of a lake or river if bottom is given (mtl: its .mtl's
    path without the extension, or None), and the socket for its colour, the light it gives back: black until set."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    shader, waves, params = _read_water(name, mtl, basedir, report, DEFAULT_WAVES if bottom else None)
    setting = lambda key, default: float(params.get(key, default))
    river_shader = shader == "watervolume"  # Crysis 3's lakes and rivers; MWO's have the ocean's

    if river_shader:
        reflection, flatten, tiles = 1.0, VOLUME_BUMP_SCALE, setting("Tilling", 1)
    else:
        reflection = min(setting("ReflectionScale", 1) * (1 if bottom else REFLECTION_SCALE) * BREAKUP, 1)
        flatten, tiles = setting("ReflectionBumpScale", 0.1), WAVE_TILES * setting("Tilling", 10)
    mirror = _node(tree, 'ShaderNodeBsdfGlossy', {'Color': (reflection,) * 3 + (1.0,), 'Roughness': ROUGHNESS})
    facing = _node(tree, 'ShaderNodeLayerWeight', {'Blend': 0.5})
    if waves and setting("NormalsScale", 1.25):
        slopes = _waves(tree, waves, tiles, setting)
        tree.links.new(_normal(tree, slopes, flatten), mirror.inputs['Normal'])
        tree.links.new(_normal(tree, slopes, 1), facing.inputs['Normal'])
    bias = setting("FresnelBias", 0.05)
    fresnel = _math(tree, 'MULTIPLY_ADD', _math(tree, 'POWER', facing.outputs['Facing'], 5), 1 - bias, bias)
    depths = _node(tree, 'ShaderNodeEmission', {'Color': (0.0, 0.0, 0.0, 1.0)})
    below = depths.outputs[0]
    if bottom is not None:
        clarity, thickness = _through_water(tree, bottom)
        clear = _node(tree, 'ShaderNodeBsdfTransparent')
        below = _node(tree, 'ShaderNodeMixShader', {0: clarity, 1: below, 2: clear.outputs[0]}).outputs[0]
        shore = _math(tree, 'MULTIPLY', thickness, setting("SoftIntersectionFactor", 1), clamp=True)
        fresnel = _math(tree, 'MULTIPLY', fresnel, shore)
    mix = _node(tree, 'ShaderNodeMixShader', {0: fresnel, 1: below, 2: mirror.outputs[0]})
    _node(tree, 'ShaderNodeOutputMaterial', {0: mix.outputs[0]})
    return material, depths.inputs['Color']


def _through_water(tree, bottom):
    """How much of the bottom shows, and the metres of water the view passes through to it."""
    geometry = _node(tree, 'ShaderNodeNewGeometry').outputs
    depth = bottom.unknown
    if bottom.ground is not None:
        side = bottom.ground.size[0]
        uv = _node(tree, 'ShaderNodeMapping', {'Vector': geometry['Position'], 'Location': (0.5 / side, 0.5 / side, 0.0),
                                               'Scale': (1 / bottom.extent, 1 / bottom.extent, 0.0)})
        ground = _node(tree, 'ShaderNodeTexImage', {0: uv.outputs[0]}, image=bottom.ground, extension='EXTEND')
        height, hole, _ = _node(tree, 'ShaderNodeSeparateColor', {0: ground.outputs['Color']}).outputs
        surface = _node(tree, 'ShaderNodeSeparateXYZ', {0: geometry['Position']}).outputs['Z']
        depth = _math(tree, 'MAXIMUM', _math(tree, 'SUBTRACT', surface, height), 0.0)
        depth = _node(tree, 'ShaderNodeMix', {0: _math(tree, 'GREATER_THAN', hole, 0.0), 2: depth, 3: bottom.unknown}).outputs[0]
    slant = _node(tree, 'ShaderNodeSeparateXYZ', {0: geometry['Incoming']}).outputs['Z']
    thickness = _math(tree, 'DIVIDE', depth, _math(tree, 'MAXIMUM', _math(tree, 'ABSOLUTE', slant), 0.01))
    return _math(tree, 'POWER', 2.0, _math(tree, 'MULTIPLY', thickness, -bottom.density)), thickness


def _read_water(name, mtl, basedir, report, default_waves):
    """The .mtl's shader (lower case), its wave texture's file, or None, and its settings."""
    file = material_source_file(mtl + ".mtl", basedir) if mtl else None
    root = _read_mtl(file) if file and os.path.isfile(file) else None
    if root is None:
        return "", None, {}
    params = root.find("PublicParams")
    texture = read_material(root, mtl + ".mtl").textures.get("Bumpmap") or default_waves
    waves = os.path.normpath(os.path.join(basedir, os.path.splitext(texture)[0] + ".dds")) if texture else None
    if waves and not (os.path.isfile(waves) or os.path.isfile(waves + ".0")):
        waves = None
    if waves and _fix_textures({waves}, unsplitter_command()):
        report.add_warning(f"{name}: Blender can't read the wave texture (split or SNORM); install DDS-Unsplitter "
                           f"({unsplitter.DOWNLOAD_URL}) and set it in the add-on preferences")
        waves = None
    return root.get("Shader", "").lower(), waves, params.attrib if params is not None else {}


def _waves(tree, file, tiles, setting):
    """The water's slope in x and y: the map laid three times over, large, medium (tiles: repeats a metre)
    and (DetailTilling) small."""
    image = load_texture(file)
    image.colorspace_settings.name = 'Non-Color'
    position = _node(tree, 'ShaderNodeNewGeometry').outputs['Position']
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
