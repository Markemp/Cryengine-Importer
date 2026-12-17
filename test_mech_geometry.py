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

from io_cryengine_importer.utilities import aim_tail, import_usd, minimize_angle, normalize_part_name, pole_position, resolve_submaterial, select_root_mesh, tail_at_length, upright_tail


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


class TestResolveSubmaterial(unittest.TestCase):
    # The converter names a part's material slots after the .mtl submaterial: either
    # <library>_mtl_material<N> (N = position in the .mtl) or <library>_mtl_<name>.
    RAVEN_BODY = ["raven_body", "decals", "raven_variant", "raven_window", "generic"]
    COCKPIT = ["raven_a_cockpit_standard", "raven_a_cockpit_standard_main", "glass", "steel"]

    def test_by_index(self):
        self.assertEqual(resolve_submaterial("mechDefault_mtl_material3", self.RAVEN_BODY), "raven_window")

    def test_by_index_ignores_blender_duplicate_suffix(self):
        self.assertEqual(resolve_submaterial("mechDefault_mtl_material4.001", self.RAVEN_BODY), "generic")

    def test_index_out_of_range_is_none(self):
        self.assertIsNone(resolve_submaterial("mechDefault_mtl_material12", self.RAVEN_BODY))

    def test_by_name(self):
        self.assertEqual(resolve_submaterial("raven_a_cockpit_standard_mtl_glass", self.COCKPIT), "glass")

    def test_by_name_prefers_the_longest_match(self):
        self.assertEqual(resolve_submaterial("raven_a_cockpit_standard_mtl_raven_a_cockpit_standard_main", self.COCKPIT),
                         "raven_a_cockpit_standard_main")

    def test_by_name_ignores_blender_duplicate_suffix(self):
        self.assertEqual(resolve_submaterial("raven_a_cockpit_standard_mtl_steel.002", self.COCKPIT), "steel")

    def test_name_from_another_library_is_none(self):
        self.assertIsNone(resolve_submaterial("raven_body_mtl_raven_body", self.COCKPIT))

    def test_name_without_mtl_marker_is_none(self):
        self.assertIsNone(resolve_submaterial("glass", self.COCKPIT))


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


class TestTailAtLength(unittest.TestCase):
    """A control bone copied from the bone it drives keeps that bone's
    direction (so their local axes match) at a fixed widget-friendly length."""

    def assertVec(self, a, b):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y)

    def test_shortens_along_the_bone(self):
        self.assertVec(tail_at_length((1, 2, 3), (5, 2, 3), 1.0), (2, 2, 3))

    def test_lengthens_along_the_bone(self):
        self.assertVec(tail_at_length((0, 0, 0), (0, -0.5, 0), 2.0), (0, -2, 0))

    def test_diagonal(self):
        self.assertVec(tail_at_length((0, 0, 0), (3, 4, 0), 1.0), (0.6, 0.8, 0))

    def test_zero_length_bone_points_forward(self):
        self.assertVec(tail_at_length((1, 1, 1), (1, 1, 1), 1.0), (1, 2, 1))


class TestUprightTail(unittest.TestCase):
    """A bone whose children cancel out (the Raven's pelvis: hips at +/-0.71 m,
    Bip01_Pitch on its head) keeps its USD tail; when that is ~0 long too, it
    points up instead, so its widget lies flat and copies of it have size."""

    def test_usable_usd_bone_is_kept(self):
        self.assertIsNone(upright_tail((0, 0, 7), (0, 0.5, 7), [(0.7, 0, 7)]))

    def test_tiny_bone_points_up_as_far_as_its_farthest_child(self):
        tail = upright_tail((0, 0, 6.92), (0, 0.0001, 6.92), [(0.708, 0, 6.92), (0, 0, 6.92), (-0.708, 0, 6.92)])
        for got, want in zip(tail, (0, 0, 6.92 + 0.708)):
            self.assertAlmostEqual(got, want)

    def test_tiny_bone_without_children_gets_the_default_length(self):
        from io_cryengine_importer.utilities import UPRIGHT_LENGTH
        self.assertEqual(upright_tail((1, 2, 3), (1, 2, 3), []), (1, 2, 3 + UPRIGHT_LENGTH))

    def test_children_on_the_head_get_the_default_length(self):
        from io_cryengine_importer.utilities import UPRIGHT_LENGTH
        self.assertEqual(upright_tail((1, 2, 3), (1, 2, 3), [(1, 2, 3)]), (1, 2, 3 + UPRIGHT_LENGTH))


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


class TestMinimizeAngle(unittest.TestCase):
    @staticmethod
    def bowl(center):
        # Smallest at `center`, measured around the circle.
        return lambda a: abs(math.atan2(math.sin(a - center), math.cos(a - center)))

    def test_finds_minimum(self):
        self.assertAlmostEqual(minimize_angle(self.bowl(1.0)), 1.0, places=3)

    def test_finds_minimum_near_the_seam(self):
        best = minimize_angle(self.bowl(3.1))
        self.assertAlmostEqual(math.cos(best - 3.1), 1.0, places=5)

    def test_finds_narrow_minimum_between_coarse_samples(self):
        # A dip narrower than the 15 deg coarse step still has a slope to follow.
        error = lambda a: min(1.0, abs(a + 1.338) * 2)
        self.assertAlmostEqual(minimize_angle(error), -1.338, places=3)


class TestImportUsd(unittest.TestCase):
    def test_never_lets_blender_change_the_scene_frame_range(self):
        # Mech, part and prefab USDs are static (range 0-0); letting each import
        # set the scene range left playback stuck on frame 0.
        bpy_mock.ops.wm.usd_import.reset_mock()
        import_usd("adder.usda", import_meshes=True)
        bpy_mock.ops.wm.usd_import.assert_called_once_with(
            filepath="adder.usda", import_meshes=True, set_frame_range=False)


class TestAddIkSwitch(unittest.TestCase):
    def test_starts_on_animation(self):
        """Most users play the imported clips, so the switch starts at 0 (FK)."""
        from io_cryengine_importer.bones import IK_FK_PROP, add_ik_switch
        armature = MagicMock()
        armature.pose.bones = []
        add_ik_switch(armature)
        armature.__setitem__.assert_called_once_with(IK_FK_PROP, 0.0)

    def test_control_bones_show_only_while_ik_is_on(self):
        """At 0 (Animation) the control bones would do nothing, so hide them."""
        from io_cryengine_importer import constants
        from io_cryengine_importer.bones import IK_FK_PROP, add_ik_switch
        armature = MagicMock()
        armature.pose.bones = []
        control = armature.data.collections_all.get.return_value
        control.path_from_id.return_value = 'collections_all["Control Bones"].is_visible'
        add_ik_switch(armature)

        armature.data.collections_all.get.assert_called_once_with(constants.CONTROL_BONES_COLLECTION)
        control.path_from_id.assert_called_once_with("is_visible")
        armature.data.driver_add.assert_called_once_with('collections_all["Control Bones"].is_visible')
        driver = armature.data.driver_add.return_value.driver
        self.assertEqual(driver.type, 'SCRIPTED')
        var = driver.variables.new.return_value
        self.assertEqual(driver.expression, f"{var.name} > 0")
        self.assertIs(var.targets[0].id, armature)
        self.assertEqual(var.targets[0].data_path, f'["{IK_FK_PROP}"]')

    def test_no_control_bones_no_visibility_driver(self):
        from io_cryengine_importer.bones import add_ik_switch
        armature = MagicMock()
        armature.pose.bones = []
        armature.data.collections_all.get.return_value = None
        add_ik_switch(armature)
        armature.data.driver_add.assert_not_called()


class TestFindMechArmature(unittest.TestCase):
    """The Mech Rig panel works from any selected part of the mech, since at
    Animation (ik_fk 0) the armature has no visible bones to click."""

    class Obj(dict):
        def __init__(self, type_, parent=None, modifiers=(), rig=False):
            super().__init__()
            self.type, self.parent, self.modifiers = type_, parent, list(modifiers)
            if rig:
                from io_cryengine_importer.bones import IK_FK_PROP
                self[IK_FK_PROP] = 0.0

    @staticmethod
    def armature_modifier(obj):
        mod = MagicMock()
        mod.type, mod.object = 'ARMATURE', obj
        return mod

    def find(self, obj):
        from io_cryengine_importer.bones import find_mech_armature
        return find_mech_armature(obj)

    def test_the_armature_itself(self):
        rig = self.Obj('ARMATURE', rig=True)
        self.assertIs(self.find(rig), rig)

    def test_a_part_parented_to_it(self):
        rig = self.Obj('ARMATURE', rig=True)
        weapon = self.Obj('MESH', parent=self.Obj('EMPTY', parent=rig))
        self.assertIs(self.find(weapon), rig)

    def test_a_part_deformed_by_it(self):
        rig = self.Obj('ARMATURE', rig=True)
        self.assertIs(self.find(self.Obj('MESH', modifiers=[self.armature_modifier(rig)])), rig)

    def test_armatures_without_the_switch_and_unrelated_objects(self):
        plain = self.Obj('ARMATURE')
        self.assertIsNone(self.find(plain))
        self.assertIsNone(self.find(self.Obj('MESH', parent=plain, modifiers=[self.armature_modifier(plain)])))
        self.assertIsNone(self.find(self.Obj('MESH')))
        self.assertIsNone(self.find(None))


class TestRootBoneCollection(unittest.TestCase):
    """Bip01 (the root rose) stays visible in Animation mode, when Control
    Bones are hidden, so it gets a collection of its own."""

    def test_root_goes_only_into_its_own_visible_collection(self):
        from io_cryengine_importer import constants
        from io_cryengine_importer.bones import set_bone_collections
        armature = MagicMock()
        armature.mode = 'POSE'
        made = {}
        armature.data.collections.get.return_value = None
        armature.data.collections.new.side_effect = lambda name: made.setdefault(name, MagicMock(name=name))
        root, foot = MagicMock(), MagicMock()
        root.name, foot.name = constants.ROOT_NAME, 'Foot_IK.R'
        armature.pose.bones = [root, foot]

        set_bone_collections(armature)

        own = made[constants.ROOT_BONE_COLLECTION]
        own.assign.assert_called_once_with(root.bone)
        self.assertTrue(own.is_visible)
        for name in (constants.CONTROL_BONES_COLLECTION, constants.DEFORM_BONES_COLLECTION):
            self.assertNotIn(root.bone, [c.args[0] for c in made[name].assign.call_args_list])
        made[constants.CONTROL_BONES_COLLECTION].assign.assert_called_once_with(foot.bone)


if __name__ == "__main__":
    unittest.main()
