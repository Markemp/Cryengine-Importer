"""The hair-coloured scalp of Star Citizen's hair. A hair's .mtl has a HAIR_CAP material its model doesn't
use: the game paints it on the head, so thin hair doesn't show bare skin.

Its map is laid out over the skull, as the hair's second UV map, and heads have no such layout: it's taken
from the shaved hair, a cap lying on the skull with it."""

import os

import bpy
import numpy as np
from mathutils import bvhtree, geometry

from . import character_import, constants, conversion, converter as cry_converter, materials, utilities

CAPS = {"male": "Objects/Characters/Human/heads/shared/hair_v2/sc/male/m_hair_02.skin",
        "female": "Objects/Characters/Human/heads/shared/hair_v2/sc/female/f_hair_02.skin"}
REACH = 0.015  # Metres: no further from the cap than this is scalp
UV_MAP = "st_scalp"
BARE = "cryengine_bare_head"  # On a painted head: the name of its own material


def paint(armature, basedir, gender, converter=None, report=None):
    """Paint the scalp of the hair armature (a male or female) wears on its head, or take it off a head without hair."""
    worn = {}
    for mesh in (o for o in armature.children if o.type == 'MESH'):
        worn.setdefault(mesh.get(character_import.SLOT_PROPERTY), []).append(mesh)
    head = next((m for m in worn.get("Head", ()) if m.data.materials and m.data.materials[0]
                 and m.data.materials[0].get(materials.SKIN)), None)
    if head is None:
        return
    bare = bpy.data.materials.get(head.get(BARE, "")) or head.data.materials[0]
    constants.basedir = basedir
    cap = next((found for mesh in worn.get("Hair", ()) if (found := _cap(mesh))), None)
    if cap and UV_MAP not in head.data.uv_layers and not _lay_out(head, CAPS[gender], basedir, converter, report):
        cap = None
    head.data.materials[0] = _painted(bare, *cap) if cap else bare
    if cap:
        bare.use_fake_user = True
        head[BARE] = bare.name
    elif BARE in head:
        del head[BARE]


def _lay_out(head, cap, basedir, converter, report):
    """Give head the scalp's UV map: at each corner, that of the nearest point of the cap. Faces reaching
    past it get the map's corner, where scalps are clear. False if the cap can't be had."""
    path = os.path.normpath(os.path.join(basedir, cap))
    if os.path.isfile(path) and cry_converter.conversion_reason(path, cry_converter.existing_usda(path)):
        conversion.convert_models([path], basedir, converter, report)
    objects = utilities.import_usd_objects(character_import._usd_path(basedir, cap)) or []
    try:
        mesh = next((o.data for o in objects if o.type == 'MESH' and o.data.uv_layers), None)
        if mesh is None:
            return False
        mesh.calc_loop_triangles()
        points = [v.co.copy() for v in mesh.vertices]
        triangles = [tuple(t.vertices) for t in mesh.loop_triangles]
        corners = [[mesh.uv_layers[0].uv[i].vector.to_3d() for i in t.loops] for t in mesh.loop_triangles]
        tree = bvhtree.BVHTree.FromPolygons(points, triangles)
        places, off = np.zeros((len(head.data.vertices), 2), np.float32), np.zeros(len(head.data.vertices), bool)
        for i, vertex in enumerate(head.data.vertices):
            at, _, triangle, distance = tree.find_nearest(vertex.co)
            off[i] = distance > REACH
            places[i] = geometry.barycentric_transform(at, *(points[v] for v in triangles[triangle]), *corners[triangle])[:2]
    finally:
        for data in {o.data for o in objects if o.data}:
            (bpy.data.meshes if isinstance(data, bpy.types.Mesh) else bpy.data.armatures).remove(data)
    loops = np.empty(len(head.data.loops), np.int32)
    head.data.loops.foreach_get("vertex_index", loops)
    places = places[loops]
    for face in head.data.polygons:
        if off[loops[face.loop_start:face.loop_start + face.loop_total]].any():
            places[face.loop_start:face.loop_start + face.loop_total] = 0
    head.data.uv_layers.new(name=UV_MAP, do_init=False).uv.foreach_set("vector", places.ravel())
    return True


def _cap(mesh):
    """(its .mtl, its MaterialInfo) of the scalp hair's .mtl has and its mesh doesn't use, or None."""
    for material in filter(None, mesh.data.materials):
        mtl = material.get("cryengine_mtl")
        root = materials._load_mtl(mtl) if mtl else None
        used = {m.name for m in mesh.data.materials if m}
        for submaterial in root.iter("Material") if root is not None else ():
            info = materials.read_material(submaterial, mtl)
            if ("HAIR_CAP" in info.flags and "TexSlot1" in info.textures
                    and materials.blender_material_name(mtl, info.name or "") not in used):
                return mtl, info
    return None


def _painted(bare, mtl, info):
    """A copy of the head's material with the scalp over its colour."""
    name = f"{bare.name} ({materials.blender_material_name(mtl, info.name or '')})"
    painted = bpy.data.materials.get(name)
    if painted is None:
        painted = bare.copy()
        painted.name = name
        tree = painted.node_tree
        bsdf = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')
        cap = materials._image(tree, info.textures["TexSlot1"], constants.texture_extension, 'Non-Color', (-500, 1100))
        layout = tree.nodes.new('ShaderNodeUVMap')
        layout.uv_map = UV_MAP
        tree.links.new(layout.outputs[0], cap.inputs['Vector'])
        skin = bsdf.inputs['Base Color'].links[0].from_socket
        tree.links.new(materials._mix(tree, cap.outputs['Alpha'], skin, info.diffuse + (1.0,)), bsdf.inputs['Base Color'])
    return painted
