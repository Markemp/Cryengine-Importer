"""Sibling .mtl variants (mtl_variants.py): <base>_<suffix>.mtl beside a host's .mtl, with the
same submaterials, grouped into one material set per suffix. No game data needed."""

import os
import sys
import tempfile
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

from io_cryengine_importer.mtl_variants import variant_sets

ROCK = "Objects/natural/rocks/rock_cliff_kh_a.mtl"
HAIR = "Objects/characters/hair/hair_01.mtl"


def mtl(*names):
    return ('<Material MtlFlags="256"><SubMaterials>'
            + "".join(f'<Material Name="{n}" Shader="Illum"/>' for n in names) + "</SubMaterials></Material>")


class VariantSetsTests(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.game = self.folder.name
        self.write(ROCK, mtl("rock", "moss"))
        self.write("Objects/natural/rocks/rock_cliff_kh_a_wet.mtl", mtl("rock", "moss"))
        self.write("Objects/natural/rocks/Rock_Cliff_KH_A_Dark.mtl", mtl("ROCK", "Moss"))  # case doesn't matter
        self.write("Objects/natural/rocks/rock_cliff_kh_a_glass.mtl", mtl("glass"))  # another part, not a variant
        self.write("Objects/natural/rocks/rock_cliff_kh_ab.mtl", mtl("rock", "moss"))  # another rock
        self.write(HAIR, mtl("hair"))
        self.write("Objects/characters/hair/hair_01_dark.mtl", mtl("hair"))
        self.write("Objects/characters/hair/hair_01_red.mtl", mtl("hair"))

    def tearDown(self):
        self.folder.cleanup()

    def write(self, name, text):
        path = os.path.join(self.game, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def test_siblings_with_the_same_submaterials_are_variants_named_after_their_suffix(self):
        self.assertEqual([("Dark", {ROCK: "Objects/natural/rocks/Rock_Cliff_KH_A_Dark.mtl"}),
                          ("Wet", {ROCK: "Objects/natural/rocks/rock_cliff_kh_a_wet.mtl"})],
                         variant_sets(self.game, [ROCK]))

    def test_one_set_per_suffix_swaps_every_mtl_that_has_it(self):
        sets = dict(variant_sets(self.game, [ROCK, HAIR]))
        self.assertEqual({ROCK: "Objects/natural/rocks/Rock_Cliff_KH_A_Dark.mtl",
                          HAIR: "Objects/characters/hair/hair_01_dark.mtl"}, sets["Dark"])
        self.assertEqual({HAIR: "Objects/characters/hair/hair_01_red.mtl"}, sets["Red"])
        self.assertEqual(["Dark", "Red", "Wet"], list(sets))

    def test_a_missing_or_unreadable_mtl_has_no_variants(self):
        self.write("Objects/broken.mtl", "not xml")
        self.write("Objects/broken_b.mtl", "not xml")
        self.assertEqual([], variant_sets(self.game, ["Objects/missing.mtl", "Objects/broken.mtl"]))


if __name__ == "__main__":
    unittest.main()
