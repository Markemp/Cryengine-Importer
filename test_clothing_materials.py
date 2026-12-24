"""Tests for clothing_materials.py: KCD2's %CLOTHING_SYSTEM% tints. Pure Python, tiny synthetic XML."""

import math
import os
import sys
import tempfile
import unittest

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "io_cryengine_importer"))

import clothing_materials as cm
import wardrobe

MATERIALS = """\ufeff<?xml version="1.0" encoding="utf-8"?>
<database><ClothingMaterials version="1">
 <Material Name="Textile" TextureId="5" Saturation="0" TileU="10" TileV="10" GrimeDiffuse="#332A20">
  <Material Name="Wool" TextureId="31" Hue="0" Brightness="1" Specular="#565656" TileU="15" TileV="15" AlphaTest="35">
   <Material Name="Wool_green" Hue="245" Saturation="0.1" RotateUV="90" OffsetU="0.25">
    <Material Name="Wool_green_medium" Brightness="1.5" Smoothness="255" />
   </Material>
  </Material>
  <Material Name="PlaceholderTextile" />
  <Material Name="NoDraw" AlphaTest="200" />
 </Material>
</ClothingMaterials></database>"""

COMPONENTS = """<database><CharacterComponents version="6">
 <Component Name="Male" Race="Human" Gender="Male">
  <Component Name="Clothing" FilePath="humans/male/clothing/">
   <Clothing Name="Coat"><Elements><SkinElement Model="coat.skin" Material="coat.mtl" /></Elements>
    <Features><Feature Name="CoatBase" Material="PlaceholderTextile" /></Features>
    <DerivedComponents>
     <Clothing Name="Coat_m01">
      <Features><Feature Name="CoatBase" Material="Wool_green_medium" TileU="2" TileV="1.5" />
       <Feature Name="BeltBase" Material="Wool" /></Features>
      <DerivedComponents><Clothing Name="Coat_m02"><Features><Feature Name="BeltBase" Material="Textile" />
       <Feature Name="CoatBase" TileU="3" TileV="3" OffsetV="0.5" RotateUV="90" /></Features></Clothing></DerivedComponents>
     </Clothing>
    </DerivedComponents>
   </Clothing>
  </Component>
 </Component>
</CharacterComponents></database>"""

MTL = """<Material Shader="Illum" StringGenMask="%CLOTHING_SYSTEM%NORMAL_MAP">
 <PublicParams MacroDiffuseScale="1.47" MacroBumpScale="1.6" MacroGlossScale="0.5" />
 <FeatureSlots Slot02="BeltBase" Slot05="CoatBase" />
</Material>"""

MALE = "characters/humans/male/man.chr"


class TestTints(unittest.TestCase):
    def setUp(self):
        self.tints = cm.tints(MATERIALS)

    def test_attributes_come_from_the_nearest_ancestor_that_sets_them(self):
        tint = self.tints["Wool_green_medium"]
        self.assertEqual((31, 245.0, 0.1, 1.5), (tint.texture_id, tint.hue, tint.saturation, tint.brightness))
        self.assertEqual((15.0, 15.0), tint.tile)
        self.assertEqual((90.0, (0.25, 0.0)), (tint.rotate, tint.offset))
        self.assertEqual(1.0, tint.smoothness)

    def test_alpha_test_is_a_hundredth_of_the_tables(self):
        # The shader clips atlas alpha below it, and hides a feature whose alpha test is 1 or more
        self.assertEqual((0.35, 2.0, 0.0), (self.tints["Wool_green_medium"].alpha_test, self.tints["NoDraw"].alpha_test,
                                            self.tints["Textile"].alpha_test))

    def test_specular_is_linear(self):
        self.assertAlmostEqual(0.0931, self.tints["Wool"].specular[0], places=3)

    def test_defaults_where_nothing_sets_them(self):
        tint = self.tints["Textile"]
        self.assertEqual((0.0, 0.0, 1.0), (tint.hue, tint.saturation, tint.brightness))
        self.assertEqual((0.0, (0.0, 0.0)), (tint.rotate, tint.offset))
        self.assertEqual(cm.DEFAULT_SMOOTHNESS, tint.smoothness)

    def test_a_feature_scales_its_materials_tiling_and_adds_its_offset_and_rotation(self):
        tint = cm.for_feature(self.tints["Wool_green_medium"], wardrobe.Feature("Wool_green_medium", (2.0, 1.5), (0.5, 0.25), 10.0))
        self.assertEqual(((30.0, 22.5), (0.75, 0.25), 100.0), (tint.tile, tint.offset, tint.rotate))


class TestHsv(unittest.TestCase):
    def apply(self, colour, hue, saturation, brightness):
        rows = cm.hsv_matrix(hue, saturation, brightness)
        return tuple(sum(r * c for r, c in zip(row, colour)) for row in rows)

    def test_grey_input_stays_grey_whatever_the_hue(self):
        r, g, b = self.apply((0.5, 0.5, 0.5), 245, 0.1, 1.5)
        self.assertAlmostEqual(r, g, places=2)
        self.assertAlmostEqual(g, b, places=2)

    def test_the_games_wool_green(self):
        r, g, b = self.apply((0.5, 0, 0), 245, 0.1, 1.5)  # The textile atlas is red: hue makes the colour
        self.assertEqual((0.191, 0.256, 0.149), (round(r, 3), round(g, 3), round(b, 3)))

    def test_no_change_is_nearly_the_identity(self):  # The game's constants are off by 0.001
        self.assertEqual((0.2, 0.4, 0.6), tuple(round(v, 2) for v in self.apply((0.2, 0.4, 0.6), 0, 1, 1)))


class TestFeatures(unittest.TestCase):
    def setUp(self):
        self.clothes = wardrobe.catalogue(COMPONENTS)

    def test_a_pieces_features_with_their_tiling(self):
        coat = wardrobe.find(self.clothes, "Coat_m01", MALE)
        self.assertEqual({"CoatBase": wardrobe.Feature("Wool_green_medium", (2.0, 1.5), (0.0, 0.0), 0.0),
                          "BeltBase": wardrobe.Feature("Wool", (1.0, 1.0), (0.0, 0.0), 0.0)}, coat.features)

    def test_a_variant_overrides_its_bases_features_by_name(self):
        coat = wardrobe.find(self.clothes, "Coat_m02", MALE)
        self.assertEqual({"CoatBase": wardrobe.Feature("Wool_green_medium", (3.0, 3.0), (0.0, 0.5), 90.0),
                          "BeltBase": wardrobe.Feature("Textile", (1.0, 1.0), (0.0, 0.0), 0.0)}, coat.features)
        # A feature naming no material keeps the one it inherits, with its own tiling

    def test_templates_with_only_placeholder_materials_arent_offered(self):
        self.assertEqual(["Coat_m01", "Coat_m02"], wardrobe.names(self.clothes, MALE))


class TestMtl(unittest.TestCase):
    def test_clothing_mtls_slots_and_macro_scales(self):
        info = cm.clothing_mtl(MTL)
        self.assertEqual({2: "BeltBase", 5: "CoatBase"}, info.slots)
        self.assertEqual((1.47, 1.6, 0.5), (info.diffuse_scale, info.bump_scale, info.gloss_scale))

    def test_other_mtls_arent_clothing(self):
        self.assertIsNone(cm.clothing_mtl('<Material Shader="Illum" StringGenMask="%NORMAL_MAP" />'))


class TestAtlas(unittest.TestCase):
    def test_atlas_files_by_texture_id(self):
        with tempfile.TemporaryDirectory() as game:
            folder = os.path.join(game, "EngineAssets", "Textures", "MaterialAtlas", "Diffuse")
            os.makedirs(folder)
            open(os.path.join(folder, "031_wool_diff.dds"), "w").close()
            self.assertEqual("EngineAssets/Textures/MaterialAtlas/Diffuse/031_wool_diff.dds", cm.atlas_file(game, "Diffuse", 31))
            self.assertIsNone(cm.atlas_file(game, "Diffuse", 32))
            self.assertIsNone(cm.atlas_file(game, "Normal", 31))

    def test_atlas_gloss_is_written_beside_its_normal_map(self):
        with tempfile.TemporaryDirectory() as game:
            folder = os.path.join(game, "EngineAssets", "Textures", "MaterialAtlas", "Normal")
            os.makedirs(folder)
            open(os.path.join(folder, "031_wool_ddna.dds"), "w").close()
            self.assertIsNone(cm.atlas_gloss(game, 31))  # DDS-Unsplitter before 1.3.0 writes none
            open(os.path.join(folder, "031_wool_ddna_gloss.dds"), "w").close()
            self.assertEqual("EngineAssets/Textures/MaterialAtlas/Normal/031_wool_ddna.dds", cm.atlas_file(game, "Normal", 31))
            self.assertEqual("EngineAssets/Textures/MaterialAtlas/Normal/031_wool_ddna_gloss.dds", cm.atlas_gloss(game, 31))
            self.assertIsNone(cm.atlas_gloss(game, 32))


if __name__ == "__main__":
    unittest.main()
