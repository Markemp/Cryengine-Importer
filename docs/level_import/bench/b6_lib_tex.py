import bpy, sys, os
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
from common import *
a = args(); lib = a[0]; out = os.path.join(here, '..', 'out')
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
res = dict(test='lib_link_and_textures', lib=os.path.basename(lib), lib_mb=round(os.path.getsize(lib)/1e6, 1))
m0 = mem_mb(); t = T()
with bpy.data.libraries.load(lib, link=True) as (src, dst): dst.objects = list(src.objects)
res['link_sec'] = t.lap(); res['objects'] = len(bpy.data.objects); res['meshes'] = len(bpy.data.meshes); res['materials'] = len(bpy.data.materials); res['images'] = len(bpy.data.images)
res['mem_before'] = m0; res['mem_after_link'] = mem_mb()
px = 0; n = 0; big = []
t.lap()
for im in bpy.data.images:
    w, h = im.size
    if w: n += 1; px += w*h; big.append((w*h, im.name, w, h))
res['touch_all_images_sec'] = t.lap(); res['images_loaded'] = n; res['megapixels'] = round(px/1e6, 1)
res['est_gpu_mb_rgba8_mips'] = round(px*4*1.33/2**20); res['mem_after_images'] = mem_mb()
res['res_hist'] = {}
for _, _, w, h in big: res['res_hist'][f'{max(w,h)}'] = res['res_hist'].get(f'{max(w,h)}', 0) + 1
t.lap()
k = 0
for im in bpy.data.images:
    if im.size[0] > 256:
        f = 256/max(im.size); im.scale(max(1, int(im.size[0]*f)), max(1, int(im.size[1]*f))); k += 1
res['downscale_to_256_sec'] = t.lap(); res['downscaled'] = k; res['mem_after_downscale'] = mem_mb()
log(os.path.join(out, 'results.jsonl'), res)
