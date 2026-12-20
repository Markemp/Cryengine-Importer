"""An IK rig for KCD2 human characters, added on top of the game's skeleton, as the mech rig is: the game's
bones keep deforming and playing clips; with the armature's ik_fk switch on, hand and foot controls with
elbow and knee poles drive the limbs (bones.snap_ik_to_fk moves them onto the playing pose first).
The finger bones are FK controls, and each finger has a curl slider (curl_<finger>.<side> on the armature)
that adds a curl on top of whatever the clips key (an Action constraint whose time the slider drives).
The eyes aim at a look target (Damped Track), as much as the eye_aim slider says: at 0 they play their clips.

Blender's IK solver treats each bone as the segment from its head to its tail, but the game's limb bones
point their tails sideways (only their heads are placed), so the solver works on a chain of its own
(MCH-<limb>_IK, head to head), and each game bone copies the rotation of a copy of itself riding on that
chain. Twist (Roll) bones are the limb bones' children and follow them."""

import bpy
from mathutils import Quaternion, Vector

from . import bones, constants, utilities, widgets

SIDES = (("L", "Left"), ("R", "Right"))
# control, pole, the limb's game bones (upper, lower, end), the side the pole sits on when the limb is straight
LIMBS = (("Hand", "Elbow", ("Arm", "ForeArm", "Hand"), Vector((0, -1, 0))),
         ("Foot", "Knee", ("UpLeg", "Leg", "Foot"), Vector((0, 1, 0))))
CONTROLS = "Body IK"
MECHANISM = "IK Mechanism"
HELPERS = "Game Helpers"
FINGERS = "Fingers"
FINGER_NAMES = ("Thumb", "Index", "Middle", "Ring", "Pinky")
# Radians each joint turns at full curl, knuckle first (judged by eye)
CURL = {"Thumb": (0.3, 0.6, 0.8)}
CURL_DEFAULT = (1.4, 1.6, 1.1)
CURL_FRAMES = 10  # The curl action's length: open at 0, curled at CURL_FRAMES
EYES = "Eyes"
EYE_BONES = (("eye_left_bone", "eye_right_bone"),  # KCD2's
             ("FACIAL_LOD1_L_Eyeball", "FACIAL_LOD1_R_Eyeball"))  # Star Citizen's, from the head's skin
EYE_TARGET = "Eyes_Target"
EYE_AIM = "eye_aim"
EYE_DISTANCE = 1.0  # How far in front of the eyes the target starts, in m
FORWARD = Vector((0, 1, 0))  # KCD2 characters face +y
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
    eyes = next((pair for pair in EYE_BONES if all(n in edit for n in pair)), None)
    if eyes:
        middle = sum((edit[n].head for n in eyes), Vector()) / len(eyes)
        _new(edit, EYE_TARGET, middle + FORWARD * EYE_DISTANCE, middle + FORWARD * (EYE_DISTANCE + CONTROL_LENGTH), edit[root])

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

    fingers = _fingers(armature)
    if eyes:
        _eyes(armature, eyes)
    _collections(armature, rig, helpers, fingers, eyes)
    bpy.ops.object.mode_set(mode='OBJECT')
    _widgets(armature, rig, fingers, eyes)
    bones.add_ik_switch(armature, CONTROLS)
    return True


def _fingers(armature):
    """Give every finger a curl slider: an action holding each finger joint curled toward the palm, played
    on the joint (after its own keys) by an Action constraint whose time the slider drives. The curl axes
    come from the hand's shape (the male and female finger bones are rolled differently). Returns the
    finger joints."""
    bones_ = armature.data.bones
    joints = []  # (slider, bone, curled rotation in the bone's frame)
    for side, prefix in SIDES:
        hand, index, pinky = (bones_.get(f"{prefix}Hand{n}") for n in ("", "Index1", "Pinky1"))
        if not (hand and index and pinky):
            continue
        across, back = index.head_local - hand.head_local, pinky.head_local - hand.head_local
        palm = (back.cross(across) if side == "L" else across.cross(back)).normalized()
        for finger in FINGER_NAMES:
            for number, angle in enumerate(CURL.get(finger, CURL_DEFAULT), 1):
                bone, child = (bones_.get(f"{prefix}Hand{finger}{n}") for n in (number, number + 1))
                if bone and (child or bone.parent):
                    # Along the finger: to the next joint, or on from the last (Star Citizen has no tip bones)
                    along = child.head_local - bone.head_local if child else bone.head_local - bone.parent.head_local
                    axis = bone.matrix_local.to_3x3().inverted() @ along.cross(palm)
                    joints.append((f"curl_{finger}.{side}", bone.name, Quaternion(axis.normalized(), angle)))
    if not joints:
        return []

    action = bpy.data.actions.new(f"{armature.name} Finger Curl")
    slot = action.slots.new('OBJECT', armature.name)
    channels = action.layers.new("Curl").strips.new(type='KEYFRAME').channelbag(slot, ensure=True)
    for slider, name, curled in joints:
        # Euler keys too: the constraint reads the channels of the bone's own rotation mode
        for path, values in (("rotation_quaternion", (Quaternion(), curled)),
                             ("rotation_euler", (Vector(), curled.to_euler('XYZ')))):
            for i in range(len(values[0])):
                curve = channels.fcurves.new(f'pose.bones["{name}"].{path}', index=i)
                for frame, value in zip((0, CURL_FRAMES), values):
                    curve.keyframe_points.insert(frame, value[i]).interpolation = 'LINEAR'
        if slider not in armature:
            armature[slider] = 0.0
            armature.id_properties_ui(slider).update(min=0.0, max=1.0, description="Curl the finger (on top of its animation)")
        con = armature.pose.bones[name].constraints.new('ACTION')
        con.name = "Curl"
        con.action, con.action_slot = action, slot
        con.use_eval_time, con.frame_start, con.frame_end = True, 0, CURL_FRAMES
        con.mix_mode = 'AFTER_SPLIT'
        driver = con.driver_add("eval_time").driver
        driver.type = 'AVERAGE'
        var = driver.variables.new()
        var.type = 'SINGLE_PROP'
        var.targets[0].id_type, var.targets[0].id = 'OBJECT', armature
        var.targets[0].data_path = f'["{slider}"]'
    return [name for _, name, _ in joints]


def _eyes(armature, eyes):
    """Each eye tracks the look target along the axis it looks down at rest, as much as the eye_aim slider says."""
    armature[EYE_AIM] = 0.0
    armature.id_properties_ui(EYE_AIM).update(min=0.0, max=1.0, description="1 = the eyes look at Eyes_Target, 0 = they play their animation")
    for name in eyes:
        rest = armature.data.bones[name].matrix_local.to_3x3()
        axis, sign = max(((i, s) for i in range(3) for s in (1, -1)), key=lambda a: a[1] * rest.col[a[0]].dot(FORWARD))
        con = armature.pose.bones[name].constraints.new('DAMPED_TRACK')
        con.target, con.subtarget = armature, EYE_TARGET
        con.track_axis = f"TRACK_{'' if sign > 0 else 'NEGATIVE_'}{'XYZ'[axis]}"
        driver = con.driver_add("influence").driver
        driver.type = 'AVERAGE'
        var = driver.variables.new()
        var.type = 'SINGLE_PROP'
        var.targets[0].id_type, var.targets[0].id = 'OBJECT', armature
        var.targets[0].data_path = f'["{EYE_AIM}"]'


def _new(edit, name, head, tail, parent):
    bone = edit.new(name)
    bone.head, bone.tail, bone.parent, bone.use_deform = head, tail, parent, False
    return bone


def _copy(edit, bone, name, parent):
    """A non-deforming bone with bone's rest matrix."""
    copy = _new(edit, name, bone.head, bone.tail, parent)
    copy.roll = bone.roll
    return copy


def _collections(armature, rig, helpers, fingers, eyes):
    collections = armature.data.collections
    controls, mechanism, game, hands, look = (collections.get(n) or collections.new(n)
                                              for n in (CONTROLS, MECHANISM, HELPERS, FINGERS, EYES))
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
    for name in fingers:
        hands.assign(bones_[name])
    if eyes:
        look.assign(bones_[EYE_TARGET])
        bones_[EYE_TARGET].color.palette = 'THEME02'


def _widgets(armature, rig, fingers, eyes):
    shapes = [(name, widgets.create_sphere_widget) for name in fingers + ([EYE_TARGET] if eyes else [])]
    for side, control, pole, *_ in rig:
        shapes += [(f"{control}_IK.{side}", widgets.create_cube_widget), (f"{pole}_IK.{side}", widgets.create_sphere_widget)]
    for name, make in shapes:
        make(armature, name)
        armature.pose.bones[name].custom_shape = bpy.data.objects[f"{constants.WIDGET_PREFIX}{armature.name}_{name}"]
    collection = bpy.data.collections[constants.WIDGETS_COLLECTION]
    collection.hide_viewport = collection.hide_render = True
