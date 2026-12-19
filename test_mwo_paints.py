"""Tests for mwo_paints: the camos MWO's PaintStats.xml offers a mech (no bpy)."""

import os
import sys
import tempfile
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

from io_cryengine_importer.mwo_paints import camo_sets, camos, colors

PAINT_STATS = """<PaintStats DefaultColor="0x666633" DefaultSkinPath="objects/mechs/skins/">
  <MechPaintGroups>
    <MechPaintGroup Name="atlas" IDs="16,17,103" />
    <MechPaintGroup Name="cicada" IDs="339" />
  </MechPaintGroups>
  <PaintSchemeList>
    <PaintCustomization OneShotID="5000" name="Default" category="@ui_skincat_Default">
      <PaintStats PermanentID="5000" MechGroup="atlas" MTL="objects/mechs/atlas/body/atlas_body" />
      <PaintStats PermanentID="5000" MechIDs="103" MTL="objects/mechs/skins/hero_a/atlas_hero_a" />
      <PaintStats PermanentID="5000" MechIDs="339" MTL="objects/mechs/skins/hero_a/cicada_hero_a" />
    </PaintCustomization>
    <PaintCustomization OneShotID="21400" name="Applejack" FileName="applejack_a">
      <PaintStats PermanentID="21410" MechIDs="339" MTL="objects/mechs/skins/applejack_a/cicada_applejackhex_a" />
      <PaintStats PermanentID="21411" MechGroup="atlas" />
    </PaintCustomization>
    <PaintCustomization OneShotID="21500" name="Blood" FileName="blood_a">
      <PaintStats PermanentID="21510" MechGroup="atlas" />
    </PaintCustomization>
    <PaintCustomization OneShotID="21600" name="Gone" FileName="gone_a">
      <PaintStats PermanentID="21610" MechGroup="atlas" />
    </PaintCustomization>
  </PaintSchemeList>
</PaintStats>"""


class CamosTests(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.game = self.folder.name
        for path in ("objects/mechs/skins/hero_a/atlas_hero_a.mtl", "objects/mechs/skins/hero_a/cicada_hero_a.mtl",
                     "objects/mechs/skins/applejack_a/atlas_applejack_a.mtl",
                     "objects/mechs/skins/applejack_a/cicada_applejackhex_a.mtl",
                     "Objects/Mechs/Skins/Blood_A/Atlas_Blood_A.mtl"):  # Case differs on disk
            full = os.path.join(self.game, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            open(full, "w").close()
        self.root = ET.fromstring(PAINT_STATS)

    def tearDown(self):
        self.folder.cleanup()

    def test_a_mechs_camos_are_named_with_their_mtl(self):
        # No MTL: DefaultSkinPath/<FileName>/<mech>_<FileName>.mtl. The Default entry
        # is the mech's own .mtl, not a camo; a variant's hero skin is named after its .mtl.
        self.assertEqual([("atlas_hero_a", "objects/mechs/skins/hero_a/atlas_hero_a.mtl"),
                          ("Applejack", "objects/mechs/skins/applejack_a/atlas_applejack_a.mtl"),
                          ("Blood", "objects/mechs/skins/blood_a/atlas_blood_a.mtl")],
                         camos(self.root, "atlas", self.game))

    def test_a_camos_own_mtl_wins(self):
        self.assertEqual([("cicada_hero_a", "objects/mechs/skins/hero_a/cicada_hero_a.mtl"),
                          ("Applejack", "objects/mechs/skins/applejack_a/cicada_applejackhex_a.mtl")],
                         camos(self.root, "cicada", self.game))

    def test_the_mech_is_matched_in_any_case(self):
        self.assertEqual(3, len(camos(self.root, "Atlas", self.game)))

    def test_a_mech_without_a_paint_group_has_none(self):
        self.assertEqual([], camos(self.root, "urbanmech", self.game))


class CamoSetsTests(CamosTests):

    def test_each_camo_swaps_the_mechs_body_mtl(self):
        path = os.path.join(self.game, "Libs", "Items", "PaintStats.xml")
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as f:
            f.write(b"\xef\xbb\xbf" + PAINT_STATS.encode())  # The game's has a byte-order mark
        body = "Objects/mechs/atlas/body/atlas_body.mtl"
        sets = camo_sets(self.game, "atlas", body)
        self.assertEqual(("Applejack", {body: "objects/mechs/skins/applejack_a/atlas_applejack_a.mtl"}), sets[1])
        self.assertEqual(3, len(sets))

    def test_a_game_without_paint_stats_has_none(self):
        self.assertEqual([], camo_sets(self.game, "atlas", "Objects/mechs/atlas/body/atlas_body.mtl"))


COLOR_STATS = """<ColorStats>
  <ColorCodes>
    <Color id="10000" label="@ui_Col_Basic_Free_Red" value="0x703737" />
    <Color id="10305" label="@ui_Col_Impossible_Pink" value="0xF64CD4" />
    <Color id="10400" value="0xFFFFFF" />
  </ColorCodes>
  <ColorPalettes>
    <Palette label="@ui_Pal_Basic" mask="0" codes="10000" />
  </ColorPalettes>
</ColorStats>"""


class ColorsTests(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.game = self.folder.name

    def tearDown(self):
        self.folder.cleanup()

    def test_the_named_colours_in_srgb_named_after_their_labels(self):
        path = os.path.join(self.game, "Libs", "Items", "ColorStats.xml")
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as f:
            f.write(b"\xef\xbb\xbf" + COLOR_STATS.encode())
        found = colors(self.game)
        self.assertEqual(["Basic Free Red", "Impossible Pink", "10400"], [name for name, _ in found])
        for actual, expected in zip(found[0][1], (0x70 / 255, 0x37 / 255, 0x37 / 255)):
            self.assertAlmostEqual(expected, actual)

    def test_a_game_without_color_stats_has_none(self):
        self.assertEqual([], colors(self.game))


if __name__ == "__main__":
    unittest.main()
