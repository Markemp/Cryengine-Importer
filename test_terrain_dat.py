import dataclasses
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

from terrain_fixtures import (BOX, MATRIX, brush_bytes, decal_bytes, header_bytes, kcd2_header_bytes, kcd2_terrain_bytes, merged_mesh_bytes, name_field,
                              node_bytes, octree_node, record_head, road_bytes, road_piece_bytes, tables_bytes, vegetation_bytes,
                              water_bytes, water_volume_bytes)
from io_cryengine_importer.terrain_dat import (TerrainHeader, TerrainTables, read_header, read_tables, skip_terrain,
                                               read_objects, read_leaves, BrushRecord, DecalRecord, RoadRecord, TerrainLeaf, VegetationRecord,
                                               WaterRecord)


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
        data = header_bytes(version=28) + tables_bytes(brushes=BRUSHES)
        with self.assertRaisesRegex(ValueError, "28"):
            read_tables(data)


def quadtree_header(sectors_per_side):
    """64 m sectors of 2 m units, so each node carries log2(32) = 5 LOD error floats."""
    return TerrainHeader(version=24, flags=2, flags2=0, chunk_size=0, heightmap_size=32 * sectors_per_side,
                         unit_size=2.0, sector_size=64, sectors_per_side=sectors_per_side, ocean_level=0.0)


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


class TestReadLeaves(unittest.TestCase):
    def test_leaf_fields(self):
        node = node_bytes(size=3, surface_types=b"\x04\x07", bounds=(64, 128, 5, 128, 192, 40), offset=2.5,
                          height_range=0.01, samples=[10, 11, 12, 20, 21, 22, 30, 31, 32])
        [leaf] = read_leaves(b"PRE!" + node, 4, quadtree_header(1))
        self.assertEqual(leaf, TerrainLeaf(bounds=(64.0, 128.0, 5.0, 128.0, 192.0, 40.0), offset=2.5,
                                           range=leaf.range, size=3,
                                           samples=struct.pack("<9H", 10, 11, 12, 20, 21, 22, 30, 31, 32),
                                           surface_types=(4, 7)))
        self.assertAlmostEqual(leaf.range, 0.01, places=6)

    def test_version_25_samples_are_whole_heights(self):
        # Crysis 3: neighbouring sectors' edges meet only read as 16-bit heights (no surface bits)
        node = node_bytes(size=2, version=6, samples=[0, 1, 2, 3])
        header = dataclasses.replace(quadtree_header(1), version=25)
        [leaf] = read_leaves(node, 0, header)
        self.assertFalse(leaf.packed)
        self.assertTrue(read_leaves(node_bytes(size=2), 0, quadtree_header(1))[0].packed)

    def test_only_nodes_with_samples_in_pre_order(self):
        nodes = [node_bytes(), node_bytes(2, b"\x00", offset=1.0), node_bytes(), node_bytes(5, offset=3.0),
                 node_bytes(9, b"\x03", offset=4.0)]
        leaves = read_leaves(b"".join(nodes), 0, quadtree_header(2))
        self.assertEqual([(l.size, l.offset) for l in leaves], [(2, 1.0), (5, 3.0), (9, 4.0)])


class TestRecordSizes(unittest.TestCase):
    """The builders above must match the plan's record sizes, or the tests below prove nothing."""
    def test_sizes(self):
        self.assertEqual([len(brush_bytes(0)), len(vegetation_bytes(0)), len(road_bytes(2)), len(water_bytes(1, 2))],
                         [104, 64, 72 + 24, 124 + 36])


class TestReadObjects(unittest.TestCase):
    def test_roads(self):
        points = [(0.0, 0.0, 5.0), (0.0, 4.0, 5.0), (8.0, 0.0, 6.0), (8.0, 4.0, 6.0)]
        for version in (24, 25):
            with self.subTest(version=version):
                data = octree_node([road_piece_bytes(points, (0.5, 2.5), (-3.0, 9.0), priority=50, material=2, layer=4, version=version),
                                    road_bytes(2, version=version)],  # Too short to have a surface
                                   version=5 if version == 25 else 4)
                self.assertEqual([RoadRecord(4, (0, 0, 5, 8, 4, 6), 2, 50, (0.5, 2.5), (-3.0, 9.0), tuple(points))],
                                 read_objects(data, 0, version=version))

    def test_brush_and_vegetation_around_a_road(self):
        data = octree_node([brush_bytes(7, material=2), road_bytes(), vegetation_bytes(4)])
        self.assertEqual(read_objects(data, 0), [
            BrushRecord(index=7, layer=3, bounds=BOX, matrix=MATRIX, material=2),
            VegetationRecord(index=4, layer=3, bounds=BOX, position=(10.0, 20.0, 5.0), scale=1.5, angle=64)])

    def test_decals(self):
        turned = (0, 0, 1, 2, 0, 0, 0, 1, 0)
        for version in (24, 25):
            with self.subTest(version=version):
                records = [decal_bytes((1, 2, 3), 10, turned, priority=5, material=2, layer=4, version=version),
                           decal_bytes((1, 2, 3), 10, projected=False, version=version),
                           decal_bytes((1, 2, 3), 10, projected=False, kind=2, version=version)]
                self.assertEqual(116 if version == 25 else 120, len(records[0]))
                first, flat, onto_objects = read_objects(octree_node(records, version=5 if version == 25 else 4), 0, version=version)
                self.assertEqual(DecalRecord(4, (-19, -18, -17, 21, 22, 23), 2, 5, True, (1, 2, 3), (0, 0, 10, 20, 0, 0, 0, 10, 0)), first)
                self.assertEqual([False, True], [flat.projected, onto_objects.projected])

    def test_skipped_types(self):
        cloud = record_head(12, 0) + b"\0" * 28
        data = octree_node([water_bytes(), cloud, brush_bytes(1)])
        self.assertEqual([r.index for r in read_objects(data, 0)], [1])

    def test_water_volumes(self):
        lake = [(0.0, 0.0, 5.3), (8.0, 0.0, 5.0), (8.0, 6.0, 5.0)]
        piece = [(0.0, 0.0, 7.0), (0.0, 4.0, 7.0), (9.0, 0.0, 7.0), (9.0, 4.0, 7.0)]
        for version in (24, 25):
            with self.subTest(version=version):
                data = octree_node([water_volume_bytes(lake, 5.0, material=2, layer=4, flags=0x10000, version=version),
                                    water_volume_bytes(piece, 7.0, river=True, flags=0x20000, version=version)],
                                   version=5 if version == 25 else 4)
                first, second = read_objects(data, 0, version=version)
                self.assertEqual((WaterRecord, False, 4, 2, 0.5, True),
                                 (type(first), first.river, first.layer, first.material, first.density, first.sunlit))
                self.assertEqual([0.1, 0.2, 0.3], [round(c, 5) for c in first.colour])
                self.assertEqual(((0.0, 0.0, 5.0), (8.0, 0.0, 5.0), (8.0, 6.0, 5.0)), first.points)  # Brought onto the surface
                self.assertEqual((True, False, tuple(piece)), (second.river, second.sunlit, second.points))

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


class TestVersion25(unittest.TestCase):
    """Crysis 3: every level is version 25. Laid out as 24, but its vegetation entries are 352 bytes,
    its quadtree nodes version 6, its octree nodes version 5, and its records' own fields start
    at +40, not +44."""
    def test_header(self):
        self.assertEqual(read_header(header_bytes(version=25)).unit_size, 2.0)

    def test_tables(self):
        data = header_bytes(version=25) + tables_bytes(VEGETATION, BRUSHES, MATERIALS, version=25)
        self.assertEqual(read_tables(data), TerrainTables(list(VEGETATION), list(BRUSHES), list(MATERIALS), len(data)))

    def test_quadtree_nodes_are_version_6(self):
        header = dataclasses.replace(quadtree_header(2), version=25)
        nodes = [node_bytes(version=6), node_bytes(2, b"\x00", version=6, offset=1.0)] + [node_bytes(version=6)] * 3
        self.assertEqual([l.offset for l in read_leaves(b"".join(nodes), 0, header)], [1.0])

    def test_brushes_and_vegetation_among_skipped_records(self):
        light_shape = record_head(22, 0, version=25) + b"\0" * 52
        voxel = struct.pack("<i6fi", 5, *BOX, 100)
        data = octree_node([brush_bytes(7, material=2, version=25), road_bytes(3, version=25),
                            water_bytes(2, 1, version=25), light_shape, merged_mesh_bytes(3), voxel,
                            vegetation_bytes(4, version=25)], version=5)
        self.assertEqual(read_objects(data, 0, version=25), [
            BrushRecord(index=7, layer=3, bounds=BOX, matrix=MATRIX, material=2),
            VegetationRecord(index=4, layer=3, bounds=BOX, position=(10.0, 20.0, 5.0), scale=1.5, angle=64)])

    def test_record_sizes(self):
        self.assertEqual([len(brush_bytes(0, version=25)), len(vegetation_bytes(0, version=25))], [100, 60])


class TestVersion29(unittest.TestCase):
    """KCD2: its heights read as MWO's. Its models and plants are in hlods.dat (hlods.py)."""

    def test_heights_become_mwos_samples(self):
        data = kcd2_terrain_bytes([(0, 1), (79, 2), (4095, 15), (20, 1)], b"\x0b\x04")
        head, tables = read_header(data), read_tables(data)
        self.assertEqual((["objects/tree.cgf"], ["objects/rock.cgf"]), (tables.vegetation, tables.brushes))
        (leaf,) = read_leaves(data, tables.end, head)
        self.assertEqual((0 << 4 | 1, 79 << 4 | 2, 4095 << 4 | 15, 20 << 4 | 1), struct.unpack("<4H", leaf.samples))
        self.assertEqual((2, 2.0, b"\x0b\x04", True), (leaf.size, leaf.offset, bytes(leaf.surface_types), leaf.packed))
        self.assertAlmostEqual(0.05, leaf.range * 65535 / 4095)

    def test_roads_decals_and_water(self):
        strip = [(0, 0, 1), (0, 4, 1), (8, 0, 1), (8, 4, 1), (16, 0, 1), (16, 4, 1)]
        shore = [(0, 0, 5), (9, 0, 5), (9, 9, 5), (0, 9, 5), (0, 5, 5)]
        data = kcd2_terrain_bytes([(0, 0)] * 4, b"\x00", records=[
            merged_mesh_bytes(3, version=29), road_piece_bytes(strip, along=(0.5, 1), whole=(0, 2), priority=126, material=4, layer=0, version=29),
            decal_bytes((1, 2, 3), 10, priority=5, material=2, layer=0, version=29),
            water_volume_bytes(shore, 5.0, layer=0, material=3, version=29), decal_bytes((7, 8, 9), 1, layer=0, version=29)])
        road, decal, water, last = read_objects(data, skip_terrain(data, read_tables(data).end, read_header(data)), 29)
        self.assertEqual((4, 126, (0.5, 1.0), (0.0, 2.0), strip), (road.material, road.priority, road.along, road.whole, list(road.points)))
        self.assertEqual((2, 5, True, (1.0, 2.0, 3.0), 10.0), (decal.material, decal.priority, decal.projected, decal.position, decal.axes[0]))
        self.assertEqual((3, 0.5, False, True, shore), (water.material, water.density, water.river, water.sunlit, list(water.points)))
        self.assertEqual((7.0, 8.0, 9.0), last.position)


if __name__ == "__main__":
    unittest.main()
