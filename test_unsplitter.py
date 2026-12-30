"""Tests for unsplitter.py: finding DDS-Unsplitter and the textures it must fix. Pure Python."""

import os
import struct
import sys
import tempfile
import unittest

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "io_cryengine_importer"))

import unsplitter

FAKE = """import struct, sys
with open(sys.argv[1], "r+b") as f:  # BC5_SNORM -> BC5_UNORM, as DDS-Unsplitter 1.2.0 does
    f.seek(128)
    f.write(struct.pack("<I", 83))
"""
OLD = "pass  # DDS-Unsplitter before 1.2.0 leaves SNORM textures as they are"


def dds(dxgi=None, size=200):
    """A DDS header, DX10 with dxgi format when given, padded to size bytes."""
    header = bytearray(148 if dxgi else 128)
    header[0:4] = b"DDS "
    if dxgi:
        header[84:88] = b"DX10"
        header[128:132] = struct.pack("<I", dxgi)
    return bytes(header) + bytes(max(0, size - len(header)))


class UnsplitterTestCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.folder.cleanup()

    def write(self, name, data):
        path = os.path.join(self.folder.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path


class TestFind(UnsplitterTestCase):
    def test_the_converters_own_before_one_on_path(self):
        """The converter's installer brings it along; an older one on PATH may mix textures up."""
        folder = os.path.join(self.folder.name, "Cryengine Converter")
        os.makedirs(folder)
        beside = self.write(os.path.join("Cryengine Converter", "DDS-Unsplitter.exe"), b"")
        chosen, on_path = self.write("chosen.exe", b""), self.write("DDS-Unsplitter.exe", b"")
        converter = os.path.join(folder, "cgf-converter.exe")
        self.assertEqual(beside, unsplitter.find("", converter, which=lambda name: on_path))
        self.assertEqual(chosen, unsplitter.find(chosen, converter, which=lambda name: on_path))
        os.remove(beside)
        self.assertEqual(on_path, unsplitter.find("", converter, which=lambda name: on_path))

    def test_the_preference_then_path(self):
        exe = self.write("DDS-Unsplitter.exe", b"")
        self.assertEqual(exe, unsplitter.find(exe, which=lambda name: None))
        self.assertEqual(exe, unsplitter.find("", which=lambda name: exe if name == unsplitter.EXE_NAME else None))
        self.assertIsNone(unsplitter.find(os.path.join(self.folder.name, "gone.exe"), which=lambda name: None))


class TestNeeds(UnsplitterTestCase):
    def test_a_split_texture(self):
        path = self.write("a_diff.dds", dds(size=200))
        self.write("a_diff.dds.1", bytes(1000))
        self.assertTrue(unsplitter.needs_fixing(path))

    def test_a_combined_texture_with_its_old_parts_beside_it(self):
        path = self.write("a_diff.dds", dds(size=5000))
        self.write("a_diff.dds.1", bytes(1000))
        self.assertFalse(unsplitter.needs_fixing(path))

    def test_snorm_textures_blender_cant_read(self):
        self.assertTrue(unsplitter.needs_fixing(self.write("n_ddna.dds", dds(dxgi=84))))  # BC5_SNORM
        self.assertTrue(unsplitter.needs_fixing(self.write("m.dds", dds(dxgi=81))))  # BC4_SNORM
        self.assertFalse(unsplitter.needs_fixing(self.write("d_diff.dds", dds(dxgi=78))))  # BC3 sRGB
        self.assertFalse(unsplitter.needs_fixing(self.write("old.dds", dds())))

    def test_a_split_texture_with_its_header_in_its_first_piece(self):
        # Crysis 3's: no .dds at all, the header in .dds.0; a lone .dds.0 is a whole small texture
        self.write("scar_tp.dds.0", dds(size=148))
        self.write("scar_tp.dds.1", bytes(1000))
        self.write("black.dds.0", dds(size=148))
        self.assertTrue(unsplitter.needs_fixing(os.path.join(self.folder.name, "scar_tp.dds")))
        self.assertFalse(unsplitter.needs_fixing(os.path.join(self.folder.name, "black.dds")))

    def test_a_missing_texture_needs_nothing(self):
        self.assertFalse(unsplitter.needs_fixing(os.path.join(self.folder.name, "gone.dds")))


class TestRun(UnsplitterTestCase):
    def test_each_texture_is_given_to_it(self):
        script = self.write("fake.py", FAKE.encode())
        paths = [self.write("a.dds", dds(dxgi=84)), self.write("b.dds", dds(dxgi=84))]
        self.assertEqual([], unsplitter.run([sys.executable, script], paths))
        self.assertFalse(any(unsplitter.needs_fixing(p) for p in paths))

    def test_a_texture_still_unreadable_afterwards_failed(self):
        script = self.write("old.py", OLD.encode())
        path = self.write("a.dds", dds(dxgi=84))
        self.assertEqual([path], unsplitter.run([sys.executable, script], [path]))

    def test_failures_are_returned(self):
        script = self.write("fail.py", b"import sys; sys.exit(3)")
        path = self.write("a.dds", dds(dxgi=84))
        self.assertEqual([path], unsplitter.run([sys.executable, script], [path]))


if __name__ == "__main__":
    unittest.main()
