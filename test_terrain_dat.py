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

from io_cryengine_importer.terrain_dat import TerrainHeader, TerrainTables, read_header, read_tables


def header_bytes(version=24, chunk_size=12_200_000, ocean=16.0):
    """A 32-byte terrain.dat header as an MWO level writes it (unit size an int)."""
    return struct.pack("<4b5i2f", version, 0, 2, 0, chunk_size, 4096, 2, 64, 128, 0.5, ocean)


def kcd2_header_bytes():
    """Version 29 (KCD2) stores the unit size as a float."""
    return struct.pack("<4b2if2i2f", 29, 0, 6, 1, 67_151_924, 2048, 1.0, 64, 32, 0.0038, 0.0)


def name_field(name, size=256, junk=b""):
    """A fixed-size NUL-terminated name, optionally with leftover bytes after the NUL."""
    raw = name.encode("latin1") + b"\0" + junk
    return raw + b"\0" * (size - len(raw))


def tables_bytes(vegetation=(), brushes=(), materials=()):
    data = struct.pack("<i", len(vegetation))
    data += b"".join(name_field(n) + b"\x01" * 80 for n in vegetation)  # 80 bytes of group parameters
    data += struct.pack("<i", len(brushes)) + b"".join(name_field(n) for n in brushes)
    data += struct.pack("<i", len(materials)) + b"".join(name_field(n) for n in materials)
    return data


VEGETATION = ("objects/vegetation/grass_a.cgf", "objects/vegetation/tree_b.cgf")
BRUSHES = ("objects/rocks/rock_a.cgf", "%level%/Brush/12.cgf", "objects/walls/wall_c.cgf")
MATERIALS = ("materials/terrain/grass",)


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


class TestReadTables(unittest.TestCase):
    def test_names_round_trip_and_end_offset(self):
        data = header_bytes() + tables_bytes(VEGETATION, BRUSHES, MATERIALS)
        self.assertEqual(read_tables(data),
                         TerrainTables(vegetation=list(VEGETATION), brushes=list(BRUSHES),
                                       materials=list(MATERIALS), end=len(data)))

    def test_empty_tables(self):
        data = header_bytes() + tables_bytes()
        self.assertEqual(read_tables(data), TerrainTables([], [], [], end=32 + 12))

    def test_bytes_after_the_nul_are_ignored(self):
        data = header_bytes() + struct.pack("<i", 0) + struct.pack("<i", 1) + \
            name_field("objects/a.cgf", junk=b"old/longer/name.cgf") + struct.pack("<i", 0)
        self.assertEqual(read_tables(data).brushes, ["objects/a.cgf"])

    def test_the_octree_after_the_tables_is_not_read(self):
        data = header_bytes() + tables_bytes(brushes=BRUSHES)
        self.assertEqual(read_tables(data + b"\x07" * 64).end, len(data))

    def test_truncated_table_raises(self):
        data = header_bytes() + tables_bytes(VEGETATION, BRUSHES, MATERIALS)
        with self.assertRaises(ValueError):
            read_tables(data[:-10])

    def test_unverified_version_raises_with_the_version(self):
        data = kcd2_header_bytes() + tables_bytes(brushes=BRUSHES)
        with self.assertRaisesRegex(ValueError, "29"):
            read_tables(data)


if __name__ == "__main__":
    unittest.main()
