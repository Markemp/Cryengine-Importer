import os
import sys
import tempfile
import unittest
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

from io_cryengine_importer.vehicles import (VehiclePart, archetype_properties, read_vehicle, vehicle_options,  # noqa: E402
                                            vehicle_scripts)

# Crysis 3's AssaultBuggy.xml, cut down
BUGGY = """<Vehicle name="AssaultBuggy" actionMap="">
 <Parts>
  <Part name="body" class="Animated" mass="0">
   <Parts>
    <Part name="monitor" class="AnimatedJoint" mass="0" isHidden="1" />
    <Part name="dials_speedometer" class="AnimatedJoint" mass="0"><AnimatedJoint /></Part>
    <Part name="pods_attachement" class="AnimatedJoint" mass="0">
     <AnimatedJoint filename="objects/vehicles/assault_buggy/rocket_pods.cgf" filenameDestroyed="x.cgf" id="idPods" />
    </Part>
    <Part name="wheel1" class="SubPartWheel" component="wheel1" mass="80">
     <SubPartWheel axle="0" />
     <SubPart filename="objects/vehicles/assault_buggy/assault_buggy_tire.cga" geometryname="wheel" id="idWheel1" />
    </Part>
    <Part name="headLightLeft" class="Light" helper="headLightLeft" />
   </Parts>
   <Animated filename="objects/vehicles/assault_buggy/assault_buggy.cga" filenameDestroyed="y.cga" id="idMesh" />
  </Part>
  <Part name="massBox" class="MassBox" mass="80400" />
 </Parts>
 <Paints>
  <Paint name="grey" material="objects/vehicles/assault_buggy/buggy_grey.mtl" />
 </Paints>
 <Modifications>
  <Modification name="unarmed"><Elems><Elem idRef="idPods" name="filename" value="" /></Elems></Modification>
  <Modification name="civil" parent="unarmed"><Elems>
   <Elem idRef="idMesh" name="filename" value="objects/vehicles/assault_buggy/civil_buggy.cga" />
   <Elem idRef="idWheel1" name="filename" value="objects/vehicles/tires/civ_tire_a.cgf" />
  </Elems></Modification>
 </Modifications>
</Vehicle>"""


class VehicleTestCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.scripts = os.path.join(self.folder.name, "Scripts", "Entities", "Vehicles", "Implementations", "Xml")
        os.makedirs(self.scripts)
        self.path = os.path.join(self.scripts, "AssaultBuggy.xml")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(BUGGY)

    def tearDown(self):
        self.folder.cleanup()


class TestReadVehicle(VehicleTestCase):
    def test_the_body_and_the_parts_on_its_nodes(self):
        vehicle = read_vehicle(self.path)
        self.assertEqual(("AssaultBuggy", "objects/vehicles/assault_buggy/assault_buggy.cga"), (vehicle.name, vehicle.body))
        self.assertEqual([VehiclePart("pods_attachement", "objects/vehicles/assault_buggy/rocket_pods.cgf", None),
                          VehiclePart("wheel1", "objects/vehicles/assault_buggy/assault_buggy_tire.cga", "wheel")],
                         vehicle.parts)  # Lights, mass boxes and parts with no model of their own aren't parts
        self.assertEqual({"monitor"}, vehicle.hidden)  # Body nodes the game hides

    def test_a_modification_overrides_by_id_after_its_parent(self):
        vehicle = read_vehicle(self.path, "Civil")  # Names match in any case, as the game's
        self.assertEqual("objects/vehicles/assault_buggy/civil_buggy.cga", vehicle.body)
        self.assertEqual([VehiclePart("wheel1", "objects/vehicles/tires/civ_tire_a.cgf", "wheel")], vehicle.parts)

    def test_paints_name_their_material(self):
        self.assertEqual({"grey": "objects/vehicles/assault_buggy/buggy_grey.mtl"}, read_vehicle(self.path).paints)


class TestVehicleScripts(VehicleTestCase):
    def test_scripts_by_vehicle_class(self):
        # Entities name the class (the script's root name), in any case
        self.assertEqual({"assaultbuggy": self.path}, vehicle_scripts(self.folder.name))

    def test_no_scripts(self):
        self.assertEqual({}, vehicle_scripts(os.path.join(self.folder.name, "nowhere")))



class TestVehicleOptions(unittest.TestCase):
    ARCHETYPES = """<EntityPrototypeLibrary Name="c3_vehicles">
 <EntityPrototype Name="Land_Vehicles.Assault_Buggy_unarmed" Id="{543FD797}" Library="c3_vehicles" Class="AssaultBuggy">
  <Properties Modification="unarmed" Paint="" material=""><Physics/></Properties>
 </EntityPrototype>
</EntityPrototypeLibrary>"""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        with open(os.path.join(self.folder.name, "c3_vehicles.xml"), "w", encoding="utf-8") as f:
            f.write(self.ARCHETYPES)
        self.archetypes = archetype_properties(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def test_an_archetype_gives_the_modification_and_paint(self):
        self.assertEqual(("unarmed", None),
                         vehicle_options({}, "c3_vehicles.Land_Vehicles.Assault_Buggy_unarmed", self.archetypes))

    def test_without_an_archetype_the_entity_gives_them(self):
        self.assertEqual(("civcar_b", "civcar_b_red"), vehicle_options({"Modification": "civcar_b", "Paint": "civcar_b_red"},
                                                                       None, self.archetypes))

    def test_an_unknown_archetype_gives_none(self):
        self.assertEqual((None, None), vehicle_options({}, "c3_vehicles.gone", self.archetypes))
        self.assertEqual({}, archetype_properties(os.path.join(self.folder.name, "nowhere")))


if __name__ == "__main__":
    unittest.main()
