"""Tests for places.py: the named places of a KCD2 map."""

import os
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import MagicMock

for name in ("bpy", "bpy.types", "bpy.utils", "bpy.props", "bpy_extras", "bpy_extras.io_utils", "mathutils", "rna_prop_ui"):
    sys.modules[name] = MagicMock()
sys.modules["bpy"].types.Operator = type("Operator", (), {})
sys.modules["bpy"].types.Panel = type("Panel", (), {})
sys.modules["bpy_extras"].io_utils.ImportHelper = type("ImportHelper", (), {})
sys.modules["bpy_extras"].io_utils.orientation_helper = lambda **kw: lambda cls: cls
sys.modules["bpy_extras.io_utils"] = sys.modules["bpy_extras"].io_utils

from io_cryengine_importer import places
from io_cryengine_importer.placements import trs_matrix
from terrain_fixtures import hlods_bytes, model_bytes

LOCATIONS = """<database><locations>
  <location location_id="1a" location_name="location_kutnaHora"/><location location_id="2b" location_name="location_tvrzNebakov"/>
  <location location_id="3c" location_name="location_tvrzNebakov"/></locations></database>"""
TEXT = """<Table><Row><Cell>location_kutnahora</Cell><Cell>Kuttenberg</Cell><Cell>Kuttenberg EN</Cell></Row></Table>"""


def outline(name, location, x, y, size, layer="Main/town/part/_script", rotate="1,0,0,0"):
    points = "".join(f'<Point Pos="{px},{py},0"/>' for px, py in ((0, 0), (size, 0), (size, size), (0, size)))
    return (f'<Entity Name="{name}" EntityClass="SmartAreaShape" EditorLayer="{layer}" Pos="{x},{y},5" Rotate="{rotate}">'
            f'<Properties guidLocationId="{location}"/><Area><Points>{points}</Points></Area></Entity>')


def thing(layer, x, y, more=""):
    return f'<Entity Name="cup" EntityClass="GeomEntity" EditorLayer="{layer}" Pos="{x},{y},1" {more}/>'


CITY = "Main/kkut_kutnaHora/city/"
OBJECTS = "<Objects>" + "".join((
    outline("area_1", "1a", 0, 0, 100, layer=CITY + "_script/location"), outline("area_2", "2b", 200, 0, 10),
    outline("area_3", "3c", 300, 0, 20), outline("area_4", "0", 0, 0, 10),
    thing(CITY + "konskyTrh/02_home", 10, 10), thing(CITY + "konskyTrh/02_home/_common", 12, 10), thing(CITY + "konskyTrh/02_home", 90, 90),
    thing(CITY + "konskyTrh/02_home", 1, 1, 'ParentId="7"'), thing(CITY + "konskyTrh/12_tavernDira", 40, 10),
    thing(CITY + "tarmark/01_apothecary", 60, 10), thing(CITY + "tarmark/_common", 60, 60),
    thing("Main/kmis_miskovicko/village/01_home", 500, 10))) + "</Objects>"


class TestPlaces(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.game = folder.name
        self.write("Libs/Tables/rpg/location.xml", LOCATIONS)
        self.pak = os.path.join(self.game, "Levels", "map", "level.pak")
        os.makedirs(os.path.dirname(self.pak))
        self.write_pak(OBJECTS)

    def write(self, path, text):
        os.makedirs(os.path.dirname(os.path.join(self.game, path)), exist_ok=True)
        with open(os.path.join(self.game, path), "w", encoding="utf-8") as f:
            f.write(text)

    def write_pak(self, objects):
        model = lambda x, y: model_bytes(0, trs_matrix((x, y, 0), None, None))
        tree, data = hlods_bytes(("root", [], [("Main", [model(11, 10), model(41, 10), model(42, 10), model(61, 10), model(80, 80), model(205, 5)], [])]))
        with zipfile.ZipFile(self.pak, "w") as z:
            z.writestr("objects_mission0.xml", objects)
            z.writestr("terrain/hlods.xml", tree)
            z.writestr("terrain/hlods.dat", data)

    def text(self, folder):
        os.makedirs(folder, exist_ok=True)
        with zipfile.ZipFile(os.path.join(folder, "English_xml.pak"), "w") as z:
            z.writestr("text_ui_quest.xml", TEXT)

    def read(self):
        return places.read(self.pak, self.game)

    def test_towns_with_their_streets_and_buildings(self):
        self.assertEqual([("Kutna Hora", 5), ("Kutna Hora > Konsky Trh", 3), ("Kutna Hora > Konsky Trh > 02 Home", 1),
                          ("Kutna Hora > Konsky Trh > 12 Tavern Dira", 2), ("Kutna Hora > Tarmark", 1), ("Kutna Hora > Tarmark > 01 Apothecary", 1),
                          ("Tvrz Nebakov", 0), ("Tvrz Nebakov 2", 1)],
                         [(p.name, p.count) for p in self.read().places])  # The bigger of two of a name first

    def test_names_in_english_where_the_game_has_them(self):
        """In the extracted game, or beside Data in an installed one."""
        self.text(os.path.join(self.game, "Localization"))
        self.assertEqual("Kuttenberg EN", self.read().places[0].name)

    def test_english_names_beside_the_data_folder(self):
        self.game = os.path.join(self.game, "Data")
        self.write("Libs/Tables/rpg/location.xml", LOCATIONS)
        self.text(os.path.join(os.path.dirname(self.game), "Localization"))
        self.assertEqual("Kuttenberg EN", self.read().places[0].name)

    def test_a_town_is_its_outline_and_a_margin(self):
        region = self.read().region("Tvrz Nebakov", margin=20)
        self.assertEqual(("Tvrz Nebakov", 20, (300, 0, 320, 20)), (region.name, region.reach, region._replace(reach=0).square))

    def test_outlines_can_be_turned(self):
        self.write_pak("<Objects>" + outline("area_1", "1a", 50, 50, 10, rotate="0.7071068,0,0,0.7071068") + "</Objects>")
        self.assertEqual([40, 50, 50, 60], [round(v, 3) for v in self.read().region("Kutna Hora", 0).square])

    def test_a_street_is_what_is_nearest_to_its_buildings(self):
        found = self.read()
        street = found.region("Kutna Hora > Konsky Trh", margin=20)
        self.assertEqual([True, True, False, False], street.holds([10, 45, 55, 10], [10, 10, 10, 80]).tolist())
        self.assertEqual("Konsky Trh", street.name)
        home = found.region("Kutna Hora > Konsky Trh > 02 Home", margin=20)
        self.assertEqual([True, False], home.holds([10, 40], [10, 10]).tolist())
        self.assertEqual("02 Home", home.name)

    def test_a_map_without_any(self):
        self.write_pak("<Objects/>")
        self.assertEqual((), self.read().places)
        os.remove(os.path.join(self.game, "Libs/Tables/rpg/location.xml"))
        self.assertEqual((), self.read().places)

    def test_they_can_be_stored(self):
        found = self.read()
        self.assertEqual(found, places.load(places.dump(found)))


if __name__ == "__main__":
    unittest.main()
