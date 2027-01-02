"""Tests for regions.py: the parts of a KCD2 map the user loads."""

import sys
import unittest
from unittest.mock import MagicMock

for name in ("bpy", "bpy.types", "bpy.utils", "bpy.props", "bpy_extras", "bpy_extras.io_utils", "mathutils", "rna_prop_ui"):
    sys.modules[name] = MagicMock()
sys.modules["bpy"].types.Operator = type("Operator", (), {})
sys.modules["bpy"].types.Panel = type("Panel", (), {})
sys.modules["bpy_extras"].io_utils.ImportHelper = type("ImportHelper", (), {})
sys.modules["bpy_extras"].io_utils.orientation_helper = lambda **kw: lambda cls: cls
sys.modules["bpy_extras.io_utils"] = sys.modules["bpy_extras"].io_utils

import json
from types import SimpleNamespace

from io_cryengine_importer.regions import Area, Region, sectors

LEVEL = SimpleNamespace(sector_size=64, heightmap_size=256, unit_size=1)
YARD = ((0, 0), (10, 0), (10, 10), (5, 5), (0, 10))  # Notched at the top


def held(area, *points):
    return area.holds(*zip(*points)).tolist()


class TestRegion(unittest.TestCase):
    def test_a_circle_is_exact(self):
        self.assertEqual([True, True, False], held(Region(centres=((10, 10),), reach=5), (10, 10), (13, 14), (14, 14)))

    def test_an_outline_and_its_margin(self):
        points = (2, 2), (5, 8), (-1, 5), (-3, 5), (12, 12)
        self.assertEqual([True, False, False, False, False], held(Region(outline=YARD), *points))
        self.assertEqual([True, False, True, False, False], held(Region(outline=YARD, reach=2), *points))
        self.assertEqual([True, True, True, True, True], held(Region(outline=YARD, reach=3), *points))

    def test_buildings_take_what_is_nearest_to_them(self):
        street = Region(centres=((0, 0), (10, 0)), rivals=((20, 0),), reach=8)
        self.assertEqual([True, True, False, False], held(street, (0, 7), (14, 0), (16, 0), (0, 9)))

    def test_it_can_be_stored(self):
        for region in (Region("a", outline=YARD, reach=20), Region("b", centres=((1.5, 2),), rivals=((3, 4),), reach=30)):
            self.assertEqual(region, Region.load(json.loads(json.dumps(region._asdict()))))

    def test_the_square_around_it(self):
        self.assertEqual((-2, -2, 12, 12), Region(outline=YARD, reach=2).square)
        self.assertEqual((-5, -5, 15, 5), Region(centres=((0, 0), (10, 0)), rivals=((99, 0),), reach=5).square)


class TestArea(unittest.TestCase):
    def test_what_another_region_has_is_left_to_it(self):
        area = Area(Region(centres=((0, 0),), reach=10), (Area(Region(centres=((10, 0),), reach=5)),))
        self.assertEqual([True, False, False], held(area, (0, 0), (6, 0), (12, 0)))

    def test_what_comes_whole(self):
        area = Area(Region(centres=((0, 0),), reach=10), (Area(Region(centres=((20, 0),), reach=5)),))
        for expected, xs in ((True, (9, 13)), (False, (11, 13)), (False, (9, 16))):
            self.assertIs(expected, area.takes_whole(xs, (0, 0)))

    def test_among_rivals_a_building_goes_by_its_middle(self):
        """Houses of a terrace touch: each would bring in the next."""
        left, right = Region(centres=((0, 0),), rivals=((10, 0),), reach=30), Region(centres=((10, 0),), rivals=((0, 0),), reach=30)
        house = (4, 8, 12), (0, 0, 0)
        self.assertEqual([False, True], [Area(r).takes_whole(*house) for r in (left, right)])

    def test_what_a_region_left_to_one_now_gone_can_come_back(self):
        first, second = Region(centres=((0, 0),), reach=10), Region(centres=((10, 0),), reach=10)
        left = Area(second, (Area(first),))  # The first is removed, and added again
        again = Area(first, (left,))
        self.assertEqual([True, True, False], held(again, (-5, 0), (5, 0), (15, 0)))
        self.assertTrue(again.takes_whole((5, 6), (0, 0)))


class TestSectors(unittest.TestCase):
    def test_the_terrain_under_a_region_in_whole_sectors(self):
        self.assertEqual({(0, 0), (1, 0)}, sectors(Region(centres=((64, 10),), reach=5), LEVEL))
        self.assertEqual({(3, 3)}, sectors(Region(centres=((250, 250),), reach=20), LEVEL))  # Not past its edge

    def test_a_region_off_the_level_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "outside the 256 m level"):
            sectors(Region("here", centres=((-50, 10),), reach=5), LEVEL)


if __name__ == "__main__":
    unittest.main()
