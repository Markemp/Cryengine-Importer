import io
import os
import sys
import tempfile
import unittest
import zipfile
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

SONG = "cin_s1950t_kejkliri__michaldavid_song"
# A cutscene layer as KCD2's level.pak holds it (layers/<cutscene>_<guid>.xml), cut down from the bards' song
SONG_LAYER = f"""<Objects>
  <Entity Name="cin_s1950t_david" Pos="1644.791,2157.361,35.35739" Rotate="0.7071068,0,0,0.7071068"
          EntityClass="AnimChar" EntityGuid="8ff93a5e-66d3-11eb">
    <Properties><Body guidBodyPresetId="435f6426-88cc-d2bc-9707-baa8e9d1e498"/></Properties>
  </Entity>
  <Entity Name="cin_s1950t_cam_01" Pos="1644.888,2158.657,40.70501" Rotate="0.8253886,0.0711187,-0.5497967,-0.1067678"
          EntityClass="CameraSource" EntityGuid="8c88a4b0-66d3-11eb">
    <CameraProxy Fov="0.2443461" NearZ="0.25" FarZ="1024"/>
  </Entity>
  <Entity Name="cin_s1950t_kejkliri__michaldavid_song" EntityClass="SequenceObject" EntityGuid="1">
    <Sequence Name="{SONG}" StartTime="0" EndTime="133.7333">
      <Nodes>
        <Node Id="1" Type="Director" Name="Director">
          <Track paramType="Camera"><Key time="0" node="cin_s1950t_cam_01"/><Key time="11.36667" node="cin_s1950t_cam_01"/></Track>
        </Node>
        <Node Id="48" Type="Group" Name="cameras"/>
        <Node Id="2" Type="Camera" Name="cin_s1950t_cam_01" ParentNode="48" EntityGUID="8c88a4b0-66d3-11eb" FOV="14">
          <Track paramType="FOV"><Key time="0" value="0,14"/><Key time="9.07344" value="9.07344,21"/></Track>
          <Track paramType="Position"/>
          <Track paramType="Animation"><Key time="0" anim="csshake_fk_standing_001" length="39.73333" speed="0.2"/></Track>
        </Node>
        <Node Id="47" Type="Entity" Name="cin_s1950t_david" ParentNode="49" EntityGUID="8ff93a5e-66d3-11eb">
          <Track paramType="Position"/>
          <Track paramType="Animation">
            <Key time="0" anim="{SONG}_cin_s1950t_david" length="133.7" end="11.33333"/>
            <Key time="11.36667" anim="{SONG}_cin_s1950t_david" length="133.7" end="14.1" start="11.36667" speed="0.965"/>
            <Key time="20" anim="relaxed_both_idle_applause_sad_03" length="2.5" loop="1"/>
            <Key time="31.64"/>
          </Track>
        </Node>
        <Node Id="50" Type="Entity" Name="cin_s1950t_extra" EntityGUID="no-such-entity">
          <Track paramType="Animation"><Key time="0" anim="waiting_stand_02_var7" length="3"/></Track>
        </Node>
      </Nodes>
    </Sequence>
  </Entity>
</Objects>"""


def write_level_pak(folder, layers):
    """A level.pak holding these layers ({file name under layers/: XML text}) and a mission file."""
    path = os.path.join(folder, "level.pak")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mission_mission0.xml", "<Mission/>")
        for name, text in layers.items():
            z.writestr(f"layers/{name}", text)
    return path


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

    def test_the_director_cuts_between_cameras(self):
        self.assertEqual(((0.0, "cin_s1950t_cam_01"), (11.36667, "cin_s1950t_cam_01")), self.song().cuts)

    def test_a_cutscene_the_level_does_not_have_is_none(self):
        self.assertIsNone(read_cutscene(self.pak, "cin_nothing"))


if __name__ == "__main__":
    unittest.main()
