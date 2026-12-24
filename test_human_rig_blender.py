"""Blender-side tests for the IK rig added to KCD2 human characters (human_rig.py). Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_human_rig_blender.py
Fixtures: a man with KCD2's limb bones (joints unrotated, so the bones' tails point sideways off the
limb, as the game's do); no game data needed.
"""

import math
import os
import sys
import unittest

import bpy
from mathutils import Euler, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from io_cryengine_importer import bones, human_rig
from io_cryengine_importer.character_import import add_character
from test_characters_blender import CharacterTestCase, cdf, skeleton_usda


def human_joints(root="Human_Male", tips=True, eyes=("eye_left_bone", "eye_right_bone")):
    """KCD2's limb bones: elbows bent back, knees forward, the man facing +y. Star Citizen's skeleton has
    the same names but no fingertip bones (tips=False), and its eyeballs come with the head."""
    joints = [(root, (0, 0, 0)), (f"{root}/Hips", (0, 0, 0.9)), (f"{root}/Hips/Spine", (0, 0, 1.0)),
              (f"{root}/LeftHand_IKTarget", (0, 0, 0)), (f"{root}/Hips/Spine/Head", (0, 0, 1.6)),
              (f"{root}/Hips/Spine/Head/{eyes[0]}", (-0.03, 0.1, 1.65)),
              (f"{root}/Hips/Spine/Head/{eyes[1]}", (0.03, 0.1, 1.65))]
    for prefix, x in (("Left", -1), ("Right", 1)):
        shoulder = f"{root}/Hips/Spine/{prefix}Shoulder"
        arm, forearm = f"{shoulder}/{prefix}Arm", f"{shoulder}/{prefix}Arm/{prefix}ForeArm"
        upleg = f"{root}/Hips/{prefix}UpLeg"
        leg, foot = f"{upleg}/{prefix}Leg", f"{upleg}/{prefix}Leg/{prefix}Foot"
        joints += [(shoulder, (0.06 * x, 0, 1.4)), (arm, (0.18 * x, 0, 1.4)),
                   (f"{arm}/{prefix}ArmRoll", (0.24 * x, 0, 1.3)), (forearm, (0.35 * x, -0.03, 1.15)),
                   (f"{forearm}/{prefix}Hand", (0.5 * x, 0.02, 0.95)),
                   (upleg, (0.1 * x, 0, 0.9)), (leg, (0.12 * x, 0.03, 0.5)), (foot, (0.14 * x, -0.02, 0.09)),
                   (f"{foot}/{prefix}ToeBase", (0.15 * x, 0.12, 0.02))]
        for finger, y in (("Thumb", 0.06), ("Index", 0.04), ("Middle", 0.02), ("Ring", 0), ("Pinky", -0.02)):
            path = f"{forearm}/{prefix}Hand"
            for joint, z in enumerate((0.9, 0.86, 0.83, 0.81)[:4 if tips else 3], 1):
                path += f"/{prefix}Hand{finger}{joint}"
                joints.append((path, (0.52 * x, y, z)))
    return joints


class ManTestCase(CharacterTestCase):
    def man(self):
        return add_character(self.write("objects/man/man.cdf", cdf()), self.game, self.report)


class RigTestCase(ManTestCase):
    joints = staticmethod(human_joints)

    def setUp(self):
        super().setUp()
        joints = self.joints()
        for name in ("man", "body", "head"):
            self.write(f"objects/man/{name}.usda", skeleton_usda(name, joints, weighted=joints[1][0]))
        self.armature = self.man()
        self.assertTrue(human_rig.add(self.armature, self.report), self.report.error)

    def pose(self, name):
        return self.armature.pose.bones[name]

    def head(self, name):
        bpy.context.view_layer.update()
        return self.armature.matrix_world @ self.pose(name).head

    def switch(self, value):
        bones._set_ik_fk(self.armature, value)

    def assertAt(self, actual, expected, places=3):
        self.assertLess((Vector(actual) - Vector(expected)).length, 10 ** -places, f"{actual} != {expected}")


class TestAddRig(RigTestCase):
    def test_controls_for_hands_feet_elbows_and_knees(self):
        for side in ("L", "R"):
            for control in ("Hand_IK", "Foot_IK", "Elbow_IK", "Knee_IK"):
                bone = self.armature.data.bones[f"{control}.{side}"]
                self.assertFalse(bone.use_deform)
                self.assertIn(human_rig.CONTROLS, [c.name for c in bone.collections])
                self.assertIsNotNone(self.pose(bone.name).custom_shape)

    def test_hand_and_foot_controls_sit_on_their_bones(self):
        bones_ = self.armature.data.bones
        for control, bone in (("Hand_IK.L", "LeftHand"), ("Foot_IK.R", "RightFoot")):
            self.assertAt(bones_[control].matrix_local.translation, bones_[bone].matrix_local.translation)
            self.assertLess(bones_[control].matrix_local.to_quaternion().rotation_difference(
                bones_[bone].matrix_local.to_quaternion()).angle, 1e-4)

    def test_poles_sit_on_the_bend_side(self):
        bones_ = self.armature.data.bones
        self.assertLess(bones_["Elbow_IK.L"].head_local.y, bones_["LeftForeArm"].head_local.y)  # behind
        self.assertGreater(bones_["Knee_IK.R"].head_local.y, bones_["RightLeg"].head_local.y)  # in front

    def test_the_switch_starts_on_animation_so_clips_play(self):
        self.assertEqual(self.armature[bones.IK_FK_PROP], 0.0)
        self.pose("LeftArm").rotation_mode = 'XYZ'
        self.pose("LeftArm").rotation_euler = (0.5, 0, 0)
        moved = self.head("LeftHand").copy()
        self.pose("LeftArm").rotation_euler = (0, 0, 0)
        self.assertNotAlmostEqual((moved - self.head("LeftHand")).length, 0, places=2)

    def test_ik_at_rest_keeps_the_rest_pose(self):
        self.switch(1.0)
        for name in ("LeftArm", "LeftForeArm", "LeftHand", "RightLeg", "RightFoot", "LeftToeBase"):
            self.assertAt(self.head(name), self.armature.data.bones[name].head_local)

    def test_moving_a_hand_control_brings_the_hand_there(self):
        self.switch(1.0)
        target = self.armature.data.bones["LeftHand"].head_local + Vector((0.05, 0.15, 0.1))
        self.pose("Hand_IK.L").location = self.pose("Hand_IK.L").bone.matrix_local.to_3x3().inverted() @ Vector((0.05, 0.15, 0.1))
        self.assertAt(self.head("LeftHand"), target)

    def test_a_foot_takes_its_controls_rotation(self):
        self.switch(1.0)
        self.pose("Foot_IK.L").rotation_mode = 'XYZ'
        self.pose("Foot_IK.L").rotation_euler = (0.4, 0, 0)
        bpy.context.view_layer.update()
        foot, control = self.pose("LeftFoot").matrix.to_quaternion(), self.pose("Foot_IK.L").matrix.to_quaternion()
        self.assertLess(foot.rotation_difference(control).angle, 1e-4)

    def test_twist_bones_follow_their_limb(self):
        self.switch(1.0)
        self.pose("Hand_IK.L").location = (0.1, 0.1, 0.1)
        bpy.context.view_layer.update()
        arm, roll = self.pose("LeftArm"), self.pose("LeftArmRoll")
        self.assertAt(roll.head, arm.matrix @ (arm.bone.matrix_local.inverted() @ roll.bone.head_local))

    def test_snapping_puts_the_controls_on_the_animated_pose(self):
        for name, angle in (("LeftArm", (0.6, 0.2, 0)), ("LeftForeArm", (0.5, 0, 0)), ("RightUpLeg", (-0.4, 0, 0)),
                            ("RightLeg", (0.6, 0, 0))):
            self.pose(name).rotation_mode = 'XYZ'
            self.pose(name).rotation_euler = angle
        animated = {name: self.head(name).copy() for name in ("LeftForeArm", "LeftHand", "RightLeg", "RightFoot")}
        bones.snap_ik_to_fk(self.armature)
        self.assertEqual(self.armature[bones.IK_FK_PROP], 1.0)
        for name, position in animated.items():
            self.assertAt(self.head(name), position, places=2)

    def test_game_helper_bones_are_hidden(self):
        helpers = self.armature.data.collections[human_rig.HELPERS]
        self.assertFalse(helpers.is_visible)
        self.assertIn("LeftHand_IKTarget", [b.name for b in helpers.bones])
        self.assertNotIn("Hand_IK.L", [b.name for b in helpers.bones])

    def test_the_controls_show_only_on_ik(self):
        controls = self.armature.data.collections[human_rig.CONTROLS]
        self.switch(0.0)
        self.assertFalse(controls.is_visible)
        self.switch(1.0)
        self.assertTrue(controls.is_visible)

    def test_widgets_are_hidden(self):
        widget = self.pose("Hand_IK.L").custom_shape
        self.assertTrue(all(c.hide_viewport and c.hide_render for c in widget.users_collection))

    def test_adding_twice_changes_nothing(self):
        count = len(self.armature.data.bones)
        self.assertTrue(human_rig.add(self.armature, self.report))
        self.assertEqual(len(self.armature.data.bones), count)


class TestFingers(RigTestCase):
    def tip(self, finger="Index", side="Left"):
        return self.head(f"{side}Hand{finger}4")

    def curl(self, finger, value):
        self.armature[f"curl_{finger}"] = value
        self.armature.update_tag()
        bpy.context.view_layer.update()

    def test_finger_bones_are_controls(self):
        fingers = [b.name for b in self.armature.data.collections[human_rig.FINGERS].bones]
        for name in ("LeftHandIndex1", "LeftHandIndex3", "RightHandThumb2"):
            self.assertIn(name, fingers)
            self.assertIsNotNone(self.pose(name).custom_shape)
        self.assertNotIn("LeftHandIndex4", fingers)  # The tip is an end, it bends nothing

    def test_a_curl_slider_per_finger_starting_open(self):
        for finger in ("Thumb.L", "Index.L", "Middle.R", "Pinky.R"):
            self.assertEqual(self.armature[f"curl_{finger}"], 0.0)
        self.assertAt(self.tip(), self.armature.data.bones["LeftHandIndex4"].head_local)

    def test_curling_brings_the_tip_toward_the_palm(self):
        rest = self.tip().copy()
        self.curl("Index.L", 1.0)
        self.assertGreater(self.tip().x - rest.x, 0.02)  # The left palm faces the body, at x 0
        self.assertAt(self.tip("Middle"), self.armature.data.bones["LeftHandMiddle4"].head_local)
        self.curl("Index.R", 1.0)
        self.assertLess(self.head("RightHandIndex4").x - self.armature.data.bones["RightHandIndex4"].head_local.x, -0.02)

    def test_a_curl_adds_to_the_animated_pose(self):
        knuckle = self.pose("LeftHandIndex1")
        knuckle.rotation_mode = 'XYZ'
        knuckle.rotation_euler = (0, 0.6, 0)
        animated = self.tip().copy()
        self.curl("Index.L", 0.5)
        self.assertGreater((self.tip() - animated).length, 0.01)
        self.curl("Index.L", 0.0)
        self.assertAt(self.tip(), animated)

    def test_curls_work_with_the_ik_switch_off(self):
        self.switch(0.0)
        self.curl("Ring.L", 1.0)
        self.assertGreater((self.tip("Ring") - self.armature.data.bones["LeftHandRing4"].head_local).length, 0.02)

    def test_fingers_are_visible(self):
        self.switch(0.0)
        self.assertTrue(self.armature.data.collections[human_rig.FINGERS].is_visible)


class TestEyes(RigTestCase):
    def aim(self, value):
        self.armature[human_rig.EYE_AIM] = value
        self.armature.update_tag()
        bpy.context.view_layer.update()

    def looking(self, eye):
        """Where the eye looks: its rest-forward (+y) axis, posed."""
        pose = self.pose(eye)
        return (pose.matrix.to_3x3() @ (pose.bone.matrix_local.to_3x3().inverted() @ Vector((0, 1, 0)))).normalized()

    def test_a_look_target_in_front_of_the_eyes(self):
        target = self.armature.data.bones[human_rig.EYE_TARGET]
        self.assertIn(human_rig.EYES, [c.name for c in target.collections])
        self.assertGreater(target.head_local.y, 0.5)
        self.assertAlmostEqual(target.head_local.z, 1.65, places=3)
        self.assertIsNotNone(self.pose(human_rig.EYE_TARGET).custom_shape)

    def test_the_eyes_follow_their_clips_until_aimed(self):
        self.assertEqual(self.armature[human_rig.EYE_AIM], 0.0)
        self.pose(human_rig.EYE_TARGET).location = (0, 0, 0.5)
        bpy.context.view_layer.update()
        self.assertAt(self.looking("eye_left_bone"), (0, 1, 0))

    def test_aimed_eyes_look_at_the_target(self):
        self.aim(1.0)
        target = self.pose(human_rig.EYE_TARGET)
        target.matrix = target.matrix.Translation((0.5, 1.0, 2.0)) @ target.bone.matrix_local.to_3x3().to_4x4()
        bpy.context.view_layer.update()
        for eye in ("eye_left_bone", "eye_right_bone"):
            self.assertAt(self.looking(eye), (Vector((0.5, 1.0, 2.0)) - self.pose(eye).head).normalized())

    def test_aiming_works_with_the_ik_switch_off(self):
        self.switch(0.0)
        self.aim(1.0)
        self.pose(human_rig.EYE_TARGET).location = (0.3, 0, 0)
        bpy.context.view_layer.update()
        self.assertNotAlmostEqual(self.looking("eye_right_bone").x, 0, places=2)


class TestStarCitizen(RigTestCase):
    """Star Citizen's men and women: KCD2's bone names, three finger joints, the head's eyeballs."""
    EYES = ("FACIAL_LOD1_L_Eyeball", "FACIAL_LOD1_R_Eyeball")
    joints = staticmethod(lambda: human_joints("World", tips=False, eyes=TestStarCitizen.EYES))

    def test_a_fingers_last_joint_curls_too(self):
        self.assertIn("LeftHandIndex3", [b.name for b in self.armature.data.collections[human_rig.FINGERS].bones])
        self.armature["curl_Index.L"] = 1.0
        self.armature.update_tag()
        bpy.context.view_layer.update()
        last = self.pose("LeftHandIndex3")
        turned = last.matrix.to_quaternion().rotation_difference(self.pose("LeftHandIndex2").matrix.to_quaternion())
        self.assertGreater(turned.angle, 1.0)  # Bent against the joint before, not only carried

    def test_the_eyes_look_at_the_target(self):
        self.armature[human_rig.EYE_AIM] = 1.0
        target = self.pose(human_rig.EYE_TARGET)
        target.location = (0, 0, 0.5)
        self.armature.update_tag()
        bpy.context.view_layer.update()
        for eye in self.EYES:
            pose = self.pose(eye)
            looking = pose.matrix.to_3x3() @ (pose.bone.matrix_local.to_3x3().inverted() @ Vector((0, 1, 0)))
            self.assertAt(looking.normalized(), (target.head - pose.head).normalized())


class TestNotHuman(ManTestCase):
    def test_a_skeleton_without_limbs_gets_no_rig(self):
        armature = self.man()
        self.assertFalse(human_rig.add(armature, self.report))
        self.assertFalse(human_rig.has_rig(armature))
        self.assertIn("LeftArm", self.report.error)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
