"""The ground's material: a level's colour map (terrain_cover.py) under the tiling detail textures
of its surface types, as Crysis 3's and KCD2's Terrain.cfx mix them (MWO's isn't shipped; taken to
be Crysis 3's).

Everything is laid out in the terrain meshes' own (world) coordinates, so no UV maps are needed.
"""

import os
from dataclasses import dataclass

import bpy
import numpy as np

from . import unsplitter
from .materials import (_fix_textures, _group, _math, _multiply, _node, _read_mtl, load_texture, material_source_file,
                        read_material, unsplitter_command)
from .terrain import NO_SURFACE

EARTH = (0.09, 0.07, 0.05)  # Linear; a level without a colour map
PER_IMAGE = 3               # Surface types per weight image, one a channel
MAX_IMAGES = 28             # EEVEE takes 32 textures a material, some its own: past this, normal maps are left out
MAX_SURFACES = 20           # and, of a level's surface types, the least used (KCD2 has up to 39)


@dataclass(frozen=True)
class _Surface:
    id: int
    name: str
    diffuse: str     # Texture files on disk; None without one
    normal: str
    tiling: tuple    # Repeats per metre
    strength: float
    fade: float      # Metres at which the colour map has replaced the texture (KCD2)
    tint: tuple
    box: bool        # Projected along each axis (a .mtl with x, y and z submaterials), for cliffs


def build(name, cover, extent, surface_grid, unit, surfaces, basedir, report, coloured=False):
    """A material for terrain meshes in world coordinates. cover: a terrain_cover.Cover over
    extent metres from the origin, or None for plain earth. surface_grid: terrain.surface_grid's
    ids, a point every unit metres; surfaces: id -> .mtl path without its extension.
    coloured: the detail textures are the ground's colours (KCD2), not greys that shade the colour map."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    position = _node(tree, 'ShaderNodeTexCoord').outputs['Object']
    base = EARTH + (1.0,)
    if cover is not None:
        image = _texture(tree, position, _image(name, cover.pixels), (1 / extent, 1 / extent), extension='EXTEND')
        base = _multiply(tree, image.outputs['Color'], (cover.multiplier,) * 3, (0, 0))

    layers = _surfaces(name, surface_grid, surfaces, basedir, report)
    weights = _weights(tree, name, position, surface_grid, unit, layers)
    spare = MAX_IMAGES - (cover is not None) - -(-len(layers) // PER_IMAGE) - len(layers)
    colour, bumps = base, None
    for surface, weight in zip(layers, weights):
        detail = _texture(tree, position, _detail_texture(surface.diffuse, 'sRGB' if coloured else 'Non-Color'), surface.tiling,
                          **({'projection': 'BOX', 'projection_blend': 0.3} if surface.box else {}))
        layer = _node(tree, 'ShaderNodeGroup', node_tree=_coloured_layer_group() if coloured else _layer_group(),
                      label=surface.name)
        for socket, value in (("Colour", colour), ("Base", base), ("Detail", detail.outputs['Color']), ("Weight", weight),
                              ("Fade", surface.fade) if coloured else ("Strength", surface.strength), ("Tint", surface.tint)):
            _feed(tree, value, layer.inputs[socket])
        colour = layer.outputs[0]
        if surface.normal and spare > 0:
            spare -= 1
            normal = _texture(tree, position, _detail_texture(surface.normal), surface.tiling)
            bump = _node(tree, 'ShaderNodeGroup', node_tree=_bump_group())
            for socket, value in (("Map", normal.outputs['Color']), ("Weight", weight)):
                _feed(tree, value, bump.inputs[socket])
            bumps = bump.outputs[0] if bumps is None else _vector(tree, 'ADD', bumps, bump.outputs[0])

    shader = _node(tree, 'ShaderNodeBsdfPrincipled', {'Base Color': colour, 'Roughness': 1.0, 'Specular IOR Level': 0.0})
    if bumps is not None:
        tilted = _vector(tree, 'ADD', _node(tree, 'ShaderNodeNewGeometry').outputs['Normal'], bumps)
        tree.links.new(_vector(tree, 'NORMALIZE', tilted), shader.inputs['Normal'])
    _node(tree, 'ShaderNodeOutputMaterial', {'Surface': shader.outputs[0]})
    return material


def _surfaces(name, surface_grid, surfaces, basedir, report):
    """The surface types the grid uses, most used first, with their textures ready for Blender."""
    ids, counts = np.unique(surface_grid[surface_grid != NO_SURFACE], return_counts=True)
    found, missing, files = [], [], set()
    for surface_id in ids[np.argsort(-counts)].tolist():
        if surface_id not in surfaces:
            continue
        surface = _read_surface(surface_id, surfaces[surface_id], basedir)
        if surface is None:
            missing.append(surfaces[surface_id])
            continue
        found.append(surface)
        files |= {f for f in (surface.diffuse, surface.normal) if f}
        if len(found) == MAX_SURFACES:
            break
    if missing:
        report.add_warning(f"{name}: no material or texture for {', '.join(missing)}")
    unreadable = _fix_textures(files, unsplitter_command())
    if unreadable:
        report.add_warning(f"{name}: {len(unreadable)} textures Blender can't read (split or SNORM); install "
                           f"DDS-Unsplitter ({unsplitter.DOWNLOAD_URL}) and set it in the add-on preferences")
    return found


def _read_surface(surface_id, path, basedir):
    mtl = path + ".mtl"
    file = material_source_file(mtl, basedir)
    root = _read_mtl(file) if file and os.path.isfile(file) else None
    if root is None:
        return None
    sides = root.findall("SubMaterials/Material")
    xml = next((s for s in sides if s.get("Name") == "z"), sides[0]) if sides else root
    info = read_material(xml, mtl)
    diffuse = _texture_file(info.textures.get("Diffuse"), basedir)
    if diffuse is None:
        return None
    tiling = xml.find("Textures/Texture[@Map='Diffuse']/TexMod")
    tiling = tiling.attrib if tiling is not None else {}
    params = xml.find("PublicParams")
    params = params.attrib if params is not None else {}
    return _Surface(surface_id, os.path.basename(path), diffuse, None if sides else _texture_file(info.textures.get("Bumpmap"), basedir),
                    (float(tiling.get("TileU", 1)), float(tiling.get("TileV", 1))),
                    float(params.get("DetailTextureStrength", 1)), 100 * float(params.get("SecondPassDistance", 1)), tuple(info.diffuse[:3]) + (1.0,), bool(sides))


def _texture_file(texture, basedir):
    """A texture's .dds on disk (maybe still split, its header in .dds.0), or None."""
    if not texture:
        return None
    file = os.path.normpath(os.path.join(basedir, os.path.splitext(texture)[0] + ".dds"))
    return file if os.path.isfile(file) or os.path.isfile(file + ".0") else None


def _weights(tree, name, position, surface_grid, unit, layers):
    """A 0-1 socket per layer: where the grid has its surface type, blended between points as the
    game blends them between vertices."""
    side = surface_grid.shape[0]
    scale = 1 / (side * unit)
    sockets = []
    for start in range(0, len(layers), PER_IMAGE):
        pixels = np.zeros((side, side, 3), np.uint8)
        for channel, surface in enumerate(layers[start:start + PER_IMAGE]):
            pixels[..., channel] = (surface_grid.T == surface.id) * 255
        image = _image(f"{name} Weights", pixels)
        image.colorspace_settings.name = 'Non-Color'
        # Half a pixel along: a pixel's centre is a grid point
        texture = _texture(tree, position, image, (scale, scale), offset=0.5 / side, extension='EXTEND')
        sockets += _node(tree, 'ShaderNodeSeparateColor', {0: texture.outputs['Color']}).outputs[:3]
    return sockets


def _layer_group():
    """Colour with one surface type laid over it. The detail texture is a mid grey that brightens and
    darkens the colour map, in the game's square-root gamma; the material's Diffuse tints the result."""
    def layer(tree, given, result):
        root = _vector(tree, 'POWER', given["Base"], (0.5,) * 3)
        change = _vector(tree, 'SCALE', _vector(tree, 'SUBTRACT', given["Detail"], (0.5,) * 3), scale=given["Strength"])
        lit = _vector(tree, 'MINIMUM', _vector(tree, 'MAXIMUM', _vector(tree, 'ADD', root, change), (0.0,) * 3), (1.0,) * 3)
        _lay_over(tree, given, _vector(tree, 'MULTIPLY', lit, lit), result)

    return _group("CryEngine Ground Layer", _layer_inputs("Strength"), [("Colour", 'NodeSocketColor')], layer)


def _coloured_layer_group():
    """KCD2's: the detail texture's own colour near the camera, the colour map from Fade metres on."""
    def layer(tree, given, result):
        distance = _node(tree, 'ShaderNodeCameraData').outputs['View Distance']
        far = _math(tree, 'DIVIDE', distance, given["Fade"], clamp=True)
        change = _vector(tree, 'SCALE', _vector(tree, 'SUBTRACT', given["Base"], given["Detail"]), scale=far)
        _lay_over(tree, given, _vector(tree, 'ADD', given["Detail"], change), result)

    return _group("CryEngine Coloured Ground Layer", _layer_inputs("Fade"), [("Colour", 'NodeSocketColor')], layer)


def _layer_inputs(setting):
    return [("Colour", 'NodeSocketColor'), ("Base", 'NodeSocketColor'), ("Detail", 'NodeSocketColor'),
            ("Weight", 'NodeSocketFloat'), (setting, 'NodeSocketFloat'), ("Tint", 'NodeSocketColor')]


def _lay_over(tree, given, shown, result):
    """The colour so far, with the tinted layer in place of its share of the colour map."""
    difference = _vector(tree, 'SUBTRACT', _vector(tree, 'MULTIPLY', shown, given["Tint"]), given["Base"])
    tree.links.new(_vector(tree, 'ADD', given["Colour"], _vector(tree, 'SCALE', difference, scale=given["Weight"])), result[0])


def _bump_group():
    """How far one surface type's normal map tilts the ground: its x and y, as the ground lies."""
    def bump(tree, given, result):
        rgb = _node(tree, 'ShaderNodeSeparateColor', {0: given["Map"]}).outputs
        x, y = (_math(tree, 'MULTIPLY', _math(tree, 'MULTIPLY_ADD', c, 2.0, -1.0), given["Weight"]) for c in rgb[:2])
        tree.links.new(_node(tree, 'ShaderNodeCombineXYZ', {0: x, 1: y}).outputs[0], result[0])

    return _group("CryEngine Ground Bump", [("Map", 'NodeSocketColor'), ("Weight", 'NodeSocketFloat')],
                  [("Tilt", 'NodeSocketVector')], bump)


def _vector(tree, operation, a, b=None, scale=None):
    node = _node(tree, 'ShaderNodeVectorMath', operation=operation)
    for value, socket in ((a, node.inputs[0]), (b, node.inputs[1]), (scale, node.inputs[3])):
        if value is not None:
            _feed(tree, value, socket)
    return node.outputs[0]


def _feed(tree, value, socket):
    if isinstance(value, (int, float, tuple)):
        socket.default_value = value
    else:
        tree.links.new(value, socket)


def _texture(tree, position, image, scale, offset=0.0, **props):
    """The image over the ground, repeated scale times a metre."""
    uv = _node(tree, 'ShaderNodeMapping', {'Vector': position, 'Location': (offset, offset, 0.0), 'Scale': (*scale, scale[0])})
    return _node(tree, 'ShaderNodeTexImage', {0: uv.outputs[0]}, image=image, **props)


def _detail_texture(file, colorspace='Non-Color'):
    """A detail or normal map; the shader uses their values as they are, but for KCD2's colours."""
    image = load_texture(file)
    image.colorspace_settings.name = colorspace
    return image


def _image(name, pixels):
    """The pixels ([y][x] RGB bytes) as an image packed into the .blend: it's in no file of its own."""
    height, width = pixels.shape[:2]
    image = bpy.data.images.new(name, width, height, alpha=False)
    rgba = np.ones((height, width, 4), np.float32)
    rgba[..., :3] = pixels / np.float32(255)
    image.pixels.foreach_set(rgba.ravel())
    image.pack()
    return image
