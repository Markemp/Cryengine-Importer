"""NOT RUN (needs a window). Open one of out/level_<level>_<mode>.blend in a *foreground* Blender,
paste this in the Python console / Text editor and run. Prints ms per viewport redraw for a few display setups."""
import bpy
def redraw_ms(n=20):
    import time
    t = time.perf_counter(); bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=n); return (time.perf_counter()-t)/n*1000
vl = bpy.context.view_layer
print('all, solid:', redraw_ms())
for k in ('veg', 'ent'): vl.layer_collection.children[k].exclude = True
print('brushes only:', redraw_ms())
for k in ('veg', 'ent'): vl.layer_collection.children[k].exclude = False
for o in bpy.context.scene.objects: o.display_type = 'BOUNDS'
print('all, bounds display:', redraw_ms())
for o in bpy.context.scene.objects: o.display_type = 'TEXTURED'
