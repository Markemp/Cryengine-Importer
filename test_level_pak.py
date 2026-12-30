import io
import os
import sys
import tempfile
import unittest
import zipfile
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

from io_cryengine_importer.level_pak import LevelFiles, detail_distance_ratio, extract_entries, level_game_dir, layer_names, layer_parents, open_level, surface_types

TERRAIN = b"\x18terrain bytes"
MISSION = b"<Mission/>"
LEVELDATA = b"<LevelData/>"


def zip_bytes(entries, compression=zipfile.ZIP_DEFLATED):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buffer.getvalue()


def backslash_local_names(data):
    """KCD2's terrain.pak: the local file header spells the name with backslashes while the
    central directory uses slashes, which zipfile refuses."""
    out = bytearray(data)
    offset = 0
    while out[offset:offset + 4] == b"PK\x03\x04":
        name_length = int.from_bytes(out[offset + 26:offset + 28], "little")
        extra_length = int.from_bytes(out[offset + 28:offset + 30], "little")
        compressed = int.from_bytes(out[offset + 18:offset + 22], "little")
        start = offset + 30
        out[start:start + name_length] = out[start:start + name_length].replace(b"/", b"\\")
        offset = start + name_length + extra_length + compressed
    return bytes(out)


class LevelFolder(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def pak(self, name, data):
        path = os.path.join(self.folder.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path


class TestOpenLevel(LevelFolder):
    def test_mwo_level_pak_holds_everything(self):
        # MWO: terrain.dat, mission and leveldata in level.pak; names in any case
        pak = self.pak("level.pak", zip_bytes({"Terrain/terrain.dat": TERRAIN, "mission_mission0.xml": MISSION,
                                               "LevelData.xml": LEVELDATA}))
        self.assertEqual(open_level(pak), LevelFiles(terrain=TERRAIN, mission=MISSION, leveldata=LEVELDATA))

    def test_kcd2_terrain_pak_next_to_level_pak(self):
        level = self.pak("level.pak", zip_bytes({"mission_mission0.xml": MISSION, "leveldata.xml": LEVELDATA}))
        self.pak("terrain.pak", backslash_local_names(zip_bytes({"terrain/terrain.dat": TERRAIN, "terrain/cover.ctc": b"x"})))
        self.assertEqual(open_level(level).terrain, TERRAIN)

    def test_stored_entries_read_too(self):
        level = self.pak("level.pak", backslash_local_names(zip_bytes({"terrain/terrain.dat": TERRAIN},
                                                                      zipfile.ZIP_STORED)))
        self.assertEqual(open_level(level).terrain, TERRAIN)

    def test_missing_files_are_none(self):
        level = self.pak("level.pak", zip_bytes({"mission_mission0.xml": MISSION}))
        self.assertEqual(open_level(level), LevelFiles(terrain=None, mission=MISSION, leveldata=None))

    def test_not_a_zip_raises(self):
        with self.assertRaises(ValueError):
            open_level(self.pak("level.pak", b"not a zip"))


class TestExtractEntries(LevelFolder):
    def setUp(self):
        super().setUp()
        self.level = self.pak("level.pak", zip_bytes({"brush/1.cgf": b"one", "Brush/2.CGF": b"two", "terrain/terrain.dat": TERRAIN}))
        self.out = os.path.join(self.folder.name, "out")

    def test_writes_the_named_entries_in_any_case(self):
        written = extract_entries(self.level, ["Brush/1.cgf", "brush/2.cgf"], self.out)
        self.assertEqual(written, [os.path.join(self.out, "Brush", "1.cgf"), os.path.join(self.out, "brush", "2.cgf")])
        with open(written[1], "rb") as f:
            self.assertEqual(f.read(), b"two")

    def test_names_the_pak_lacks_are_skipped(self):
        self.assertEqual(extract_entries(self.level, ["brush/9.cgf"], self.out), [])

    def test_kcd2_backslash_entries(self):
        pak = self.pak("odd.pak", backslash_local_names(zip_bytes({"brush/1.cgf": b"one"})))
        [path] = extract_entries(pak, ["brush/1.cgf"], self.out)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"one")

    def test_names_outside_the_folder_are_refused(self):
        for name in ("../escape.cgf", "brush/../../escape.cgf", os.path.abspath("x.cgf")):
            with self.assertRaises(ValueError):
                extract_entries(self.level, [name], self.out)


class TestLayerNames(unittest.TestCase):
    def test_ids_to_names_without_zero(self):
        xml = b"""<LevelData><Layers>
            <Layer Name="assault" Parent="" Id="0"/>
            <Layer Name="main" Parent="" Id="1"/>
            <Layer Name="conquest" Parent="" Id="0"/>
            <Layer Name="academy" Parent="" Id="2"/>
        </Layers></LevelData>"""
        self.assertEqual(layer_names(xml), {1: "main", 2: "academy"})

    def test_shared_ids_are_left_out(self):
        xml = b'<LevelData><Layers><Layer Name="a" Id="3"/><Layer Name="b" Id="3"/><Layer Name="c" Id="4"/></Layers></LevelData>'
        self.assertEqual(layer_names(xml), {4: "c"})

    def test_none_is_empty(self):
        self.assertEqual(layer_names(None), {})


class TestLayerParents(unittest.TestCase):
    def test_each_layer_with_its_parent(self):
        # Crysis 3 nests its layers: AB3 > AB3_Art; MWO's have no parent
        xml = b"""<LevelData><Layers>
            <Layer Name="AB3_Art" Parent="AB3" Id="1"/>
            <Layer Name="AB3" Id="2"/>
            <Layer Name="main" Parent="" Id="3"/>
        </Layers></LevelData>"""
        self.assertEqual(layer_parents(xml), {"AB3_Art": "AB3", "AB3": None, "main": None})

    def test_none_is_empty(self):
        self.assertEqual(layer_parents(None), {})

    def test_malformed_leveldata_is_a_value_error(self):
        for read in (layer_parents, layer_names):
            with self.assertRaisesRegex(ValueError, "leveldata.xml"):
                read(b"<LevelData>")


class TestLevelGameDir(unittest.TestCase):
    def test_folder_above_levels(self):
        self.assertEqual(level_game_dir(os.path.join("D:", os.sep, "depot", "MWO", "Levels", "forestcolony", "level.pak")),
                         os.path.join("D:", os.sep, "depot", "MWO"))

    def test_nested_level_folders_and_any_case(self):
        self.assertEqual(level_game_dir(os.path.join("D:", os.sep, "PE", "levels", "multiplayer", "WhereThe", "level.pak")),
                         os.path.join("D:", os.sep, "PE"))

    def test_outside_levels_is_none(self):
        self.assertIsNone(level_game_dir(os.path.join("D:", os.sep, "downloads", "level.pak")))


class TestSurfaceTypes(unittest.TestCase):
    def test_detail_materials_by_id(self):
        leveldata = b"""<LevelData><SurfaceTypes><SurfaceType Name="a" SurfaceTypeID="0" DetailMaterial="Materials/terrain/mud"/>
                        <SurfaceType Name="b" SurfaceTypeID="3" DetailMaterial=""/></SurfaceTypes></LevelData>"""
        self.assertEqual({0: "Materials/terrain/mud"}, surface_types(leveldata))
        self.assertEqual({}, surface_types(None))

    def test_detail_distance_ratio(self):
        mission = b'<Mission><Environment><Terrain DetailLayersViewDistRatio="2.5"/></Environment></Mission>'
        self.assertEqual(2.5, detail_distance_ratio(mission))
        self.assertEqual(1.0, detail_distance_ratio(b"<Mission><Environment/></Mission>"))  # The engine's default
        self.assertEqual(1.0, detail_distance_ratio(None))


if __name__ == "__main__":
    unittest.main()
