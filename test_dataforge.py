"""Star Citizen's DataForge database (Game2.dcb) maps item names to models, holds ships'
default loadouts and resolves the class ids in .soc files. The reader seeks straight to
the records it's asked for rather than reading all 300 MB."""

import sys
import unittest
import uuid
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

from dataforge_fixtures import (BOOLEAN, CLASS, INT32, REFERENCE, SINGLE, STRING, STRONG_POINTER,
                                Arr, DataForgeBuilder, Prop, Ptr, Ref)
from io_cryengine_importer.dataforge import DataForge, Reference, read_guid

GLADIUS_ID = "6048f4e2-cccb-c978-e90a-674923548f91"
SABRE_ID = "1b6f5a6e-7d0c-4a3b-9e2f-5c8d1a2b3c4d"
GATLING_ID = "590303e4-a3e3-49fc-a02b-c9f02663a506"


def open_built(builder):
    return DataForge(builder.build())


class DataForgeTests(unittest.TestCase):

    def test_a_record_is_found_by_name_and_reads_its_values(self):
        b = DataForgeBuilder()
        ship = b.struct("Ship", Prop("name", STRING), Prop("mass", SINGLE), Prop("flies", BOOLEAN))
        b.record("Ship.AEGS_Gladius", ship, GLADIUS_ID, "Gladius", 48552.0, True)

        dcb = open_built(b)
        gladius = dcb.read(dcb.find("Ship.AEGS_Gladius"))

        self.assertEqual("Ship", gladius.type_name)
        self.assertEqual("Gladius", gladius["name"])
        self.assertEqual(48552.0, gladius["mass"])
        self.assertIs(True, gladius["flies"])

    def test_a_record_is_found_by_id(self):
        b = DataForgeBuilder()
        ship = b.struct("Ship", Prop("name", STRING))
        b.record("Ship.AEGS_Gladius", ship, GLADIUS_ID, "Gladius")

        dcb = open_built(b)

        self.assertEqual("Ship.AEGS_Gladius", dcb.find_id(uuid.UUID(GLADIUS_ID)).name)
        self.assertEqual("Ship.AEGS_Gladius", dcb.find_id(GLADIUS_ID.upper()).name)  # as .soc files may write it
        self.assertIsNone(dcb.find_id(GATLING_ID))

    def test_names_are_matched_without_case(self):
        b = DataForgeBuilder()
        ship = b.struct("Ship", Prop("name", STRING))
        b.record("Ship.AEGS_Gladius", ship, GLADIUS_ID, "Gladius")

        self.assertIsNotNone(open_built(b).find("ship.aegs_gladius"))

    def test_a_record_is_read_from_its_own_row_among_other_types_and_instances(self):
        b = DataForgeBuilder()
        item = b.struct("Item", Prop("name", STRING))
        ship = b.struct("Ship", Prop("name", STRING), Prop("crew", INT32))
        b.record("Item.Gatling", item, GATLING_ID, "Gatling")
        b.record("Ship.AEGS_Avenger", ship, str(uuid.uuid4()), "Avenger", 1)
        b.record("Ship.AEGS_Gladius", ship, GLADIUS_ID, "Gladius", 1)

        dcb = open_built(b)
        gladius = dcb.read(dcb.find("Ship.AEGS_Gladius"))

        self.assertEqual(("Gladius", 1), (gladius["name"], gladius["crew"]))

    def test_properties_include_the_parent_types_first(self):
        b = DataForgeBuilder()
        entity = b.struct("Entity", Prop("name", STRING))
        ship = b.struct("Ship", Prop("crew", INT32), parent=entity)
        b.record("Ship.AEGS_Gladius", ship, GLADIUS_ID, "Gladius", 1)

        dcb = open_built(b)

        self.assertEqual(["name", "crew"], list(dcb.read(dcb.find("Ship.AEGS_Gladius")).properties))

    def test_an_inline_class_is_read_in_place(self):
        b = DataForgeBuilder()
        geometry = b.struct("Geometry", Prop("path", STRING))
        ship = b.struct("Ship", Prop("Geometry", CLASS, geometry), Prop("crew", INT32))
        b.record("Ship.AEGS_Gladius", ship, GLADIUS_ID, ("Objects\\Spaceships\\AEGS_Gladius.cga",), 1)

        dcb = open_built(b)
        gladius = dcb.read(dcb.find("Ship.AEGS_Gladius"))

        self.assertEqual("Objects\\Spaceships\\AEGS_Gladius.cga", gladius["Geometry"]["path"])
        self.assertEqual(1, gladius["crew"])

    def test_a_strong_pointer_is_followed_and_a_missing_one_is_none(self):
        b = DataForgeBuilder()
        geometry = b.struct("Geometry", Prop("path", STRING))
        ship = b.struct("Ship", Prop("Geometry", STRONG_POINTER), Prop("Damaged", STRONG_POINTER))
        model = Ptr(geometry, b.instance(geometry, "AEGS_Gladius.cga"))
        b.record("Ship.AEGS_Gladius", ship, GLADIUS_ID, model, None)

        dcb = open_built(b)
        gladius = dcb.read(dcb.find("Ship.AEGS_Gladius"))

        self.assertEqual("AEGS_Gladius.cga", gladius["Geometry"]["path"])
        self.assertIsNone(gladius["Damaged"])

    def test_a_reference_gives_the_record_id(self):
        b = DataForgeBuilder()
        item = b.struct("Item", Prop("name", STRING))
        port = b.struct("Port", Prop("name", STRING), Prop("item", REFERENCE))
        b.record("Item.Gatling", item, GATLING_ID, "Gatling")
        b.record("Port.Nose", port, GLADIUS_ID, "hardpoint_gun_nose", Ref(GATLING_ID))

        dcb = open_built(b)
        nose = dcb.read(dcb.find("Port.Nose"))

        self.assertEqual(Reference(uuid.UUID(GATLING_ID)), nose["item"])
        self.assertEqual("Item.Gatling", dcb.find_id(nose["item"].record_id).name)

    def test_arrays_of_values_pointers_and_classes_are_read(self):
        b = DataForgeBuilder()
        entry = b.struct("Entry", Prop("port", STRING))
        item = b.struct("Item", Prop("name", STRING))
        ship = b.struct("Ship", Prop("tags", STRING, array=True), Prop("components", STRONG_POINTER, array=True),
                        Prop("entries", CLASS, entry, array=True))
        gatling = Ptr(item, b.instance(item, "Gatling"))
        laser = Ptr(item, b.instance(item, "Laser"))
        b.record("Ship.AEGS_Gladius", ship, GLADIUS_ID, Arr(("fighter", "aegis")), Arr((gatling, laser)),
                 Arr((("hardpoint_gun_nose",), ("hardpoint_gun_left_wing",))))

        dcb = open_built(b)
        gladius = dcb.read(dcb.find("Ship.AEGS_Gladius"))

        self.assertEqual(["fighter", "aegis"], gladius["tags"])
        self.assertEqual("Laser", gladius["components"][1]["name"])
        self.assertEqual("hardpoint_gun_left_wing", gladius["entries"][1]["port"])

    def test_a_record_id_reads_as_the_game_writes_it(self):
        # Bytes of EntityClassDefinition.AudioAreaAmbience in SC 4.6's Game2.dcb, and the id .soc files use for it.
        self.assertEqual(uuid.UUID("590303e4-a3e3-49fc-a02b-c9f02663a506"),
                         read_guid(bytes.fromhex("fc49e3a3e403035906a56326f0c92ba0")))

    def test_version_8_records_carry_an_extra_field(self):
        # SC 5.0's Game2.dcb: each record is 36 bytes, a field after the file name
        b = DataForgeBuilder()
        b.struct("Entity", Prop("name", STRING))
        ship = b.struct("Ship", Prop("name", STRING), Prop("crew", INT32))
        b.record("Ship.AEGS_Gladius", ship, GLADIUS_ID, "Gladius", 1)
        b.record("Ship.AEGS_Sabre", ship, SABRE_ID, "Sabre", 1)

        dcb = DataForge(b.build(version=8))

        self.assertEqual(("Ship", SABRE_ID), (dcb.find("Ship.AEGS_Sabre").type_name, str(dcb.find("Ship.AEGS_Sabre").id)))
        self.assertEqual("Sabre", dcb.read(dcb.find("Ship.AEGS_Sabre"))["name"])

    def test_other_versions_are_refused(self):
        with self.assertRaises(ValueError):
            DataForge(DataForgeBuilder().build(version=5))


if __name__ == "__main__":
    unittest.main()
