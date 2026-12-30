import math
import unittest
import tempfile
import os
import shutil
import sys
import unittest.mock
from unittest.mock import MagicMock

# Mock Blender modules so we can import animations without Blender
bpy_mock = MagicMock()
# Ensure bpy.types classes can be used as base classes without metaclass conflicts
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


class TestGetSkeletonNameFromChrparams(unittest.TestCase):
    def test_returns_filename_stem(self):
        from io_cryengine_importer.animations import get_skeleton_name_from_chrparams
        path = r"D:\depot\Game\Objects\characters\skeleton_player.chrparams"
        self.assertEqual(get_skeleton_name_from_chrparams(path), "skeleton_player")

    def test_handles_nested_path(self):
        from io_cryengine_importer.animations import get_skeleton_name_from_chrparams
        path = r"D:\depot\Game\Objects\chars\human\generic\skeleton_player_generic.chrparams"
        self.assertEqual(get_skeleton_name_from_chrparams(path), "skeleton_player_generic")


class TestParseChrparams(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.test_dir)

    def _write_xml(self, relative_path, content):
        full_path = os.path.join(self.test_dir, relative_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w") as f:
            f.write(content)
        return full_path

    def test_simple_chrparams_no_animations(self):
        """A chrparams with only IK_Definition and no AnimationList."""
        from io_cryengine_importer.animations import parse_chrparams
        path = self._write_xml("Objects/chars/skeleton.chrparams", """<?xml version="1.0" ?>
<Params>
    <IK_Definition/>
</Params>""")
        result = parse_chrparams(path, self.test_dir)
        self.assertEqual(result["filepath"], None)
        self.assertEqual(result["patterns"], [])

    def test_chrparams_with_filepath_and_patterns(self):
        """A chrparams with #filepath and wildcard patterns."""
        from io_cryengine_importer.animations import parse_chrparams
        path = self._write_xml("animations/human/player.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="#filepath" path="animations/human/male"/>
        <Animation name="*" path="*/*.caf"/>
        <Animation name="*" path="*/*.bspace"/>
    </AnimationList>
</Params>""")
        result = parse_chrparams(path, self.test_dir)
        self.assertEqual(result["filepath"], "animations/human/male")
        self.assertEqual(result["patterns"], ["*/*.caf", "*/*.bspace"])

    def test_chrparams_with_include(self):
        """A chrparams that $Includes another chrparams file."""
        from io_cryengine_importer.animations import parse_chrparams
        self._write_xml("animations/human/male/player.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="#filepath" path="animations/human/male"/>
        <Animation name="*" path="*/*.caf"/>
    </AnimationList>
</Params>""")
        root_path = self._write_xml("Objects/chars/skeleton.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="$AnimEventDatabase" path="animations/human/male/events.animevents"/>
        <Animation name="$Include" path="animations/human/male/player.chrparams"/>
        <Animation name="$facelib" path="Objects/chars/skeleton.fxl"/>
    </AnimationList>
</Params>""")
        result = parse_chrparams(root_path, self.test_dir)
        self.assertEqual(result["filepath"], "animations/human/male")
        self.assertEqual(result["patterns"], ["*/*.caf"])

    def test_include_missing_file_skipped_gracefully(self):
        """An $Include pointing to a nonexistent file should not crash."""
        from io_cryengine_importer.animations import parse_chrparams
        path = self._write_xml("Objects/chars/skeleton.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="$Include" path="animations/nonexistent.chrparams"/>
        <Animation name="#filepath" path="animations/human"/>
        <Animation name="*" path="*.caf"/>
    </AnimationList>
</Params>""")
        result = parse_chrparams(path, self.test_dir)
        self.assertEqual(result["filepath"], "animations/human")
        self.assertEqual(result["patterns"], ["*.caf"])

    def test_depth_limit_prevents_infinite_recursion(self):
        """Circular includes should be stopped by the depth limit."""
        from io_cryengine_importer.animations import parse_chrparams
        # File A includes File B, File B includes File A
        self._write_xml("a.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="$Include" path="b.chrparams"/>
    </AnimationList>
</Params>""")
        self._write_xml("b.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="$Include" path="a.chrparams"/>
    </AnimationList>
</Params>""")
        path_a = os.path.join(self.test_dir, "a.chrparams")
        # Should not raise, just stop recursing
        result = parse_chrparams(path_a, self.test_dir)
        self.assertIsInstance(result, dict)

    def test_special_names_are_skipped(self):
        """$AnimEventDatabase, $TracksDatabase, $facelib should not appear in patterns."""
        from io_cryengine_importer.animations import parse_chrparams
        path = self._write_xml("skeleton.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="$AnimEventDatabase" path="events.animevents"/>
        <Animation name="$TracksDatabase" path="animations/*.dba"/>
        <Animation name="$facelib" path="skeleton.fxl"/>
        <Animation name="*" path="*.caf"/>
    </AnimationList>
</Params>""")
        result = parse_chrparams(path, self.test_dir)
        self.assertEqual(result["patterns"], ["*.caf"])

    def test_multiple_includes_merged(self):
        """Multiple $Include directives should all be followed."""
        from io_cryengine_importer.animations import parse_chrparams
        self._write_xml("inc1.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="#filepath" path="animations/set1"/>
        <Animation name="*" path="*.caf"/>
    </AnimationList>
</Params>""")
        self._write_xml("inc2.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="*" path="*.bspace"/>
    </AnimationList>
</Params>""")
        root_path = self._write_xml("root.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="$Include" path="inc1.chrparams"/>
        <Animation name="$Include" path="inc2.chrparams"/>
    </AnimationList>
</Params>""")
        result = parse_chrparams(root_path, self.test_dir)
        self.assertEqual(result["filepath"], "animations/set1")
        self.assertIn("*.caf", result["patterns"])
        self.assertIn("*.bspace", result["patterns"])


class TestDiscoverAnimationsFromChrparams(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.test_dir)

    def _write_xml(self, relative_path, content):
        full_path = os.path.join(self.test_dir, relative_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w") as f:
            f.write(content)
        return full_path

    def _touch(self, relative_path):
        full_path = os.path.join(self.test_dir, relative_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w") as f:
            f.write("")
        return full_path

    def test_discovers_usda_files_in_skeleton_directory(self):
        """Should find animation USDs alongside the chrparams file."""
        from io_cryengine_importer.animations import discover_animations_from_chrparams
        chrparams = self._write_xml("Objects/chars/skeleton.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="$Include" path="animations/player.chrparams"/>
    </AnimationList>
</Params>""")
        self._write_xml("animations/player.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="#filepath" path="animations"/>
        <Animation name="*" path="*.caf"/>
    </AnimationList>
</Params>""")
        # Create USDA animation files alongside the chrparams
        skeleton_dir = os.path.dirname(chrparams)
        self._touch("Objects/chars/skeleton_anim_idle.usda")
        self._touch("Objects/chars/skeleton_anim_run.usda")
        self._touch("Objects/chars/skeleton.usda")  # Not an anim file

        files = discover_animations_from_chrparams(chrparams, self.test_dir, "skeleton")
        self.assertEqual(len(files), 2)
        basenames = [os.path.basename(f) for f in files]
        self.assertIn("skeleton_anim_idle.usda", basenames)
        self.assertIn("skeleton_anim_run.usda", basenames)

    def test_discovers_usda_in_resolved_animation_directory(self):
        """Should also search in the resolved #filepath directory."""
        from io_cryengine_importer.animations import discover_animations_from_chrparams
        chrparams = self._write_xml("Objects/chars/skeleton.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="#filepath" path="animations/human"/>
        <Animation name="*" path="*.caf"/>
    </AnimationList>
</Params>""")
        # Animations in the resolved filepath dir, not alongside chrparams
        self._touch("animations/human/skeleton_anim_walk.usda")
        self._touch("animations/human/skeleton_anim_jump.usda")

        files = discover_animations_from_chrparams(chrparams, self.test_dir, "skeleton")
        self.assertEqual(len(files), 2)

    def test_no_duplicates_when_same_directory(self):
        """Should not return duplicates if chrparams dir and filepath dir overlap."""
        from io_cryengine_importer.animations import discover_animations_from_chrparams
        chrparams = self._write_xml("animations/skeleton.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="#filepath" path="animations"/>
        <Animation name="*" path="*.caf"/>
    </AnimationList>
</Params>""")
        self._touch("animations/skeleton_anim_idle.usda")

        files = discover_animations_from_chrparams(chrparams, self.test_dir, "skeleton")
        self.assertEqual(len(files), 1)

    def test_returns_empty_when_no_animations_found(self):
        """Should return empty list when no matching USDA files exist."""
        from io_cryengine_importer.animations import discover_animations_from_chrparams
        chrparams = self._write_xml("Objects/chars/skeleton.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="#filepath" path="animations"/>
    </AnimationList>
</Params>""")
        files = discover_animations_from_chrparams(chrparams, self.test_dir, "skeleton")
        self.assertEqual(files, [])


class TestDiscoverAnimationFiles(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def _touch(self, *names):
        for n in names:
            open(os.path.join(self.dir, n), "w").close()
        return [os.path.join(self.dir, n) for n in names]

    def test_finds_clips_named_after_the_skeleton(self):
        from io_cryengine_importer.animations import discover_animation_files
        clips = self._touch("kingcrab_anim_stand.usda", "kingcrab_anim_walk_fwd.usda")
        self.assertEqual(discover_animation_files(self.dir, "kingcrab"), sorted(clips))

    def test_finds_clips_converted_with_keepext(self):
        # -keepext keeps the .chr's extension in its clips' names too.
        from io_cryengine_importer.animations import discover_animation_files
        clips = self._touch("kingcrab.chr_anim_stand.usda")
        self.assertEqual(discover_animation_files(self.dir, "kingcrab"), clips)

    def test_prefers_keepext_clips_over_older_ones(self):
        # Both sets after reconverting with -keepext: the newer names are the current conversion.
        from io_cryengine_importer.animations import discover_animation_files
        self._touch("kingcrab_anim_stand.usda")
        new = self._touch("kingcrab.chr_anim_stand.usda")
        self.assertEqual(discover_animation_files(self.dir, "kingcrab"), new)


class TestDiscoverAssetAnimations(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        # Structure: test_dir/Objects/chars/ is the asset dir
        # test_dir is the game root (parent of Objects)
        self.objects_dir = os.path.join(self.test_dir, "Objects", "chars")
        os.makedirs(self.objects_dir, exist_ok=True)
        self.imported = [MagicMock(name="the asset's objects")]

    def tearDown(self):
        shutil.rmtree(self.test_dir)

    def _write_file(self, relative_path, content=""):
        full_path = os.path.join(self.test_dir, relative_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w") as f:
            f.write(content)
        return full_path

    def test_discovers_via_chrparams(self):
        """Should find animations when chrparams exists alongside the asset."""
        from unittest.mock import patch
        from io_cryengine_importer.Cryengine_Importer import discover_asset_animations

        # Create the chrparams and animation files
        self._write_file("Objects/chars/skeleton.chrparams", """<?xml version="1.0" ?>
<Params>
    <AnimationList>
        <Animation name="#filepath" path="animations"/>
        <Animation name="*" path="*.caf"/>
    </AnimationList>
</Params>""")
        self._write_file("Objects/chars/skeleton_anim_idle.usda")
        self._write_file("Objects/chars/skeleton_anim_run.usda")
        asset_path = os.path.join(self.objects_dir, "skeleton.usda")
        self._write_file("Objects/chars/skeleton.usda")

        mock_armature = MagicMock()
        with patch("io_cryengine_importer.bones.find_armature_in_objects",
                   return_value=mock_armature) as find:
            anim_files, armature = discover_asset_animations(asset_path, self.imported)

        self.assertEqual(len(anim_files), 2)
        self.assertIs(armature, mock_armature)
        # The asset's own armature: searching the whole file found another model's
        find.assert_called_once_with(self.imported)

    def test_returns_empty_when_no_armature(self):
        """Should return empty list when no armature is found."""
        from unittest.mock import patch
        from io_cryengine_importer.Cryengine_Importer import discover_asset_animations

        self._write_file("Objects/chars/skeleton.chrparams", """<?xml version="1.0" ?>
<Params><AnimationList/></Params>""")
        asset_path = os.path.join(self.objects_dir, "skeleton.usda")
        self._write_file("Objects/chars/skeleton.usda")

        with patch("io_cryengine_importer.bones.find_armature_in_objects",
                   return_value=None):
            anim_files, armature = discover_asset_animations(asset_path, self.imported)

        self.assertEqual(anim_files, [])
        self.assertIsNone(armature)

    def test_returns_empty_when_no_cdf_or_chrparams(self):
        """Should return empty when neither CDF nor chrparams exists."""
        from unittest.mock import patch
        from io_cryengine_importer.Cryengine_Importer import discover_asset_animations

        asset_path = os.path.join(self.objects_dir, "skeleton.usda")
        self._write_file("Objects/chars/skeleton.usda")

        mock_armature = MagicMock()
        with patch("io_cryengine_importer.bones.find_armature_in_objects",
                   return_value=mock_armature):
            anim_files, armature = discover_asset_animations(asset_path, self.imported)

        self.assertEqual(anim_files, [])

    def test_discovers_the_models_own_clips(self):
        """A .cga with .anm clips has no .cdf or .chrparams: its clips are <model>_anim_*.usda beside it."""
        from unittest.mock import patch
        from io_cryengine_importer.Cryengine_Importer import discover_asset_animations

        asset_path = self._write_file("Objects/chars/drill.usda")
        opening = self._write_file("Objects/chars/drill_anim_opening.usda")
        rotation = self._write_file("Objects/chars/drill_anim_rotation.usda")
        self._write_file("Objects/chars/drill_base_anim_spin.usda")   # another model's

        with patch("io_cryengine_importer.bones.find_armature_in_objects", return_value=MagicMock()):
            anim_files, armature = discover_asset_animations(asset_path, self.imported)

        self.assertEqual([os.path.normpath(f) for f in anim_files], [os.path.normpath(opening), os.path.normpath(rotation)])


class TestClipName(unittest.TestCase):
    def test_is_the_file_name_without_the_model(self):
        from io_cryengine_importer.animations import clip_name
        self.assertEqual(clip_name(os.path.join("x", "drill_anim_opening.usda"), "drill"), "opening")
        self.assertEqual(clip_name("kingcrab.chr_anim_walk_fwd.usda", "kingcrab"), "walk_fwd")
        self.assertEqual(clip_name("skeleton_anim_idle.usda", "man"), "skeleton_anim_idle")  # another skeleton's

    def test_asset_name_is_the_model_without_its_extensions(self):
        from io_cryengine_importer.Cryengine_Importer import asset_name
        self.assertEqual(asset_name(os.path.join("x", "drill.usda")), "drill")
        self.assertEqual(asset_name("kingcrab.chr.usda"), "kingcrab")
        self.assertEqual(asset_name("body.skin.usda"), "body")


class TestRetargetKeys(unittest.TestCase):
    """Animation keys are relative to the animation skeleton's rest pose; the
    mech skeleton has the same joint positions but re-aimed/un-rolled bones.
    c is the per-bone rest offset (anim_rest^-1 @ mech_rest) as (w, x, y, z)."""
    IDENTITY = (1.0, 0.0, 0.0, 0.0)
    H = 0.7071067811865476  # cos/sin of 45 degrees
    Z90 = (H, 0.0, 0.0, H)  # 90 degrees about +Z
    X90 = (H, H, 0.0, 0.0)  # 90 degrees about +X

    def assertTupleAlmostEqual(self, a, b):
        self.assertEqual(len(a), len(b))
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y)

    def test_identity_offset_leaves_rotation_unchanged(self):
        from io_cryengine_importer.animations import retarget_rotation
        self.assertTupleAlmostEqual(retarget_rotation(self.IDENTITY, self.X90), self.X90)

    def test_rest_pose_stays_rest_pose(self):
        from io_cryengine_importer.animations import retarget_rotation
        self.assertTupleAlmostEqual(retarget_rotation(self.Z90, self.IDENTITY), self.IDENTITY)

    def test_rotation_axis_is_moved_into_mech_bone_space(self):
        # c^-1 turns +X into -Y, so 90 deg about X becomes 90 deg about -Y.
        from io_cryengine_importer.animations import retarget_rotation
        self.assertTupleAlmostEqual(retarget_rotation(self.Z90, self.X90), (self.H, 0.0, -self.H, 0.0))

    def test_identity_offset_leaves_location_unchanged(self):
        from io_cryengine_importer.animations import retarget_location
        self.assertTupleAlmostEqual(retarget_location(self.IDENTITY, (1.0, 2.0, 3.0)), (1.0, 2.0, 3.0))

    def test_location_is_moved_into_mech_bone_space(self):
        from io_cryengine_importer.animations import retarget_location
        self.assertTupleAlmostEqual(retarget_location(self.Z90, (1.0, 0.0, 5.0)), (0.0, -1.0, 5.0))


class TestFilterAnimationFiles(unittest.TestCase):
    FILES = [r"D:\body\adder_anim_walk_fwd.usda", r"D:\body\adder_anim_run_fwd.usda",
             r"D:\body\adder_anim_Walk_Bwd.usda"]

    def filter(self, pattern):
        from io_cryengine_importer.animations import filter_animation_files
        return filter_animation_files(self.FILES, pattern)

    def test_empty_or_star_keeps_everything(self):
        self.assertEqual(self.filter(""), self.FILES)
        self.assertEqual(self.filter("*"), self.FILES)

    def test_plain_text_matches_anywhere_case_insensitive(self):
        self.assertEqual(self.filter("walk"), [self.FILES[0], self.FILES[2]])

    def test_wildcards_are_used_as_given(self):
        self.assertEqual(self.filter("*run*"), [self.FILES[1]])
        self.assertEqual(self.filter("run"), [self.FILES[1]])

    def test_matches_file_name_not_directory(self):
        self.assertEqual(self.filter("body"), [])


class TestGetUsdFps(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.test_dir)

    def _usda(self, metadata):
        path = os.path.join(self.test_dir, "clip.usda")
        with open(path, "w") as f:
            f.write('#usda 1.0\n(\n' + metadata + ')\n\ndef Xform "root"\n{\n}\n')
        return path

    def fps(self, metadata):
        from io_cryengine_importer.animations import get_usd_fps
        return get_usd_fps(self._usda(metadata))

    def test_reads_time_codes_per_second(self):
        self.assertEqual(self.fps("    framesPerSecond = 24\n    timeCodesPerSecond = 30\n"), 30.0)

    def test_falls_back_to_frames_per_second(self):
        self.assertEqual(self.fps("    framesPerSecond = 25\n"), 25.0)

    def test_none_when_unspecified(self):
        self.assertIsNone(self.fps("    upAxis = \"Z\"\n"))

    def test_ignores_values_after_the_header(self):
        path = self._usda("    upAxis = \"Z\"\n")
        with open(path, "a") as f:
            f.write('def "x" { double timeCodesPerSecond = 60 }\n')
        from io_cryengine_importer.animations import get_usd_fps
        self.assertIsNone(get_usd_fps(path))

    def test_none_for_missing_file(self):
        from io_cryengine_importer.animations import get_usd_fps
        self.assertIsNone(get_usd_fps(os.path.join(self.test_dir, "missing.usda")))


class TestApplyUsdFps(unittest.TestCase):
    def apply(self, fps):
        from io_cryengine_importer import animations
        scene = MagicMock()
        scene.render.fps, scene.render.fps_base = 24, 1.0
        with unittest.mock.patch.object(animations, "get_usd_fps", return_value=fps):
            animations.apply_usd_fps(scene, "adder.usda")
        return scene.render

    def test_sets_whole_frame_rate(self):
        render = self.apply(30.0)
        self.assertEqual((render.fps, render.fps_base), (30, 1.0))

    def test_fractional_rate_uses_fps_base(self):
        render = self.apply(29.97)
        self.assertEqual(render.fps, 30)
        self.assertAlmostEqual(render.fps / render.fps_base, 29.97)

    def test_leaves_scene_alone_when_unknown(self):
        render = self.apply(None)
        self.assertEqual((render.fps, render.fps_base), (24, 1.0))


class TestMeasureRootMotion(unittest.TestCase):
    """Ground distance and speed, and net (x, y, z) travel, from root
    positions in armature space."""

    def test_straight_walk(self):
        from io_cryengine_importer.animations import measure_root_motion
        m = measure_root_motion([(0, 0, 0), (0, 4, 0), (0, 8, 0)], 2.0)
        self.assertAlmostEqual(m["distance"], 8)
        self.assertAlmostEqual(m["speed"], 4)
        self.assertEqual(m["travel"], (0, 8, 0))

    def test_ignores_vertical_bob(self):
        from io_cryengine_importer.animations import measure_root_motion
        m = measure_root_motion([(0, 0, 0), (0, 4, 1), (0, 8, 0)], 2.0)
        self.assertAlmostEqual(m["distance"], 8)

    def test_climb_is_kept_in_travel(self):
        from io_cryengine_importer.animations import measure_root_motion
        m = measure_root_motion([(0, 0, 0), (0, 0, 6), (0, 0, 12.7)], 1.0)
        self.assertEqual(m["travel"], (0, 0, 12.7))
        self.assertEqual(m["distance"], 0)

    def test_curved_path_sums_segments(self):
        from io_cryengine_importer.animations import measure_root_motion
        m = measure_root_motion([(0, 0, 0), (1, 0, 0), (1, 1, 0)], 1.0)
        self.assertAlmostEqual(m["distance"], 2)
        self.assertEqual(m["travel"], (1, 1, 0))

    def test_standing_clip_is_zero(self):
        from io_cryengine_importer.animations import measure_root_motion
        m = measure_root_motion([(0, 0, 3)] * 4, 1.0)
        self.assertEqual((m["distance"], m["speed"], m["travel"]), (0, 0, (0, 0, 0)))

    def test_no_keys_or_no_duration(self):
        from io_cryengine_importer.animations import measure_root_motion
        self.assertEqual(measure_root_motion([], 1.0)["travel"], (0, 0, 0))
        self.assertEqual(measure_root_motion([(0, 0, 0), (0, 1, 0)], 0)["speed"], 0)


def _yaw(degrees):
    import math
    h = math.radians(degrees) / 2
    return (math.cos(h), 0.0, 0.0, math.sin(h))


class TestMeasureRootTurn(unittest.TestCase):
    """Net turn about the vertical axis (radians, counter-clockwise positive)
    from root rotations in armature space (w, x, y, z)."""

    def test_left_and_right_turns(self):
        import math
        from io_cryengine_importer.animations import measure_root_turn
        self.assertAlmostEqual(measure_root_turn([_yaw(a) for a in (0, 30, 68)]), math.radians(68))
        self.assertAlmostEqual(measure_root_turn([_yaw(a) for a in (0, -30, -68)]), math.radians(-68))

    def test_no_turn(self):
        from io_cryengine_importer.animations import measure_root_turn
        self.assertEqual(measure_root_turn([_yaw(0)] * 3), 0)
        self.assertEqual(measure_root_turn([]), 0)

    def test_turn_past_half_a_circle_adds_up(self):
        import math
        from io_cryengine_importer.animations import measure_root_turn
        self.assertAlmostEqual(measure_root_turn([_yaw(a) for a in (0, 90, 170, 190, 270)]),
                               math.radians(270))


class TestIsAdditiveClip(unittest.TestCase):
    def test_additive_names(self):
        from io_cryengine_importer.animations import is_additive_clip
        self.assertTrue(is_additive_clip("adder_anim_additive_hit_react_front"))
        self.assertTrue(is_additive_clip("Raven_Anim_Additive_Recoil.001"))
        self.assertFalse(is_additive_clip("adder_anim_walk_fwd"))


class TestHoldKeys(unittest.TestCase):
    """In Place holds the root at its first key (keeping, e.g., the walk
    clips' constant -90 deg Bip01 offset) instead of snapping it to rest."""

    class Key:
        def __init__(self, frame, value):
            self.co = [frame, value]
            self.handle_left = [frame - 1, value - 0.5]
            self.handle_right = [frame + 1, value + 0.5]

    def test_every_key_and_handle_takes_the_first_value(self):
        from io_cryengine_importer.animations import hold_keys
        w = [self.Key(f, v) for f, v in [(0, 0.7), (5, 0.9), (10, 1.0)]]
        z = [self.Key(f, v) for f, v in [(0, -0.7), (5, -0.4), (10, 0.0)]]
        curves = [MagicMock(), MagicMock()]
        hold_keys(curves, list(zip(w, z)))
        for comp, first in ((w, 0.7), (z, -0.7)):
            for k in comp:
                self.assertEqual(
                    (k.co[1], k.handle_left[1], k.handle_right[1]), (first, first, first))
        self.assertEqual([k.co[0] for k in w], [0, 5, 10])  # frames untouched
        for fc in curves:
            fc.update.assert_called_once()


class TestOrientTravels(unittest.TestCase):
    """Turn every clip's travel so the mech's walk_fwd goes +Y (the Raven's
    source clips travel along -X). Height is unchanged."""

    def assertVec(self, a, b):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, places=5)

    def test_turns_all_clips_by_the_walk_fwd_correction(self):
        from io_cryengine_importer.animations import orient_travels
        out = orient_travels({"raven_anim_walk_fwd": (-8, 0, 0),
                              "raven_anim_walk_bwd": (8, 0, 0),
                              "raven_anim_stand_to_walk_fwd": (-2, 0, 1)})
        self.assertVec(out["raven_anim_walk_fwd"], (0, 8, 0))
        self.assertVec(out["raven_anim_walk_bwd"], (0, -8, 0))
        self.assertVec(out["raven_anim_stand_to_walk_fwd"], (0, 2, 1))

    def test_already_forward_is_unchanged(self):
        from io_cryengine_importer.animations import orient_travels
        out = orient_travels({"adder_anim_walk_fwd": (0, 8, 0), "adder_anim_walk_bwd": (0, -8, 0)})
        self.assertVec(out["adder_anim_walk_bwd"], (0, -8, 0))

    def test_no_walk_fwd_or_standing_walk_fwd_leaves_travels_alone(self):
        from io_cryengine_importer.animations import orient_travels
        self.assertEqual(orient_travels({"x_anim_run_fwd": (-8, 0, 0)}), {"x_anim_run_fwd": (-8, 0, 0)})
        self.assertEqual(orient_travels({"x_anim_walk_fwd": (0, 0, 2), "x_anim_run_fwd": (-8, 0, 0)})["x_anim_run_fwd"], (-8, 0, 0))

    def test_reimported_walk_fwd_still_counts(self):
        from io_cryengine_importer.animations import orient_travels
        self.assertVec(orient_travels({"walk_fwd": (-8, 0, 0)})["walk_fwd"], (0, 8, 0))  # Asset import's names
        out = orient_travels({"raven_anim_walk_fwd.001": (-8, 0, 0)})
        self.assertVec(out["raven_anim_walk_fwd.001"], (0, 8, 0))


class TestPlantedFootTravel(unittest.TestCase):
    """With the root held, a planted foot slides backward under the body;
    the opposite of that slide is the way the clip walks."""

    def travel(self, left, right):
        from io_cryengine_importer.animations import planted_foot_travel
        return planted_foot_travel(left, right)

    def test_planted_feet_sliding_back_mean_walking_forward(self):
        # Left planted sliding -Y while right swings +Y, then they swap.
        left = [(0, 0, 0), (0, -1, 0), (0, -2, 0), (0, 0, 1), (0, 2, 1)]
        right = [(0, -2, 1), (0, 0, 1), (0, 2, 1), (0, 1, 0), (0, 0, 0)]
        x, y = self.travel(left, right)
        self.assertAlmostEqual(x, 0)
        self.assertAlmostEqual(y, 3)  # two left steps and one right step

    def test_swinging_foot_is_ignored(self):
        left = [(0, 0, 0), (0, 0, 0), (0, 0, 0)]
        right = [(5, 0, 1), (0, 9, 2), (-3, 1, 1)]
        self.assertEqual(self.travel(left, right), (0, 0))

    def test_sideways_slide(self):
        left = [(0, 0, 0), (1, 0, 0), (2, 0, 0)]
        right = [(0, 0, 1)] * 3
        self.assertEqual(self.travel(left, right), (-2, 0))

    def test_too_few_frames(self):
        self.assertEqual(self.travel([], []), (0, 0))
        self.assertEqual(self.travel([(0, 0, 0)], [(0, 0, 1)]), (0, 0))


class TestPickTravel(unittest.TestCase):
    """Root keys and the converter's start/end positions differ by the clip's
    start rotation, and either can be the sideways one (Raven: root keys,
    Adder: metadata). The feet decide which."""

    RAVEN_START = (math.cos(math.radians(-88.3) / 2), 0, 0, math.sin(math.radians(-88.3) / 2))
    ADDER_START = (math.cos(math.radians(-90) / 2), 0, 0, math.sin(math.radians(-90) / 2))

    def pick(self, travel, start, feet):
        from io_cryengine_importer.animations import pick_travel
        return pick_travel(travel, start, feet)

    def test_raven_root_keys_are_turned_onto_the_feet(self):
        x, y, z = self.pick((-8.3, 0.25, 0), self.RAVEN_START, (0, 8.2))
        self.assertLess(abs(x), 0.5)
        self.assertAlmostEqual(math.hypot(x, y), math.hypot(-8.3, 0.25), places=5)
        self.assertGreater(y, 8)

    def test_raven_walking_backward(self):
        x, y, _ = self.pick((8.3, -0.25, 0), self.RAVEN_START, (0, -8.2))
        self.assertLess(abs(x), 0.5)
        self.assertLess(y, -8)

    def test_adder_root_keys_already_agree_with_the_feet(self):
        self.assertEqual(self.pick((0, 8.4, 0), self.ADDER_START, (0, 7.8)), (0, 8.4, 0))

    def test_height_is_kept(self):
        self.assertAlmostEqual(self.pick((-9, 0, 2.5), self.RAVEN_START, (0, 7))[2], 2.5)

    def test_unchanged_without_start_rotation(self):
        self.assertEqual(self.pick((-8, 0, 0), None, (0, 8)), (-8, 0, 0))

    def test_unchanged_when_the_feet_barely_move(self):
        self.assertEqual(self.pick((-8, 0, 0), self.RAVEN_START, (0, 0.1)), (-8, 0, 0))


class TestGetUsdStartRotation(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.test_dir)

    def read(self, body):
        from io_cryengine_importer.animations import get_usd_start_rotation
        path = os.path.join(self.test_dir, "clip.usda")
        with open(path, "w") as f:
            f.write(body)
        return get_usd_start_rotation(path)

    def test_reads_the_quaternion(self):
        q = self.read('def SkelAnimation "walk"\n{\n'
                      '    uniform quatf cryengine:startRotation = (0.71746814, 3.8E-05, -3.6E-05, -0.6965913)\n}\n')
        self.assertEqual(q, (0.71746814, 3.8E-05, -3.6E-05, -0.6965913))

    def test_none_when_absent(self):
        self.assertIsNone(self.read('def SkelAnimation "walk"\n{\n}\n'))

    def test_none_for_missing_file(self):
        from io_cryengine_importer.animations import get_usd_start_rotation
        self.assertIsNone(get_usd_start_rotation(os.path.join(self.test_dir, "missing.usda")))


class TestGetUsdAdditive(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.test_dir)

    def write(self, name, body):
        path = os.path.join(self.test_dir, name)
        with open(path, "w") as f:
            f.write(body)
        return path

    def test_reads_the_flag(self):
        from io_cryengine_importer.animations import get_usd_additive
        self.assertTrue(get_usd_additive(self.write("a.usda", "    uniform bool cryengine:additive = 1\n")))
        self.assertFalse(get_usd_additive(self.write("b.usda", "    uniform bool cryengine:additive = 0\n")))

    def test_none_when_absent_or_missing(self):
        from io_cryengine_importer.animations import get_usd_additive
        self.assertIsNone(get_usd_additive(self.write("a.usda", 'def SkelAnimation "walk"\n{\n}\n')))
        self.assertIsNone(get_usd_additive(os.path.join(self.test_dir, "missing.usda")))

    def test_flag_wins_over_the_name(self):
        from io_cryengine_importer.animations import clip_is_additive
        self.assertTrue(clip_is_additive(self.write("x_anim_recoil.usda", "uniform bool cryengine:additive = 1\n")))
        self.assertFalse(clip_is_additive(self.write("x_anim_additive_hit.usda", "uniform bool cryengine:additive = 0\n")))

    def test_name_decides_without_a_flag(self):
        from io_cryengine_importer.animations import clip_is_additive
        self.assertTrue(clip_is_additive(self.write("x_anim_additive_hit.usda", "\n")))
        self.assertFalse(clip_is_additive(self.write("x_anim_walk_fwd.usda", "\n")))


class TestWalkFwdFallback(unittest.TestCase):
    """Files from before converter 2.1.0 have no start rotation, so the mech's
    walk_fwd still decides; newer files were already oriented per clip."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.test_dir)

    def orient(self, with_start_rotation):
        from io_cryengine_importer.animations import orient_root_travel
        path = os.path.join(self.test_dir, "raven_anim_walk_fwd.usda")
        with open(path, "w") as f:
            f.write("uniform quatf cryengine:startRotation = (1, 0, 0, 0)\n" if with_start_rotation else "\n")
        walk = {"root_travel": (-8.0, 0.0, 0.0)}
        action = MagicMock()
        action.name = "raven_anim_walk_fwd"
        action.__contains__.side_effect = walk.__contains__
        action.__getitem__.side_effect = walk.__getitem__
        action.__setitem__.side_effect = walk.__setitem__
        orient_root_travel([action], [path])
        return walk["root_travel"]

    def test_old_files_use_walk_fwd(self):
        x, y, _ = self.orient(False)
        self.assertAlmostEqual(x, 0)
        self.assertAlmostEqual(y, 8)

    def test_new_files_are_left_as_picked(self):
        self.assertEqual(self.orient(True), (-8.0, 0.0, 0.0))


class TestDistanceByFrame(unittest.TestCase):
    """How far a mech has travelled by each frame, from its NLA tracks (bottom
    to top): Replace strips set the speed from their clip's root_distance;
    overlays and clips without root motion don't."""

    WALK = dict(distance=8.34, length=60)  # raven walk_fwd: 8.34 m per 60-frame cycle
    RUN = dict(distance=27.0, length=30)

    def strip(self, start, end, clip, scale=1.0, blend_in=0.0, blend_out=0.0, blend_type="REPLACE"):
        from io_cryengine_importer.animations import Strip
        return Strip(start=start, end=end, distance=clip["distance"], length=clip["length"],
                     scale=scale, blend_in=blend_in, blend_out=blend_out, blend_type=blend_type)

    def dist(self, tracks, first=1, last=200):
        from io_cryengine_importer.animations import distance_by_frame
        d = distance_by_frame(tracks, first, last)
        self.assertEqual(len(d), last - first + 1)
        return lambda frame: d[frame - first]

    def test_repeated_walk_then_hold(self):
        d = self.dist([[self.strip(1, 121, self.WALK)]])
        self.assertAlmostEqual(d(1), 0)
        self.assertAlmostEqual(d(61), 8.34)
        self.assertAlmostEqual(d(121), 16.68)
        self.assertAlmostEqual(d(200), 16.68)

    def test_slowed_strip_covers_one_cycle_over_its_length(self):
        d = self.dist([[self.strip(1, 121, self.WALK, scale=2.0)]])
        self.assertAlmostEqual(d(121), 8.34)

    def test_gap_between_strips_stands_still(self):
        d = self.dist([[self.strip(1, 61, self.WALK), self.strip(81, 141, self.WALK)]])
        self.assertAlmostEqual(d(81), 8.34)
        self.assertAlmostEqual(d(141), 16.68)

    def test_walk_then_run(self):
        d = self.dist([[self.strip(1, 61, self.WALK), self.strip(61, 91, self.RUN)]])
        self.assertAlmostEqual(d(91), 8.34 + 27.0)

    def test_blend_in_eases_from_the_speed_below(self):
        walk, run = 8.34 / 60, 27.0 / 30
        d = self.dist([[self.strip(1, 200, self.WALK)], [self.strip(51, 200, self.RUN, blend_in=10)]])
        # frames 51-61 average half-way between the two speeds
        self.assertAlmostEqual(d(61), 60 * walk + 10 * (run - walk) * 0.5)
        self.assertAlmostEqual(d(71) - d(61), 10 * run)

    def test_blend_out_eases_back(self):
        walk, run = 8.34 / 60, 27.0 / 30
        d = self.dist([[self.strip(1, 200, self.WALK)], [self.strip(1, 61, self.RUN, blend_out=10)]])
        self.assertAlmostEqual(d(61) - d(51), 10 * walk + 10 * (run - walk) * 0.5)

    def test_standing_clip_on_top_stops_the_mech(self):
        stand = dict(distance=0.0, length=45)
        d = self.dist([[self.strip(1, 200, self.WALK)], [self.strip(61, 106, stand)]])
        self.assertAlmostEqual(d(106), d(61))

    def test_overlays_and_clips_without_root_motion_change_nothing(self):
        hit = dict(distance=None, length=29)
        d = self.dist([[self.strip(1, 121, self.WALK)],
                       [self.strip(30, 59, hit)],
                       [self.strip(60, 90, self.RUN, blend_type="COMBINE")]])
        self.assertAlmostEqual(d(121), 16.68)

    def test_no_tracks(self):
        self.assertEqual(self.dist([], 1, 3)(3), 0)


class TestStripsFromNla(unittest.TestCase):
    """Blender NLA tracks -> Strip lists for distance_by_frame."""

    class Action(dict):
        def __init__(self, frame_range, **props):
            super().__init__(**props)
            self.frame_range = frame_range

    def nla_strip(self, action, start, end, mute=False, scale=1.0, blend_type='REPLACE'):
        from types import SimpleNamespace
        return SimpleNamespace(action=action, frame_start=start, frame_end=end, mute=mute, scale=scale,
                               blend_in=2.0, blend_out=3.0, blend_type=blend_type)

    def convert(self, tracks):
        from types import SimpleNamespace
        from io_cryengine_importer.animations import strips_from_nla
        return strips_from_nla([SimpleNamespace(mute=m, strips=s) for m, s in tracks])

    def test_strip_fields(self):
        walk = self.Action((0.0, 60.0), root_distance=8.34)
        (track,) = self.convert([(False, [self.nla_strip(walk, 1.0, 121.0, scale=1.5, blend_type='COMBINE')])])
        s = track[0]
        self.assertEqual((s.start, s.end, s.distance, s.length, s.scale, s.blend_in, s.blend_out, s.blend_type),
                         (1.0, 121.0, 8.34, 60.0, 1.5, 2.0, 3.0, 'COMBINE'))

    def test_clip_without_root_motion_has_no_distance(self):
        hit = self.Action((0.0, 29.0))
        (track,) = self.convert([(False, [self.nla_strip(hit, 1.0, 30.0)])])
        self.assertIsNone(track[0].distance)

    def test_muted_tracks_strips_and_empty_strips_are_skipped(self):
        walk = self.Action((0.0, 60.0), root_distance=8.34)
        tracks = self.convert([(True, [self.nla_strip(walk, 1.0, 61.0)]),
                               (False, [self.nla_strip(walk, 1.0, 61.0, mute=True),
                                        self.nla_strip(None, 61.0, 90.0),
                                        self.nla_strip(walk, 90.0, 150.0)])])
        self.assertEqual([[s.start for s in t] for t in tracks], [[90.0]])


if __name__ == "__main__":
    unittest.main()
