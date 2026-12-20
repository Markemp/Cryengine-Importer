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


def human_joints(root="Human_Male"):
    """KCD2's limb bones: elbows bent back, knees forward, the man facing +y."""
    joints = [(root, (0, 0, 0)), (f"{root}/Hips", (0, 0, 0.9)), (f"{root}/Hips/Spine", (0, 0, 1.0)),
              (f"{root}/LeftHand_IKTarget", (0, 0, 0))]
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
    return joints


class ManTestCase(CharacterTestCase):
    def man(self):
        return add_character(self.write("objects/man/man.cdf", cdf()), self.game, self.report)


class RigTestCase(ManTestCase):
    def setUp(self):
        super().setUp()
        joints = human_joints()
        for name in ("man", "body", "head"):
            self.write(f"objects/man/{name}.usda", skeleton_usda(name, joints, weighted="Human_Male/Hips"))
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


class TestNotHuman(ManTestCase):
    def test_a_skeleton_without_limbs_gets_no_rig(self):
        armature = self.man()
        self.assertFalse(human_rig.add(armature, self.report))
        self.assertFalse(human_rig.has_rig(armature))
        self.assertIn("LeftArm", self.report.error)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
