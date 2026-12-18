"""Star Citizen object containers (.socpak): reading their files.

Run: python test_socpak.py
Fixtures are small zips written to a temp folder; no game data needed.
"""
import math
import os
import struct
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

from io_cryengine_importer.socpak import LightState, SocEntity, read_socpak, soc_brushes, soc_entities, soc_lights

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


GEOM_ENTITY = """<Entity Name="notebook-002" Pos="1,2,3" Rotate="0.70710678,0,0,0.70710678" Scale="2,2,2"
    EntityClass="GeomEntity" EntityClassGUID="01817445-e0c4-49a1-821d-e17740b5ffcc">
  <PropertiesDataCore>
    <EntityGeometryResource __type="SGeometryResourceParams">
      <Geometry __type="SGeometryNodeParams">
        <Geometry __type="SGeometryDataParams" Wear="0.0">
          <Geometry __type="GlobalResourceGeometry" path="objects/props/notebook.cgf"/>
          <Material __type="GlobalResourceMaterial" path=""/>
        </Geometry>
      </Geometry>
    </EntityGeometryResource>
  </PropertiesDataCore>
</Entity>"""
DOOR = """<Entity Name="door-001" Pos="0,5,0" EntityClass="Door_RN" EntityClassGUID="3c0fe485-6142-47b9-914f-8ceeca7395a8"
    Material="Objects/Ships/Carrack/carrack_interior"><PropertiesDataCore/></Entity>"""
AREA = """<Entity Name="shape" Pos="0,0,0" EntityClass="GenericShape" EntityClassGUID="11111111-6142-47b9-914f-8ceeca7395a8">
  <AreaComponent><Entities><Entity EntityCryGUID="47558633-2831-d652-67e1-0614a9c8f787"/></Entities></AreaComponent>
</Entity>"""


def entities(*xml):
    return ("<Entities>" + "".join(xml) + "</Entities>").encode()


class SocEntitiesTests(unittest.TestCase):
    def test_an_entitys_class_and_placement(self):
        door, = soc_entities(soc_file([], [], entities=entities(DOOR)))
        self.assertEqual(SocEntity("door-001", "Door_RN", "3c0fe485-6142-47b9-914f-8ceeca7395a8", "",
                                   "Objects/Ships/Carrack/carrack_interior", (1, 0, 0, 0, 0, 1, 0, 5, 0, 0, 1, 0)), door)

    def test_a_geom_entity_names_its_own_model_and_is_turned_and_scaled(self):
        notebook, = soc_entities(soc_file([], [], entities=entities(GEOM_ENTITY)))
        self.assertEqual("objects/props/notebook.cgf", notebook.geometry)
        for got, want in zip(notebook.matrix, (0, -2, 0, 1, 2, 0, 0, 2, 0, 0, 2, 3)):  # 90 degrees about Z
            self.assertAlmostEqual(want, got)

    def test_paths_written_from_the_sc_root_are_made_game_relative(self):
        # The Carrack's captain's monitor is "data/data/objects/...": a typo, but the game finds it
        xml = GEOM_ENTITY.replace("objects/props/notebook.cgf", "data/Data/objects/props/notebook.cgf")
        notebook, = soc_entities(soc_file([], [], entities=entities(xml)))
        self.assertEqual("objects/props/notebook.cgf", notebook.geometry)
        brush, = soc_brushes(soc_file(["Data/objects/a.cgf"], [brush_record(0, IDENTITY)]))
        self.assertEqual("objects/a.cgf", brush.model)

    def test_only_top_level_entities_count(self):
        # An area shape lists the entities inside it by id
        self.assertEqual(["shape"], [e.name for e in soc_entities(soc_file([], [], entities=entities(AREA)))])

    def test_a_soc_without_entities_has_none(self):
        self.assertEqual([], soc_entities(soc_file(["a.cgf"], [brush_record(0, IDENTITY)])))


def light_xml(kind, default, emergency, temperature=False, active=True, fov=90.0):
    """A light's EntityComponentLight; default/emergency: (intensity, (r, g, b), temperature)."""
    def state(tag, values):
        return (f'<{tag} intensity="{values[0]}" temperature="{values[2]}">'
                f'<color r="{values[1][0]}" g="{values[1][1]}" b="{values[1][2]}"/></{tag}>')
    return (f'<EntityComponentLight __type="LightComponentParams" active="{int(active)}" lightType="{kind}" '
            f'useTemperature="{int(temperature)}">'
            '<sizeParams lightRadius="4.0" bulbRadius="0.05" planeWidth="0.5" planeHeight="2.0"/>'
            + state("defaultState", default) + state("auxiliaryState", (9, (1, 1, 1), 6600))
            + state("emergencyState", emergency)
            + f'<projectorParams texture="textures/lights/a.dds" FOV="{fov}"/></EntityComponentLight>')


OFF = (0.0, (1, 1, 1), 6600)
LIGHT_GROUP = ('<Entity Name="LightGroup_Bridge" Pos="10,0,0" EntityClass="LightGroup"><PropertiesDataCore/>'
               '<EntityComponentLightGroup><BakedInLights>'
               '<Light EntityCryGUID="1">' + light_xml("Projector", (0.5, (0.1, 0.2, 0.5), 15000), OFF, fov=140.0)
               + '<RelativeXForm rotation="0.70710678,0.70710678,0,0" translation="0,2,3"/></Light>'
               '<Light EntityCryGUID="2">' + light_xml("Planar", OFF, OFF)
               + '<RelativeXForm rotation="1,0,0,0" translation="0,0,0"/></Light>'
               '<Light EntityCryGUID="3">' + light_xml("Planar", OFF, (2.0, (0.9, 0.3, 0.1), 6600))
               + '<RelativeXForm rotation="1,0,0,0" translation="1,0,0"/></Light>'
               '</BakedInLights></EntityComponentLightGroup></Entity>')
LONE_LIGHT = ('<Entity Name="Light-626" Pos="3,0,1" EntityClass="Light"><PropertiesDataCore>'
              + light_xml("SoftOmni", (0.01, (0.2, 0.2, 0.1), 2000), OFF, temperature=True, active=False)
              + '</PropertiesDataCore></Entity>')


class SocLightsTests(unittest.TestCase):
    def lights(self, *xml):
        return soc_lights(soc_file([], [], entities=entities(*xml)))

    def test_a_light_groups_lights_are_placed_relative_to_the_group(self):
        spot = self.lights(LIGHT_GROUP)[0]
        self.assertEqual(("LightGroup_Bridge_1", "Projector", True), (spot.name, spot.kind, spot.active))
        for got, want in zip(spot.matrix, (1, 0, 0, 10, 0, 0, -1, 2, 0, 1, 0, 3)):  # 90 degrees about X
            self.assertAlmostEqual(want, got)

    def test_a_light_keeps_its_size_and_cone(self):
        spot = self.lights(LIGHT_GROUP)[0]
        self.assertEqual((4.0, 0.05, 0.5, 2.0, 140.0), (spot.radius, spot.bulb_radius, spot.width, spot.height, spot.fov))

    def test_a_light_keeps_its_default_and_emergency_states(self):
        spot, strip = self.lights(LIGHT_GROUP)
        self.assertEqual(LightState(0.5, (0.1, 0.2, 0.5), None), spot.default)
        self.assertEqual(("LightGroup_Bridge_3", LightState(2.0, (0.9, 0.3, 0.1), None)), (strip.name, strip.emergency))

    def test_lights_dark_in_both_states_are_left_out(self):
        self.assertEqual(["LightGroup_Bridge_1", "LightGroup_Bridge_3"], [l.name for l in self.lights(LIGHT_GROUP)])

    def test_a_standalone_light_says_whether_it_is_on_and_may_use_its_colour_temperature(self):
        lone, = self.lights(LONE_LIGHT, DOOR)
        self.assertEqual(("Light-626", "SoftOmni", False), (lone.name, lone.kind, lone.active))
        self.assertEqual((1, 0, 0, 3, 0, 1, 0, 0, 0, 0, 1, 1), lone.matrix)
        self.assertEqual(LightState(0.01, (0.2, 0.2, 0.1), 2000.0), lone.default)

    def test_a_soc_without_entities_has_no_lights(self):
        self.assertEqual([], soc_lights(soc_file(["a.cgf"], [brush_record(0, IDENTITY)])))


if __name__ == "__main__":
    unittest.main()
