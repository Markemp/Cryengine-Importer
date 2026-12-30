"""Tests for mission.py: a level's mission_mission0.xml entities as ParsedObjects. No bpy."""
import sys
import unittest
from unittest.mock import MagicMock

# Mock Blender modules so the package imports without Blender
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

from io_cryengine_importer.mission import parse_mission
from io_cryengine_importer.placements import ParsedObject

MISSION = b"""<Mission>
  <Environment/>
  <Objects>
    <Entity Name="crate_1" EntityClass="GeomEntity" EntityId="12" EntityGuid="{A}" Layer="main"
            Pos="10,20,30" Rotate="0.7071068,0,0,0.7071068" Scale="2,2,2"
            Material="objects/crate_wet" Geometry="objects/crate.cgf"/>
    <Entity Name="tree_7" EntityClass="MWBreakable" EntityId="13" EntityGuid="{B}" Layer="incursion" Pos="1,2,3">
      <Properties objModel="objects/tree_brk.cgf" bPickable="0"/>
    </Entity>
    <Entity Name="tower" EntityClass="MWDestructable" EntityId="14" EntityGuid="{C}" Layer="main" Pos="0,0,0">
      <Properties objModel="objects/tower.cgf" objModelDestroyed="objects/tower_dead.cgf"/>
    </Entity>
    <Entity Name="wall" EntityClass="MWCollisionWall" EntityId="15" EntityGuid="{D}" Layer="main" Pos="0,0,0"
            Material="Objects/editor/nodraw">
      <Properties object_Model="objects/default/primitive_cube.cgf"/>
    </Entity>
    <Entity Name="barrel" EntityClass="DestroyableObject" EntityId="21" EntityGuid="{J}" Layer="main" Pos="0,0,0">
      <Properties object_Model="objects/barrel.cgf" object_ModelDestroyed="objects/barrel_destroyed.cgf"/>
    </Entity>
    <Entity Name="buggy" Archetype="c3_vehicles.Land_Vehicles.Assault_Buggy_unarmed" EntityClass="AssaultBuggy"
            EntityId="20" EntityGuid="{I}" Layer="main" Pos="1,2,3"/>
    <Entity Name="laptop" EntityClass="InteractiveEntity" EntityId="19" EntityGuid="{H}" Layer="main" Pos="0,0,0">
      <Properties fileModel="objects/props/laptop.cgf" fileModelDestroyed="objects/props/laptop.cgf"/>
    </Entity>
    <Entity Name="lamp" EntityClass="Light" EntityId="16" EntityGuid="{E}" Layer="main" Pos="0,1,5" ParentId="12">
      <Properties Radius="8"><Color clrDiffuse="1,0.5,0"/><Options bAmbientLight="1"/></Properties>
    </Entity>
    <Entity Name="marker" EntityClass="GeomEntity" EntityId="17" EntityGuid="{F}" Layer="main" Pos="0,0,0"
            HiddenInGame="1" Geometry="objects/default/primitive_sphere_noproxy.cgf"/>
    <Entity Name="spawn" EntityClass="MWOSpawnPoint" EntityId="18" EntityGuid="{G}" Layer="assault"/>
    <Object Type="Group" Name="wall_01" Pos="1,2,3"/>
    <Object Type="Decal" Name="decal_3" Pos="1,2,3"/>
  </Objects>
</Mission>"""


class TestParseMission(unittest.TestCase):
    def setUp(self):
        self.entities = {e.name: e for e in parse_mission(MISSION)}

    def test_only_entities_are_parsed(self):
        # Mission Groups are empty shells (their members are in terrain.dat); decals come later
        self.assertEqual(sorted(self.entities), ["barrel", "buggy", "crate_1", "lamp", "laptop", "marker", "spawn", "tower", "tree_7", "wall"])

    def test_geom_entity(self):
        self.assertEqual(self.entities["crate_1"], ParsedObject(
            id="12", name="crate_1", type="Entity", entity_class="GeomEntity", geometry_path="objects/crate.cgf",
            material="objects/crate_wet", pos=(10.0, 20.0, 30.0), rotate=(0.7071068, 0.0, 0.0, 0.7071068),
            scale=(2.0, 2.0, 2.0), layer="main"))

    def test_model_from_properties(self):
        self.assertEqual(self.entities["tree_7"].geometry_path, "objects/tree_brk.cgf")
        self.assertEqual(self.entities["tree_7"].layer, "incursion")
        self.assertEqual(self.entities["wall"].geometry_path, "objects/default/primitive_cube.cgf")
        self.assertEqual(self.entities["laptop"].geometry_path, "objects/props/laptop.cgf")  # Crysis 3's InteractiveEntity

    def test_archetype(self):
        # Crysis 3's vehicles take their modification and paint from it
        self.assertEqual("c3_vehicles.Land_Vehicles.Assault_Buggy_unarmed", self.entities["buggy"].archetype)
        self.assertIsNone(self.entities["crate_1"].archetype)

    def test_destroyed_model(self):
        tower = self.entities["tower"]
        self.assertEqual((tower.geometry_path, tower.destroyed_path), ("objects/tower.cgf", "objects/tower_dead.cgf"))
        self.assertIsNone(self.entities["tree_7"].destroyed_path)
        self.assertEqual("objects/barrel_destroyed.cgf", self.entities["barrel"].destroyed_path)  # Crysis 3's name

    def test_parent_is_an_entity_id(self):
        self.assertEqual(self.entities["lamp"].parent_id, "12")

    def test_light_keeps_its_properties(self):
        lamp = self.entities["lamp"]
        self.assertIsNone(lamp.geometry_path)
        self.assertEqual(lamp.properties["Color"]["clrDiffuse"], "1,0.5,0")
        self.assertEqual(lamp.properties["Options"]["bAmbientLight"], "1")

    def test_hidden_in_game(self):
        self.assertTrue(self.entities["marker"].hidden_in_game)
        self.assertFalse(self.entities["crate_1"].hidden_in_game)

    def test_entity_without_position(self):
        self.assertIsNone(self.entities["spawn"].pos)

    def test_no_mission(self):
        self.assertEqual(parse_mission(None), [])

    def test_mission_without_objects(self):
        self.assertEqual(parse_mission(b"<Mission><Environment/></Mission>"), [])

    def test_not_xml_raises_value_error(self):
        with self.assertRaises(ValueError):
            parse_mission(b"\x00\x01 not xml")


if __name__ == "__main__":
    unittest.main()
