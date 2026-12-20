"""Tests for npcs.py: a KCD2 soul's preset (looks and outfit) from the game's tables and Storm rules.
Pure Python, tiny synthetic files in a temporary game folder."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "io_cryengine_importer"))

import npcs

DAVID = "435f6426-88cc-d2bc-9707-baa8e9d1e498"
FILES = {
    "Libs/Tables/rpg/soul.xml": """<database><souls version="2">
 <soul soul_id="00000000-0000-0000-0000-00000000000a" soul_name="tzel_woman_5" soul_archetype_id="1" />
</souls></database>""",
    "Libs/Tables/rpg/soul__tzel.xml": f"""<database><souls version="2">
 <soul soul_id="{DAVID}" soul_name="tzel_david" soul_archetype_id="0" social_class_id="86" />
 <soul soul_id="00000000-0000-0000-0000-00000000000b" soul_name="tzel_man_5" soul_archetype_id="0" />
 <soul soul_id="00000000-0000-0000-0000-00000000000c" soul_name="tzel_rowdy_3" soul_archetype_id="0" />
 <soul soul_id="00000000-0000-0000-0000-00000000000d" soul_name="kmal_dog_3" soul_archetype_id="8" />
 <soul soul_id="00000000-0000-0000-0000-00000000000e" soul_name="player_henry" soul_archetype_id="13" />
</souls></database>""",
    "Libs/Tables/rpg/SoulPool.xml": "<not well formed",
    "Libs/Tables/rpg/soul_archetype.xml": """<database><soul_archetypes version="1">
 <soul_archetype soul_archetype_id="0" soul_archetype_name="NPC" gender_id="1" race_id="0" />
 <soul_archetype soul_archetype_id="1" soul_archetype_name="NPC_Female" gender_id="2" race_id="0" />
 <soul_archetype soul_archetype_id="8" soul_archetype_name="Dog" gender_id="0" race_id="6" />
 <soul_archetype soul_archetype_id="13" soul_archetype_name="Hero" gender_id="1" race_id="0" />
</soul_archetypes></database>""",
    "Libs/Storm/appearance/common/appearance_tzel.xml": """<storm><rules>
 <rule name="appearance_tzel_david"><selectors><or><hasName name="tzel_david"/><hasName name="pranyr_david"/></or></selectors>
  <operations><setHead name="m_head_049" /><setBeard name="m_beard_00" /></operations></rule>
 <rule name="appearance_tzel_david_again"><selectors><hasName Name="tzel_david"/></selectors>
  <operations><setHead name="m_head_001" /><setHair name="m_hair_014_black" /></operations></rule>
 <rule name="appearance_tzel_woman_5"><selectors><hasName name="tzel_woman_5"/></selectors>
  <operations><setHead name="f_head_043" /></operations></rule>
</rules></storm>""",
    "Libs/Storm/equipment/quests/kejkliri.xml": """<storm><rules>
 <rule name="inventory_kejkliri_david"><selectors><or><hasName name="tzel_david"/></or></selectors>
  <operations><setInventory preset="inventory_kejkliri_david" /></operations></rule>
 <rule name="inventory_tzel_rowdy_3"><selectors><hasName name="tzel_rowdy_3"/></selectors>
  <operations><setInventory preset="inventory_tzel_rowdy_3" /></operations></rule>
</rules></storm>""",
    "Libs/Storm/equipment/world/classes.xml": """<storm><rules>
 <rule name="inventory_villager_male" Mode="and"><selectors><hasSocialClass name="villager" /><isMan /></selectors>
  <operations><setInventory preset="inventory_villager_male"/></operations></rule>
</rules></storm>""",
    "Libs/Tables/item/InventoryPreset__quests_kejkliri.xml": """<database><InventoryPresets version="2">
 <InventoryPreset Name="inventory_kejkliri_david"><ClothingPresetRef Name="tzel_david" /><InventoryPresetRef Name="pockets_musician" /></InventoryPreset>
 <InventoryPreset Name="pockets_musician"><ClothingPresetRef Name="musician_hat" /></InventoryPreset>
 <InventoryPreset Name="inventory_tzel_rowdy_3"><InventoryPresetRef Name="clothes_villager_male"/></InventoryPreset>
 <InventoryPreset Name="clothes_villager_male" Mode="OneChild"><ClothingPresetRef Name="villager_01" /><ClothingPresetRef Name="villager_02" /></InventoryPreset>
</InventoryPresets></database>""",
    "Libs/Tables/item/InventoryPreset__pockets.xml": "<database><broken",
    "Libs/Tables/item/clothing_preset.xml": """<database><clothing_presets version="2">
 <clothing_preset clothing_preset_name="tzel_david" gender="Male"><Items><Guid>a9a69e72-0000-0000-0000-000000000001</Guid><Guid>a9a69e72-0000-0000-0000-000000000002</Guid></Items></clothing_preset>
 <clothing_preset clothing_preset_name="musician_hat" gender="Male"><Items><Guid>a9a69e72-0000-0000-0000-000000000003</Guid><Guid>a9a69e72-0000-0000-0000-00000000dead</Guid></Items></clothing_preset>
 <clothing_preset clothing_preset_name="villager_01" gender="Male"><Items><Guid>a9a69e72-0000-0000-0000-000000000001</Guid></Items></clothing_preset>
</clothing_presets></database>""",
    "Libs/Tables/item/item.xml": """<database><items version="2">
 <Armor Id="a9a69e72-0000-0000-0000-000000000001" Clothing="HoseSeparate01_mPattern01_m01" Name="hose" />
 <Armor Id="a9a69e72-0000-0000-0000-000000000002" Clothing="Coat05_m05" Name="coat" />
</items></database>""",
    "Libs/Tables/item/item__unique.xml": """<database><items version="2">
 <Hat Id="a9a69e72-0000-0000-0000-000000000003" Clothing="Hat02_m01" Name="hat" />
</items></database>""",
}


class TestPresets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        for path, text in FILES.items():
            full = os.path.join(cls.folder.name, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(text)
        cls.data = npcs.read(cls.folder.name)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_a_named_soul_has_its_looks_and_its_outfit(self):
        david = npcs.preset(self.data, "tzel_david")
        self.assertEqual("male", david.gender)
        self.assertEqual({"Head": "m_head_049", "Beard": "m_beard_00", "Hair": "m_hair_014_black", "Body": "male_body_npc"},
                         david.looks)  # The first rule naming the soul wins each look; the default body
        self.assertEqual(["HoseSeparate01_mPattern01_m01", "Coat05_m05", "Hat02_m01"], david.clothes)

    def test_a_soul_is_found_by_its_id_too(self):
        self.assertEqual("tzel_david", npcs.preset(self.data, DAVID).soul)

    def test_the_skeleton_is_the_genders(self):
        self.assertEqual("Objects/characters/humans/male/skeleton/male.chr", npcs.skeleton("male"))

    def test_a_woman_gets_the_female_body(self):
        woman = npcs.preset(self.data, "tzel_woman_5")
        self.assertEqual(("female", {"Head": "f_head_043", "Body": "female_body"}), (woman.gender, woman.looks))

    def test_an_item_the_tables_lack_is_noted(self):
        self.assertTrue(any("a9a69e72-0000-0000-0000-00000000dead" in n for n in npcs.preset(self.data, "tzel_david").notes))

    def test_a_random_outfit_is_noted_not_chosen(self):
        rowdy = npcs.preset(self.data, "tzel_rowdy_3")
        self.assertEqual([], rowdy.clothes)
        self.assertTrue(any("random" in n for n in rowdy.notes))

    def test_a_soul_no_rule_names_has_no_looks_and_a_note(self):
        man = npcs.preset(self.data, "tzel_man_5")
        self.assertEqual(({"Head": "m_head_000", "Body": "male_body_npc"}, []), (man.looks, man.clothes))  # The defaults
        self.assertTrue(any("random" in n for n in man.notes))

    def test_a_soul_whose_head_no_rule_names_gets_the_default_head_noted(self):
        self.data.looks["tzel_rowdy_3"] = {"Hair": "m_hair_014_black"}
        try:
            rowdy = npcs.preset(self.data, "tzel_rowdy_3")
        finally:
            del self.data.looks["tzel_rowdy_3"]
        self.assertEqual("m_head_000", rowdy.looks["Head"])
        self.assertTrue(any("head" in n for n in rowdy.notes))

    def test_henry_has_his_head_and_body_and_no_outfit(self):
        henry = npcs.preset(self.data, "player_henry")
        self.assertEqual(({"Head": "henry", "Body": "henry_body"}, []), (henry.looks, henry.clothes))
        self.assertTrue(any("player" in n for n in henry.notes))

    def test_animals_and_unknown_souls_have_no_preset(self):
        self.assertIsNone(npcs.preset(self.data, "kmal_dog_3"))
        self.assertIsNone(npcs.preset(self.data, "nobody"))

    def test_the_souls_offered_are_the_named_humans(self):
        self.assertEqual(["player_henry", "tzel_david", "tzel_rowdy_3", "tzel_woman_5"], npcs.names(self.data))

    def test_malformed_tables_are_skipped_and_named(self):
        self.assertEqual(["InventoryPreset__pockets.xml"], [os.path.basename(p) for p in self.data.unreadable])


if __name__ == "__main__":
    unittest.main()
