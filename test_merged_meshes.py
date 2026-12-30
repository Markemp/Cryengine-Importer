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


from terrain_fixtures import merged_sector_block as block
from io_cryengine_importer import merged_meshes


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


if __name__ == "__main__":
    unittest.main()
