"""A level's roads (painted lines, patches and tracks included): terrain.dat's strips laid on the terrain,
one object per material on each layer.
"""

import collections
import os

import bpy
import numpy as np

from . import constants, drape, materials, unsplitter, utilities
from .materials import _fix_textures, _node, unsplitter_command
from .terrain_dat import RoadRecord

LIFT = 0.02        # Metres over what lies below: enough not to flicker, too little to notice
PRIORITY = 0.004   # and more for each drawing priority a level uses
IN_TURN = 16       # Neighbours of one priority are this many small steps apart, so overlaps don't flicker either
FADE = "cryengine_fade"


def gather(records, tables, layer_names, square):
    """{(layer, .mtl path without its extension or None): [(RoadRecord, lift)]} for terrain.dat's roads, only
    those reaching into square (all if None)."""
    roads = [r for r in records if isinstance(r, RoadRecord) and (square is None or _reaches(r.bounds, square))]
    ranks = {priority: rank for rank, priority in enumerate(sorted({r.priority for r in roads}))}
    groups = collections.defaultdict(list)
    for turn, record in enumerate(roads):
        material = tables.materials[record.material] if 0 <= record.material < len(tables.materials) else None
        lift = LIFT + PRIORITY * (ranks[record.priority] + turn % IN_TURN / IN_TURN)
        groups[layer_names.get(record.layer), material].append((record, lift))
    return groups


def _reaches(bounds, square):
    return bounds[0] <= square[2] and bounds[3] >= square[0] and bounds[1] <= square[3] and bounds[4] >= square[1]


def add_roads(roads, grids, collection_for, report):
    """An object per group of gather's in collection_for(layer), laid on grids: levels._terrain_grids' meshes."""
    built = _materials({mtl for _, mtl in roads}, report)
    for (layer, mtl), pieces in roads.items():
        name = os.path.basename((mtl or "Road").replace("\\", "/"))
        if mtl not in built:
            report.add_skipped(name, f"road material not found: {mtl}")
            continue
        mesh = _road_mesh(name, pieces, grids)
        if mesh is None:  # All of it over holes
            continue
        mesh.materials.append(built[mtl])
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


def _materials(mtls, report):
    """{.mtl path as given: its (first) material, see-through by its texture whatever its Opacity}, without those
    with no .mtl. No model names these textures, so the converter hasn't joined the split ones."""
    infos = {}
    for mtl in sorted(filter(None, mtls)):
        path = f"{os.path.splitext(mtl)[0]}.mtl"
        root = materials._load_mtl(path)
        if root is None:
            continue
        parts = root.find("SubMaterials")
        info = materials.read_material(parts[0] if parts is not None and len(parts) else root, path)
        infos[mtl] = path, info._replace(shader="illum", opacity=min(info.opacity, 0.9999), flags=info.flags - {"GLOSS_DIFFUSEALPHA"})
    if constants.texture_extension == ".dds":
        files = {os.path.normpath(utilities.get_filename(f, ".dds")) for _, info in infos.values() for f in info.textures.values() if f}
        unreadable = _fix_textures(files, unsplitter_command())
        if unreadable:
            report.add_warning(f"{len(unreadable)} road textures Blender can't read (split or SNORM); install DDS-Unsplitter "
                               f"({unsplitter.DOWNLOAD_URL}) and set it in the add-on preferences")
    return {mtl: _material(*info) for mtl, info in infos.items()}


def _material(path, info):
    material = bpy.data.materials.new(os.path.splitext(os.path.basename(path.replace("\\", "/")))[0])
    material.use_nodes = True
    materials.build_material(material, info, constants.texture_extension)
    material["cryengine_mtl"] = path
    material.surface_render_method = 'DITHERED'  # Blended ones are sorted by their object, hiding branches in front of them
    if "VERTCOLORS" in info.flags:
        tree = material.node_tree
        _fade(tree, _node(tree, 'ShaderNodeAttribute', attribute_name=FADE).outputs['Fac'])
    return material


def _fade(tree, share):
    """Only share of the material shows."""
    output = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL')
    clear = _node(tree, 'ShaderNodeBsdfTransparent').outputs[0]
    surface = output.inputs['Surface'].links[0].from_socket
    tree.links.new(_node(tree, 'ShaderNodeMixShader', {0: share, 1: clear, 2: surface}).outputs[0], output.inputs['Surface'])
