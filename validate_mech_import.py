"""Validate mech imports against real MWO data (run inside Blender).

For each mech: imports the .cdf with the addon, then checks that
  - every mesh except the mech's own placeholder is parented (bone or weapon root),
  - every variant collection received at least one object.

Usage:
    blender -b --factory-startup --python validate_mech_import.py -- [game_root] [mech1 mech2 ...]
Defaults: game_root=D:/depot/mwo, mechs=kodiak kingcrab annihilator
Exit code 1 if any check fails.
"""

import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from io_cryengine_importer import Cryengine_Importer as ci  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
game_root = args[0] if args else "D:/depot/mwo"
mechs = args[1:] or ["kodiak", "kingcrab", "annihilator"]


def reset_scene():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for coll in list(bpy.data.collections):
        bpy.data.collections.remove(coll)


def validate(mech):
    reset_scene()
    mech_dir = os.path.join(game_root, "Objects", "mechs", mech)
    ci.import_mech(bpy.context, auto_save_file=False, add_control_bones=False,
                   path=os.path.join(mech_dir, mech + ".cdf"))
    failures = []
    for obj in bpy.data.objects:
        # The mech-named mesh from the armature .usda is a known unparented placeholder.
        if obj.type == 'MESH' and obj.parent is None and not obj.name.startswith(mech):
            failures.append(f"unparented mesh: {obj.name}")
    for filename in os.listdir(mech_dir):
        if filename.lower().endswith(".mdf"):
            name = os.path.splitext(filename)[0].upper()
            coll = bpy.data.collections.get(name)
            if coll is not None and len(coll.objects) == 0:
                failures.append(f"empty variant collection: {name}")
    return failures


exit_code = 0
results = []
for mech in mechs:
    failures = validate(mech)
    results.append((mech, failures))
    if failures:
        exit_code = 1

print("\n===== validate_mech_import =====")
for mech, failures in results:
    print(f"{mech}: {'OK' if not failures else f'{len(failures)} failures'}")
    for f in failures[:20]:
        print("   " + f)
sys.stdout.flush()
sys.exit(exit_code)
