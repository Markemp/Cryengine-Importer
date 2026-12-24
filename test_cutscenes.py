import sys
import tempfile
import unittest
from unittest.mock import MagicMock

# Mock Blender modules so the package imports without Blender
bpy_mock = MagicMock()
bpy_mock.types.Operator = type("Operator", (), {})
bpy_mock.types.Panel = type("Panel", (), {})
bpy_mock.types.PropertyGroup = type("PropertyGroup", (), {})
bpy_mock.types.AddonPreferences = type("AddonPreferences", (), {})
bpy_mock.types.UIList = type("UIList", (), {})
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

from io_cryengine_importer.cutscenes import ClipKey, cutscene_names, read_cutscene

from cutscene_fixtures import SONG, SONG_LAYER, write_level_pak


class CutsceneTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.pak = write_level_pak(self.folder, {
            f"{SONG}_04b7910f-c970-11e9-a74f-fcaa140428b5.xml": SONG_LAYER,
            "beznecinnosti_2b3eaad2.xml": "<Objects/>",  # Not a cutscene layer
        })

    def song(self):
        return read_cutscene(self.pak, SONG)

    def test_a_level_lists_its_cutscenes(self):
        self.assertEqual([SONG], cutscene_names(self.pak))

    def test_a_cutscene_has_its_length(self):
        self.assertEqual((SONG, 133.7333), (self.song().name, self.song().length))

    def test_an_actor_is_its_placed_character_with_its_soul(self):
        [david] = self.song().actors
        self.assertEqual(("cin_s1950t_david", "435f6426-88cc-d2bc-9707-baa8e9d1e498"), (david.name, david.soul))
        self.assertEqual(((1644.791, 2157.361, 35.35739), (0.7071068, 0, 0, 0.7071068)), (david.position, david.rotation))

    def test_an_actors_clip_keys_play_pieces_of_clips_at_their_times(self):
        [david] = self.song().actors
        clip = f"{SONG}_cin_s1950t_david"
        self.assertEqual([ClipKey(0.0, clip, 0.0, 11.33333, 1.0, False),
                          ClipKey(11.36667, clip, 11.36667, 14.1, 0.965, False),
                          ClipKey(20.0, "relaxed_both_idle_applause_sad_03", 0.0, 2.5, 1.0, True),
                          ClipKey(31.64, None, 0.0, 0.0, 1.0, False)],  # Stops the looping clip
                         list(david.keys))

    def test_a_camera_has_its_placement_and_field_of_view_keys(self):
        [camera] = self.song().cameras
        self.assertEqual(("cin_s1950t_cam_01", (1644.888, 2158.657, 40.70501), 14.0),
                         (camera.name, camera.position, camera.fov))
        self.assertEqual(((0.0, 14.0), (9.07344, 21.0)), camera.fov_keys)

    def test_a_camera_moves_by_its_keys_each_axis_on_its_own(self):
        [camera] = self.song().cameras
        self.assertEqual((((0.0, 1644.5), (11.96667, 1644.6)), ((0.0, 2162.652),), ()), camera.position_keys)
        self.assertEqual((((0.0, -14.74108),), (), ()), camera.rotation_keys)  # Euler degrees, XYZ

    def test_an_actor_without_keys_stays_put(self):
        [david] = self.song().actors
        self.assertEqual(((), (), ()), david.position_keys)
        self.assertEqual(((), (), ()), david.rotation_keys)

    def test_the_director_cuts_between_cameras(self):
        self.assertEqual(((0.0, "cin_s1950t_cam_01"), (11.36667, "cin_s1950t_cam_01")), self.song().cuts)

    def test_a_cutscene_the_level_does_not_have_is_none(self):
        self.assertIsNone(read_cutscene(self.pak, "cin_nothing"))


if __name__ == "__main__":
    unittest.main()
