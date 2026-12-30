"""Import every unique mesh of a level once. args: level mats(0/1) [limit]"""
import bpy, sys, os, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
a = args(); level = a[0]; mats = a[1] == '1'; limit = int(a[2]) if len(a) > 2 else 0
here = os.path.dirname(os.path.abspath(__file__))
inst = json.load(open(os.path.join(here, '..', f'inst_{level}.json')))
names = sorted({b[0] for b in inst['brush']} | {v[0] for v in inst['veg']} | {e[0] for e in inst.get('ent', [])})
paths = [(n, usda_for(n)) for n in names]
paths = [(n, p) for n, p in paths if os.path.isfile(p)]
if limit: paths = paths[:limit]
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
m0 = mem_mb(); t = T(); tt = T()
per = {}
for n, p in paths:
    before = set(bpy.data.objects)
    bpy.ops.wm.usd_import(filepath=p, set_frame_range=False, import_meshes=True, import_materials=mats, import_usd_preview=mats)
    new = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in new if o.type == 'MESH']
    per[n] = dict(sec=t.lap(), mb=round(os.path.getsize(p)/1e6, 2), objs=len(new), meshes=len(meshes),
                  verts=sum(len(o.data.vertices) for o in meshes), tris=sum(len(o.data.polygons) for o in meshes),
                  mesh_names=[o.name for o in meshes])
total = tt.lap(); m1 = mem_mb()
res = dict(test='unique_import', level=level, mats=mats, files=len(paths), total_sec=total, mem_before=m0, mem_after=m1,
           file_mb=round(sum(v['mb'] for v in per.values()), 1), objects=len(bpy.data.objects), meshes=len(bpy.data.meshes),
           materials=len(bpy.data.materials), images=len(bpy.data.images), verts=sum(v['verts'] for v in per.values()), tris=sum(v['tris'] for v in per.values()),
           multi_mesh_files=sum(1 for v in per.values() if v['meshes'] > 1), empties=sum(1 for o in bpy.data.objects if o.type == 'EMPTY'))
import re
res['materials_distinct_basename'] = len({re.sub(r'\.\d{3}$', '', m.name) for m in bpy.data.materials})
res['images_distinct_path'] = len({i.filepath for i in bpy.data.images})
imgsz = 0; missing = 0
for fp in {i.filepath for i in bpy.data.images}:
    ap = bpy.path.abspath(fp)
    if os.path.isfile(ap): imgsz += os.path.getsize(ap)
    else: missing += 1
res['image_files_mb'] = round(imgsz/1e6, 1); res['image_files_missing'] = missing
slow = sorted(per.items(), key=lambda kv: -kv[1]['sec'])[:5]
res['slowest'] = [(k.split('/')[-1], v['sec'], v['mb'], v['tris']) for k, v in slow]
log(os.path.join(here, '..', 'out', 'results.jsonl'), res)
json.dump(per, open(os.path.join(here, '..', 'out', f'per_{level}_{int(mats)}.json'), 'w'))
if len(a) > 3:
    t = T(); bpy.ops.wm.save_as_mainfile(filepath=a[3]); print('RESULT save', t.lap(), os.path.getsize(a[3])/1e6)
