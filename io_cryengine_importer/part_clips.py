"""A part's clips on the armature it hangs on: MWO weapon recoil (<part>_fire.anm, converted with -anim,
converter 2.2). The part's keyed nodes become bones of that armature, under the bone the part is on, in a
hidden bone collection; the meshes they move ride those bones; its clips become actions of the armature,
named after the game's files (<part>_<clip>), so walk and fire clips share one NLA."""

import glob
import os
import re

import bpy

from . import animations

COLLECTION = "Weapon Parts"
_BONE = re.compile(r'pose\.bones\["(.+?)"\]')


def _clip_actions(part_armature, binding):
    """(clip, action) for the part's clips: the one inside its .usda, then <stem>_anim_<clip>.usda files."""
    stem = os.path.splitext(binding)[0]
    clips = []
    data = part_armature.animation_data
    if data and data.action:
        clips.append((re.sub(r"\.\d{3}$", "", data.action.name), data.action))  # Not fire.001: one per part
    for path in sorted(glob.glob(glob.escape(stem) + "_anim_*.usda")):
        action = animations.import_animation(path, part_armature)
        if action:
            clips.append((animations.clip_name(path, os.path.basename(stem)), action))
    return clips


def record(part_armature, meshes, root, file_root, bone, binding):
    """What add needs of a placed part, read before its own armature is deleted: its clips, its keyed
    bones' rest in file space with their nearest keyed ancestor, and which keyed bone moves each mesh
    (its joint's, a mesh's joint being its vertex group of a part bone). None when it has no clips.
    root: the part's root mesh; file_root: its file-space matrix; bone: the mech bone it's on."""
    clips = _clip_actions(part_armature, binding)
    keyed = {m.group(1) for _, action in clips
             for fc in animations.action_fcurves(action) if (m := _BONE.match(fc.data_path))}
    keyed &= set(part_armature.data.bones.keys())
    if not keyed:
        for _, action in clips:
            bpy.data.actions.remove(action)
        return None

    def keyed_self_or_ancestor(b):
        while b is not None and b.name not in keyed:
            b = b.parent
        return b.name if b is not None else None

    bones = {}
    for b in sorted((part_armature.data.bones[n] for n in keyed), key=lambda b: len(b.parent_recursive)):
        bones[b.name] = (part_armature.matrix_world @ b.matrix_local, b.length, keyed_self_or_ancestor(b.parent))
    moved = {}
    for mesh in meshes:
        joint = next((g.name for g in mesh.vertex_groups if g.name in part_armature.data.bones), None)
        rider = keyed_self_or_ancestor(part_armature.data.bones[joint]) if joint else None
        if rider:
            moved[mesh] = rider
    return {"root": root, "file_root": file_root.copy(), "bone": bone, "bones": bones, "meshes": moved,
            "clips": clips, "stem": os.path.splitext(os.path.basename(binding))[0]}


def add(armature, parts):
    """Put recorded parts' keyed bones, meshes and clips on the armature. Returns the new actions."""
    parts = [p for p in parts if p]
    if not parts:
        return []
    for part in parts:  # Where each part now is, from where it was in its file
        part["placed"] = part["root"].matrix_world @ part["file_root"].inverted_safe()
    to_armature = armature.matrix_world.inverted_safe()
    names = {}  # (part index, node) -> bone: as Blender names it (63 characters at most, unique)
    name = lambda part, bone: names[(id(part), bone)]

    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode='EDIT')
    edit_bones = armature.data.edit_bones
    for part in parts:
        for bone, (matrix, length, parent) in part["bones"].items():
            root = part["root"].name
            eb = edit_bones.new(root if bone == root else f"{root}:{bone}")
            names[(id(part), bone)] = eb.name
            eb.head, eb.tail = (0, 0, 0), (0, length or 0.1, 0)
            eb.matrix = to_armature @ part["placed"] @ matrix
            eb.parent = edit_bones[name(part, parent) if parent else part["bone"]]
            eb.use_deform = False
    bpy.ops.object.mode_set(mode='OBJECT')

    collection = armature.data.collections.get(COLLECTION) or armature.data.collections.new(COLLECTION)
    collection.is_visible = False
    for part in parts:
        for bone in part["bones"]:
            collection.assign(armature.data.bones[name(part, bone)])
        for mesh, bone in part["meshes"].items():
            world = mesh.matrix_world.copy()
            mesh.parent, mesh.parent_type, mesh.parent_bone = armature, 'BONE', name(part, bone)
            mesh.matrix_world = world

    actions = []
    for part in parts:
        for clip, source in part["clips"]:
            action = source.copy()
            action.name = f"{part['stem']}_{clip}"
            action.use_fake_user = True
            for fc in animations.action_fcurves(action):
                m = _BONE.match(fc.data_path)
                if m and m.group(1) in part["bones"]:
                    fc.data_path = fc.data_path.replace(f'"{m.group(1)}"', f'"{name(part, m.group(1))}"', 1)
            for slot in action.slots:
                slot.name_display = armature.name
            bpy.data.actions.remove(source)
            actions.append(action)
    return actions
