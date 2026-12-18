"""Star Citizen object containers (.socpak): reading their files.

Run: python test_socpak.py
Fixtures are small zips written to a temp folder; no game data needed.
"""
import importlib.util
import math
import os
import struct
import tempfile
import unittest
import zipfile

# Loaded by path: the add-on folder on sys.path would shadow the standard library's collections.
_spec = importlib.util.spec_from_file_location(
    "socpak", os.path.join(os.path.dirname(os.path.abspath(__file__)), "io_cryengine_importer", "socpak.py"))
socpak = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(socpak)
read_socpak = socpak.read_socpak
soc_brushes = socpak.soc_brushes

from socpak_fixtures import IDENTITY, brush_record, instance_record, soc_file, write_socpak


class ReadSocpakTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "front.socpak")
        write_socpak(self.path, {"front.soc": b"CrCh" + bytes(40), "front.xml": b"<ObjectContainer/>",
                                 "front/cubemaps/probe_cm.dds": b"DDS cubemap data",
                                 "front/lights.soc": b"CrCh nested"})

    def tearDown(self):
        self.folder.cleanup()

    def test_the_game_s_backslashed_entries_trip_zipfile(self):
        # Why read_socpak reads entries itself.
        with zipfile.ZipFile(self.path) as z, self.assertRaises(zipfile.BadZipFile):
            z.read("front/lights.soc")

    def test_its_soc_and_xml_files_by_name(self):
        files = read_socpak(self.path)
        self.assertEqual({"front.soc", "front.xml", "front/lights.soc"}, set(files))
        self.assertEqual(b"CrCh" + bytes(40), files["front.soc"])
        self.assertEqual(b"CrCh nested", files["front/lights.soc"])

    def test_other_files_on_request(self):
        files = read_socpak(self.path, (".dds",))
        self.assertEqual({"front/cubemaps/probe_cm.dds": b"DDS cubemap data"}, files)


class SocBrushesTests(unittest.TestCase):
    def test_each_brush_has_its_model_and_matrix(self):
        moved = (0, -1, 0, 5, 1, 0, 0, 6, 0, 0, 1, 7)
        data = soc_file(["objects/a.cgf", "objects/b.cgf"], [brush_record(1, moved), brush_record(0, IDENTITY)],
                        materials=["objects/a.mtl"], palettes=["Libs/Foundry/Records/TintPalettes/default"])
        brushes = soc_brushes(data)
        self.assertEqual(["objects/b.cgf", "objects/a.cgf"], [b.model for b in brushes])
        self.assertEqual(moved, brushes[0].matrix)

    def test_records_tails_vary_in_length(self):
        data = soc_file(["a.cgf", "b.cgf"], [brush_record(0, IDENTITY, tail=b"\0" * 16),
                                             brush_record(1, IDENTITY, tail=b"\x08\0\xff\xff" + bytes(40)),
                                             brush_record(0, IDENTITY, tail=b"")])
        self.assertEqual(["a.cgf", "b.cgf", "a.cgf"], [b.model for b in soc_brushes(data)])

    def test_an_instance_becomes_a_matrix_from_its_rotation_position_and_scale(self):
        half = math.sqrt(0.5)  # 90 degrees about Z
        data = soc_file(["rock.cgf"], [instance_record(0, (0, 0, half, half), (1, 2, 3), 2.0)])
        brush, = soc_brushes(data)
        self.assertEqual("rock.cgf", brush.model)
        for got, want in zip(brush.matrix, (0, -2, 0, 1, 2, 0, 0, 2, 0, 0, 2, 3)):
            self.assertAlmostEqual(want, got)

    def test_a_soc_without_brushes_has_none(self):
        data = struct.pack("<4sIII", b"CrCh", 0x746, 0, 16)
        self.assertEqual([], soc_brushes(data))


if __name__ == "__main__":
    unittest.main()
