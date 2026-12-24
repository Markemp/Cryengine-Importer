"""Tests for wardrobe.py: KCD2's clothing catalogue (CharacterComponent.xml) and equipment slots
(equipment_slot.xml). Pure Python, tiny synthetic XML."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "io_cryengine_importer"))

import wardrobe

COMPONENTS = """\ufeff<?xml version="1.0" encoding="utf-8"?>
<database><CharacterComponents version="6">
 <Component Name="Horse" Race="Horse" Gender="NotDefined">
  <Component Name="Clothing" FilePath="animals/horse/clothing/">
   <Clothing Name="BasicSaddle"><Elements>
    <SkinElement EquipmentPart="horse_back" Model="saddle/saddle.skin" Material="saddle/saddle.mtl" />
   </Elements></Clothing>
  </Component>
 </Component>
 <Component Name="Male" Race="Human" Gender="Male">
  <Component Name="Clothing" FilePath="humans/male/clothing/">
   <Clothing Name="Helmet" />
   <Clothing Name="Decor"><DerivedComponents>
   <Clothing Name="Coat05_m01" HidingGroups="UnderWaist">
    <Elements>
     <SkinElement EquipmentPart="torso" Model="torso/coat05_torso.skin" Material="torso/coat05_m01_torso.mtl" />
     <VClothElement SimBinding="torso/coat05_waist_sim.skin" EquipmentPart="waist" Model="torso/coat05_waist.skin" Material="torso/coat05_m01_waist.mtl" />
     <JointElement Name="Bottle" Joint="belt_bottle" />
    </Elements>
    <DerivedComponents>
     <Clothing Name="Coat05_m02"><Features><Feature Name="Torso" Material="Red" /></Features>
      <DerivedComponents><Clothing Name="Coat05_m02b" /></DerivedComponents>
     </Clothing>
    </DerivedComponents>
   </Clothing>
   </DerivedComponents></Clothing>
  </Component>
  <Head Name="Head" FilePath="humans/male/"><Elements>
   <SkinElement EquipmentPart="face" Model="uberlod/uberlod_head.skin" />
  </Elements><DerivedComponents>
   <Head Name="m_head_049" FilePath="humans/male/head/m_head_049"><Elements>
    <SkinElement EquipmentPart="face" Model="m_head_049.skin" Material="m_head_049_m01.mtl" />
   </Elements></Head>
  </DerivedComponents></Head>
  <Body Name="Body" FilePath="humans/male/body/"><Elements>
   <SkinElement EquipmentPart="torso" Model="../uberlod/uberlod_torso.skin" />
  </Elements><DerivedComponents>
   <Body Name="male_body_npc" Diffuse="#999999"><Elements>
    <SkinElement EquipmentPart="torso" Model="male_body_torso.skin" Material="male_body_mat.mtl" />
    <SkinElement EquipmentPart="arms" Model="dummy" />
   </Elements><DerivedComponents>
    <Body Name="m_pale"><DerivedComponents><Body Name="m_body_pale_01" Diffuse="#FFFFFF" /></DerivedComponents></Body>
    <Body Name="m_invisible"><Elements><SkinElement EquipmentPart="torso" Model="dummy" /></Elements></Body>
   </DerivedComponents></Body>
  </DerivedComponents></Body>
  <Beard Name="m_beard_06" FilePath="humans/male/beard/"><Elements>
   <SkinElement EquipmentPart="beard" Model="beards/m_beard_06.skin" Material="beard_base/m_beard_small.mtl" />
  </Elements></Beard>
  <Hair Name="Hair" FilePath="humans/male/hair/"><Elements>
   <SkinElement EquipmentPart="head" Model="../uberlod/uberlod_hair.skin" />
  </Elements><DerivedComponents>
   <Hair Name="x_hair_14" Diffuse="#1E1009"><Elements>
    <SkinElement EquipmentPart="head" Model="m_hair_14/m_hair_14.skin" Material="hair_base/m_hair_03.mtl" />
   </Elements><DerivedComponents><Hair Name="m_hair_014_black" Diffuse="#14100C" /></DerivedComponents></Hair>
  </DerivedComponents></Hair>
 </Component>
 <Component Name="Female" Race="Human" Gender="Female">
  <Component Name="Clothing" FilePath="humans/female/clothing/">
   <Clothing Name="F_Smock01_m01"><Elements>
    <SkinElement EquipmentPart="torso" Model="torso/smock01.skin" Material="torso/smock01.mtl" />
   </Elements></Clothing>
  </Component>
 </Component>
</CharacterComponents></database>"""

SLOTS = """<?xml version="1.0" encoding="us-ascii"?>
<database><EquipmentSlots version="1">
 <EquipmentSlot BodyLayerTypeId="4" Id="7" Name="body_coat" />
 <EquipmentSlot ArmorTypes="CoifSmall CoifLarge CoifMail" Id="32" Name="head_coif_padded" />
 <EquipmentSlot ArmorTypes="Cap F_Hood" Id="33" Name="head_cap" RequiresEmptySlot="head_coif_padded" />
 <EquipmentSlot ArmorTypes="KettleHat BascinetVisor" Id="34" Name="head_helmet" RequiresFilledSlot="head_coif_padded" />
 <EquipmentSlot ArmorTypes="TunicShort F_Smock" Id="1" Name="body_cloth" />
</EquipmentSlots></database>"""

MALE_CHR = "Objects/characters/humans/male/skeleton/male.chr"


class TestCatalogue(unittest.TestCase):
    def setUp(self):
        self.catalogue = wardrobe.catalogue(COMPONENTS)

    def test_clothing_has_its_skins_game_relative(self):
        coat = wardrobe.find(self.catalogue, "Coat05_m01", MALE_CHR)
        self.assertEqual((("Objects/characters/humans/male/clothing/torso/coat05_torso.skin",
                           "Objects/characters/humans/male/clothing/torso/coat05_m01_torso.mtl"),
                          ("Objects/characters/humans/male/clothing/torso/coat05_waist.skin",
                           "Objects/characters/humans/male/clothing/torso/coat05_m01_waist.mtl")), coat.elements)
        self.assertIsNone(coat.variant_of)

    def test_a_variant_wears_its_base_skins(self):
        base = wardrobe.find(self.catalogue, "Coat05_m01", MALE_CHR)
        for name in ("Coat05_m02", "Coat05_m02b"):
            variant = wardrobe.find(self.catalogue, name, MALE_CHR)
            self.assertEqual(base.elements, variant.elements)
            self.assertEqual("Coat05_m01", variant.variant_of)

    def test_a_head_has_its_skin_in_its_own_folder(self):
        head = wardrobe.find(self.catalogue, "m_head_049", MALE_CHR)
        self.assertEqual("Head", head.kind)
        self.assertEqual((("Objects/characters/humans/male/head/m_head_049/m_head_049.skin",
                           "Objects/characters/humans/male/head/m_head_049/m_head_049_m01.mtl"),), head.elements)

    def test_a_body_variant_wears_its_base_skins_but_no_dummies(self):
        body = wardrobe.find(self.catalogue, "m_body_pale_01", MALE_CHR)
        self.assertEqual((("Objects/characters/humans/male/body/male_body_torso.skin",
                           "Objects/characters/humans/male/body/male_body_mat.mtl"),), body.elements)

    def test_a_component_whose_only_model_is_a_dummy_wears_nothing(self):
        self.assertEqual((), next(c for c in self.catalogue if c.name == "m_invisible").elements)

    def test_paths_going_up_a_folder_are_resolved(self):
        self.assertEqual((("Objects/characters/humans/male/uberlod/uberlod_torso.skin", ""),),
                         wardrobe.find(self.catalogue, "Body", MALE_CHR).elements)

    def test_a_hair_colour_is_its_tint(self):
        hair = wardrobe.find(self.catalogue, "m_hair_014_black", MALE_CHR)
        self.assertEqual(("Hair", "#14100C"), (hair.kind, hair.tint))
        self.assertEqual("Objects/characters/humans/male/hair/m_hair_14/m_hair_14.skin", hair.elements[0][0])

    def test_a_beard_is_fitted_to_its_head(self):
        beard, head = (wardrobe.find(self.catalogue, n, MALE_CHR) for n in ("m_beard_06", "m_head_049"))
        self.assertEqual((("Objects/characters/humans/male/head/m_head_049/beards/m_beard_06.skin",
                           "Objects/characters/humans/male/beard/beard_base/m_beard_small.mtl"),), wardrobe.fitted(beard, head))

    def test_heads_and_hair_are_not_offered_as_clothing(self):
        self.assertNotIn("m_head_049", wardrobe.names(self.catalogue, MALE_CHR))

    def test_a_character_is_offered_its_own_gender_clothing(self):
        self.assertEqual(["Coat05_m01", "Coat05_m02", "Coat05_m02b"], wardrobe.names(self.catalogue, MALE_CHR))  # Not Decor
        self.assertEqual(["F_Smock01_m01"], wardrobe.names(self.catalogue, "objects/characters/humans/female/female.chr"))
        self.assertIsNone(wardrobe.find(self.catalogue, "F_Smock01_m01", MALE_CHR))

    def test_a_character_from_another_game_is_offered_nothing(self):
        self.assertEqual([], wardrobe.names(self.catalogue, "Objects/mechs/atlas/body/atlas.chr"))


class TestSlots(unittest.TestCase):
    def setUp(self):
        self.rules = wardrobe.slot_rules(SLOTS)

    def test_armour_type_is_the_longest_known_prefix(self):
        self.assertEqual("TunicShort", wardrobe.armor_type("TunicShort05_m09", self.rules))
        self.assertEqual("F_Smock", wardrobe.armor_type("F_Smock01_m01", self.rules))
        self.assertEqual("BascinetVisor", wardrobe.armor_type("BascinetVisorZizka_m01", self.rules))
        self.assertEqual("Hood", wardrobe.armor_type("HoodGodwin_m01", self.rules))
        self.assertEqual("CoifMail", wardrobe.armor_type("CoifMailZizka_m01", self.rules))
        self.assertIsNone(wardrobe.armor_type("prop_BascinetVisor02_m01_helmet", self.rules))

    def test_slot_from_the_games_armour_types(self):
        self.assertEqual("body_cloth", wardrobe.slot_for("TunicShort05_m09", self.rules))
        self.assertEqual("head_helmet", wardrobe.slot_for("KettleHat02_m01", self.rules))

    def test_types_the_data_leaves_out_use_the_table(self):
        self.assertEqual("body_coat", wardrobe.slot_for("Coat05_m01", self.rules))
        self.assertEqual("boot", wardrobe.slot_for("BootsKnee03_m02", self.rules))

    def test_unknown_types_take_their_own_name(self):
        self.assertEqual("Spectacles01", wardrobe.slot_for("Spectacles01", self.rules))

    def test_broken_rules_are_described(self):
        self.assertEqual(["head_helmet needs head_coif_padded filled"],
                         wardrobe.broken_rules({"head_helmet"}, self.rules))
        self.assertEqual(["head_cap needs head_coif_padded empty"],
                         wardrobe.broken_rules({"head_cap", "head_coif_padded"}, self.rules))
        self.assertEqual([], wardrobe.broken_rules({"head_helmet", "head_coif_padded", "Spectacles01"}, self.rules))


if __name__ == "__main__":
    unittest.main()
