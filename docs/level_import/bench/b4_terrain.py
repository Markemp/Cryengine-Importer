"""args: level step [render]"""
import bpy, sys, os, json, numpy as np
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here); sys.path.insert(0, os.path.join(here, '..', 'scripts'))
from common import *; import inst, tdat_full, heightmap
a = args(); level = a[0]; step = int(a[1]); out = os.path.join(here, '..', 'out')
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
res = dict(test='terrain', level=level, step_units=step)
m0 = mem_mb(); t = T()
p = os.path.join(here, '..', 'extract', level, 'terrain', 'terrain.dat')
r = tdat_full.parse(p); res['parse_sec'] = t.lap()
H, hole = heightmap.build(r, step); res['grid_sec'] = t.lap()
N = H.shape[0]; u = r['hdr']['unit']*step; res['grid'] = N; res['spacing_m'] = u
xs = np.arange(N, dtype='f4')*u
co = np.empty((N, N, 3), 'f4'); co[..., 0] = xs[:, None]; co[..., 1] = xs[None, :]; co[..., 2] = H
idx = np.arange(N*N, dtype='i4').reshape(N, N)
quads = np.stack([idx[:-1, :-1], idx[1:, :-1], idx[1:, 1:], idx[:-1, 1:]], -1).reshape(-1, 4)
keep = ~(hole[:-1, :-1] | hole[1:, :-1] | hole[1:, 1:] | hole[:-1, 1:]).ravel()
quads = quads[keep]
me = bpy.data.meshes.new('terrain')
me.vertices.add(N*N); me.vertices.foreach_set('co', co.ravel())
me.loops.add(quads.size); me.loops.foreach_set('vertex_index', quads.ravel())
me.polygons.add(len(quads)); me.polygons.foreach_set('loop_start', np.arange(0, quads.size, 4, dtype='i4'))
me.update(calc_edges=True); me.validate()
ob = bpy.data.objects.new('terrain', me); bpy.context.scene.collection.objects.link(ob)
res['mesh_sec'] = t.lap(); res['verts'] = N*N; res['quads'] = int(len(quads))
bpy.context.view_layer.update(); res['update_sec'] = t.lap(); res['mem_before'] = m0; res['mem_after'] = mem_mb()
size = r['hdr']['hm']*r['hdr']['unit']
inst.setup_render((size/2, size/2, 0), size, (1024, 1024))
bpy.context.scene.render.filepath = os.path.join(out, f'terrain_{level}_{step}.png')
t.lap(); bpy.ops.render.render(write_still=True); res['workbench_render1_sec'] = t.lap()
bpy.ops.render.render(write_still=False); res['workbench_render2_sec'] = t.lap(); res['mem_after_render'] = mem_mb()
f = os.path.join(out, 'terrain_tmp.blend'); bpy.ops.wm.save_as_mainfile(filepath=f); res['save_sec'] = t.lap(); res['blend_mb'] = round(os.path.getsize(f)/1e6, 1); os.remove(f)
log(os.path.join(out, 'results.jsonl'), res)
