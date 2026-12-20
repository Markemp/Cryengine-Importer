"""Fixtures for KCD2 cutscenes: a level.pak with cutscene layers (no bpy, no mocks: Blender tests use it too)."""

import os
import zipfile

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
          <Track paramType="Position">
            <NewSubTrack defaultValue="0,1644.888"><Key time="0" value="0,1644.5"/><Key time="11.96667" value="11.96667,1644.6"/></NewSubTrack>
            <NewSubTrack defaultValue="0,2158.657"><Key time="0" value="0,2162.652"/></NewSubTrack>
            <NewSubTrack defaultValue="0,40.70501"/>
          </Track>
          <Track paramType="Rotation">
            <NewSubTrack defaultValue="0,31.3561"><Key time="0" value="0,-14.74108"/></NewSubTrack>
            <NewSubTrack defaultValue="0,-63.17709"/><NewSubTrack defaultValue="0,-34.32601"/>
          </Track>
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


INTRO = "cin_intro"
# A cutscene for test_characters_blender's man (his .chrparams takes Animations/man/cinematics/cin_intro/*.caf):
# he stands at (100, 200, 5) turned 90 degrees, walks to x 102 playing his clip in two pieces, and one camera
# films him, rising from z 6 to 8 and turning from y to x
INTRO_LAYER = f"""<Objects>
  <Entity Name="cin_intro_man" Pos="100,200,5" Rotate="0.7071068,0,0,0.7071068" EntityClass="AnimChar" EntityGuid="man">
    <Properties><Body guidBodyPresetId="soul-of-the-man"/></Properties>
  </Entity>
  <Entity Name="cin_intro_cam" Pos="100,190,6" Rotate="1,0,0,0" EntityClass="CameraSource" EntityGuid="cam"/>
  <Entity Name="cin_intro" EntityClass="SequenceObject" EntityGuid="seq">
    <Sequence Name="{INTRO}" StartTime="0" EndTime="4">
      <Nodes>
        <Node Id="1" Type="Director" Name="Director">
          <Track paramType="Camera"><Key time="0" node="cin_intro_cam"/><Key time="2" node="cin_intro_cam"/></Track>
        </Node>
        <Node Id="2" Type="Camera" Name="cin_intro_cam" EntityGUID="cam" FOV="40">
          <Track paramType="FOV"><Key time="0" value="0,40"/><Key time="2" value="2,20"/></Track>
          <Track paramType="Position">
            <NewSubTrack/><NewSubTrack/><NewSubTrack><Key time="2" value="2,6"/><Key time="4" value="4,8"/></NewSubTrack>
          </Track>
          <Track paramType="Rotation">
            <NewSubTrack/><NewSubTrack/><NewSubTrack><Key time="0" value="0,0"/><Key time="2" value="2,-90"/></NewSubTrack>
          </Track>
        </Node>
        <Node Id="3" Type="Entity" Name="cin_intro_man" EntityGUID="man">
          <Track paramType="Position">
            <NewSubTrack><Key time="0" value="0,100"/><Key time="4" value="4,102"/></NewSubTrack><NewSubTrack/><NewSubTrack/>
          </Track>
          <Track paramType="Animation">
            <Key time="0" anim="cin_intro_man" length="4" end="2"/>
            <Key time="2" anim="cin_intro_man" length="4" start="2" end="4" speed="0.5"/>
          </Track>
        </Node>
      </Nodes>
    </Sequence>
  </Entity>
</Objects>"""
