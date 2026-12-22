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

from io_cryengine_importer.vehicles import (Suspension, Turret, VehicleLight, Wheel, VehiclePart, archetype_properties,  # noqa: E402
                                            clip_joints, light_defaults, read_vehicle, vehicle_options, vehicle_scripts)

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



LIGHTS = """<DefaultVehicleLights><Lights>
  <Light type="Headlight" diffuse="1,1,1" diffuseMult="0.25" frustumAngle="50" radius="20" texture="x.dds"/>
  <Light type="Brake" diffuse="1,0,0" diffuseMult="800" radius="0.095"/>
  <Light type="Rear" diffuse="1,0,0" diffuseMult="10" radius="0.075"/>
</Lights></DefaultVehicleLights>"""

# Crysis 3's icv.xml, cut down: lights at helpers, switched by the driver's Lights seat actions
ICV = """<Vehicle name="icv">
 <Helpers>
  <Helper name="headLightLeft" position="-0.27,2.55,1.03" direction="0.5,1,-0.2" part="body" />
  <Helper name="rearLightLeft" position="-0.8,-2.5,1" direction="0,-1,0" part="body" />
 </Helpers>
 <Parts><Part name="body" class="Animated"><Parts>
  <Part name="headLightLeft" class="Light" helper="headLightLeft"><Light type="Headlight" /></Part>
  <Part name="rearLightLeft" class="Light" helper="rearLightLeft"><Light type="Rear" /></Part>
  <Part name="brakeLightLeft" class="Light" helper="rearLightLeft"><Light type="Brake" /></Part>
  <Part name="groundLight" class="Light" helper="headLightLeft"><Light type="HeadlightGround" /></Part>
 </Parts><Animated filename="objects/icv.cga" /></Part></Parts>
 <Seats><Seat name="driver"><SeatActions>
  <SeatAction class="Lights"><Lights activation="toggle"><LightParts>
   <LightPart value="headLightLeft"/><LightPart value="rearLightLeft"/></LightParts></Lights></SeatAction>
 </SeatActions></Seat></Seats>
</Vehicle>"""


class TestVehicleLights(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        folder = os.path.join(self.folder.name, "Scripts", "Entities", "Vehicles", "Lights")
        os.makedirs(folder)
        with open(os.path.join(folder, "DefaultVehicleLights.xml"), "w", encoding="utf-8") as f:
            f.write(LIGHTS)
        self.path = os.path.join(self.folder.name, "icv.xml")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(ICV)
        self.lights = {light.name: light for light in read_vehicle(self.path, defaults=light_defaults(self.folder.name)).lights}

    def tearDown(self):
        self.folder.cleanup()

    def test_a_light_takes_its_types_settings_at_its_helper(self):
        self.assertEqual(VehicleLight("headLightLeft", "Headlight", "Headlights", (-0.27, 2.55, 1.03), (0.5, 1, -0.2),
                                      (1, 1, 1), 0.25, 20, 50, "body"), self.lights["headLightLeft"])

    def test_groups_are_how_the_driver_switches_them(self):
        # toggle: the lights key; a light no action lists goes by its type (brake lights light when braking)
        self.assertEqual({"headLightLeft": "Headlights", "rearLightLeft": "Headlights", "brakeLightLeft": "Brake"},
                         {name: light.group for name, light in self.lights.items()})
        self.assertIsNone(self.lights["brakeLightLeft"].angle)  # Not a spot

    def test_a_type_with_no_settings_makes_no_light(self):
        self.assertNotIn("groundLight", self.lights)  # HeadlightGround: defined nowhere

    def test_no_defaults_file(self):
        self.assertEqual({}, light_defaults(os.path.join(self.folder.name, "nowhere")))



# Cut down from Crysis 3's US_VTOL_GunShip.xml: a turret whose yaw part holds its pitch part
GUNSHIP = """<Vehicle name="Gunship">
 <Parts><Part name="body" class="Animated"><Parts>
  <Part name="mounted_turret01" class="AnimatedJoint"><Parts>
   <Part name="mounted_gun01" class="AnimatedJoint"><AnimatedJoint/></Part>
  </Parts><AnimatedJoint/></Part>
  <Part name="wing" class="AnimatedJoint"><AnimatedJoint filename="objects/wing.cgf"/></Part>
  <Part name="headLight" class="Light" helper="h"/>
 </Parts><Animated filename="objects/gunship.cga"/></Part></Parts>
 <Seats><Seat name="gunner"><SeatActions><SeatAction class="RotateTurret"><RotateTurret>
  <Pitch part="mounted_gun01" speed="150" worldSpace="1"><Limits><Limit value="-75"/><Limit value="30"/></Limits></Pitch>
  <Yaw part="mounted_turret01" speed="150"/>
 </RotateTurret></SeatAction></SeatActions></Seat></Seats>
</Vehicle>"""


class TestJointsAndTurrets(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "gunship.xml")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(GUNSHIP)
        self.vehicle = read_vehicle(self.path)

    def tearDown(self):
        self.folder.cleanup()

    def test_joints_nest_as_their_parts(self):
        # The parts that move, by their parent joint (None: the body); lights and the body aren't joints
        self.assertEqual({"mounted_turret01": None, "mounted_gun01": "mounted_turret01", "wing": None}, self.vehicle.joints)

    def test_wheels_and_how_far_they_steer(self):
        path = os.path.join(self.folder.name, "car.xml")
        with open(path, "w", encoding="utf-8") as f:
            f.write("""<Vehicle name="Car"><Parts><Part name="body" class="Animated"><Parts>
             <Part name="wheel1" class="SubPartWheel"><SubPartWheel axle="0" rimRadius="0.25" suspLength="0.1"/></Part>
             <Part name="wheel3" class="SubPartWheel"><SubPartWheel axle="1" suspLength="0.2"/></Part>
            </Parts></Part></Parts>
            <MovementParams><ArcadeWheeled v0SteerMax="40"/></MovementParams></Vehicle>""")
        car = read_vehicle(path)
        self.assertEqual([Wheel("wheel1", 0, 0.25, 0.1), Wheel("wheel3", 1, None, 0.2)], car.wheels)
        self.assertEqual(40.0, car.steer_max)
        self.assertEqual(30.0, self.vehicle.steer_max)  # None given

    def test_a_turret_yaws_one_part_and_pitches_another_within_limits(self):
        # A yaw with no limits turns all the way round
        self.assertEqual([Turret("mounted_turret01", (-180.0, 180.0), "mounted_gun01", (-75.0, 30.0))], self.vehicle.turrets)



SUSPENSION_SCRIPT = """<Vehicle name="Buggy">
 <Helpers>
  <Helper name="wheel1_ik" position="0,0,0" part="wheel1"/>
  <Helper name="arm_term" position="0,0,0" part="arm"/>
 </Helpers>
 <Parts><Part name="body" class="Animated"><Parts>
  <Part name="wheel1" class="SubPartWheel"><SubPartWheel axle="0" rimRadius="0.5" suspLength="0.2"/></Part>
  <Part name="arm" class="SuspensionPart"><IK target="wheel1" targetHelper="wheel1_ik" mode="rotate" ignoreTargetRotation="1"/></Part>
  <Part name="damper" class="SuspensionPart"><IK target="arm" targetHelper="arm_term" mode="stretch" ignoreTargetRotation="0"/></Part>
 </Parts><Animated filename="objects/buggy.cga"/></Part></Parts>
</Vehicle>"""


class TestSuspension(unittest.TestCase):
    def test_suspension_parts_aim_at_or_stretch_to_their_helpers(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "buggy.xml")
            with open(path, "w", encoding="utf-8") as f:
                f.write(SUSPENSION_SCRIPT)
            buggy = read_vehicle(path)
        self.assertEqual([Suspension("arm", "wheel1", "wheel1_ik", "rotate", True),
                          Suspension("damper", "arm", "arm_term", "stretch", False)], buggy.suspension)



class TestClipJoints(unittest.TestCase):
    def test_the_nodes_a_clip_keys_not_its_whole_skeleton(self):
        text = """def Skeleton "Skeleton"
        {
            uniform token[] joints = ["heli", "heli/body", "heli/body/rotor_top", "heli/body/glass"]
            def SkelAnimation "rotate"
            {
                uniform token[] joints = ["heli/body/rotor_top", "heli/body"]
            }
        }"""
        self.assertEqual({"rotor_top", "body"}, clip_joints(text))


if __name__ == "__main__":
    unittest.main()
