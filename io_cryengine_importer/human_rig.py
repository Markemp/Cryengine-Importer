"""An IK rig for KCD2 human characters, added on top of the game's skeleton, as the mech rig is: the game's
bones keep deforming and playing clips; with the armature's ik_fk switch on, hand and foot controls with
elbow and knee poles drive the limbs (bones.snap_ik_to_fk moves them onto the playing pose first).

Blender's IK solver treats each bone as the segment from its head to its tail, but the game's limb bones
point their tails sideways (only their heads are placed), so the solver works on a chain of its own
(MCH-<limb>_IK, head to head), and each game bone copies the rotation of a copy of itself riding on that
chain. Twist (Roll) bones are the limb bones' children and follow them."""

import bpy
from mathutils import Vector

from . import bones, constants, utilities, widgets

SIDES = (("L", "Left"), ("R", "Right"))
# control, pole, the limb's game bones (upper, lower, end), the side the pole sits on when the limb is straight
LIMBS = (("Hand", "Elbow", ("Arm", "ForeArm", "Hand"), Vector((0, -1, 0))),
         ("Foot", "Knee", ("UpLeg", "Leg", "Foot"), Vector((0, 1, 0))))
CONTROLS = "Body IK"
MECHANISM = "IK Mechanism"
HELPERS = "Game Helpers"
HELPER_NAMES = ("slot", "_ik", "align", "camera")  # The game's attachment and IK helper bones, by name
CONTROL_LENGTH = 0.1
POLE_DISTANCE = 0.4  # Out from the elbow or knee, in m


def has_rig(armature):
    return bones.IK_FK_PROP in armature


def add(armature, report):
    """Add the IK rig to a character's armature. Returns False if it has no human limbs."""
    if has_rig(armature):
        return True
    missing = [prefix + name for _, prefix in SIDES for _, _, limb, _ in LIMBS for name in limb
               if prefix + name not in armature.data.bones]
    if missing:
        report.fail(f"{armature.name}: no {', '.join(missing)}: not a human skeleton, no IK rig")
        return False
    helpers = [b.name for b in armature.data.bones if any(n in b.name.lower() for n in HELPER_NAMES)]
    root = armature.data.bones[f"{SIDES[0][1]}{LIMBS[1][2][0]}"]
    while root.parent:
        root = root.parent
    root = root.name

    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode='EDIT')
    edit = armature.data.edit_bones
    rig = []  # (side, control, pole, upper, lower, end, chain upper, chain lower)
    for side, prefix in SIDES:
        for control, pole, limb, bend in LIMBS:
            upper, lower, end = (edit[prefix + name] for name in limb)
            chain_upper = _new(edit, f"MCH-{limb[0]}_IK.{side}", upper.head, lower.head, upper.parent)
            chain_lower = _new(edit, f"MCH-{limb[1]}_IK.{side}", lower.head, end.head, chain_upper)
            chain_lower.use_connect = True
            for game, chain in ((upper, chain_upper), (lower, chain_lower)):
                _copy(edit, game, f"MCH-{game.name}", chain)
            _copy(edit, end, f"{control}_IK.{side}", edit[root]).length = CONTROL_LENGTH
            where = utilities.pole_position(upper.head, lower.head, end.head, POLE_DISTANCE)
            where = Vector(where) if where else lower.head + bend * POLE_DISTANCE
            direction = (where - lower.head).normalized()
            _new(edit, f"{pole}_IK.{side}", where, where + direction * CONTROL_LENGTH, edit[root])
            rig.append((side, control, pole, upper.name, lower.name, end.name, chain_upper.name, chain_lower.name))

    bpy.ops.object.mode_set(mode='POSE')
    pose = armature.pose.bones
    for side, control, pole, upper, lower, end, chain_upper, chain_lower in rig:
        ik = pose[chain_lower].constraints.new('IK')
        ik.target, ik.subtarget = armature, f"{control}_IK.{side}"
        ik.pole_target, ik.pole_subtarget = armature, f"{pole}_IK.{side}"
        ik.chain_count = 2
        pose[chain_upper][bones.FK_PROP], pose[chain_lower][bones.FK_PROP] = upper, lower
        for owner, target in ((upper, f"MCH-{upper}"), (lower, f"MCH-{lower}"), (end, f"{control}_IK.{side}")):
            copy = pose[owner].constraints.new('COPY_ROTATION')
            copy.target, copy.subtarget = armature, target
            copy.target_space = copy.owner_space = 'WORLD'
    bones.fit_pole_angles(armature)

    _collections(armature, rig, helpers)
    bpy.ops.object.mode_set(mode='OBJECT')
    _widgets(armature, rig)
    bones.add_ik_switch(armature, CONTROLS)
    return True


def _new(edit, name, head, tail, parent):
    bone = edit.new(name)
    bone.head, bone.tail, bone.parent, bone.use_deform = head, tail, parent, False
    return bone


def _copy(edit, bone, name, parent):
    """A non-deforming bone with bone's rest matrix."""
    copy = _new(edit, name, bone.head, bone.tail, parent)
    copy.roll = bone.roll
    return copy


def _collections(armature, rig, helpers):
    collections = armature.data.collections
    controls, mechanism, game = (collections.get(n) or collections.new(n) for n in (CONTROLS, MECHANISM, HELPERS))
    mechanism.is_visible = game.is_visible = False
    bones_ = armature.data.bones
    for side, control, pole, upper, lower, end, chain_upper, chain_lower in rig:
        for name in (f"{control}_IK.{side}", f"{pole}_IK.{side}"):
            controls.assign(bones_[name])
            bones_[name].color.palette = 'THEME02'
        for name in (chain_upper, chain_lower, f"MCH-{upper}", f"MCH-{lower}"):
            mechanism.assign(bones_[name])
    for name in helpers:
        game.assign(bones_[name])


def _widgets(armature, rig):
    for side, control, pole, *_ in rig:
        for name, make in ((f"{control}_IK.{side}", widgets.create_cube_widget),
                           (f"{pole}_IK.{side}", widgets.create_sphere_widget)):
            make(armature, name)
            armature.pose.bones[name].custom_shape = bpy.data.objects[f"{constants.WIDGET_PREFIX}{armature.name}_{name}"]
    collection = bpy.data.collections[constants.WIDGETS_COLLECTION]
    collection.hide_viewport = collection.hide_render = True
