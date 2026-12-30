"""args: mode(naive|dupes|collinst|gn) N [cgf]"""
import bpy, sys, os, json, math, random, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *; import inst, numpy as np, mathutils
a = args(); mode = a[0]; N = int(a[1]); cgf = a[2] if len(a) > 2 else 'objects/environments/forest/fc_grass_a/fc_grass_med_a01_x.cgf'
here = os.path.dirname(os.path.abspath(__file__)); out = os.path.join(here, '..', 'out')
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
random.seed(0)
side = int(math.ceil(math.sqrt(N))); sp = 2000.0/side
pos = np.array([((i % side)*sp, (i//side)*sp, 0.0) for i in range(N)], 'f4')
ang = [random.uniform(0, 6.283) for _ in range(N)]
quat = np.array([(math.cos(x/2), 0, 0, math.sin(x/2)) for x in ang], 'f4'); scl = np.ones((N, 3), 'f4')
def mat(i): return mathutils.Matrix.Translation(pos[i].tolist()) @ mathutils.Quaternion(quat[i].tolist()).to_matrix().to_4x4()
path = usda_for(cgf); coll = bpy.context.scene.collection
res = dict(test='strategy', mode=mode, N=N, mesh=cgf.split('/')[-1])
m0 = mem_mb(); t = T()
if mode == 'naive':
    laps = []
    for i in range(N):
        new = inst.import_once(path)
        for o in new: o.matrix_world = mat(i)
        if i % 100 == 99: laps.append(t.lap())
    res['sec_per_100_imports'] = laps; res['create_sec'] = round(sum(laps), 2)
else:
    new = inst.import_once(path); meshes = [o for o in new if o.type == 'MESH']
    res['tris_per_instance'] = sum(len(o.data.polygons) for o in meshes)
    t.lap()
    if mode == 'dupes':
        inst.linked_dupes('d', meshes, [mat(i) for i in range(N)], coll)
        for o in meshes: bpy.data.objects.remove(o)
    elif mode == 'collinst':
        pc = inst.proto_collection('proto', new); inst.coll_instances('i', pc, [mat(i) for i in range(N)], coll)
    elif mode == 'gn':
        pc = inst.proto_collection('proto', new); inst.gn_points('pts', pc, pos, quat, scl, coll)
    res['create_sec'] = t.lap()
res['objects'] = len(bpy.data.objects); res['meshes'] = len(bpy.data.meshes); res['materials'] = len(bpy.data.materials)
t.lap(); bpy.context.view_layer.update(); res['first_update_sec'] = t.lap()
dg = bpy.context.evaluated_depsgraph_get(); t.lap(); n = sum(1 for _ in dg.object_instances); res['iter_instances_sec'] = t.lap(); res['depsgraph_instances'] = n
ob = next(o for o in bpy.context.scene.objects if o.type in ('MESH', 'EMPTY'))
ob.location.z += 1; t.lap(); bpy.context.view_layer.update(); res['move_one_update_sec'] = t.lap()
bpy.context.scene.frame_set(2); res['frame_change_sec'] = t.lap()
res['mem_before'] = m0; res['mem_after_build'] = mem_mb()
inst.setup_render((1000, 1000, 0), 2100)
bpy.context.scene.render.filepath = os.path.join(out, f'r_{mode}_{N}.png')
t.lap(); bpy.ops.render.render(write_still=True); res['workbench_render1_sec'] = t.lap()
bpy.ops.render.render(write_still=False); res['workbench_render2_sec'] = t.lap()
res['mem_after_render'] = mem_mb()
f = os.path.join(out, f's_{mode}_{N}.blend'); t.lap(); bpy.ops.wm.save_as_mainfile(filepath=f); res['save_sec'] = t.lap(); res['blend_mb'] = round(os.path.getsize(f)/1e6, 1)
t.lap(); bpy.ops.wm.open_mainfile(filepath=f); bpy.context.view_layer.update(); res['load_sec'] = t.lap()
os.remove(f)
log(os.path.join(out, 'results.jsonl'), res)
