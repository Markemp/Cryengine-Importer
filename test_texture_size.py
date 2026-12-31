"""Tests for texture_size.py's smaller copies of DDS files."""

import os
import struct
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

for name in ("bpy", "bpy.types", "bpy.utils", "bpy.props", "bpy_extras", "bpy_extras.io_utils", "mathutils", "rna_prop_ui"):
    sys.modules[name] = MagicMock()
sys.modules["bpy"].types.Operator = type("Operator", (), {})
sys.modules["bpy"].types.Panel = type("Panel", (), {})
sys.modules["bpy_extras"].io_utils.ImportHelper = type("ImportHelper", (), {})
sys.modules["bpy_extras"].io_utils.orientation_helper = lambda **kw: lambda cls: cls
sys.modules["bpy_extras.io_utils"] = sys.modules["bpy_extras"].io_utils

from io_cryengine_importer import texture_size
from terrain_fixtures import dds_bytes as dds


class TestSmaller(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "wall_diff.dds")

    def smaller(self, data, steps=1):
        with open(self.path, "wb") as f:
            f.write(data)
        found = texture_size.smaller(self.path, steps)
        if found is None:
            return None
        with open(found, "rb") as f:
            return f.read()

    def test_a_copy_without_its_biggest_levels(self):
        for four, dxgi in ((b"DXT1", None), (b"DXT5", None), (b"ATI1", None), (b"ATI2", None), (b"DX10", 71), (b"DX10", 98), (b"DX10", 80)):
            for steps in (1, 2):
                with self.subTest(four=four, dxgi=dxgi, steps=steps):
                    small, whole = self.smaller(dds(2048, 1024, 12, four, dxgi), steps), dds(2048 >> steps, 1024 >> steps, 12 - steps, four, dxgi)
                    head = 148 if dxgi else 128
                    self.assertEqual(whole[:head], small[:head])
                    self.assertEqual(len(whole), len(small))
                    self.assertEqual({steps}, set(small[head:head + 100]))

    def test_it_stands_beside_the_original_and_is_made_once(self):
        self.smaller(dds(1024, 1024, 11))
        path = texture_size.smaller(self.path, 1)
        self.assertEqual("wall_diff.half.dds", os.path.basename(path))
        before = os.stat(path).st_mtime_ns
        self.assertEqual(before, os.stat(texture_size.smaller(self.path, 1)).st_mtime_ns)
        self.assertEqual("wall_diff.quarter.dds", os.path.basename(texture_size.smaller(self.path, 2)))

    def test_a_newer_original_makes_it_again(self):
        self.smaller(dds(1024, 1024, 11))
        os.utime(os.path.splitext(self.path)[0] + ".half.dds", (1, 1))
        self.assertEqual({1}, set(self.smaller(dds(1024, 1024, 11))[128:200]))
        self.assertGreater(os.stat(texture_size.smaller(self.path, 1)).st_mtime, 1)

    def test_small_ones_stop_at_the_least_worth_having(self):
        self.assertEqual((512, 512), struct.unpack_from("<2I", self.smaller(dds(1024, 1024, 11), 1), 12))
        self.assertEqual((256, 256), struct.unpack_from("<2I", self.smaller(dds(512, 512, 10), 2), 12))
        self.assertIsNone(self.smaller(dds(256, 256, 9), 1))

    def test_what_has_no_smaller_levels_stays(self):
        for data in (dds(1024, 1024, 1), dds(1024, 1024, 0), dds(1024, 1024, 11)[:4000], b"not a dds", dds(1024, 1024, 11, b"\0\0\0\0")):
            self.assertIsNone(self.smaller(data))
        self.assertIsNone(texture_size.smaller(self.path + "gone", 1))


if __name__ == "__main__":
    unittest.main()
