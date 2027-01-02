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


from terrain_fixtures import grass_block, merged_sector_block as block
from io_cryengine_importer import merged_meshes
from io_cryengine_importer.regions import Area, Region


class TestReadSectors(unittest.TestCase):
    def test_instances_by_vegetation_type(self):
        # Crysis 3's Fields: sector_100_10_7.dat holds blocks of grass (type 45, 46...), each repeating the header
        data = block(100, 10, 7, 45, [(0, 65535, 32768, 64, 0), (65535, 0, 0, 128, 64)]) + block(100, 10, 7, 46, [(0, 0, 0, 32, 0)])
        types = merged_meshes.read_sectors([data])
        self.assertEqual([45, 46], sorted(types))
        positions, matrices = types[45]
        self.assertEqual(2, len(positions) // 3)
        for got, want in zip(positions[:3], (1600, 176, 120)):  # (sector + offset / 65535) * 16 m
            self.assertAlmostEqual(want, got, places=3)
        self.assertAlmostEqual(1.0, matrices[0], places=5)  # Scale byte / 64, no rotation: column-major
        self.assertEqual(list(positions[:3]), list(matrices[12:15]))
        turn = 64 / 255 * 2 * math.pi  # The angle byte turns about z, as terrain.dat's vegetation
        second = matrices[16:32]
        for got, want in zip((second[0], second[1], second[10]), (2 * math.cos(turn), 2 * math.sin(turn), 2)):
            self.assertAlmostEqual(want, got, places=5)

    def test_only_instances_in_the_region(self):
        data = block(0, 0, 0, 3, [(0, 0, 0, 64, 0), (65535, 65535, 0, 64, 0)]) + block(5, 5, 0, 3, [(0, 0, 0, 64, 0)])
        positions, _ = merged_meshes.read_sectors([data], square=(0, 0, 10, 10))[3]
        self.assertEqual([0, 0, 0], list(positions))

    def test_a_file_that_is_not_a_sector(self):
        with self.assertRaises(ValueError):
            merged_meshes.read_sectors([b"\0" * 24])


GRASS, FERN = "71f21aef-16ab-4c60-a1b6-f5e752a18cdc", "63e98672-69f0-4861-ab24-7f5d99ebba37"
UP, QUARTER, FALLEN = (0, 0, 0, 127), (0, 0, 90, 90), (90, 0, 0, 90)  # Turned a quarter about z; tipped a quarter about x


class TestKcd2Grass(unittest.TestCase):
    """KCD2's blocks name their plant by a hash of its group's GUID and turn each plant any way."""
    MODELS = {GRASS: "objects/grass.cgf", FERN: "objects/fern.cgf"}

    def read(self, *sectors, area=None):
        return merged_meshes.read_groups(sectors, self.MODELS, area)

    def test_plants_by_model(self):
        grass, fern = map(merged_meshes.group_hash, (GRASS, FERN))
        plants, unlisted = self.read(grass_block(2, 0, 1, grass, [(0, 65535, 0, 128, UP)]) + grass_block(2, 0, 1, fern, [(0, 0, 0, 64, UP)]),
                                     grass_block(0, 0, 0, grass, [(0, 0, 65535, 64, UP)]), grass_block(0, 0, 0, 7, [(0, 0, 0, 64, UP)] * 3))
        self.assertEqual(({"objects/grass.cgf", "objects/fern.cgf"}, 3), (set(plants), unlisted))
        positions, matrices = plants["objects/grass.cgf"]
        self.assertEqual([32, 16, 16, 0, 0, 16], [round(float(v), 3) for v in positions])
        self.assertEqual([2, 0, 0, 0, 0, 2, 0, 0, 0, 0, 2, 0, 32, 16, 16, 1], [round(float(v), 3) for v in matrices[:16]])

    def test_plants_are_turned(self):
        for turn, x_axis, z_axis in ((QUARTER, (0, 1, 0), (0, 0, 1)), (FALLEN, (1, 0, 0), (0, -1, 0))):
            plants, _ = self.read(grass_block(0, 0, 0, merged_meshes.group_hash(GRASS), [(0, 0, 0, 64, turn)]))
            matrix = [round(float(v), 3) for v in plants["objects/grass.cgf"][1]]
            self.assertEqual((x_axis, z_axis), (tuple(matrix[:3]), tuple(matrix[8:11])))

    def test_only_the_region(self):
        sector = grass_block(0, 0, 0, merged_meshes.group_hash(GRASS), [(0, 0, 0, 64, UP), (65535, 0, 0, 64, UP)])
        plants, _ = self.read(sector, area=Area(Region(centres=((16, 0),), reach=6)))
        self.assertEqual([16, 0, 0], list(plants["objects/grass.cgf"][0]))
        self.assertEqual({}, self.read(sector, area=Area(Region(centres=((150, 0),), reach=6)))[0])

    def test_sector_files_by_region(self):
        wanted = [merged_meshes.sector_wanted(merged_meshes.FOLDER + name, (16, 0, 31, 15)) for name in
                  ("sector_1_0_0_0.dat", "sector_0_0_0_0.dat", "sector_2_1_0.dat", "mmrm_used_meshes.lst")]
        self.assertEqual([True, True, False, False], wanted)  # The second reaches its edge
        self.assertTrue(merged_meshes.sector_wanted(merged_meshes.FOLDER + "sector_9_9_0.dat", None))

    def test_a_broken_file_is_an_error(self):
        with self.assertRaises(ValueError):
            self.read(grass_block(0, 0, 0, 1, [(0, 0, 0, 64, UP)])[:-4])


if __name__ == "__main__":
    unittest.main()
