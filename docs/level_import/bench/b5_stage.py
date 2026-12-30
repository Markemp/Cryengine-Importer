"""Write a stage .usda referencing every asset, import it in one go. args: level kind(xform|pointinstancer) [limit]"""
import bpy, sys, os, json, math, mathutils
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
from common import *
from collections import defaultdict
a = args(); level = a[0]; kind = a[1]; limit = int(a[2]) if len(a) > 2 else 0
out = os.path.join(here, '..', 'out')
data = json.load(open(os.path.join(here, '..', f'inst_{level}.json')))
def vec(s, d): return tuple(float(x) for x in s.split(',')) if s else d
kinds = {}
groups = defaultdict(list)
for name, layer, m in data['brush']: groups[name].append(mathutils.Matrix((m[0:4], m[4:8], m[8:12], (0, 0, 0, 1))))
for name, p, s, ang, br in data['veg']: groups[name].append(mathutils.Matrix.LocRotScale(p, mathutils.Euler((0, 0, ang/255*2*math.pi)), (s, s, s)))
for name, p, r, s, cls, layer in data['ent']: groups[name].append(mathutils.Matrix.LocRotScale(vec(p, (0, 0, 0)), mathutils.Quaternion(vec(r, (1, 0, 0, 0))), vec(s, (1, 1, 1))))
groups = {k: v for k, v in groups.items() if os.path.isfile(usda_for(k))}
if limit: groups = dict(list(groups.items())[:limit])
t = T(); n = 0
L = ['#usda 1.0', '(', '    defaultPrim = "level"', '    metersPerUnit = 1', '    upAxis = "Z"', ')', 'def Xform "level"', '{']
def m4(M): return '( ' + ', '.join('(%r, %r, %r, %r)' % tuple(M.col[c]) for c in range(4)) + ' )'   # USD row-vector convention = transpose
if kind == 'xform':
    for gi, (name, ms) in enumerate(groups.items()):
        ref = usda_for(name).replace('\\', '/')
        for i, M in enumerate(ms):
            L.append(f'    def Xform "a{gi}_{i}" ( instanceable = true\n        prepend references = @{ref}@ )\n    {{\n        matrix4d xformOp:transform = {m4(M)}\n        uniform token[] xformOpOrder = ["xformOp:transform"]\n    }}'); n += 1
elif kind == 'multi':
    names = list(groups); cells = defaultdict(lambda: ([], [], [], []))
    for gi, name in enumerate(names):
        for M in groups[name]:
            l, q, s_ = M.decompose(); c = cells[(int(l.x//1024), int(l.y//1024))]
            c[0].append(gi); c[1].append(l[:]); c[2].append((q.w, q.x, q.y, q.z)); c[3].append(s_[:]); n += 1
    L.append('    def Scope "protos"\n    {')
    for gi, name in enumerate(names):
        L.append(f'        def Xform "p{gi}" ( prepend references = @{usda_for(name)}@ )\n        {{\n        }}'.replace('\\', '/'))
    L.append('    }')
    for (cx, cy), (idx, pos, ori, scl) in cells.items():
        used = sorted(set(idx)); remap = {g: i for i, g in enumerate(used)}
        L.append(f'    def PointInstancer "cell_{cx+100}_{cy+100}"\n    {{')
        L.append('        rel prototypes = [' + ', '.join(f'</level/protos/p{g}>' for g in used) + ']')
        L.append('        int[] protoIndices = [' + ', '.join(str(remap[i]) for i in idx) + ']')
        L.append('        point3f[] positions = [' + ', '.join('(%r, %r, %r)' % p for p in pos) + ']')
        L.append('        quath[] orientations = [' + ', '.join('(%r, %r, %r, %r)' % o for o in ori) + ']')
        L.append('        float3[] scales = [' + ', '.join('(%r, %r, %r)' % s_ for s_ in scl) + ']')
        L.append('    }')
    res_cells = len(cells)
else:
    L.append('    def PointInstancer "instances"\n    {')
    L.append('        rel prototypes = [' + ', '.join(f'</level/instances/protos/p{gi}>' for gi in range(len(groups))) + ']')
    idx = []; pos = []; ori = []; scl = []
    for gi, (name, ms) in enumerate(groups.items()):
        for M in ms:
            l, q, s = M.decompose(); idx.append(gi); pos.append(l[:]); ori.append((q.w, q.x, q.y, q.z)); scl.append(s[:]); n += 1
    L.append('        int[] protoIndices = [' + ', '.join(map(str, idx)) + ']')
    L.append('        point3f[] positions = [' + ', '.join('(%r, %r, %r)' % p for p in pos) + ']')
    L.append('        quath[] orientations = [' + ', '.join('(%r, %r, %r, %r)' % o for o in ori) + ']')
    L.append('        float3[] scales = [' + ', '.join('(%r, %r, %r)' % s for s in scl) + ']')
    L.append('        def Scope "protos"\n        {')
    for gi, name in enumerate(groups):
        L.append(f'            def Xform "p{gi}" ( prepend references = @{usda_for(name)}@ )\n            {{\n            }}'.replace('\\', '/'))
    L.append('        }\n    }')
L.append('}')
f = os.path.join(out, f'stage_{level}_{kind}.usda'); open(f, 'w').write('\n'.join(L))
res = dict(test='stage', level=level, kind=kind, instances=n, assets=len(groups), write_sec=t.lap(), stage_mb=round(os.path.getsize(f)/1e6, 2))
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
m0 = mem_mb(); t.lap()
bpy.ops.wm.usd_import(filepath=f, set_frame_range=False, import_meshes=True, import_materials=True, import_usd_preview=True)
res['import_sec'] = t.lap(); bpy.context.view_layer.update(); res['update_sec'] = t.lap()
res['mem_before'] = m0; res['mem_after'] = mem_mb()
res.update(objects=len(bpy.data.objects), meshes=len(bpy.data.meshes), materials=len(bpy.data.materials), collections=len(bpy.data.collections),
           pointclouds=len(bpy.data.pointclouds), node_groups=len(bpy.data.node_groups),
           types={k: sum(1 for o in bpy.data.objects if o.type == k) for k in {o.type for o in bpy.data.objects}},
           coll_instances=sum(1 for o in bpy.data.objects if o.instance_type == 'COLLECTION'))
dg = bpy.context.evaluated_depsgraph_get(); res['depsgraph_instances'] = sum(1 for _ in dg.object_instances)
import inst, numpy as np
inst.setup_render((4200, 4300, 0), 8900, (1024, 1024)); bpy.context.scene.render.filepath = os.path.join(out, f'stage_{level}_{kind}.png')
t.lap(); bpy.ops.render.render(write_still=True); res['workbench_render1_sec'] = t.lap(); bpy.ops.render.render(write_still=False); res['workbench_render2_sec'] = t.lap()
res['mem_after_render'] = mem_mb()
log(os.path.join(out, 'results.jsonl'), res)
