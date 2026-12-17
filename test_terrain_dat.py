import struct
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

from io_cryengine_importer.terrain_dat import TerrainHeader, read_header


def header_bytes(version=24, chunk_size=12_200_000, ocean=16.0):
    """A 32-byte terrain.dat header as an MWO level writes it (unit size an int)."""
    return struct.pack("<4b5i2f", version, 0, 2, 0, chunk_size, 4096, 2, 64, 128, 0.5, ocean)


def kcd2_header_bytes():
    """Version 29 (KCD2) stores the unit size as a float."""
    return struct.pack("<4b2if2i2f", 29, 0, 6, 1, 67_151_924, 2048, 1.0, 64, 32, 0.0038, 0.0)


class TestReadHeader(unittest.TestCase):
    def test_reads_every_field(self):
        self.assertEqual(read_header(header_bytes()),
                         TerrainHeader(version=24, flags=2, flags2=0, chunk_size=12_200_000,
                                       heightmap_size=4096, unit_size=2.0, sector_size=64,
                                       sectors_per_side=128, ocean_level=16.0))

    def test_ignores_what_follows_the_header(self):
        self.assertEqual(read_header(header_bytes() + b"\x07" * 100).heightmap_size, 4096)

    def test_version_28_unit_size_is_an_int(self):
        self.assertEqual(read_header(header_bytes(version=28)).unit_size, 2.0)

    def test_version_29_unit_size_is_a_float(self):
        self.assertEqual(read_header(kcd2_header_bytes()),
                         TerrainHeader(version=29, flags=6, flags2=1, chunk_size=67_151_924,
                                       heightmap_size=2048, unit_size=1.0, sector_size=64,
                                       sectors_per_side=32, ocean_level=0.0))

    def test_short_data_raises(self):
        with self.assertRaises(ValueError):
            read_header(header_bytes()[:31])

    def test_unknown_version_raises_with_the_version(self):
        with self.assertRaisesRegex(ValueError, "23"):
            read_header(header_bytes(version=23))


if __name__ == "__main__":
    unittest.main()
