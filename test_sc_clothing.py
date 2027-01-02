"""What Star Citizen's clothes cover (sc_clothing.py): in each body zone only the highest layer shows. No game data needed."""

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

from sc_fixtures import Game
from io_cryengine_importer.sc_clothing import BODY_ZONES, Clothing, covered, zone_names
from io_cryengine_importer.sc_entities import clothing, clothing_of

BODY = Clothing("Body", {zone: 0 for zone in BODY_ZONES}, ())
SHIRT = Clothing("Clothing_Torso_0", {"torso01": 1, "torso03": 1, "l_arm04": 1}, ())
JACKET = Clothing("Clothing_Torso_1", {"torso03": 2, "l_arm04": 2, "l_arm05_torso0": 2}, ())
SUIT = Clothing("Clothing_Torso_1", {"torso01": 2, "l_leg01": 2}, ("Clothing_Legs",))
TROUSERS = Clothing("Clothing_Legs", {"l_leg01": 1, "l_foot": 1}, ())


class CoveredTests(unittest.TestCase):
    def test_each_zone_shows_only_its_highest_layer(self):
        whole, zones = covered({"body": (BODY, set(BODY_ZONES)), "shirt": (SHIRT, {"torso01", "torso03", "l_arm04"}),
                                "jacket": (JACKET, set())})
        self.assertEqual(set(), whole)
        self.assertEqual({"body": {"torso01", "torso03", "l_arm04"}, "shirt": {"torso03", "l_arm04"}}, zones)

    def test_a_shirts_cuff_goes_under_what_covers_a_shirts_cuff(self):
        _, zones = covered({"body": (BODY, {"l_arm05"}), "shirt": (SHIRT, {"l_arm05"}), "jacket": (JACKET, set())})
        self.assertEqual({"shirt": {"l_arm05"}}, zones)  # The bare wrist still shows

    def test_an_item_hides_the_ports_it_names_and_they_cover_nothing(self):
        whole, zones = covered({"body": (BODY, {"l_foot", "l_leg01"}), "suit": (SUIT, set()), "trousers": (TROUSERS, set())})
        self.assertEqual({"trousers"}, whole)
        self.assertEqual({"body": {"l_leg01"}}, zones)

    def test_a_body_alone_is_whole(self):
        self.assertEqual((set(), {}), covered({"body": (BODY, set(BODY_ZONES))}))


class ZoneNameTests(unittest.TestCase):
    def test_a_womans_body_has_every_zone_and_a_mans_no_bra(self):
        self.assertEqual("underwear_top", zone_names(range(31))[27])
        man = zone_names(range(30))
        self.assertEqual(("l_hand", "l_arm01"), (man[26], man[27]))

    def test_other_numbers_of_zones_have_no_known_names(self):
        self.assertEqual({}, zone_names(range(16)))


class ClothingTests(unittest.TestCase):
    def setUp(self):
        g = Game()
        for name, model, kind in (("alb_jacket_01_01_01", "Objects/c/m_alb_jacket_01.skin", "Char_Clothing_Torso_1"),
                                  ("other_jacket_01", "Objects/c/m_other.skin", "Char_Clothing_Torso_1")):
            g.entity(name, None, g.model("", subs=(("Male", model),)), g.item_type(kind),
                     g.clothing((("torso03_zone", 2), ("hips_zone", 2)), ("Clothing_Hands",)),
                     folder="entities/scitem/characters/human/clothing")
        g.entity("knife", None, g.item_type("WeaponPersonal"))
        self.dcb = g.open()

    def test_an_item_gives_its_port_zones_and_what_it_hides(self):
        self.assertEqual(Clothing("Clothing_Torso_1", {"torso03": 2, "hips": 2}, ("Clothing_Hands",)),
                         clothing(self.dcb, "alb_jacket_01_01_01"))

    def test_an_item_that_isnt_clothing_has_none(self):
        self.assertIsNone(clothing(self.dcb, "knife"))

    def test_a_models_item_is_found_by_its_name(self):
        self.assertEqual("Clothing_Torso_1", clothing_of(self.dcb, "objects/c/M_ALB_jacket_01.skin").port)
        self.assertIsNone(clothing_of(self.dcb, "objects/c/m_unknown_01.skin"))


if __name__ == "__main__":
    unittest.main()
