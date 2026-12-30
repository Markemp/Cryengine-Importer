"""Build a whole level from inst_<level>.json. args: level mode(dupes|gn|collinst) [mats=1] [cell=0]"""
import bpy, sys, os, json, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *; import inst, numpy as np, mathutils
from collections import defaultdict
a = args(); level = a[0]; mode = a[1]; mats = (a[2] == '1') if len(a) > 2 else True; cell = float(a[3]) if len(a) > 3 else 0
here = os.path.dirname(os.path.abspath(__file__)); out = os.path.join(here, '..', 'out')
data = json.load(open(os.path.join(here, '..', f'inst_{level}.json')))
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
def vec(s, d): return tuple(float(x) for x in s.split(',')) if s else d
# gather: kind -> mesh -> list of Matrix
groups = defaultdict(list)
for name, layer, m in data['brush']:
    groups[('brush', name)].append(mathutils.Matrix((m[0:4], m[4:8], m[8:12], (0, 0, 0, 1))))
for name, p, s, ang, br in data['veg']:
    groups[('veg', name)].append(mathutils.Matrix.LocRotScale(p, mathutils.Euler((0, 0, ang/255*2*math.pi)), (s, s, s)))
for name, p, r, s, cls, layer in data['ent']:
    groups[('ent', name)].append(mathutils.Matrix.LocRotScale(vec(p, (0, 0, 0)), mathutils.Quaternion(vec(r, (1, 0, 0, 0))), vec(s, (1, 1, 1))))
res = dict(test='level', level=level, mode=mode, mats=mats, cell=cell, instances=sum(len(v) for v in groups.values()), distinct=len({k[1] for k in groups}))
m0 = mem_mb(); t = T(); tt = T()
protos = {}; missing = 0; missing_inst = 0
for name in sorted({k[1] for k in groups}):
    p = usda_for(name)
    if not os.path.isfile(p): missing += 1; continue
    protos[name] = inst.import_once(p, mats)
res['import_unique_sec'] = t.lap(); res['unique_imported'] = len(protos); res['unique_missing'] = missing
res['mem_after_unique'] = mem_mb()
sc = bpy.context.scene
kcoll = {}
for k in ('brush', 'veg', 'ent'):
    kcoll[k] = bpy.data.collections.new(k); sc.collection.children.link(kcoll[k])
pcoll = {}
if mode != 'dupes':
    for name, objs in protos.items(): pcoll[name] = inst.proto_collection('P:' + name.split('/')[-1], objs)
placed = 0; allpos = []
for (kind, name), mats_ in groups.items():
    if name not in protos: missing_inst += len(mats_); continue
    placed += len(mats_)
    allpos.extend(M.translation[:] for M in mats_[::20])
    short = name.split('/')[-1][:-4]
    if mode == 'dupes': inst.linked_dupes(short, protos[name], mats_, kcoll[kind])
    elif mode == 'collinst': inst.coll_instances(short, pcoll[name], mats_, kcoll[kind])
    else:
        buckets = defaultdict(list)
        for M in mats_:
            key = (int(M.translation.x//cell), int(M.translation.y//cell)) if cell else 0
            buckets[key].append(M)
        for key, ms in buckets.items():
            dec = [M.decompose() for M in ms]
            inst.gn_points(short, pcoll[name], [d[0][:] for d in dec], [d[1][:] for d in dec], [d[2][:] for d in dec], kcoll[kind])
if mode == 'dupes':
    for objs in protos.values():
        for o in objs: bpy.data.objects.remove(o)
res['place_sec'] = t.lap(); res['placed'] = placed; res['missing_inst'] = missing_inst
res['objects'] = len(bpy.data.objects); res['meshes'] = len(bpy.data.meshes); res['materials'] = len(bpy.data.materials); res['images'] = len(bpy.data.images)
res['node_groups'] = len(bpy.data.node_groups)
t.lap(); bpy.context.view_layer.update(); res['first_update_sec'] = t.lap()
dg = bpy.context.evaluated_depsgraph_get()
tris = 0; n = 0
for oi in dg.object_instances:
    n += 1
    if oi.object.type == 'MESH': tris += len(oi.object.data.polygons)
res['depsgraph_instances'] = n; res['scene_tris_instanced'] = tris; res['iter_sec'] = t.lap()
res['total_build_sec'] = tt.lap(); res['mem_before'] = m0; res['mem_after_build'] = mem_mb()
P = np.array(allpos); c = P.mean(0); size = float(max(np.ptp(P[:, 0]), np.ptp(P[:, 1])))*1.05
res['extent_m'] = [round(float(np.ptp(P[:, 0]))), round(float(np.ptp(P[:, 1])))]
inst.setup_render(((P[:, 0].min()+P[:, 0].max())/2, (P[:, 1].min()+P[:, 1].max())/2, 0), size, (1280, 1280))
sc.render.filepath = os.path.join(out, f'level_{level}_{mode}.png')
t.lap(); bpy.ops.render.render(write_still=True); res['workbench_render1_sec'] = t.lap()
bpy.ops.render.render(write_still=False); res['workbench_render2_sec'] = t.lap()
res['mem_after_render'] = mem_mb()
# exclude vegetation + entities from the view layer: what does hiding buy?
vl = bpy.context.view_layer
for k in ('veg', 'ent'): vl.layer_collection.children[k].exclude = True
t.lap(); vl.update(); res['exclude_veg_ent_update_sec'] = t.lap()
bpy.ops.render.render(write_still=False); res['render_brush_only_sec'] = t.lap()
for k in ('veg', 'ent'): vl.layer_collection.children[k].exclude = False
t.lap(); vl.update(); res['reinclude_update_sec'] = t.lap()
f = os.path.join(out, f'level_{level}_{mode}.blend'); t.lap(); bpy.ops.wm.save_as_mainfile(filepath=f); res['save_sec'] = t.lap(); res['blend_mb'] = round(os.path.getsize(f)/1e6, 1)
t.lap(); bpy.ops.wm.open_mainfile(filepath=f); bpy.context.view_layer.update(); res['load_sec'] = t.lap()
log(os.path.join(out, 'results.jsonl'), res)
