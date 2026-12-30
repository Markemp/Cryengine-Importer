"""Instancing strategies shared by benchmarks."""
import bpy, numpy as np, mathutils
def import_once(path, mats=True):
    before = set(bpy.data.objects)
    bpy.ops.wm.usd_import(filepath=path, set_frame_range=False, import_meshes=True, import_materials=mats, import_usd_preview=mats)
    new = [o for o in bpy.data.objects if o not in before]
    bpy.context.view_layer.update()
    keep = [(o, o.matrix_world.copy()) for o in new if o.type != 'EMPTY']
    for o in new:
        if o.type == 'EMPTY': bpy.data.objects.remove(o)
    for o, M in keep:
        o.parent = None; o.matrix_world = M
    return [o for o, _ in keep]
def proto_collection(name, new):
    """Move an imported asset into its own (unlinked) collection, keeping hierarchy."""
    c = bpy.data.collections.new(name)
    for o in new:
        for uc in list(o.users_collection): uc.objects.unlink(o)
        c.objects.link(o)
    return c
_shared = {}
def gn_group(proto_coll, name):
    if 'ng' in _shared: return _shared['ng']
    ng = bpy.data.node_groups.new('CryInstances', 'GeometryNodeTree'); _shared['ng'] = ng
    ng.interface.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    _shared['sock'] = ng.interface.new_socket('Asset', in_out='INPUT', socket_type='NodeSocketCollection').identifier
    ng.interface.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    n = ng.nodes
    gi = n.new('NodeGroupInput'); go = n.new('NodeGroupOutput'); iop = n.new('GeometryNodeInstanceOnPoints')
    ci = n.new('GeometryNodeCollectionInfo')
    ci.inputs['Separate Children'].default_value = False
    rot = n.new('GeometryNodeInputNamedAttribute'); rot.data_type = 'QUATERNION'; rot.inputs['Name'].default_value = 'rot'
    scl = n.new('GeometryNodeInputNamedAttribute'); scl.data_type = 'FLOAT_VECTOR'; scl.inputs['Name'].default_value = 'scl'
    l = ng.links
    l.new(gi.outputs[0], iop.inputs['Points']); l.new(gi.outputs[1], ci.inputs['Collection']); l.new(ci.outputs[0], iop.inputs['Instance'])
    l.new(rot.outputs[0], iop.inputs['Rotation']); l.new(scl.outputs[0], iop.inputs['Scale'])
    l.new(iop.outputs[0], go.inputs[0])
    return ng
def gn_points(name, proto_coll, pos, quat, scl, coll):
    """pos (n,3), quat (n,4 wxyz), scl (n,3) numpy float32"""
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(pos)); me.vertices.foreach_set('co', np.asarray(pos, 'f4').ravel())
    a = me.attributes.new('rot', 'QUATERNION', 'POINT'); a.data.foreach_set('value', np.asarray(quat, 'f4').ravel())
    a = me.attributes.new('scl', 'FLOAT_VECTOR', 'POINT'); a.data.foreach_set('vector', np.asarray(scl, 'f4').ravel())
    ob = bpy.data.objects.new(name, me); coll.objects.link(ob)
    md = ob.modifiers.new('instances', 'NODES'); md.node_group = gn_group(proto_coll, name); md[_shared['sock']] = proto_coll
    return ob
def linked_dupes(name, proto_objs, mats, coll):
    """proto_objs: mesh objects of the asset; mats: list of 4x4 world matrices. One object per mesh per instance."""
    out = []
    for M in mats:
        for po in proto_objs:
            ob = bpy.data.objects.new(name, po.data); ob.matrix_world = M @ po.matrix_world; coll.objects.link(ob); out.append(ob)
    return out
def coll_instances(name, proto_coll, mats, coll):
    out = []
    for M in mats:
        ob = bpy.data.objects.new(name, None); ob.instance_type = 'COLLECTION'; ob.instance_collection = proto_coll
        ob.matrix_world = M; coll.objects.link(ob); out.append(ob)
    return out
def setup_render(center, size, res=(640, 360)):
    sc = bpy.context.scene
    cam = bpy.data.cameras.new('cam'); cam.type = 'ORTHO'; cam.ortho_scale = size; cam.clip_end = 100000
    co = bpy.data.objects.new('cam', cam); sc.collection.objects.link(co)
    co.location = (center[0], center[1], center[2] + 5000); sc.camera = co
    sc.render.engine = 'BLENDER_WORKBENCH'; sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.resolution_percentage = 100
