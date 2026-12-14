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

from io_cryengine_importer.utilities import normalize_part_name, select_root_mesh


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


if __name__ == "__main__":
    unittest.main()
