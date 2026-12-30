"""Tests for terrain.py: terrain.dat height leaves resampled to a grid. numpy, no bpy."""
import struct
import sys
import unittest
from unittest.mock import MagicMock

import numpy as np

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

from terrain_fixtures import header_bytes
from io_cryengine_importer.terrain import NO_SURFACE, height_grid, leaf_heights, surface_grid, surface_ids
from io_cryengine_importer.terrain_dat import TerrainLeaf, read_header

HOLE = 15


def leaf(heights, x=0, y=0, offset=0.0, height_range=0.001, surface=0, holes=()):
    """A 64 m leaf at (x, y) whose samples are heights[x][y] in 0.05 m steps (small range)."""
    size = len(heights)
    values = [(h << 4) | (HOLE if (i, j) in holes else surface) for i, row in enumerate(heights) for j, h in enumerate(row)]
    return TerrainLeaf(bounds=(x, y, 0, x + 64, y + 64, 100), offset=offset, range=height_range, size=size,
                       samples=struct.pack(f"<{size * size}H", *values), surface_types=(0,))


def header(sectors_per_side):
    return read_header(header_bytes(sectors_per_side=sectors_per_side))  # 2 m units, 64 m sectors


class TestLeafHeights(unittest.TestCase):
    def test_offset_plus_steps_of_five_centimetres(self):
        heights, holes = leaf_heights(leaf([[0, 100], [20, 4095]], offset=12.5))
        np.testing.assert_allclose(heights, [[12.5, 17.5], [13.5, 12.5 + 204.75]], atol=1e-4)
        self.assertFalse(holes.any())

    def test_step_doubles_until_the_range_fits(self):
        # Range 300 m: 4095 x 0.05 = 204.75 is too small, 4095 x 0.1 = 409.5 fits
        heights, _ = leaf_heights(leaf([[0, 100], [0, 0]], height_range=300 / 65535))
        self.assertAlmostEqual(float(heights[0][1]), 10.0, places=4)

    def test_surface_index_15_is_a_hole(self):
        _, holes = leaf_heights(leaf([[1, 1], [1, 1]], holes={(1, 0)}))
        self.assertEqual(holes.tolist(), [[False, False], [True, False]])


    def test_whole_samples_are_offset_plus_sample_times_range(self):
        samples = struct.pack("<4H", 0, 65534, 14, 32768)
        plain = TerrainLeaf(bounds=(0, 0, 0, 64, 64, 100), offset=12.5, range=300 / 65535, size=2,
                            samples=samples, surface_types=(0,), packed=False)
        heights, holes = leaf_heights(plain)
        np.testing.assert_allclose(heights, [[12.5, 12.5 + 65534 * 300 / 65535],
                                             [12.5 + 14 * 300 / 65535, 12.5 + 32768 * 300 / 65535]], atol=1e-3)
        self.assertFalse(holes.any())

    def test_whole_samples_whose_low_4_bits_are_15_are_holes(self):
        # As in packed samples: Crysis 3's sectors flagged all-holes hold only such samples
        samples = struct.pack("<4H", 15, 0x1230, 0xFFFF, 0x123F)
        plain = TerrainLeaf(bounds=(0, 0, 0, 64, 64, 100), offset=0, range=1 / 65535, size=2,
                            samples=samples, surface_types=(0,), packed=False)
        self.assertEqual([[True, False], [True, True]], leaf_heights(plain)[1].tolist())


class TestHeightGrid(unittest.TestCase):
    def test_one_sector_resampled_bilinearly(self):
        # 3 x 3 samples over 64 m: 32 m apart. A 16 m grid puts points halfway between.
        grid, holes = height_grid([leaf([[0, 20, 40], [100, 120, 140], [200, 220, 240]])], header(1), 16)
        self.assertEqual(grid.shape, (5, 5))
        self.assertAlmostEqual(float(grid[0][0]), 0.0, places=4)
        self.assertAlmostEqual(float(grid[1][0]), 2.5, places=4)   # x = 16 m: halfway from 0 to 5 m
        self.assertAlmostEqual(float(grid[2][2]), 6.0, places=4)   # The centre sample
        self.assertAlmostEqual(float(grid[4][4]), 12.0, places=4)
        self.assertAlmostEqual(float(grid[1][1]), 3.0, places=4)   # Bilinear in both directions
        self.assertFalse(holes.any())

    def test_coarser_than_the_samples(self):
        grid, _ = height_grid([leaf([[0, 20, 40], [100, 120, 140], [200, 220, 240]])], header(1), 64)
        np.testing.assert_allclose(grid, [[0.0, 2.0], [10.0, 12.0]], atol=1e-4)

    def test_leaves_land_at_their_bounds(self):
        leaves = [leaf([[0, 0], [0, 0]], x=0), leaf([[0, 0], [0, 0]], x=64, offset=5.0),
                  leaf([[0, 0], [0, 0]], y=64, offset=7.0), leaf([[0, 0], [0, 0]], x=64, y=64, offset=9.0)]
        grid, _ = height_grid(leaves, header(2), 32)
        self.assertEqual(grid.shape, (5, 5))
        self.assertAlmostEqual(float(grid[3][1]), 5.0)  # x = 96 m, y = 32 m: the second leaf
        self.assertAlmostEqual(float(grid[1][3]), 7.0)  # x = 32 m, y = 96 m: the third
        self.assertAlmostEqual(float(grid[4][4]), 9.0)

    def test_points_that_interpolate_from_a_hole_are_holes(self):
        # A hole sample's height means nothing, so every grid point it weighs into is a hole:
        # x and y index 3 (halfway to the hole sample) and 4 (on it)
        _, holes = height_grid([leaf([[1, 1, 1], [1, 1, 1], [1, 1, 1]], holes={(2, 2)})], header(1), 16)
        self.assertEqual(sorted(zip(*np.nonzero(holes))), [(3, 3), (3, 4), (4, 3), (4, 4)])

    def test_area_without_a_leaf_is_a_hole(self):
        _, holes = height_grid([leaf([[0, 0], [0, 0]], x=64)], header(2), 32)
        self.assertFalse(holes[2:5, 0:3].any())  # The leaf: x 64-128 m, y 0-64 m
        self.assertTrue(holes[0:2].all() and holes[:, 3:].all())

    def test_part_of_the_level(self):
        leaves = [leaf([[0, 0], [0, 0]], x=0), leaf([[0, 20, 40], [100, 120, 140], [200, 220, 240]], x=64)]
        grid, holes = height_grid(leaves, header(2), 32, area=(64, 0, 128, 64))
        self.assertEqual(grid.shape, (3, 3))  # x 64-128 m, y 0-64 m
        np.testing.assert_allclose(grid, [[0, 1, 2], [5, 6, 7], [10, 11, 12]], atol=1e-4)
        self.assertFalse(holes.any())

    def test_part_of_the_level_without_leaves_is_holes(self):
        _, holes = height_grid([leaf([[0, 0], [0, 0]], x=0)], header(2), 32, area=(64, 64, 128, 128))
        self.assertTrue(holes.all())

    def test_spacing_must_fit_the_sectors(self):
        for spacing in (1, 3, 128):  # Below the 2 m unit, not dividing 64 m, above a sector
            with self.assertRaises(ValueError):
                height_grid([], header(1), spacing)


class TestSurfaces(unittest.TestCase):
    def leaf(self, indices, types, x=0, packed=True):
        """A leaf whose samples hold these surface indices ([x][y]) and list these types."""
        values = [(7 << 4) | i for row in indices for i in row]
        return TerrainLeaf(bounds=(x, 0, 0, x + 64, 64, 100), offset=0.0, range=0.001, size=len(indices),
                           samples=struct.pack(f"<{len(values)}H", *values), surface_types=types, packed=packed)

    def test_indices_pick_from_the_leafs_types(self):
        self.assertEqual([[3, 1], [1, 3]], surface_ids(self.leaf([[0, 1], [1, 0]], (3, 1))).tolist())

    def test_the_types_leave_out_unused_indices(self):
        """Caustic Valley: types (2, 0) for samples using 1 and 4."""
        self.assertEqual([[2, 0], [0, 2]], surface_ids(self.leaf([[1, 4], [4, 1]], (2, 0))).tolist())

    def test_crysis_3_samples_hold_the_type_itself(self):
        self.assertEqual([[4, 4], [2, 4]], surface_ids(self.leaf([[4, 4], [2, 4]], (4,), packed=False)).tolist())

    def test_unset_holes_and_indices_past_the_types_have_none(self):
        self.assertEqual([[5, NO_SURFACE], [NO_SURFACE, NO_SURFACE]],
                         surface_ids(self.leaf([[0, 14], [15, 3]], (5,))).tolist())

    def test_grid_covers_the_terrain_at_the_heightmaps_spacing(self):
        """Coarser leaves take the nearest sample; sectors with no leaf have none."""
        grid = surface_grid([self.leaf([[0, 1], [0, 1]], (3, 1))], header(2))
        self.assertEqual((65, 65), grid.shape)
        self.assertEqual([3, 1], [grid[5, 0], grid[5, 32]])
        self.assertEqual(NO_SURFACE, grid[60, 60])


if __name__ == "__main__":
    unittest.main()
