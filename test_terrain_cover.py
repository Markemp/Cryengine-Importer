"""Tests for terrain_cover.py: the colour map of a level's ground (cover.ctc). numpy, no bpy."""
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

from terrain_fixtures import bc3_tile, cover_bytes
from io_cryengine_importer.terrain_cover import read_cover

RED, GREEN, BLUE, WHITE, BLACK = 0xF800, 0x07E0, 0x001F, 0xFFFF, 0
RGB = {RED: (255, 0, 0), GREEN: (0, 255, 0), BLUE: (0, 0, 255), WHITE: (255, 255, 255), BLACK: (0, 0, 0)}
NONE = [-1] * 4  # A finest tile's children
PLAIN = lambda colour: bc3_tile(((colour, colour), (colour, colour)))


class TestReadCover(unittest.TestCase):
    def assertColour(self, cover, x, y, colour):
        self.assertEqual(RGB[colour], tuple(int(c) for c in cover.pixels[y, x]), (x, y))

    def test_one_tile_rows_run_along_x(self):
        """The game stores x down the rows; the image comes out as [y][x]."""
        cover = read_cover(cover_bytes([0, *NONE], [bc3_tile(((RED, GREEN), (BLUE, WHITE)))], multiplier=0.125))
        self.assertEqual((256, 256, 3), cover.pixels.shape)
        self.assertEqual(0.125, cover.multiplier)
        self.assertColour(cover, 0, 0, RED)
        self.assertColour(cover, 0, 255, GREEN)
        self.assertColour(cover, 255, 0, BLUE)
        self.assertColour(cover, 255, 255, WHITE)

    def test_the_finest_tiles_are_used_first_child_along_x(self):
        cover = read_cover(cover_bytes([0, 1, *NONE, 2, *NONE, 3, *NONE, 4, *NONE], [PLAIN(c) for c in (BLACK, RED, GREEN, BLUE, WHITE)]))
        self.assertEqual((512, 512, 3), cover.pixels.shape)
        self.assertColour(cover, 0, 0, RED)
        self.assertColour(cover, 511, 0, GREEN)
        self.assertColour(cover, 0, 511, BLUE)
        self.assertColour(cover, 511, 511, WHITE)

    def test_a_node_without_a_tile_shows_its_parents(self):
        cover = read_cover(cover_bytes([0, 1, *NONE, -1, -1, -1], [bc3_tile(((RED, GREEN), (BLUE, WHITE))), PLAIN(BLACK)]))
        self.assertColour(cover, 0, 0, BLACK)
        self.assertColour(cover, 511, 0, BLUE)
        self.assertColour(cover, 0, 511, GREEN)

    def test_coarser_tiles_are_smoothed_when_enlarged(self):
        """As the game's filtering does: a quarter of the way, then three quarters."""
        cover = read_cover(cover_bytes([0, 1, *NONE, -1, -1, -1], [bc3_tile(((BLACK, BLACK), (WHITE, WHITE))), PLAIN(BLACK)]))
        self.assertEqual([0, 64, 191, 255], [int(v) for v in cover.pixels[511, 254:258, 0]])

    def test_kcd2s_dxt1_tiles(self):
        tile = bc3_tile(((RED, GREEN), (BLUE, WHITE)))
        tile = b"".join(tile[i + 8:i + 16] for i in range(0, len(tile), 16))  # The colour half of each block
        cover = read_cover(cover_bytes([0, *NONE], [tile], texture_format=22))
        self.assertColour(cover, 0, 255, GREEN)
        self.assertColour(cover, 255, 0, BLUE)

    def test_junk_above_the_format_byte_is_ignored(self):
        """Some levels leave leftovers there (Alpine Peaks 0xA1EF18)."""
        read_cover(cover_bytes([0, *NONE], [PLAIN(RED)], texture_format=0xA1EF18))

    def test_what_it_cannot_read_is_a_value_error(self):
        good = cover_bytes([0, *NONE], [PLAIN(RED)])
        for bad in (b"", b"XXXX" + good[4:], good[:-1], good[:30], cover_bytes([0, *NONE], [PLAIN(RED)], texture_format=23),
                    cover_bytes([-1], []), cover_bytes([0, 0], [PLAIN(RED)])):
            with self.assertRaises(ValueError):
                read_cover(bad)


if __name__ == "__main__":
    unittest.main()
