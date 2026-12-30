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

from io_cryengine_importer.socpak import (LightState, SocChild, container_children, extract_meshes, read_socpak, SocEntity,
                                          soc_entities, soc_lights, soc_objects)

from socpak_fixtures import (IDENTITY, LIGHT_GROUP, LONE_LIGHT, OFF, brush_record, decal_record, entities, light_xml,
                             soc_file, write_socpak)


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


class ExtractMeshesTests(unittest.TestCase):
    """A container's Designer brushes are meshes inside it: front/brush/designer_N.cgf, with a .cgfm."""
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "front.socpak")
        write_socpak(self.path, {"front.soc": b"CrCh", "front/brush/designer_7.cgf": b"mesh",
                                 "front/brush/designer_7.cgfm": b"mesh more", "front/cubemaps/probe_cm.dds": b"DDS"})

    def tearDown(self):
        self.folder.cleanup()

    def brush(self, name):
        return os.path.join(self.folder.name, "front", "brush", name)

    def test_its_meshes_are_written_beside_it(self):
        written = extract_meshes(self.path)
        self.assertEqual(sorted([self.brush("designer_7.cgf"), self.brush("designer_7.cgfm")]), sorted(written))
        with open(self.brush("designer_7.cgfm"), "rb") as f:
            self.assertEqual(b"mesh more", f.read())
        self.assertFalse(os.path.exists(os.path.join(self.folder.name, "front", "cubemaps")))

    def test_meshes_already_there_are_left_alone(self):
        os.makedirs(os.path.dirname(self.brush("designer_7.cgf")))
        with open(self.brush("designer_7.cgf"), "wb") as f:
            f.write(b"converted earlier")
        self.assertEqual([self.brush("designer_7.cgfm")], extract_meshes(self.path))
        with open(self.brush("designer_7.cgf"), "rb") as f:
            self.assertEqual(b"converted earlier", f.read())

    def test_an_entry_reaching_outside_its_folder_is_not_written(self):
        write_socpak(self.path, {"front.soc": b"CrCh", "../evil.cgf": b"x"})
        self.assertEqual([], extract_meshes(self.path))
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.folder.name), "evil.cgf")))


class SocBrushesTests(unittest.TestCase):
    def test_each_brush_has_its_model_and_matrix(self):
        moved = (0, -1, 0, 5, 1, 0, 0, 6, 0, 0, 1, 7)
        data = soc_file(["objects/a.cgf", "objects/b.cgf"], [brush_record(1, moved), brush_record(0, IDENTITY)],
                        materials=["objects/a.mtl"], palettes=["Libs/Foundry/Records/TintPalettes/default"])
        brushes, _ = soc_objects(data)
        self.assertEqual(["objects/b.cgf", "objects/a.cgf"], [b.model for b in brushes])
        self.assertEqual(moved, brushes[0].matrix)

    def test_records_tails_vary_in_length(self):
        data = soc_file(["a.cgf", "b.cgf"], [brush_record(0, IDENTITY, tail=b"\0" * 16),
                                             brush_record(1, IDENTITY, tail=b"\x08\0\xff\xff" + bytes(40)),
                                             brush_record(0, IDENTITY, tail=b"")])
        self.assertEqual(["a.cgf", "b.cgf", "a.cgf"], [b.model for b in soc_objects(data)[0]])

    def test_a_decal_has_its_material_and_box(self):
        half = math.sqrt(0.5)  # A quarter turn about x: it faces -y
        data = soc_file(["certificate.cgf", "wall.cgf"], [
            brush_record(1, IDENTITY), decal_record(1, (half, 0, 0, half), (1, 2, 3), 2.0, depth=255, priority=20),
            decal_record(0, (0, 0, 0, 1), (4, 5, 6), 1.0), brush_record(0, IDENTITY)],
            materials=["materials/decals/rust", "data/materials/decals/oil"])
        brushes, (oil, rust) = soc_objects(data)
        self.assertEqual(["wall.cgf", "certificate.cgf"], [b.model for b in brushes])
        self.assertEqual(("materials/decals/oil", (1, 2, 3), 20), (oil.material, oil.position, oil.priority))
        for expected, value in zip((2, 0, 0, 0, 0, -2, 0, 2, 0), oil.axes):
            self.assertAlmostEqual(expected, value, places=6)
        self.assertEqual("materials/decals/rust", rust.material)
        self.assertAlmostEqual(0.5, rust.axes[8], places=2)  # Half as deep as it is wide

    def test_a_decal_naming_no_material_is_left_out(self):
        data = soc_file(["wall.cgf"], [decal_record(3, (0, 0, 0, 1), (0, 0, 0), 1.0), brush_record(0, IDENTITY)], materials=["a"])
        self.assertEqual((1, []), (len(soc_objects(data)[0]), soc_objects(data)[1]))

    def test_a_soc_without_brushes_has_none(self):
        data = struct.pack("<4sIII", b"CrCh", 0x746, 0, 16)
        self.assertEqual(([], []), soc_objects(data))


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
        (brush,), _ = soc_objects(soc_file(["Data/objects/a.cgf"], [brush_record(0, IDENTITY)]))
        self.assertEqual("objects/a.cgf", brush.model)

    def test_a_designer_brushs_doubled_slash_is_collapsed(self):
        (brush,), _ = soc_objects(soc_file(["ObjectContainers/PU/hangar//Brush/designer_72.cgf"], [brush_record(0, IDENTITY)]))
        self.assertEqual("ObjectContainers/PU/hangar/Brush/designer_72.cgf", brush.model)

    def test_only_top_level_entities_count(self):
        # An area shape lists the entities inside it by id
        self.assertEqual(["shape"], [e.name for e in soc_entities(soc_file([], [], entities=entities(AREA)))])

    def test_a_soc_without_entities_has_none(self):
        self.assertEqual([], soc_entities(soc_file(["a.cgf"], [brush_record(0, IDENTITY)])))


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

    def test_a_projectors_softness_is_its_textures_number(self):
        # spot_075: full brightness to a quarter of the way out, then fading to nothing at the cone's edge
        self.assertEqual(0.75, self.lights(LIGHT_GROUP)[0].softness)

    def test_a_projector_with_another_texture_is_fully_soft(self):
        # IES profiles and shaped textures (soft edges, grates) all fade out well before the edge
        ies = light_xml("Projector", (1.0, (1, 1, 1), 6600), OFF, texture="textures/lights/IES_Profiles/IES4.dds")
        self.assertEqual(1.0, self.lights(f'<Entity Name="Uplight" Pos="0,0,0" EntityClass="Light"><PropertiesDataCore>{ies}'
                                          '</PropertiesDataCore></Entity>')[0].softness)

    def test_a_light_says_whether_it_casts_shadows(self):
        self.assertEqual([True, False], [light.shadows for light in self.lights(LIGHT_GROUP)])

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

    def test_a_state_without_a_colour_is_white_and_a_missing_state_is_dark(self):
        # SC 5.0 writes a dark state as <emergencyState intensity="0"/>, and may leave one out
        lit = LONE_LIGHT.replace('active="0"', 'active="1"')
        bare = lit.replace('<emergencyState intensity="0.0" temperature="6600"><color r="1" g="1" b="1"/></emergencyState>',
                           '<emergencyState intensity="0"/>')
        gone = lit.replace('<emergencyState intensity="0.0" temperature="6600"><color r="1" g="1" b="1"/></emergencyState>', "")
        self.assertNotEqual(lit, bare)
        for xml in (bare, gone):
            lone, = self.lights(xml, DOOR)
            self.assertEqual(LightState(0.0, (1.0, 1.0, 1.0), 6600.0), lone.emergency)

    def test_a_soc_without_entities_has_no_lights(self):
        self.assertEqual([], soc_lights(soc_file(["a.cgf"], [brush_record(0, IDENTITY)])))


HANGAR_XML = b"""<ObjectContainer version="12" name="hangar_medfrnt_001">
  <ChildObjectContainers>
    <Child external="1" name="Data/objectcontainers/setup/elevator_setup/playerhangar/elev_gateway.socpak"
        entityName="elev-023" class="ObjectContainer" pos="21,-136,0" rot="0.70710678,0,0,0.70710678"/>
    <Child external="1" name="Data/objectcontainers/pu/loc/turret_a.socpak" entityName="ObjectContainer-106"
        class="ObjectContainer" pos="-67.5,6.5,0.5" rot="1,0,0,0" hasAdditionalData="1"/>
  </ChildObjectContainers>
  <StreamingOCs><OC name="hangar_medfrnt_001.soc"/></StreamingOCs>
</ObjectContainer>"""


class ContainerChildrenTests(unittest.TestCase):
    def test_a_container_places_child_containers_game_relative(self):
        elevator, turret = container_children(HANGAR_XML)
        self.assertEqual("objectcontainers/setup/elevator_setup/playerhangar/elev_gateway.socpak", elevator.file)
        self.assertEqual(SocChild("objectcontainers/pu/loc/turret_a.socpak", (1, 0, 0, -67.5, 0, 1, 0, 6.5, 0, 0, 1, 0.5)),
                         turret)

    def test_a_childs_rotation_is_w_x_y_z(self):
        elevator = container_children(HANGAR_XML)[0]
        for got, want in zip(elevator.matrix, (0, -1, 0, 21, 1, 0, 0, -136, 0, 0, 1, 0)):  # 90 degrees about z
            self.assertAlmostEqual(want, got)

    def test_procedural_locations_are_left_out(self):
        # A planet's locations (class RastarLocationEntity) name no .socpak: planets come later
        xml = HANGAR_XML.replace(b"<ChildObjectContainers>", b'<ChildObjectContainers><Child name="" '
                                 b'entityName="HDRSO-Pearce" class="RastarLocationEntity" pos="1,2,3" rot="1,0,0,0"/>')
        self.assertEqual(2, len(container_children(xml)))

    def test_a_container_without_children_has_none(self):
        self.assertEqual([], container_children(b'<ObjectContainer name="a"><StreamingOCs/></ObjectContainer>'))


if __name__ == "__main__":
    unittest.main()
