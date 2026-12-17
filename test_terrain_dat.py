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

from io_cryengine_importer.terrain_dat import (TerrainHeader, TerrainTables, read_header, read_tables, skip_terrain,
                                               read_objects, BrushRecord, VegetationRecord)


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


def quadtree_header(sectors_per_side):
    """64 m sectors of 2 m units, so each node carries log2(32) = 5 LOD error floats."""
    return TerrainHeader(version=24, flags=2, flags2=0, chunk_size=0, heightmap_size=32 * sectors_per_side,
                         unit_size=2.0, sector_size=64, sectors_per_side=sectors_per_side, ocean_level=0.0)


def node_bytes(size=0, surface_types=b"", version=7):
    """One quadtree node: 44-byte header, size x size uint16 samples padded to 4 bytes,
    5 LOD error floats, surface type ids padded to 4 bytes."""
    head = struct.pack("<2h6f2f2i", version, 0, 0, 0, 0, 64, 64, 10, 1.0, 5.0, size, len(surface_types))
    samples = struct.pack(f"<{size * size}H", *range(size * size))
    samples += b"\0" * (-len(samples) % 4)
    errors = struct.pack("<5f", 0.1, 0.2, 0.3, 0.4, 0.5)
    surfaces = surface_types + b"\0" * (-len(surface_types) % 4)
    return head + samples + errors + surfaces


class TestSkipTerrain(unittest.TestCase):
    def test_single_leaf_padding(self):
        # 3 x 3 samples = 18 bytes, padded to 20; 3 surface types padded to 4
        node = node_bytes(size=3, surface_types=b"\x00\x01\x02")
        self.assertEqual(len(node), 44 + 20 + 20 + 4)
        self.assertEqual(skip_terrain(b"PRE!" + node + b"\x07" * 16, 4, quadtree_header(1)), 4 + len(node))

    def test_root_and_four_children_in_pre_order(self):
        nodes = [node_bytes(), node_bytes(2, b"\x00"), node_bytes(33, b"\x00\x01"), node_bytes(5), node_bytes(9, b"\x03")]
        data = b"".join(nodes)
        self.assertEqual(skip_terrain(data + b"\x07" * 16, 0, quadtree_header(2)), len(data))

    def test_depth_follows_sectors_per_side(self):
        data = node_bytes() * (1 + 4 + 16)  # Root, 4 children, 16 grandchildren
        self.assertEqual(skip_terrain(data, 0, quadtree_header(4)), len(data))

    def test_unexpected_node_version_raises_with_its_offset(self):
        data = node_bytes() + node_bytes(version=6) + node_bytes() * 3
        with self.assertRaisesRegex(ValueError, str(len(node_bytes()))):
            skip_terrain(data, 0, quadtree_header(2))

    def test_truncated_tree_raises(self):
        data = node_bytes() * 4  # One child short
        with self.assertRaises(ValueError):
            skip_terrain(data, 0, quadtree_header(2))


BOX = (1.0, 2.0, 3.0, 4.0, 5.0, 6.0)
MATRIX = (1.0, 0.0, 0.0, 100.0, 0.0, 1.0, 0.0, 200.0, 0.0, 0.0, 1.0, 30.0)


def record_head(kind, index, layer=3):
    """The 44 bytes every object record starts with."""
    return struct.pack("<i6fHBBIHBBi", kind, *BOX, layer, 0, 0, 0x40, index, 100, 50, 0)


def brush_bytes(index, material=-1):
    return record_head(1, index) + struct.pack("<12f4i", *MATRIX, 0, material, 0, 0)[:60]


def vegetation_bytes(index):
    return record_head(2, index) + struct.pack("<3ffBB2x", 10.0, 20.0, 5.0, 1.5, 200, 64)


def road_bytes(vertices=2):
    body = struct.pack("<i", vertices) + b"\0" * 24 + struct.pack(f"<{vertices * 3}f", *range(vertices * 3))
    return record_head(11, 0) + body


def water_bytes(n1=1, n2=2):
    body = b"\0" * 64 + struct.pack("<i", n1) + b"\0" * 8 + struct.pack("<i", n2)
    return record_head(9, 0) + body + b"\0" * 12 * (n1 + n2)


def octree_node(records, children=0):
    block = b"".join(records)
    return struct.pack("<2h6fi", 4, children, *BOX, len(block)) + block


class TestRecordSizes(unittest.TestCase):
    """The builders above must match the plan's record sizes, or the tests below prove nothing."""
    def test_sizes(self):
        self.assertEqual([len(brush_bytes(0)), len(vegetation_bytes(0)), len(road_bytes(2)), len(water_bytes(1, 2))],
                         [104, 64, 72 + 24, 124 + 36])


class TestReadObjects(unittest.TestCase):
    def test_brush_and_vegetation_around_a_road(self):
        data = octree_node([brush_bytes(7, material=2), road_bytes(), vegetation_bytes(4)])
        self.assertEqual(read_objects(data, 0), [
            BrushRecord(index=7, layer=3, bounds=BOX, matrix=MATRIX, material=2),
            VegetationRecord(index=4, layer=3, bounds=BOX, position=(10.0, 20.0, 5.0), scale=1.5, angle=64)])

    def test_skipped_types(self):
        decal = record_head(7, 0) + b"\0" * 76
        cloud = record_head(12, 0) + b"\0" * 28
        data = octree_node([decal, water_bytes(), cloud, brush_bytes(1)])
        self.assertEqual([r.index for r in read_objects(data, 0)], [1])

    def test_children_follow_their_parent_in_mask_order(self):
        child_a = octree_node([brush_bytes(2)], children=0b10)
        grandchild = octree_node([vegetation_bytes(3)])
        child_b = octree_node([brush_bytes(4)])
        data = octree_node([brush_bytes(1)], children=0b10000001) + child_a + grandchild + child_b
        self.assertEqual([r.index for r in read_objects(data, 0)], [1, 2, 3, 4])

    def test_starts_at_the_given_offset(self):
        self.assertEqual(len(read_objects(b"QUAD" + octree_node([brush_bytes(1)]), 4)), 1)

    def test_unknown_type_raises_with_the_type(self):
        with self.assertRaisesRegex(ValueError, "type 5"):
            read_objects(octree_node([record_head(5, 0) + b"\0" * 20]), 0)

    def test_record_past_its_node_raises(self):
        node = octree_node([brush_bytes(1)])
        short = node[:28] + struct.pack("<i", 100) + node[32:132]  # Block claims 100 bytes; a brush is 104
        with self.assertRaises(ValueError):
            read_objects(short, 0)

    def test_unexpected_node_version_raises(self):
        node = octree_node([brush_bytes(1)])
        with self.assertRaisesRegex(ValueError, "version 3"):
            read_objects(struct.pack("<h", 3) + node[2:], 0)


if __name__ == "__main__":
    unittest.main()
