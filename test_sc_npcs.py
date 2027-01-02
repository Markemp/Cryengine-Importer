"""Star Citizen's people (sc_npcs.py): who can be built, what they wear, and the models that takes. No game data needed."""

import sys
import unittest
import xml.etree.ElementTree as ET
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

from sc_fixtures import Game
from io_cryengine_importer import sc_npcs

HEADS = "Objects/heads/"
SHARED = HEADS + "protos/protos_head.skin"
FILES = {HEADS + "protos": ["protos_head.skin", "protos_eyes.skin", "protos_eyes_material.mtl", "protos_teeth.skin", "protos_teeth_material.mtl"],
         HEADS + "eckhart": ["eckhart_t2_head.skin", "eckhart_t2_head_material.mtl", "eckhart_t2_eyes.skin", "eckhart_t2_dead_eyes.mtl",
                             "eckhart_t2_eyes_material.mtl", "eckhart_t2_teeth.skin", "eckhart_t2_eyebrow.skin",
                             "eckhart_t2_brows_01.mtl", "eckhart_t2_eyelashes.skin"],
         "Objects/Characters/Human/heads/male/pu/brunt": ["brunt_t1_head.skin", "brunt_t1_head_material.mtl", "brunt_t1_eyes.skin"],
         HEADS + "forge": ["forge_t1_head_material.mtl", "forge_eyes_01.mtl"]}
XML = {"scripts/body.xml": """<Loadout><Items><Item portName="Body_ItemPort" itemName="m_body_01"><Items>
  <Item portName="Skin_Variant" itemName="Skin_Var_03"/>
  <Item portName="Eyebrow_ItemPort" itemName="PU_Head_Eyebrow"/>
  <Item portName="weapon_attach_hand_right" itemName="glass"/>
  <Item portName="Head_ItemPort" itemName="eckhart_t2_head"><Items>
   <Item portName="Eyes_ItemPort" itemName="Head_Eyes_Green"/><Item portName="Teeth_ItemPort" itemName="no_model"/>
   <Item portName="Hair_ItemPort" itemName="hair_02"><Items><Item portName="Material_Variant" itemName="Hair_Var_Brown"/></Items></Item>
  </Items></Item></Items></Item></Items></Loadout>""",
       "scripts/clothes.xml": """<Loadout><Items><Item portName="Body_ItemPort" itemName=""><Items>
  <Item portName="Clothing_Feet" itemName="boots"/><Item portName="Clothing_Legs" itemName="gone"/></Items></Item></Items></Loadout>"""}


class PeopleTestCase(unittest.TestCase):
    def setUp(self):
        g = Game()
        actor = {"folder": "actor/actors/npc_archetypes"}
        g.entity("NPC_Archetypes-Male-Human-MissionGivers-MilesEckhart", None, g.dressed("scripts/body.xml", ("scripts/clothes.xml", "scripts/other.xml")), **actor)
        g.entity("NPC_Archetypes-Female-Human-Guards-Lorville_01", None, g.dressed("scripts/body.xml", ("scripts/clothes.xml",)), **actor)
        g.entity("NPC_Archetypes-Male-Human-Civilians-Random_01", None, g.random_looks(), **actor)
        g.entity("FeatureTest_Human_Male", None, g.dressed("scripts/body.xml"), **actor)
        g.entity("Kopion", None, g.dressed("scripts/body.xml"), **actor)
        body = (("Male", "Objects/body/m_body.skin"), ("Female", "Objects/body/f_body.skin"))
        g.entity("m_body_01", None, g.model("", subs=body, variants=(("skinVar_03", "Objects/body/m_body_03.mtl"),)), g.item_type("Char_Body"))
        g.entity("Skin_Var_03", None, g.item_type("Char_Skin_Color", tags="Personal $$skinVar_03++"))
        g.entity("eckhart_t2_head", None, g.model(SHARED, HEADS + "eckhart/eckhart_t2_head_material.mtl"), g.item_type("Char_Head"))
        g.entity("forge_head", None, g.model(SHARED, HEADS + "forge/forge_t1_head_material.mtl"), g.item_type("Char_Head"))
        g.entity("anyones_head", None, g.model(SHARED), g.item_type("Char_Head"))
        g.entity("Head_Eyes_Green", None, g.model("", "Objects/eyes/green.mtl"), g.item_type("Char_Head_Eyes"))
        g.entity("no_model", None, g.item_type("Char_Accessory_Head"))
        g.entity("glass", None, g.model("Objects/glass.cdf"), g.item_type("Carryable"))
        g.entity("hair_02", None, g.model("", subs=(("Male", "Objects/hair/m_hair_02.skin"), ("Female", "Objects/hair/f_hair_02.skin"), ("hat", "Objects/hair/hat.skin")),
                                          variants=(("hairVar_Brown", "Objects/hair/brown.mtl"), ("hairVar_Red", "Objects/hair/red.mtl"))), g.item_type("Char_Head_Hair"))
        g.entity("Hair_Var_Brown", None, g.item_type("Char_Hair_Color", tags="Personal $$hairVar_Brown++"))
        g.entity("boots", None, g.model("Objects/boots/m_boots.skin", "Objects/boots/boots.mtl"), g.item_type("Char_Clothing_Feet"))
        self.dcb = g.open()

    def elements(self, item, gender="male"):
        return sc_npcs.elements(self.dcb, item, gender, lambda folder: FILES.get(folder, []))


class PeopleTests(PeopleTestCase):
    def test_named_people_come_first_then_those_with_a_fixed_outfit(self):
        self.assertEqual([("Miles Eckhart", "NPC_Archetypes-Male-Human-MissionGivers-MilesEckhart"),
                          ("NPC_Archetypes-Female-Human-Guards-Lorville_01",) * 2], list(sc_npcs.people(self.dcb).items()))

    def test_names_are_split_into_words(self):
        for name, words in (("SAIC_RowenaDulli", "SAIC Rowena Dulli"), ("ReccoBattaglia-MC", "Recco Battaglia MC"), ("DefendNPC01", "Defend NPC01")):
            self.assertEqual(words, sc_npcs.spaced(name))


class PresetTests(PeopleTestCase):
    def test_a_person_wears_their_bodys_and_first_outfits_items(self):
        preset = sc_npcs.preset(self.dcb, "NPC_Archetypes-Male-Human-MissionGivers-MilesEckhart",
                                lambda path: ET.fromstring(XML[path]) if path in XML else None)
        self.assertEqual("male", preset.gender)
        self.assertEqual({"Body": "m_body_01 Skin_Var_03", "Head": "eckhart_t2_head Head_Eyes_Green", "Hair": "hair_02 Hair_Var_Brown",
                          "Clothing_Feet": "boots"}, preset.items)
        self.assertEqual(["gone: not in the game's database"], preset.notes)

    def test_someone_unknown_has_none(self):
        self.assertIsNone(sc_npcs.preset(self.dcb, "nobody", lambda path: None))


class ElementTests(PeopleTestCase):
    def test_a_model_and_its_material_go_by_gender_and_variant(self):
        self.assertEqual([("Objects/hair/m_hair_02.skin", "Objects/hair/brown.mtl")], self.elements("hair_02 Hair_Var_Brown"))
        self.assertEqual([("Objects/hair/f_hair_02.skin", None)], self.elements("hair_02", "female"))

    def test_a_persons_head_brings_their_own_parts(self):
        own = HEADS + "eckhart/eckhart_t2_"
        self.assertEqual([(own + "head.skin", own + "head_material.mtl"), (own + "eyes.skin", own + "eyes_material.mtl"),
                          (own + "teeth.skin", HEADS + "protos/protos_teeth_material.mtl"),
                          (own + "eyebrow.skin", own + "brows_01.mtl"), (own + "eyelashes.skin", None)],
                         self.elements("eckhart_t2_head"))

    def test_a_head_without_parts_has_the_shared_ones(self):
        shared = HEADS + "protos/protos_"
        self.assertEqual([(SHARED, HEADS + "forge/forge_t1_head_material.mtl"), (shared + "eyes.skin", HEADS + "forge/forge_eyes_01.mtl"),
                          (shared + "teeth.skin", shared + "teeth_material.mtl")], self.elements("forge_head"))

    def test_the_eyes_worn_with_a_head_colour_its_eyes(self):
        self.assertEqual("Objects/eyes/green.mtl", dict(self.elements("anyones_head Head_Eyes_Green"))[HEADS + "protos/protos_eyes.skin"])

    def test_a_head_missing_from_the_database_is_found_by_its_name(self):
        own = "Objects/Characters/Human/heads/male/pu/brunt/brunt_t1_"  # The record asks for brunt_t3_head
        self.assertEqual([(own + "head.skin", own + "head_material.mtl"), (own + "eyes.skin", None)], self.elements("brunt_t3_head"))

    def test_an_item_the_game_hasnt_has_no_models(self):
        self.assertEqual([], self.elements("gone"))


if __name__ == "__main__":
    unittest.main()
