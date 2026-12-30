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
 <soul soul_id="00000000-0000-0000-0000-00000000000b" soul_name="tzel_man_5" soul_archetype_id="0" social_class_id="1"
       factionName="trosecko_settlements_zelejov_peasants" />
 <soul soul_id="00000000-0000-0000-0000-00000000000c" soul_name="tzel_rowdy_3" soul_archetype_id="0" social_class_id="60" />
 <soul soul_id="00000000-0000-0000-0000-00000000000f" soul_name="tpod_monk_1" soul_archetype_id="0" social_class_id="11" />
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
    "Libs/Tables/rpg/social_class.xml": """<database><social_classs version="1">
 <social_class social_class_id="1" social_class_name="villager" paleness="Suntanned" roughness="Ordinary" />
 <social_class social_class_id="11" social_class_name="monk" paleness="Pale" roughness="Cleric" />
 <social_class social_class_id="60" social_class_name="ruffian" paleness="Suntanned" roughness="Rough" />
</social_classs></database>""",
    "Libs/Tables/rpg/FactionTree.xml": """<database><FactionTree version="1">
 <Faction Name="trosecko"><Children>
  <Faction Name="trosecko_settlements"><Children><Faction Name="trosecko_settlements_zelejov_peasants" /></Children></Faction>
 </Children></Faction>
</FactionTree></database>""",
    # Storm loads its files in storm.xml's order (not alphabetical): a later rule's operation replaces an earlier one's
    "Libs/Storm/storm.xml": """<storm><common><source path="common\\base.xml" /></common><tasks>
 <task name="appearance" class="appearance"><source path="appearance\\common\\heads.xml" /><source path="appearance\\common\\appearance_tzel.xml" /></task>
 <task name="equipment" class="equipment"><source path="equipment\\world\\default.xml" /><source path="equipment\\world\\classes.xml" />
  <source path="equipment\\quests\\kejkliri.xml" /></task>
</tasks></storm>""",
    "Libs/Storm/common/base.xml": """<storm><common>
 <customSelector name="isMan"><hasSoulArchetype name="NPC" /></customSelector>
 <customSelector name="isWoman"><hasSoulArchetype name="NPC_Female" /></customSelector>
 <customSelector name="isClergy" mode="or"><hasSocialClass name="priest" /><hasSocialClass name="nobody" /></customSelector>
 <customSelector name="isClergy" mode="or"><hasSocialClass name="priest" /><hasSocialClass name="monk" /></customSelector>
 <customSelector name="isTrosecko"><hasFaction name="trosecko" /></customSelector>
</common></storm>""",
    "Libs/Storm/appearance/common/heads.xml": """<storm><rules>
 <rule name="head_man"><selectors><isMan /></selectors><operations><setHead name="m_head_0*" /></operations></rule>
 <rule name="body_man"><selectors><isMan /></selectors><operations><setBody name="m_body*" /></operations></rule>
 <rule name="hair_man"><selectors><isMan /><not><isClergy /></not></selectors><operations><setHair name="m_hair_0*" /></operations></rule>
 <rule name="beard_man"><selectors><and><isMan /><hasRandomValue min="0" max="0.5" /></and></selectors>
  <operations><setBeard name="m_beard_06" /></operations></rule>
 <rule name="beard_clergy"><selectors><isClergy /><isMan /></selectors><operations><setBeard name="m_beard_00" /></operations></rule>
 <rule name="nobody"><selectors><isMan /><hasVoice id="257" /></selectors><operations><setBody name="m_body_never" /></operations></rule>
</rules></storm>""",
    "Libs/Storm/appearance/common/appearance_tzel.xml": """<storm><rules>
 <rule name="appearance_tzel_david"><selectors><or><hasName name="tzel_david"/><hasName name="pranyr_david"/></or></selectors>
  <operations><setHead name="m_head_001" /><setBeard name="m_beard_00" /></operations></rule>
 <rule name="appearance_tzel_david_again"><selectors><hasName Name="tzel_david"/></selectors>
  <operations><setHead name="m_head_049" /><setHair name="m_hair_014_black" /></operations></rule>
 <rule name="appearance_tzel_woman_5"><selectors><hasName name="tzel_woman_5"/></selectors>
  <operations><setHead Name="f_head_043" /></operations></rule>
</rules></storm>""",
    "Libs/Storm/equipment/quests/kejkliri.xml": """<storm><rules>
 <rule name="inventory_kejkliri_david"><selectors><or><hasName name="tzel_david"/></or></selectors>
  <operations><setInventory preset="inventory_kejkliri_david" /></operations></rule>
 <rule name="inventory_tzel_rowdy_3"><selectors><hasName name="tzel_rowdy_3"/></selectors>
  <operations><setInventory preset="inventory_tzel_rowdy_3" /></operations></rule>
</rules></storm>""",
    "Libs/Storm/equipment/world/default.xml": """<storm><rules>
 <rule name="inventory_default_male" Mode="and"><selectors><isMan /></selectors>
  <operations><setInventory preset="inventory_default_male"/></operations></rule>
</rules></storm>""",
    "Libs/Storm/equipment/world/classes.xml": """<storm><rules>
 <rule name="inventory_villager_male" Mode="and"><selectors><hasSocialClass name="villager" /><isMan /><isTrosecko /></selectors>
  <operations><setInventory preset="inventory_villager_male"/></operations></rule>
</rules></storm>""",
    "Libs/Tables/item/InventoryPreset__quests_kejkliri.xml": """<database><InventoryPresets version="2">
 <InventoryPreset Name="inventory_kejkliri_david"><ClothingPresetRef Name="tzel_david" /><InventoryPresetRef Name="pockets_musician" /></InventoryPreset>
 <InventoryPreset Name="pockets_musician"><ClothingPresetRef Name="musician_hat" /></InventoryPreset>
 <InventoryPreset Name="inventory_tzel_rowdy_3"><InventoryPresetRef Name="clothes_villager_male"/></InventoryPreset>
 <InventoryPreset Name="clothes_villager_male" Mode="OneChild"><ClothingPresetRef Name="villager_01" /><ClothingPresetRef Name="villager_02" />
  <ClothingPresetRef Name="villager_never" Weight="0" /></InventoryPreset>
 <InventoryPreset Name="inventory_villager_male"><InventoryPresetRef Name="clothes_villager_male"/></InventoryPreset>
 <InventoryPreset Name="inventory_default_male"><ClothingPresetRef Name="villager_01" /></InventoryPreset>
</InventoryPresets></database>""",
    "Libs/Tables/item/InventoryPreset__pockets.xml": "<database><broken",
    "Libs/Tables/item/clothing_preset.xml": """<database><clothing_presets version="2">
 <clothing_preset clothing_preset_name="tzel_david" gender="Male"><Items><Guid>a9a69e72-0000-0000-0000-000000000001</Guid><Guid>a9a69e72-0000-0000-0000-000000000002</Guid></Items></clothing_preset>
 <clothing_preset clothing_preset_name="musician_hat" gender="Male"><Items><Guid>a9a69e72-0000-0000-0000-000000000003</Guid><Guid>a9a69e72-0000-0000-0000-00000000dead</Guid></Items></clothing_preset>
 <clothing_preset clothing_preset_name="villager_01" gender="Male"><Items><Guid>a9a69e72-0000-0000-0000-000000000001</Guid></Items></clothing_preset>
 <clothing_preset clothing_preset_name="villager_02" gender="Male"><Items><Guid>a9a69e72-0000-0000-0000-000000000002</Guid></Items></clothing_preset>
 <clothing_preset clothing_preset_name="villager_never" gender="Male"><Items><Guid>a9a69e72-0000-0000-0000-000000000003</Guid></Items></clothing_preset>
</clothing_presets></database>""",
    "Libs/Tables/item/item.xml": """<database><items version="2">
 <Armor Id="a9a69e72-0000-0000-0000-000000000001" Clothing="HoseSeparate01_mPattern01_m01" Name="hose" />
 <Armor Id="a9a69e72-0000-0000-0000-000000000002" Clothing="Coat05_m05" Name="coat" />
</items></database>""",
    # Generic looks are drawn from wildcards among the pieces fitting the soul's social class (paleness, roughness)
    "Libs/Tables/Character/CharacterComponent.xml": """<database><CharacterComponents version="6">
 <Component Name="Male" Race="Human" Gender="Male">
  <Head Name="m_head_001" />
  <Head Name="m_head_010" Paleness="Pale Ordinary Suntanned" Roughness="Rough Ordinary" Age="YoungAdult" />
  <Head Name="m_head_011" Paleness="Pale Ordinary" Roughness="Ordinary Posh" />
  <Head Name="m_head_012" Paleness="Suntanned" Roughness="Ordinary" DistributionWeight="0" />
  <Head Name="m_head_049" />
  <Body Name="m_tan" Paleness="Suntanned Ordinary" Age="YoungAdult MiddleAged"><DerivedComponents><Body Name="m_body_tan_01" /></DerivedComponents></Body>
  <Body Name="old" Age="Old Ancient"><DerivedComponents><Body Name="m_tan_old" Paleness="Suntanned"><DerivedComponents>
   <Body Name="m_body_tan_old_01" /></DerivedComponents></Body></DerivedComponents></Body>
  <Hair Name="Hair"><DerivedComponents><Hair Name="m_hair_014_black" Diffuse="#14100C" Paleness="Pale Ordinary Suntanned" />
   <Hair Name="m_hair_014_blonde" Diffuse="#99582D" Paleness="Pale Ordinary Suntanned" DistributionWeight="0.3" /></DerivedComponents></Hair>
 </Component>
 <Component Name="Female" Race="Human" Gender="Female"><Head Name="f_head_043" /></Component>
</CharacterComponents></database>""",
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
        self.assertEqual({"Head": "m_head_049", "Beard": "m_beard_00", "Hair": "m_hair_014_black"},
                         {k: v for k, v in david.looks.items() if k != "Body"})  # The last rule matching the soul wins each look
        self.assertIn(david.looks["Body"], ("m_body_tan_01", "m_body_tan_old_01"))  # His class has no tags, his head no age
        self.assertEqual(["HoseSeparate01_mPattern01_m01", "Coat05_m05", "Hat02_m01"], david.clothes)  # Not the default outfit

    def test_a_soul_is_found_by_its_id_too(self):
        self.assertEqual("tzel_david", npcs.preset(self.data, DAVID).soul)

    def test_the_skeleton_is_the_genders(self):
        self.assertEqual("Objects/characters/humans/male/skeleton/male.chr", npcs.skeleton("male"))

    def test_a_woman_gets_the_female_body(self):
        woman = npcs.preset(self.data, "tzel_woman_5")
        self.assertEqual(("female", {"Head": "f_head_043", "Body": "female_body"}), (woman.gender, woman.looks))

    def test_an_item_the_tables_lack_is_noted(self):
        self.assertTrue(any("a9a69e72-0000-0000-0000-00000000dead" in n for n in npcs.preset(self.data, "tzel_david").notes))

    def presets(self, soul, seeds=40):
        return [npcs.preset(self.data, soul, seed=f"{soul}.{i:03}") for i in range(seeds)]

    def test_a_generic_soul_is_dressed_by_its_social_class_and_faction(self):
        self.assertEqual({("HoseSeparate01_mPattern01_m01",), ("Coat05_m05",)},
                         {tuple(p.clothes) for p in self.presets("tzel_man_5")})  # One of the pool's outfits; never a weight 0 one

    def test_a_soul_no_class_rule_fits_gets_the_default_outfit(self):
        self.assertEqual(["HoseSeparate01_mPattern01_m01"], npcs.preset(self.data, "tpod_monk_1").clothes)

    def test_a_random_pick_is_the_same_for_the_same_seed(self):
        self.assertEqual(npcs.preset(self.data, "tzel_man_5", seed="x"), npcs.preset(self.data, "tzel_man_5", seed="x"))
        self.assertEqual(npcs.preset(self.data, "tzel_man_5"), npcs.preset(self.data, "tzel_man_5", seed="tzel_man_5"))

    def test_a_generic_soul_is_noted_as_drawn_at_random(self):
        self.assertTrue(any("random" in n for n in npcs.preset(self.data, "tzel_man_5").notes))
        self.assertFalse(any("random" in n for n in npcs.preset(self.data, "tzel_david").notes))

    def test_a_wildcard_look_is_drawn_among_the_pieces_fitting_the_social_class(self):
        heads = {p.looks["Head"] for p in self.presets("tzel_man_5")}
        self.assertEqual({"m_head_010"}, heads)  # Suntanned and Ordinary; never weight 0; untagged heads only if none fit

    def test_untagged_pieces_stand_in_when_no_tagged_one_fits(self):
        self.assertEqual({"m_head_001", "m_head_049"}, {p.looks["Head"] for p in self.presets("tpod_monk_1")})  # Pale Cleric

    def test_a_variant_has_its_ancestors_tags_and_the_heads_age_limits_the_rest(self):
        self.assertEqual({"m_body_tan_01"}, {p.looks["Body"] for p in self.presets("tzel_man_5")})  # Not the old body

    def test_an_ageless_head_limits_nothing(self):
        self.assertEqual({"m_body_tan_01", "m_body_tan_old_01"},
                         {npcs.pick(self.data, "male", "Body", "m_body*", (None, "Suntanned", None), f"s{i}") for i in range(40)})

    def test_a_wildcard_pick_follows_the_distribution_weights(self):
        hair = [p.looks["Hair"] for p in self.presets("tzel_man_5", 200)]
        self.assertGreater(hair.count("m_hair_014_black"), 2 * hair.count("m_hair_014_blonde"))
        self.assertIn("m_hair_014_blonde", hair)

    def test_selectors_combine_and_or_not_and_custom_selectors(self):
        monk = npcs.preset(self.data, "tpod_monk_1")
        self.assertEqual("m_beard_00", monk.looks["Beard"])  # isClergy: its later definition
        self.assertNotIn("Hair", monk.looks)  # not isClergy

    def test_the_random_value_decides_chance_rules(self):
        beards = {p.looks.get("Beard") for p in self.presets("tzel_man_5")}
        self.assertEqual({"m_beard_06", None}, beards)

    def test_selectors_we_cant_know_never_match(self):
        self.assertNotEqual("m_body_never", npcs.preset(self.data, "tzel_man_5").looks["Body"])

    def test_a_wildcard_matching_no_piece_picks_nothing(self):
        self.assertIsNone(npcs.pick(self.data, "male", "Head", "f_head_9*", None, "x"))

    def test_henry_has_his_head_and_body_and_no_outfit(self):
        henry = npcs.preset(self.data, "player_henry")
        self.assertEqual(({"Head": "henry", "Body": "henry_body"}, []), (henry.looks, henry.clothes))
        self.assertTrue(any("player" in n for n in henry.notes))

    def test_animals_and_unknown_souls_have_no_preset(self):
        self.assertIsNone(npcs.preset(self.data, "kmal_dog_3"))
        self.assertIsNone(npcs.preset(self.data, "nobody"))

    def test_the_souls_offered_are_the_named_humans(self):
        self.assertEqual(["player_henry", "tzel_david", "tzel_rowdy_3", "tzel_woman_5"], npcs.names(self.data))
        self.assertTrue(npcs.named(self.data, DAVID))
        self.assertFalse(npcs.named(self.data, "tzel_man_5"))

    def test_malformed_tables_are_skipped_and_named(self):
        self.assertEqual(["InventoryPreset__pockets.xml"], [os.path.basename(p) for p in self.data.unreadable])


if __name__ == "__main__":
    unittest.main()
