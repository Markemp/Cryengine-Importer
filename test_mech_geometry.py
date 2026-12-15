import sys
import unittest
from unittest.mock import MagicMock

# Mock Blender modules so utilities can be imported without Blender.
bpy_mock = MagicMock()
bpy_mock.types.Operator = type("Operator", (), {})
bpy_mock.types.Panel = type("Panel", (), {})
sys.modules["bpy"] = bpy_mock
sys.modules["bpy.types"] = bpy_mock.types
sys.modules["bpy.utils"] = bpy_mock.utils
sys.modules["bpy.props"] = MagicMock()
bpy_extras_mock = MagicMock()
bpy_extras_mock.io_utils.ImportHelper = type("ImportHelper", (), {})
bpy_extras_mock.io_utils.orientation_helper = lambda **kw: lambda cls: cls
sys.modules["bpy_extras"] = bpy_extras_mock
sys.modules["bpy_extras.io_utils"] = bpy_extras_mock.io_utils
sys.modules["mathutils"] = MagicMock()
sys.modules["rna_prop_ui"] = MagicMock()

import math

from io_cryengine_importer.utilities import aim_tail, ik_pole_angle, normalize_part_name, pole_position, select_root_mesh


class TestNormalizePartName(unittest.TestCase):
    def test_plain_name_unchanged(self):
        self.assertEqual(normalize_part_name("kdk_left_arm_forearm_laser_eh1"),
                         "kdk_left_arm_forearm_laser_eh1")

    def test_strips_blender_duplicate_suffix(self):
        self.assertEqual(normalize_part_name("kgc_right_torso_ac5_bh1.002"),
                         "kgc_right_torso_ac5_bh1")

    def test_maps_invalid_chars_like_converter(self):
        # Converter's CleanPathString turns '-' into '_'.
        self.assertEqual(normalize_part_name("kgc_left_arm_forearm_lbx2_bh1-002"),
                         "kgc_left_arm_forearm_lbx2_bh1_002")

    def test_case_insensitive(self):
        self.assertEqual(normalize_part_name("KDK_Head_Cockpit"), "kdk_head_cockpit")

    def test_keeps_internal_numeric_suffix(self):
        # "mount005" is a real node name, not a Blender duplicate suffix.
        self.assertEqual(normalize_part_name("kgc_right_torso_ac5_bh2_mount005"),
                         "kgc_right_torso_ac5_bh2_mount005")


class TestSelectRootMesh(unittest.TestCase):
    def test_empty_returns_none(self):
        self.assertIsNone(select_root_mesh([], ["anything"]))

    def test_single_mesh(self):
        self.assertEqual(select_root_mesh([("foo.001", 2)], ["bar"]), 0)

    def test_name_match_beats_order(self):
        meshes = [("barrel070", 3), ("kgc_right_torso_ac5_bh2_mount005", 2),
                  ("kgc_right_torso_ac5_bh1.002", 2)]
        self.assertEqual(select_root_mesh(meshes, ["kgc_right_torso_ac5_bh1"]), 2)

    def test_matches_binding_stem_with_dash(self):
        meshes = [("barrel109", 3), ("kgc_left_arm_forearm_lbx2_bh1_002", 2)]
        self.assertEqual(
            select_root_mesh(meshes, ["kgc_left_arm_forearm_lbx2_bh1-002"]), 1)

    def test_matches_any_candidate_name(self):
        meshes = [("mount", 2), ("kgc_x_bh1_002.001", 2)]
        self.assertEqual(select_root_mesh(meshes, ["unrelated_aname", "kgc_x_bh1-002"]), 1)

    def test_fallback_to_shallowest(self):
        meshes = [("barrel041", 3), ("mount", 2), ("odd_name", 1)]
        self.assertEqual(select_root_mesh(meshes, ["no_match"]), 2)

    def test_fallback_tie_takes_first(self):
        meshes = [("barrel041", 3), ("a", 2), ("b", 2)]
        self.assertEqual(select_root_mesh(meshes, ["no_match"]), 1)


class TestIkPoleAngle(unittest.TestCase):
    # Thigh points straight down (local Y = -Z) from the hip at z=10 to the foot
    # target at the origin; the knee pole sits in front of the leg (+Y).
    HIP = (0, 0, 10)
    FOOT = (0, 0, 0)
    DOWN = (0, 0, -1)
    POLE_FRONT = (0, 5, 5)

    def angle(self, x_axis, pole=POLE_FRONT):
        return ik_pole_angle(self.HIP, x_axis, self.DOWN, self.FOOT, pole)

    def test_zero_when_x_axis_matches_projected_pole_axis(self):
        self.assertAlmostEqual(self.angle((0, -1, 0)), 0.0)

    def test_quarter_turns_are_signed_around_bone_y(self):
        self.assertAlmostEqual(self.angle((1, 0, 0)), math.pi / 2)
        self.assertAlmostEqual(self.angle((-1, 0, 0)), -math.pi / 2)

    def test_opposite_axis_is_half_turn(self):
        self.assertAlmostEqual(abs(self.angle((0, 1, 0))), math.pi)

    def test_pole_behind_leg_flips_by_half_turn(self):
        # Chicken walker: pole behind the knee gives the opposite plane direction.
        self.assertAlmostEqual(abs(self.angle((0, -1, 0), pole=(0, -5, 5))), math.pi)

    def test_independent_of_pole_distance(self):
        self.assertAlmostEqual(self.angle((1, 0, 0), pole=(0, 50, 5)), math.pi / 2)


class TestPolePosition(unittest.TestCase):
    # Hip above the foot with the knee bent forward (+Y).
    HIP = (0, 0, 10)
    KNEE = (0, 2, 5)
    FOOT = (0, 0, 0)

    def assertPointAlmostEqual(self, a, b):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y)

    def test_pole_sits_out_along_the_bend_direction(self):
        self.assertPointAlmostEqual(pole_position(self.HIP, self.KNEE, self.FOOT, 4), (0, 6, 5))

    def test_bend_direction_ignores_knee_height(self):
        # Knee off the hip-foot midpoint: only the perpendicular part counts.
        self.assertPointAlmostEqual(pole_position(self.HIP, (0, 2, 8), self.FOOT, 4), (0, 6, 8))

    def test_straight_limb_has_no_bend_direction(self):
        self.assertIsNone(pole_position(self.HIP, (0, 0, 5), self.FOOT, 4))


class TestAimTail(unittest.TestCase):
    HEAD = (0, 0, 10)

    def test_single_child_head(self):
        self.assertEqual(aim_tail(self.HEAD, [(0, 0, 8)]), (0, 0, 8))

    def test_centroid_of_several_children(self):
        self.assertEqual(aim_tail(self.HEAD, [(1, 0, 8), (-1, 0, 8)]), (0, 0, 8))

    def test_no_children_keeps_original(self):
        self.assertIsNone(aim_tail(self.HEAD, []))

    def test_child_on_top_of_head_keeps_original(self):
        # e.g. MWO ForearmPitch -> Elbow, 0.26 mm apart: aiming there gives a
        # random direction, so the bone keeps its USD orientation instead.
        self.assertIsNone(aim_tail(self.HEAD, [(0.0002, 0, 10.0001)]))

    def test_just_over_the_threshold_is_aimed(self):
        self.assertEqual(aim_tail(self.HEAD, [(0, 0, 9.998)]), (0, 0, 9.998))


if __name__ == "__main__":
    unittest.main()
