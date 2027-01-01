"""Tests for hlods.py: KCD2's placed models and plants."""

import dataclasses
import math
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


from terrain_fixtures import HLOD_BOX as BOX, hlods_bytes, model_bytes, plant_bytes
from io_cryengine_importer import hlods
from io_cryengine_importer.regions import Area, Region
from io_cryengine_importer.terrain_dat import TerrainTables

TABLES = TerrainTables(vegetation=["Objects/tree.cgf", "objects/natural/vegetation/Leaves/leaves_a.cgf"],
                       brushes=["objects/wall.cgf", "data/levels/town/cestool/roof.cgf", "Objects/HLODs/town_1.cgf", "hlods/structures/tower.cgf"],
                       materials=["materials/snow"], end=0)


def matrix_at(x, y, z=0.0):
    return (1.0, 0.0, 0.0, x, 0.0, 1.0, 0.0, y, 0.0, 0.0, 1.0, z)


class TestHlods(unittest.TestCase):
    def read(self, *children, area=None):
        return hlods.read(*hlods_bytes(("root", [], children)), TABLES, area)

    def test_record_sizes(self):
        self.assertEqual((104, 64), (len(model_bytes(0, matrix_at(0, 0))), len(plant_bytes(0, 0, 0))))

    def test_models_are_placed_in_their_group(self):
        placements, plants = self.read(("Main", [model_bytes(0, matrix_at(5, 6, 7))], [
            ("city", [model_bytes(0, matrix_at(1, 2), material=0)], [])]))
        self.assertEqual([("objects/wall.cgf", matrix_at(5, 6, 7), "brush", "wall", "Main", None, BOX),
                          ("objects/wall.cgf", matrix_at(1, 2), "brush", "wall", "Main/city", "materials/snow", BOX)],
                         [(p.mesh, p.matrix, p.kind, p.name, p.layer, p.material, p.bounds) for p in placements])
        self.assertEqual({}, plants)

    def test_paths_from_the_games_root_lose_their_data_folder(self):
        placements, _ = self.read(("Main", [model_bytes(1, matrix_at(0, 0))], []))
        self.assertEqual("levels/town/cestool/roof.cgf", placements[0].mesh)

    def test_far_stand_ins_are_left_out(self):
        self.assertEqual([], self.read(("Main", [model_bytes(2, matrix_at(0, 0)), model_bytes(3, matrix_at(0, 0))], []))[0])

    def test_plants_are_matrices_by_model(self):
        _, plants = self.read(("v_1", [plant_bytes(1, 1, 2, 3)], []),
                              ("v_2", [plant_bytes(1, 4, 5, 6, scale=2, angle=255), plant_bytes(0, 7, 8)], []))
        self.assertEqual({0, 1}, set(plants))
        positions, matrices = plants[1]
        self.assertEqual([1, 2, 3, 4, 5, 6], list(positions))
        self.assertEqual([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 1, 2, 3, 1], list(matrices[:16]))
        for expected, value in zip([2, 0, 0, 0, 0, 2, 0, 0, 0, 0, 2, 0, 4, 5, 6, 1], matrices[16:]):
            self.assertAlmostEqual(expected, value, 5)  # 255 is a whole turn

    def test_plants_turn_about_z_as_terrain_dats(self):
        _, plants = self.read(("v", [plant_bytes(0, 0, 0, angle=51)], []))
        c, s = math.cos(math.radians(72)), math.sin(math.radians(72))
        for expected, value in zip([c, s, 0, 0, -s, c, 0, 0], plants[0][1]):
            self.assertAlmostEqual(expected, value, 5)

    def test_the_backdrop_is_the_levels_not_a_regions(self):
        tables = dataclasses.replace(TABLES, brushes=["objects/wall.cgf", "Objects/Panorama/hill.cgf"])
        tree, data = hlods_bytes(("root", [], [("Main", [model_bytes(0, matrix_at(5, 5))], []), ("horizon", [model_bytes(1, matrix_at(5, 5))], [])]))
        self.assertEqual([("hill", "horizon")], [(p.name, p.layer) for p in hlods.backdrop(tree, data, tables)])
        self.assertEqual(["wall"], [p.name for p in hlods.read(tree, data, tables, Area(Region(centres=((5, 5),), reach=6)))[0]])
        self.assertEqual(["wall", "hill"], [p.name for p in hlods.read(tree, data, tables)[0]])

    def test_only_what_is_in_the_region(self):
        placements, plants = self.read(
            ("Main", [model_bytes(0, matrix_at(5, 5)), model_bytes(0, matrix_at(50, 5))], []),
            ("v", [plant_bytes(0, 5, 5), plant_bytes(0, 5, 50), plant_bytes(1, 50, 50)], []), area=Area(Region(centres=((5, 5),), reach=6)))
        self.assertEqual([matrix_at(5, 5)], [p.matrix for p in placements])
        self.assertEqual({0: [5, 5, 0]}, {i: list(p) for i, (p, _) in plants.items()})

    def building(self, area):
        """A house whose interior reaches further east, and a loose barrel beside it."""
        placements, _ = self.read(("Main", [model_bytes(0, matrix_at(9, 0))], [
            ("house:Prefab", [model_bytes(0, matrix_at(0, 0)), model_bytes(0, matrix_at(10, 0))], [
                ("house(interior):Interior", [model_bytes(0, matrix_at(14, 0))], [])])]), area=area)
        return sorted((p.layer.rpartition("/")[2], p.matrix[3]) for p in placements)

    def test_buildings_come_in_whole_or_not_at_all(self):
        whole = [("house", 0), ("house", 10), ("house(interior)", 14)]
        self.assertEqual(whole, self.building(Area(Region(centres=((-1, 0),), reach=2))))
        self.assertEqual([("Main", 9)] + whole, self.building(Area(Region(centres=((9, 0),), reach=2))))
        self.assertEqual([], self.building(Area(Region(centres=((5, 0),), reach=2))))

    def test_buildings_another_region_has_are_left_to_it(self):
        west, east = Region(centres=((-1, 0),), reach=2), Region(centres=((9, 0),), reach=2)
        self.assertEqual([("Main", 9)], self.building(Area(east, (Area(west),))))

    def test_what_it_cannot_read_is_an_error(self):
        for name, children in (("unknown kind", [("a", [b"\x09" + bytes(103)], [])]),
                               ("half a record", [("a", [model_bytes(0, matrix_at(0, 0))[:-8]], [])]),
                               ("model past the table", [("a", [model_bytes(4, matrix_at(0, 0))], [])]),
                               ("plant past the table", [("a", [plant_bytes(2, 0, 0)], [])]),
                               ("material past the table", [("a", [model_bytes(0, matrix_at(0, 0), material=1)], [])])):
            with self.subTest(name), self.assertRaises(ValueError):
                self.read(*children)
        xml, data = hlods_bytes(("root", [], [("a", [plant_bytes(0, 0, 0)], [])]))
        for name, bad in (("cut short", (xml, data[:-4])), ("not XML", (b"<HLod", data)), ("version", (xml, b"\x03" + data[1:]))):
            with self.subTest(name), self.assertRaises(ValueError):
                hlods.read(*bad, TABLES)

    def test_litter_is_told_by_its_folder(self):
        self.assertEqual([False, True], [hlods.is_litter(mesh) for mesh in TABLES.vegetation])


if __name__ == "__main__":
    unittest.main()
