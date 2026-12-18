"""Star Citizen object containers (.socpak): reading their files.

Run: python test_socpak.py
Fixtures are small zips written to a temp folder; no game data needed.
"""
import importlib.util
import os
import tempfile
import unittest
import zipfile

# Loaded by path: the add-on folder on sys.path would shadow the standard library's collections.
_spec = importlib.util.spec_from_file_location(
    "socpak", os.path.join(os.path.dirname(os.path.abspath(__file__)), "io_cryengine_importer", "socpak.py"))
socpak = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(socpak)
read_socpak = socpak.read_socpak


def write_socpak(path, files):
    """A zip like the game's: entries in folders have backslashes in their local headers."""
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED if len(data) > 8 else zipfile.ZIP_STORED)
    raw = bytearray(open(path, "rb").read())
    for name in files:
        if "/" in name:
            at = raw.index(name.encode())  # the first occurrence is the local header's
            raw[at:at + len(name)] = name.replace("/", "\\").encode()
    open(path, "wb").write(bytes(raw))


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


if __name__ == "__main__":
    unittest.main()
