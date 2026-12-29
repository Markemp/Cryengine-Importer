"""A level's roads (painted lines, patches and tracks included), laid on the terrain, and its decals (cracks, dirt,
puddles...), copied from whatever lies in their boxes: one object per material on each layer.
"""

import collections
import os

import bpy
import numpy as np

from . import constants, drape, materials, unsplitter, utilities
from .materials import _fix_textures, _math, _node, unsplitter_command
from .terrain_dat import DecalRecord, RoadRecord

LIFT = 0.02        # Metres over what lies below: enough not to flicker, too little to notice
PRIORITY = 0.004   # and more for each drawing priority a level uses
IN_TURN = 16       # Neighbours of one priority are this many small steps apart, so overlaps don't flicker either
FADE, PLACE, FRONT = "cryengine_fade", "cryengine_place", "cryengine_front"
CARD = np.array([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], float)


def gather(records, tables, layer_names, square):
    """terrain.dat's roads and its decals, only those reaching into square (all if None), each as
    {(layer, .mtl path without its extension or None, whether projected): [(record, lift)]}."""
    found = [r for r in records if isinstance(r, (RoadRecord, DecalRecord)) and (square is None or _reaches(r.bounds, square))]
    projected = lambda r: isinstance(r, DecalRecord) and r.projected
    order = lambda r: (projected(r), r.priority)  # The game projects onto the finished ground, roads and all
    ranks = {key: rank for rank, key in enumerate(sorted(set(map(order, found))))}
    roads, decals = collections.defaultdict(list), collections.defaultdict(list)
    for turn, record in enumerate(found):
        material = tables.materials[record.material] if 0 <= record.material < len(tables.materials) else None
        lift = LIFT + PRIORITY * (ranks[order(record)] + turn % IN_TURN / IN_TURN)
        group = roads if isinstance(record, RoadRecord) else decals
        group[layer_names.get(record.layer), material, projected(record)].append((record, lift))
    return roads, decals


def _reaches(bounds, square):
    return bounds[0] <= square[2] and bounds[3] >= square[0] and bounds[1] <= square[3] and bounds[4] >= square[1]


def add_roads(roads, grids, collection_for, report):
    """An object per group of gather's in collection_for(layer), laid on grids: levels._terrain_grids' meshes."""
    _add(roads, "road", lambda name, pieces, _: _road_mesh(name, pieces, grids), collection_for, report)


def add_decals(decals, grids, objects, collection_for, report):
    """An object per group of gather's in collection_for(layer): cards, or copies of what lies in the decals'
    boxes, of the terrain (levels._terrain_grids' meshes) and of objects (those now shown, instances included)."""
    grounds = _Grounds(grids, objects) if any(projected for _, _, projected in decals) else None
    _add(decals, "decal", lambda name, group, projected: _wrapped_mesh(name, group, grounds) if projected else _card_mesh(name, group),
         collection_for, report)


def _add(groups, what, mesh_of, collection_for, report):
    built = _materials({key[1:] for key in groups}, what, report)
    for (layer, mtl, projected), records in groups.items():
        name = os.path.basename((mtl or what).replace("\\", "/"))
        if (mtl, projected) not in built:
            report.add_skipped(name, f"{what} material not found: {mtl}")
            continue
        mesh = mesh_of(name, records, projected)
        if mesh is None:  # Nothing under any of it
            continue
        mesh.materials.append(built[mtl, projected])
        obj = bpy.data.objects.new(name, mesh)
        obj.visible_shadow = False
        collection_for(layer).objects.link(obj)
        report.add_imported(name)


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


def _wrapped_mesh(name, decals, grounds):
    """The decals' copies, a little off what they copy, each point knowing its place in its decal's box, which
    the material cuts and fades the image by."""
    copies, fronts = [], []
    for record, lift in decals:
        axes = np.reshape(record.axes, (3, 3))
        for copy in grounds.wrapped(np.array(record.position), axes):
            copies.append(copy._replace(points=copy.points + copy.normals * lift))
            fronts.append(np.tile(axes[:, 2] / np.linalg.norm(axes[:, 2]), (len(copy.points), 1)))
    if not copies:
        return None
    points, normals, place = (np.concatenate(parts) for parts in zip(*copies))
    mesh = _mesh(name, points, np.arange(len(points)), np.full(len(points) // 3, 3), place[:, :2] / 2 + 0.5, normals)
    for attribute, values in ((PLACE, place), (FRONT, np.concatenate(fronts))):
        mesh.attributes.new(attribute, 'FLOAT_VECTOR', 'POINT').data.foreach_set("vector", values.astype(np.float32).ravel())
    return mesh


class _Grounds:
    """What decals can land on: the terrain, and the solid faces of objects and their instances, as now shown."""

    def __init__(self, grids, objects):
        """Not on what throws no shadow (water, roads, sky) or moves (a character or vehicle)."""
        objects = {o for o in objects if o.visible_shadow and not (o.parent is not None and o.parent.type == 'ARMATURE')}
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
        self.models, self.surfaces = {}, {}  # Read when a decal first reaches them

    def wrapped(self, centre, axes):
        low, high = drape.decal_box(centre, axes)
        for surface in self._under(low, high):
            copy = drape.wrap(centre, axes, surface) if surface is not None else None
            if copy is not None:
                yield copy

    def _under(self, low, high):
        for _, heights, holes, spacing, corner in self.grids:
            yield drape.grid_surface(heights, holes, spacing, corner, low, high)
        for at in np.flatnonzero(((self.low <= high) & (self.high >= low)).all(1)):
            if at not in self.surfaces:
                self.surfaces[at] = self._surface(*self.placed[at])
            yield self.surfaces[at]

    def _surface(self, matrix, mesh):
        if mesh not in self.models:
            self.models[mesh] = _solid_faces(mesh)
        if self.models[mesh] is None:
            return None
        corners, normals = self.models[mesh]
        turned = normals @ np.linalg.inv(matrix[:3, :3])
        return drape.surface(_moved(corners, matrix), turned / np.maximum(np.linalg.norm(turned, axis=-1, keepdims=True), 1e-9))


def _moved(points, matrix):
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def _solid_faces(mesh):
    """(corners, normals) of a mesh's triangles, without those one sees through (leaves, fences, glass): a copy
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
    return (points[vertices], normals[loops]) if len(vertices) else None


def _read(data, name, size, kind):
    values = np.empty(size, kind)
    data.foreach_get(name, values)
    return values


def _is_solid(material):
    if material is None or material.node_tree is None:
        return True
    shader = next((n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    return shader is not None and not shader.inputs['Alpha'].is_linked and shader.inputs['Alpha'].default_value == 1


def _mesh(name, points, corners, sizes, uv, normals):
    """A mesh of faces with sizes corners each; uv and normals per point."""
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(points))
    mesh.vertices.foreach_set("co", points.astype(np.float32).ravel())
    mesh.loops.add(len(corners))
    mesh.loops.foreach_set("vertex_index", corners.astype(np.int32))
    mesh.polygons.add(len(sizes))
    mesh.polygons.foreach_set("loop_start", (np.cumsum(sizes) - sizes).astype(np.int32))
    mesh.update(calc_edges=True)
    mesh.uv_layers.new(name="UVMap").data.foreach_set("uv", uv[corners].astype(np.float32).ravel())
    mesh.normals_split_custom_set_from_vertices(normals.astype(np.float32))
    return mesh


def _materials(kinds, what, report):
    """{(.mtl path as given, whether projected): its (first) material, see-through by its texture whatever its
    Opacity}, without those with no .mtl. No model names these textures, so the converter hasn't joined the split ones."""
    infos = {}
    for mtl, projected in sorted(kind for kind in kinds if kind[0]):
        path = f"{os.path.splitext(mtl)[0]}.mtl"
        root = materials._load_mtl(path)
        if root is None:
            continue
        parts = root.find("SubMaterials")
        info = materials.read_material(parts[0] if parts is not None and len(parts) else root, path)
        infos[mtl, projected] = path, projected, info._replace(
            shader="illum", opacity=min(info.opacity, 0.9999), alpha_test=0 if projected else info.alpha_test,
            flags=info.flags - {"GLOSS_DIFFUSEALPHA"})
    if constants.texture_extension == ".dds":
        files = {os.path.normpath(utilities.get_filename(f, ".dds")) for *_, info in infos.values() for f in info.textures.values() if f}
        unreadable = _fix_textures(files, unsplitter_command())
        if unreadable:
            report.add_warning(f"{len(unreadable)} {what} textures Blender can't read (split or SNORM); install DDS-Unsplitter "
                               f"({unsplitter.DOWNLOAD_URL}) and set it in the add-on preferences")
    return {kind: _material(*info) for kind, info in infos.items()}


def _material(path, projected, info):
    material = bpy.data.materials.new(os.path.splitext(os.path.basename(path.replace("\\", "/")))[0])
    material.use_nodes = True
    materials.build_material(material, info, constants.texture_extension)
    material["cryengine_mtl"] = path
    material.surface_render_method = 'DITHERED'  # Blended ones are sorted by their object, hiding branches in front of them
    tree = material.node_tree
    if projected:
        for node in tree.nodes:
            if node.type == 'TEX_IMAGE':
                node.extension = 'CLIP'
        _fade(tree, _projection(tree))
    elif "VERTCOLORS" in info.flags:  # A road's ends
        _fade(tree, _node(tree, 'ShaderNodeAttribute', attribute_name=FADE).outputs['Fac'])
    return material


def _projection(tree):
    """How much of a projected decal shows: all of it within its box, fading in front of and behind it and on faces
    turned away (DeferredShading.cfx's DecalPassPS)."""
    x, y, z = _node(tree, 'ShaderNodeSeparateXYZ', {0: _node(tree, 'ShaderNodeAttribute', attribute_name=PLACE).outputs['Vector']}).outputs
    depth = _math(tree, 'MULTIPLY_ADD', z, -1.25, 0.375 - 0.2)
    steep = _math(tree, 'MULTIPLY_ADD', _math(tree, 'LESS_THAN', depth, 0.0), 5 - 1.2, 1.2)
    share = _math(tree, 'SUBTRACT', 1.0, _math(tree, 'POWER', _math(tree, 'ABSOLUTE', _math(tree, 'MULTIPLY', depth, steep)), 2.0), clamp=True)
    for side in (x, y):
        share = _math(tree, 'MULTIPLY', share, _math(tree, 'LESS_THAN', _math(tree, 'ABSOLUTE', side), 1.0))
    facing = _node(tree, 'ShaderNodeVectorMath', {0: _node(tree, 'ShaderNodeNewGeometry').outputs['Normal'],
                                                  1: _node(tree, 'ShaderNodeAttribute', attribute_name=FRONT).outputs['Vector']},
                   operation='DOT_PRODUCT').outputs['Value']
    turned = _node(tree, 'ShaderNodeMapRange', {0: facing, 1: drape.FACING, 2: 1.0}, interpolation_type='SMOOTHSTEP').outputs[0]
    return _math(tree, 'MULTIPLY', share, turned)


def _fade(tree, share):
    """Only share of the material shows."""
    output = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL')
    clear = _node(tree, 'ShaderNodeBsdfTransparent').outputs[0]
    surface = output.inputs['Surface'].links[0].from_socket
    tree.links.new(_node(tree, 'ShaderNodeMixShader', {0: share, 1: clear, 2: surface}).outputs[0], output.inputs['Surface'])
