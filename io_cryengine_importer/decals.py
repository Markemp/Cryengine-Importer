"""A level's roads (painted lines, patches and tracks included), laid on the terrain, and the decals (cracks, dirt,
puddles...) of levels and Star Citizen's containers, copied from whatever lies in their boxes: one object per material
on each layer or container.
"""

import collections
import os
from typing import NamedTuple

import bpy
import numpy as np

from . import constants, drape, materials, unsplitter, utilities
from .materials import _fix_textures, _math, _node, unsplitter_command
from .terrain_dat import DecalRecord, RoadRecord

LIFT = 0.02        # Metres over what lies below: enough not to flicker, too little to notice
PRIORITY = 0.004   # and more for each one it lies over
PILE = 0.03        # but no more than this for the deepest pile
IN_TURN = 16       # Neighbours of one priority are this many small steps apart, so overlaps don't flicker either
FADE, PLACE, FRONT = "cryengine_fade", "cryengine_place", "cryengine_front"
SMOOTHEST = 0.95   # A mirror would show every light as a glaring dot
SC_DECALS = {"decal", "waterdecal"}
CARD = np.array([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], float)


class Look(NamedTuple):
    """What Star Citizen's and KCD2's decal shaders say themselves; the defaults are what the older games' do."""
    facing: float = drape.FACING  # The least a face may face it
    falloff: float = 2.0          # How sharply it fades with depth
    smoothness: float = None      # At most: a gloss map beside its normal map can lower it
    strength: float = 1.0         # Of its colour
    opacity_map: str = None       # Its shape, in place of its diffuse alpha
    tile: tuple = (1.0, 1.0)
    decal: materials.Decal = None # KCD2's settings


def gather(records, tables, layer_names, square):
    """terrain.dat's roads and its decals, only those reaching into square (all if None), each as
    {(layer, .mtl path without its extension or None, whether projected): [(record, lift)]}."""
    found = [r for r in records if isinstance(r, (RoadRecord, DecalRecord)) and (square is None or _reaches(r.bounds, square))]
    projected = lambda r: isinstance(r, DecalRecord) and r.projected
    lifts = stacked([(projected(r), r.priority) for r in found], [_box(r) for r in found])  # The game projects onto the finished ground, roads and all
    roads, decals = collections.defaultdict(list), collections.defaultdict(list)
    for record, lift in zip(found, lifts):
        material = tables.materials[record.material] if 0 <= record.material < len(tables.materials) else None
        group = roads if isinstance(record, RoadRecord) else decals
        group[layer_names.get(record.layer), material, projected(record)].append((record, lift))
    return roads, decals


def _box(record):
    """A record's box, of any height for a road: it lies on the terrain, wherever its own points are."""
    x0, y0, z0, x1, y1, z1 = record.bounds
    return (x0, y0, -np.inf, x1, y1, np.inf) if isinstance(record, RoadRecord) else record.bounds


def within(records, area, sector_size):
    """The records without the decals centred outside area (a regions.Area) and the roads that miss the
    terrain sectors under it."""
    decals = [r for r in records if isinstance(r, DecalRecord)]
    held = area.holds(*zip(*(r.position[:2] for r in decals))) if decals else ()
    out = {id(r) for r, inside in zip(decals, held) if not inside}
    low, high = np.floor(np.array(area.square[:2]) / sector_size), np.ceil(np.array(area.square[2:]) / sector_size)
    square = (*(low * sector_size), *(high * sector_size))
    return [r for r in records if id(r) not in out and (not isinstance(r, RoadRecord) or _reaches(r.bounds, square))]


def stacked(orders, boxes=None):
    """How far off what it covers to draw each of what has these orders (the higher over the lower, of
    those whose boxes, min xyz and max xyz, overlap if given: a KCD2 town has 100 orders, 40 cm on one pile)."""
    if boxes is None:
        ranks = {order: rank for rank, order in enumerate(sorted(set(orders)))}
        levels = [ranks[order] for order in orders]
    else:
        levels = _levels(orders, np.reshape(boxes, (-1, 6)))
    step = PRIORITY if boxes is None else min(PRIORITY, PILE / (max(levels, default=0) + 1))
    return [LIFT + step * (level + turn % IN_TURN / IN_TURN) for turn, level in enumerate(levels)]


def _levels(orders, boxes):
    levels, done = np.zeros(len(orders), int), []
    by_order = collections.defaultdict(list)
    for at, order in enumerate(orders):
        by_order[order].append(at)
    for order in sorted(by_order):
        below = np.array(done, int)
        for at in by_order[order]:
            box, others = boxes[at], boxes[below]
            over = ((others[:, :3] <= box[3:]) & (others[:, 3:] >= box[:3])).all(1)
            if over.any():
                levels[at] = levels[below[over]].max() + 1
        done += by_order[order]
    return levels.tolist()


def _reaches(bounds, square):
    return bounds[0] <= square[2] and bounds[3] >= square[0] and bounds[1] <= square[3] and bounds[4] >= square[1]


def add_roads(roads, grids, collection_for, report):
    """An object per group of gather's in collection_for(layer), laid on grids: levels._terrain_grids' meshes."""
    _add(roads, "road", lambda name, pieces, *_: _road_mesh(name, pieces, grids), collection_for, report)


def add_decals(decals, grids, objects, collection_for, report):
    """An object per group of gather's in collection_for(layer): cards, or copies of what lies in the decals'
    boxes, of the terrain (levels._terrain_grids' meshes) and of objects (those now shown, instances included).
    Returns [(layer, object)]."""
    grounds = _Grounds(grids, objects) if any(projected for _, _, projected in decals) else None
    return _add(decals, "decal", lambda name, group, projected, look: _wrapped_mesh(name, group, grounds, look.facing) if projected else _card_mesh(name, group),
                collection_for, report)


def _add(groups, what, mesh_of, collection_for, report):
    built = _materials({key[1:] for key in groups}, what, report)
    added = []
    for (layer, mtl, projected), records in groups.items():
        name = os.path.basename((mtl or what).replace("\\", "/"))
        if (mtl, projected) not in built:
            report.add_skipped(name, f"{what} material not found: {mtl}")
            continue
        material, look = built[mtl, projected]
        if not look.strength:  # It only changes the gloss under it
            continue
        mesh = mesh_of(name, records, projected, look)
        if mesh is None:  # Nothing under any of it
            continue
        mesh.materials.append(material)
        obj = bpy.data.objects.new(name, mesh)
        obj.visible_shadow = False
        collection_for(layer).objects.link(obj)
        report.add_imported(name)
        added.append((layer, obj))
    return added


def _road_mesh(name, pieces, grids):
    strips, along, lifts, ends = [], [], [], []
    for record, lift in pieces:
        points, count = record.points, len(record.points) // 2 - 1
        coordinates = np.linspace(*record.along, count + 1)
        for n in range(count):
            strips.append(points[2 * n:2 * n + 4])
            along.append((coordinates[n], coordinates[n + 1]))
            lifts.append(lift)
            ends.append((n == 0 and abs(record.along[0] - record.whole[0]) < 0.01,
                         n == count - 1 and abs(record.along[1] - record.whole[1]) < 0.01))
    laid = [drape.lay_strips(np.array(strips, float), heights, holes, spacing, corner)
            for _, heights, holes, spacing, corner in grids]
    points, normals, t, across, strip, sizes = (np.concatenate(parts) for parts in zip(*laid))
    if not len(points):
        return None
    along, ends = np.array(along)[strip], np.array(ends)[strip]
    points[:, 2] += np.array(lifts)[strip]
    uv = np.column_stack([along[:, 0] + t * (along[:, 1] - along[:, 0]), 1 - across])
    mesh = _mesh(name, points, np.arange(len(points)), sizes, uv, normals)
    fade = mesh.attributes.new(FADE, 'FLOAT', 'POINT')
    fade.data.foreach_set("value", np.where(ends[:, 0], t, np.where(ends[:, 1], 1 - t, 1)).astype(np.float32))
    return mesh


def _card_mesh(name, decals):
    axes = [np.reshape(record.axes, (3, 3)) for record, _ in decals]
    fronts = [a[:, 2] / np.linalg.norm(a[:, 2]) for a in axes]
    points = np.concatenate([CARD @ a.T + record.position + front * lift for a, front, (record, lift) in zip(axes, fronts, decals)])
    uv = np.tile(CARD[:, :2] / 2 + 0.5, (len(decals), 1))
    return _mesh(name, points, np.arange(len(points)), np.full(len(decals), 4), uv, np.repeat(fronts, 4, axis=0))


def _wrapped_mesh(name, decals, grounds, facing):
    """The decals' copies, a little off what they copy, each point knowing its place in its decal's box, which
    the material cuts and fades the image by."""
    copies, fronts, count = [], [], 0
    for record, lift in decals:
        axes = np.reshape(record.axes, (3, 3))
        for points, place, corners, normals in grounds.wrapped(np.array(record.position), axes, facing):
            outwards = np.empty_like(points)
            outwards[corners] = normals
            copies.append((points + outwards * lift, place.astype(np.float32), corners + count, normals.astype(np.float32)))
            fronts.append(np.tile((axes[:, 2] / np.linalg.norm(axes[:, 2])).astype(np.float32), (len(points), 1)))
            count += len(points)
    if not copies:
        return None
    points, place, corners, normals = (np.concatenate(parts) for parts in zip(*copies))
    mesh = _mesh(name, points, corners, np.full(len(corners) // 3, 3), place[:, :2] / 2 + 0.5, normals)
    for attribute, values in ((PLACE, place), (FRONT, np.concatenate(fronts))):
        mesh.attributes.new(attribute, 'FLOAT_VECTOR', 'POINT').data.foreach_set("vector", values.astype(np.float32).ravel())
    return mesh


class _Grounds:
    """What decals can land on: the terrain, and the solid faces of objects and their instances, as now shown."""

    def __init__(self, grids, objects):
        """Not on what throws no shadow (water, roads, sky)."""
        objects = {o for o in objects if o.visible_shadow}
        self.grids = grids
        self.placed, low, high = [], [], []
        for instance in bpy.context.evaluated_depsgraph_get().object_instances:
            shown = instance.parent if instance.is_instance else instance.object
            if instance.object.type != 'MESH' or shown.original not in objects:
                continue
            matrix = np.array(instance.matrix_world)
            box = _moved(np.array(instance.object.bound_box), matrix)
            self.placed.append((matrix, instance.object.original.data))
            low.append(box.min(0))
            high.append(box.max(0))
        self.low, self.high = np.reshape(low, (-1, 3)), np.reshape(high, (-1, 3))
        self.models = {}  # Read when a decal first reaches them

    def wrapped(self, centre, axes, facing):
        low, high = drape.decal_box(centre, axes)
        for faces in self._under(centre, axes, low, high):
            copy = drape.wrap(centre, axes, faces, facing) if faces is not None else None
            if copy is not None:
                yield copy

    def _under(self, centre, axes, low, high):
        for _, heights, holes, spacing, corner in self.grids:
            yield drape.grid_surface(heights, holes, spacing, corner, low, high)
        for at in np.flatnonzero(((self.low <= high) & (self.high >= low)).all(1)):
            matrix, mesh = self.placed[at]
            if mesh not in self.models:
                self.models[mesh] = _solid_faces(mesh)
            if self.models[mesh] is not None:
                yield drape.placed(self.models[mesh], matrix, centre, axes)


def _moved(points, matrix):
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def _solid_faces(mesh):
    """A mesh's triangles (a drape.Model), without those one sees through (leaves, fences, glass): a copy
    would fill their gaps. None without any."""
    mesh.calc_loop_triangles()
    count = len(mesh.loop_triangles)
    solid = np.array([_is_solid(m) for m in mesh.materials] or [True])
    if not count or not solid.any():
        return None
    kept = solid[np.minimum(_read(mesh.loop_triangles, "material_index", count, np.int32), len(solid) - 1)]
    vertices = _read(mesh.loop_triangles, "vertices", count * 3, np.int32).reshape(-1, 3)[kept]
    loops = _read(mesh.loop_triangles, "loops", count * 3, np.int32).reshape(-1, 3)[kept]
    points = _read(mesh.vertices, "co", len(mesh.vertices) * 3, np.float32).reshape(-1, 3)
    normals = _read(mesh.corner_normals, "vector", len(mesh.loops) * 3, np.float32).reshape(-1, 3)
    return drape.model(points[vertices], normals[loops], vertices) if len(vertices) else None


def _read(data, name, size, kind):
    values = np.empty(size, kind)
    data.foreach_get(name, values)
    return values


def _is_solid(material):
    if material is None or material.node_tree is None or not material.node_tree.nodes:
        return True
    shader = next((n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    return shader is not None and not shader.inputs['Alpha'].is_linked and shader.inputs['Alpha'].default_value == 1


def _mesh(name, points, corners, sizes, uv, normals):
    """A mesh of faces with sizes corners each; uv per point, normals per corner."""
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(points))
    mesh.vertices.foreach_set("co", points.astype(np.float32).ravel())
    mesh.loops.add(len(corners))
    mesh.loops.foreach_set("vertex_index", corners.astype(np.int32))
    mesh.polygons.add(len(sizes))
    mesh.polygons.foreach_set("loop_start", (np.cumsum(sizes) - sizes).astype(np.int32))
    mesh.update(calc_edges=True)
    mesh.uv_layers.new(name="UVMap").data.foreach_set("uv", uv[corners].astype(np.float32).ravel())
    # normals_split_custom_set takes 100 s for a KCD2 town's 12 million triangles, this 0.2 s
    mesh.attributes.new("custom_normal", 'FLOAT_VECTOR', 'CORNER').data.foreach_set("vector", normals.astype(np.float32).ravel())
    mesh.update()
    return mesh


def _materials(kinds, what, report):
    """{(.mtl path as given, whether projected): (its (first) material, its Look)}, the material see-through by its texture whatever
    its Opacity, without those with no .mtl. No model names these textures, so the converter hasn't joined the split ones."""
    infos = {}
    for mtl, projected in sorted(kind for kind in kinds if kind[0]):
        path = f"{os.path.splitext(mtl)[0]}.mtl"
        root = materials._load_mtl(path)
        if root is None:
            continue
        parts = root.find("SubMaterials")
        element = parts[0] if parts is not None and len(parts) else root
        info = materials.read_material(element, path)
        look = _look(element, info) if info.shader in SC_DECALS else Look()
        if info.decal is not None:
            angle = info.decal.angle
            look = Look(facing=max(1 - 1 / angle, -1.0) if angle > 0 else -1.0, decal=info.decal)
        infos[mtl, projected] = path, projected, info._replace(
            shader="illum", painted=False, decal=None if projected else info.decal, opacity=min(info.opacity, 0.9999), alpha_test=0 if projected else info.alpha_test,
            flags=info.flags - {"GLOSS_DIFFUSEALPHA"}), look
    if constants.texture_extension == ".dds":
        files = {os.path.normpath(utilities.get_filename(f, ".dds")) for _, _, info, _ in infos.values() for f in info.textures.values() if f}
        unreadable = _fix_textures(files, unsplitter_command())
        if unreadable:
            report.add_warning(f"{len(unreadable)} {what} textures Blender can't read (split or SNORM); install DDS-Unsplitter "
                               f"({unsplitter.DOWNLOAD_URL}) and set it in the add-on preferences")
    return {kind: (_material(*settings), settings[-1]) for kind, settings in infos.items()}


def _look(element, info):
    params = element.find("PublicParams")
    number = lambda name, default: float(params.get(name, default)) if params is not None else default
    mod = element.find("Textures/Texture/TexMod")
    return Look(number("AngleFadeThreshold", drape.FACING), number("AlphaFalloff", 2.0), float(element.get("Shininess", 128)) / 255,
                min(number("ColorBlendFactor", 1.0), 1.0), info.textures.get("TexSlot12"),
                tuple(float(mod.get(f"Tile{side}", 1)) for side in "UV") if mod is not None else (1.0, 1.0))


def _material(path, projected, info, look):
    material = bpy.data.materials.new(os.path.splitext(os.path.basename(path.replace("\\", "/")))[0])
    material.use_nodes = True
    materials.build_material(material, info, constants.texture_extension)
    material["cryengine_mtl"] = path
    material.surface_render_method = 'DITHERED'  # Blended ones are sorted by their object, hiding branches in front of them
    tree = material.node_tree
    if look.smoothness is not None:
        shader = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')
        smoothness = min(look.smoothness, SMOOTHEST)
        shader.inputs['Roughness'].default_value = 1 - smoothness
        gloss = materials._gloss_file(info.textures.get("Bumpmap"))
        if gloss:
            gloss = materials._image(tree, gloss, constants.texture_extension, 'Non-Color', (-900, -400))
            tree.links.new(_math(tree, 'MULTIPLY_ADD', gloss.outputs['Color'], -smoothness, 1.0), shader.inputs['Roughness'])
        if look.opacity_map:
            shape = materials._image(tree, look.opacity_map, constants.texture_extension, 'Non-Color', (-900, 0))
            tree.links.new(_math(tree, 'MULTIPLY', shape.outputs['Color'], info.opacity), shader.inputs['Alpha'])
    if projected:
        images = [n for n in tree.nodes if n.type == 'TEX_IMAGE']
        for node in images:
            node.extension = 'CLIP' if look.tile == (1.0, 1.0) else 'REPEAT'
        if look.tile != (1.0, 1.0):
            tiled = _node(tree, 'ShaderNodeMapping', {0: _node(tree, 'ShaderNodeUVMap').outputs[0], 'Scale': (*look.tile, 1.0)})
            for node in images:
                tree.links.new(tiled.outputs[0], node.inputs[0])
        share = _math(tree, 'MULTIPLY', _projection(tree, look), look.strength)
        if look.decal is not None:  # Its fade is part of the alpha the settings work on
            alpha = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED').inputs['Alpha']
            if alpha.is_linked:
                share = _math(tree, 'MULTIPLY', share, alpha.links[0].from_socket)
                tree.links.remove(alpha.links[0])
            alpha.default_value = 1.0
            share = materials.decal_alpha(tree, share, look.decal)
        _fade(tree, share)
    elif info.tiling is not None:
        materials.tile(tree, info.tiling)
    if not projected and "VERTCOLORS" in info.flags:  # A road's ends
        _fade(tree, _node(tree, 'ShaderNodeAttribute', attribute_name=FADE).outputs['Fac'])
    return material


def _projection(tree, look):
    """How much of a projected decal shows: all of it within its box, fading in front of and behind it and on faces
    turned away (DeferredShading.cfx's DecalPassPS)."""
    x, y, z = _node(tree, 'ShaderNodeSeparateXYZ', {0: _node(tree, 'ShaderNodeAttribute', attribute_name=PLACE).outputs['Vector']}).outputs
    depth = _math(tree, 'MULTIPLY_ADD', z, -1.25, 0.375 - 0.2)
    steep = _math(tree, 'MULTIPLY_ADD', _math(tree, 'LESS_THAN', depth, 0.0), 5 - 1.2, 1.2)
    share = _math(tree, 'SUBTRACT', 1.0, _math(tree, 'POWER', _math(tree, 'ABSOLUTE', _math(tree, 'MULTIPLY', depth, steep)), look.falloff), clamp=True)
    for side in (x, y):
        share = _math(tree, 'MULTIPLY', share, _math(tree, 'LESS_THAN', _math(tree, 'ABSOLUTE', side), 1.0))
    facing = _node(tree, 'ShaderNodeVectorMath', {0: _node(tree, 'ShaderNodeNewGeometry').outputs['Normal'],
                                                  1: _node(tree, 'ShaderNodeAttribute', attribute_name=FRONT).outputs['Vector']},
                   operation='DOT_PRODUCT').outputs['Value']
    if look.decal is not None:  # KCD2's DefDecalPassPS
        away = _math(tree, 'MULTIPLY', _math(tree, 'SUBTRACT', 1.0, facing), look.decal.angle, clamp=True)
        turned = _math(tree, 'SUBTRACT', 1.0, _math(tree, 'MULTIPLY', away, away))
    else:
        turned = _node(tree, 'ShaderNodeMapRange', {0: facing, 1: look.facing, 2: 1.0}, interpolation_type='SMOOTHSTEP').outputs[0]
    return _math(tree, 'MULTIPLY', share, turned)


def _fade(tree, share):
    """Only share of the material shows."""
    output = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL')
    clear = _node(tree, 'ShaderNodeBsdfTransparent').outputs[0]
    surface = output.inputs['Surface'].links[0].from_socket
    tree.links.new(_node(tree, 'ShaderNodeMixShader', {0: share, 1: clear, 2: surface}).outputs[0], output.inputs['Surface'])
