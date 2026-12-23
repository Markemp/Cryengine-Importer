"""Blender-side tests for io_cryengine_importer/vehicle_import.py (Crysis 3 vehicles).

Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_vehicles_blender.py
"""

import math
import os
import sys
import unittest

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_instancing_blender import BlenderTestCase, TRIANGLE  # noqa: E402

from io_cryengine_importer.import_report import ImportReport  # noqa: E402
from io_cryengine_importer import constants, material_sets, vehicle_import  # noqa: E402
from io_cryengine_importer.vehicle_import import import_vehicle, vehicle_sources  # noqa: E402

SCRIPT = """<Vehicle name="Buggy">
 <Helpers>
  <Helper name="headLight" position="0,2,1" direction="1,0,0" part="wheel1" />
  <Helper name="brakeLight" position="0,-2,1" direction="0,-1,0" part="body" />
 </Helpers>
 <Parts>
  <Part name="body" class="Animated">
   <Parts>
    <Part name="monitor" class="AnimatedJoint" isHidden="1" />
    <Part name="pods" class="AnimatedJoint"><AnimatedJoint filename="objects/pods.cgf" id="idPods" /></Part>
    <Part name="wheel1" class="SubPartWheel"><SubPartWheel axle="0" rimRadius="0.5"/><SubPart filename="objects/tire.cga" geometryname="wheel" /></Part>
    <Part name="gone" class="AnimatedJoint"><AnimatedJoint filename="objects/missing.cgf" /></Part>
    <Part name="headLight" class="Light" helper="headLight"><Light type="Headlight" /></Part>
    <Part name="brakeLight" class="Light" helper="brakeLight"><Light type="Brake" /></Part>
   </Parts>
   <Animated filename="objects/buggy.cga" />
  </Part>
 </Parts>
 <MovementParams><ArcadeWheeled v0SteerMax="45"/></MovementParams>
 <Modifications>
  <Modification name="unarmed"><Elems><Elem idRef="idPods" name="filename" value="" /></Elems></Modification>
 </Modifications>
</Vehicle>"""


def model(*nodes):
    """A .usda as the converter writes one: an Xform per node, holding a mesh of its name
    when it has one. nodes: (name, (x, y, z) translation, has a mesh)."""
    body = "".join(f"""
    def Xform "{name}"
    {{
        double3 xformOp:translate = {offset}
        uniform token[] xformOpOrder = ["xformOp:translate"]{TRIANGLE.format(name=name) if mesh else ""}
    }}""" for name, offset, mesh in nodes)
    return f'#usda 1.0\n(\n    defaultPrim = "root"\n    metersPerUnit = 1\n    upAxis = "Z"\n)\n\ndef Xform "root"\n{{{body}\n}}\n'


ARCHETYPES = """<EntityPrototypeLibrary Name="c3_vehicles">
 <EntityPrototype Name="Land.Buggy_unarmed" Id="{b}" Library="c3_vehicles" Class="Buggy">
  <Properties Modification="unarmed" Paint=""/>
 </EntityPrototype>
</EntityPrototypeLibrary>"""


LIGHTS = """<DefaultVehicleLights><Lights>
 <Light type="Headlight" diffuse="1,1,0.5" diffuseMult="0.25" frustumAngle="50" radius="20"/>
 <Light type="Brake" diffuse="1,0,0" diffuseMult="800" radius="0.095"/>
</Lights></DefaultVehicleLights>"""


def write_vehicle(game):
    """A Buggy vehicle script, its models and an unarmed archetype under the game folder; the script's path."""
    def write(name, text):
        path = os.path.join(game, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path
    write("objects/buggy.usda", model(("body", (0, 0, 0), True), ("monitor", (0, 1, 1), True),
                                      ("wheel1", (1, 2, 0), False), ("pods", (0, 0, 1), False), ("gone", (0, 0, 2), False)))
    write("objects/tire.usda", model(("wheel", (5, 5, 5), True), ("damper", (0, 0, 0), True)))
    write("objects/pods.usda", model(("pod", (0.5, 0, 0), True)))
    write("Libs/EntityArchetypes/c3_vehicles.xml", ARCHETYPES)
    write("Scripts/Entities/Vehicles/Lights/DefaultVehicleLights.xml", LIGHTS)
    return write("Scripts/Entities/Vehicles/Implementations/Xml/Buggy.xml", SCRIPT)


class TestImportVehicle(BlenderTestCase):
    def setUp(self):
        super().setUp()
        self.script = write_vehicle(self.folder.name)
        self.report = ImportReport()

    def build(self, **options):
        root = import_vehicle(self.script, "buggy_1", self.collection, self.folder.name, self.report, **options)
        bpy.context.view_layer.update()
        return root

    def placed(self, root):
        """{object name without .NNN: world position} of the vehicle's meshes."""
        return {o.name.split(".")[0]: tuple(round(v, 4) for v in o.matrix_world.translation)
                for o in root.children_recursive if o.type == 'MESH'}

    def test_parts_sit_on_the_body_nodes_named_after_them(self):
        root = self.build()
        self.assertEqual(("buggy_1", 'ARMATURE'), (root.name, root.type))
        self.assertEqual({"body": (0, 0, 0), "wheel": (1, 2, 0), "pod": (0.5, 0, 1)}, self.placed(root))
        # A SubPart takes only its geometry node; a hidden body node is left out

    def test_the_vehicle_follows_its_root(self):
        root = self.build()
        root.location = (10, 0, 0)
        bpy.context.view_layer.update()
        self.assertEqual((11, 2, 0), self.placed(root)["wheel"])

    def test_a_modification_changes_the_parts(self):
        self.assertNotIn("pod", self.placed(self.build(modification="unarmed")))

    def test_a_missing_part_model_is_reported(self):
        self.build()
        self.assertIn("gone", [name for name, _ in self.report.skipped])

    def test_the_models_to_convert(self):
        self.assertEqual(sorted(os.path.normpath(os.path.join(self.folder.name, "objects", f))
                                for f in ("buggy.cga", "pods.cgf", "tire.cga", "missing.cgf")),
                         sorted(vehicle_sources(self.script, self.folder.name)))



class TestImportVehicleScript(BlenderTestCase):
    """The Prefab importer takes a vehicle script, to import that vehicle alone."""

    def test_the_vehicle_in_a_collection_of_its_name(self):
        import io_cryengine_importer as addon
        addon.register()
        self.addCleanup(addon.unregister)
        script = write_vehicle(self.folder.name)
        result = bpy.ops.import_scene.prefab(filepath=script, convert_models=False, auto_save_file=False)
        self.assertEqual({'FINISHED'}, result)
        root = bpy.data.collections["Buggy"].objects["Buggy"]
        self.assertIn("pod", {o.name.split(".")[0] for o in root.children_recursive})  # No modification



class TestVehicleLights(BlenderTestCase):
    def setUp(self):
        super().setUp()
        script = write_vehicle(self.folder.name)
        self.root = import_vehicle(script, "Buggy", self.collection, self.folder.name, ImportReport())
        self.root.matrix_world.translation = (10, 0, 0)
        bpy.context.view_layer.update()
        self.lights = {o.name: o for o in self.root.children if o.type == 'LIGHT'}

    def test_lights_at_their_helpers_off(self):
        head, brake = self.lights["Buggy headLight"], self.lights["Buggy brakeLight"]
        self.assertEqual(('SPOT', 'POINT'), (head.data.type, brake.data.type))  # The brake light reaches 10 cm
        bone = self.root.data.bones[head.parent_bone]  # Hidden, so not evaluated: from its bone's tail at rest
        world = (self.root.matrix_world @ bone.matrix_local @ Matrix.Translation((0, bone.length, 0))
                 @ head.matrix_parent_inverse @ head.matrix_basis)
        self.assertEqual((10, 2, 1), world.translation.to_tuple(4))
        aim = world.to_quaternion() @ Vector((0, 0, -1))  # Blender's spots shine down their -z
        self.assertEqual((1, 0, 0), aim.to_tuple(4))
        self.assertAlmostEqual(math.radians(50), head.data.spot_size, places=4)
        self.assertEqual((1, 1, 0.5), tuple(round(c, 4) for c in head.data.color))
        self.assertTrue(all(o.hide_render and o.hide_viewport for o in self.lights.values()))

    def test_switching_a_group(self):
        self.assertEqual(["Brake", "Headlights"], vehicle_import.light_groups(self.root))
        vehicle_import.set_group(self.root, "Headlights", True)
        self.assertTrue(vehicle_import.group_on(self.root, "Headlights"))
        self.assertFalse(self.lights["Buggy headLight"].hide_render)
        self.assertTrue(self.lights["Buggy brakeLight"].hide_render)
        self.assertEqual(self.root, vehicle_import.vehicle_of(self.lights["Buggy headLight"]))

    def test_a_light_rides_its_helpers_part(self):
        self.assertEqual([("BONE", "wheel1"), ("OBJECT", "")],
                         [(self.lights[n].parent_type, self.lights[n].parent_bone) for n in ("Buggy headLight", "Buggy brakeLight")])

    def test_the_sidebar_switches_the_selected_vehicles_lights(self):
        import io_cryengine_importer as addon
        addon.register()
        self.addCleanup(addon.unregister)
        wheel = next(o for o in self.root.children if o.name.startswith("wheel"))
        bpy.context.view_layer.objects.active = wheel
        self.assertTrue(addon.VehiclePanel.poll(bpy.context))
        bpy.ops.object.cryengine_vehicle_lights(group="Brake")
        self.assertTrue(vehicle_import.group_on(self.root, "Brake"))
        bpy.ops.object.cryengine_vehicle_lights(group="Brake")
        self.assertFalse(vehicle_import.group_on(self.root, "Brake"))



PAINTED_SCRIPT = """<Vehicle name="Jeep">
 <Parts><Part name="body" class="Animated"><Animated filename="objects/jeep.cga" /></Part></Parts>
 <Paints>
  <Paint name="desert" material="objects/jeep_desert.mtl" />
  <Paint name="gone" material="objects/jeep_gone.mtl" />
  <Paint name="other" material="objects/truck.mtl" />
 </Paints>
</Vehicle>"""
JEEP_USDA = """#usda 1.0
(
    defaultPrim = "root"
    metersPerUnit = 1
    upAxis = "Z"
)

def Xform "root"
{
    def Xform "body"
    {
        def Mesh "body" (
            prepend apiSchemas = ["MaterialBindingAPI"]
        )
        {
            int[] faceVertexCounts = [3]
            int[] faceVertexIndices = [0, 1, 2]
            point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
            rel material:binding = </root/_materials/jeep_mtl_paint>
        }
    }
    def Scope "_materials"
    {
        def Material "jeep_mtl_paint"
        {
            uniform string cryengine:mtl = "objects/jeep.mtl"
            uniform int cryengine:submaterialIndex = 0
            uniform string cryengine:submaterialName = "paint"
        }
    }
}
"""


def mtl(*names):
    return "<Material><SubMaterials>" + "".join(f'<Material Name="{n}" Shader="Illum"/>' for n in names) + "</SubMaterials></Material>"


class TestVehiclePaints(BlenderTestCase):
    """A vehicle's paints (whole .mtls the game puts on the entity) as material sets."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.folder.name, "objects"))
        for name, text in (("objects/jeep.usda", JEEP_USDA), ("objects/jeep.mtl", mtl("paint")),
                           ("objects/jeep_desert.mtl", mtl("paints")),  # Matched by index: names drift
                           ("objects/truck.mtl", mtl("paint", "glass"))):
            self.write(name, text)
        self.script = self.write("Jeep.xml", PAINTED_SCRIPT)
        constants.basedir = self.folder.name

    def body(self, root):
        return next(o for o in root.children if o.type == 'MESH')

    def test_paints_that_fit_its_mtl_are_offered(self):
        root = import_vehicle(self.script, "Jeep", self.collection, self.folder.name, ImportReport())
        self.assertEqual(["Default", "desert"], material_sets.names(root))  # gone: no .mtl; other: two submaterials
        self.assertEqual("jeep_mtl_paint", self.body(root).data.materials[0].name)

    def test_the_entitys_paint_is_applied(self):
        root = import_vehicle(self.script, "Jeep", self.collection, self.folder.name, ImportReport(), paint="desert")
        self.assertEqual("desert", material_sets.current(root))
        self.assertEqual("jeep_desert_mtl_paints", self.body(root).data.materials[0].name)

    def test_a_paint_it_does_not_offer_is_reported(self):
        report = ImportReport()
        root = import_vehicle(self.script, "Jeep", self.collection, self.folder.name, report, paint="gone")
        self.assertEqual("Default", material_sets.current(root))
        self.assertIn(("Jeep", "paint not found: gone"), report.skipped)



TURRET_SCRIPT = """<Vehicle name="Tank">
 <Parts><Part name="body" class="Animated"><Parts>
  <Part name="turret" class="AnimatedJoint"><Parts>
   <Part name="gun" class="AnimatedJoint"><AnimatedJoint/></Part>
  </Parts><AnimatedJoint/></Part>
 </Parts><Animated filename="objects/tank.cga"/></Part></Parts>
 <Seats><Seat name="gunner"><SeatActions><SeatAction class="RotateTurret"><RotateTurret>
  <Yaw part="turret"><Limits><Limit value="-90"/><Limit value="90"/></Limits></Yaw>
  <Pitch part="gun"><Limits><Limit value="-10"/><Limit value="45"/></Limits></Pitch>
 </RotateTurret></SeatAction></SeatActions></Seat></Seats>
</Vehicle>"""


def node(name, offset, children=""):
    return f"""
    def Xform "{name}"
    {{
        double3 xformOp:translate = {offset}
        uniform token[] xformOpOrder = ["xformOp:translate"]{TRIANGLE.format(name=name)}{children}
    }}"""


TANK_USDA = ('#usda 1.0\n(\n    defaultPrim = "root"\n    metersPerUnit = 1\n    upAxis = "Z"\n)\n\ndef Xform "root"\n{'
             + node("body", (0, 0, 0)) + node("turret", (0, 1, 1), node("gun", (0, 0.5, 0)) + node("hatch", (0.2, 0, 0.3)))
             + "\n}\n")


class TestVehicleRig(BlenderTestCase):
    """A vehicle as an armature: a bone per moving part, turrets turned by sliders."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.folder.name, "objects"))
        self.write("objects/tank.usda", TANK_USDA)
        script = self.write("Tank.xml", TURRET_SCRIPT)
        self.root = import_vehicle(script, "Tank", self.collection, self.folder.name, ImportReport())
        self.objects = {o.name.split(".")[0]: o for o in self.root.children}

    def test_a_bone_per_moving_part_nested_as_the_script_nests_them(self):
        self.assertEqual('ARMATURE', self.root.type)
        bones = self.root.data.bones
        self.assertEqual({"turret", "gun"}, set(bones.keys()))
        self.assertEqual("turret", bones["gun"].parent.name)
        self.assertEqual((0, 1.5, 1), bones["gun"].head_local.to_tuple(4))

    def test_meshes_follow_the_part_they_sit_in(self):
        # The hatch is no part of its own: it rides its node's nearest moving ancestor
        self.assertEqual([("BONE", "turret"), ("BONE", "gun"), ("OBJECT", "")],
                         [(self.objects[n].parent_type, self.objects[n].parent_bone) for n in ("hatch", "gun", "body")])

    def test_turret_sliders_within_the_games_limits(self):
        limits = self.root.id_properties_ui("yaw:turret").as_dict()
        self.assertEqual((-90, 90), (limits["min"], limits["max"]))
        self.root["yaw:turret"] = 90.0
        self.root["pitch:gun"] = 45.0
        bpy.context.view_layer.update()
        self.assertEqual((-0.5, 1, 1), self.objects["gun"].matrix_world.translation.to_tuple(3))  # Yawed a quarter turn
        aim = self.objects["gun"].matrix_world.to_quaternion() @ Vector((0, 1, 0))
        self.assertEqual((-0.707, 0, 0.707), aim.to_tuple(3))  # Pitched up half way
        self.assertEqual((0, 0, 0), self.objects["body"].matrix_world.translation.to_tuple(3))  # On no bone



class TestWheels(BlenderTestCase):
    """Wheels roll with the distance slider and the front axle turns with the steer slider."""

    def setUp(self):
        super().setUp()
        self.root = import_vehicle(write_vehicle(self.folder.name), "Buggy", self.collection, self.folder.name, ImportReport())
        self.wheel = next(o for o in self.root.children if o.name.startswith("wheel"))

    def corner(self):
        self.root.update_tag()  # Setting a slider from Python doesn't tag it, as the panel does
        bpy.context.view_layer.update()
        return (self.wheel.matrix_world @ Vector((0, 1, 0))).to_tuple(3)  # Its triangle's corner, 1 m ahead at rest

    def test_the_wheel_rolls_by_the_distance_over_its_radius(self):
        self.assertEqual((1, 3, 0), self.corner())
        self.root["distance"] = math.pi * 0.5  # Half a turn of a 0.5 m wheel (its flat mesh has no height: rimRadius)
        self.assertEqual((1, 1, 0), self.corner())

    def test_the_front_axle_steers_within_the_games_limit(self):
        self.assertEqual(45, self.root.id_properties_ui("steer").as_dict()["max"])
        self.root["steer"] = 30.0
        self.assertEqual((0.5, 2.866, 0), self.corner())  # Positive turns left (about +z)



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


class TestSuspension(BlenderTestCase):
    """Wheels travel with their suspension sliders; wishbones aim at them and dampers stretch."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.folder.name, "objects"))
        body = ('#usda 1.0\n(\n    defaultPrim = "root"\n    metersPerUnit = 1\n    upAxis = "Z"\n)\n\ndef Xform "root"\n{'
                + node("body", (0, 0, 0)) + node("wheel1", (1, 0, 0)) + node("wheel1_ik", (1, 0, 0))
                + node("arm", (0.2, 0, 0)) + node("arm_term", (0.6, 0, 0)) + node("damper", (0.4, 0, 0.5)) + "\n}\n")
        self.write("objects/buggy.usda", body)
        script = self.write("Buggy.xml", SUSPENSION_SCRIPT)
        self.root = import_vehicle(script, "Buggy", self.collection, self.folder.name, ImportReport())

    def pose(self, **sliders):
        for key, value in sliders.items():
            self.root[key.replace("__", ":")] = value
        self.root.update_tag()
        bpy.context.view_layer.update()
        return self.root.pose.bones

    def test_the_wheel_travels_and_the_arm_follows(self):
        self.assertEqual((-0.2, 0.2), (self.root.id_properties_ui("suspension:wheel1").as_dict()["min"],
                                       self.root.id_properties_ui("suspension:wheel1").as_dict()["max"]))
        bones = self.pose(suspension__wheel1=0.2)
        self.assertEqual((1, 0, 0.2), bones["wheel1"].head.to_tuple(3))
        arm = bones["arm"]
        self.assertEqual(Vector((0.8, 0, 0.2)).normalized().to_tuple(3), (arm.tail - arm.head).normalized().to_tuple(3))

    def test_the_damper_stretches_to_the_arm(self):
        bones = self.pose(suspension__wheel1=0.2)
        self.assertEqual(bones["arm_term"].head.to_tuple(3), bones["damper"].tail.to_tuple(3))

    def test_steering_leaves_the_arm_alone(self):
        bones = self.pose(steer=30.0)
        self.assertEqual((1, 0, 0), (bones["arm"].tail - bones["arm"].head).normalized().to_tuple(3))



SPIN_CLIP = """#usda 1.0
(
    timeCodesPerSecond = 30
    upAxis = "Z"
)

def Xform "tank"
{
    def SkelRoot "Armature"
    {
        def Skeleton "Skeleton" (
            prepend apiSchemas = ["SkelBindingAPI"]
        )
        {
            uniform token[] joints = ["tank", "tank/turret", "tank/turret/hatch"]
            uniform matrix4d[] bindTransforms = [( (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1) ), ( (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 1, 1, 1) ), ( (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0.2, 1, 1.3, 1) )]
            uniform matrix4d[] restTransforms = [( (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1) ), ( (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 1, 1, 1) ), ( (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0.2, 0, 0.3, 1) )]
            rel skel:animationSource = </tank/Armature/Skeleton/spin>

            def SkelAnimation "spin"
            {
                uniform token[] joints = ["tank/turret/hatch"]
                float3[] translations.timeSamples = {
                    0: [(0.2, 0, 0.3)],
                    10: [(0.2, 0, 0.3)],
                }
                quatf[] rotations.timeSamples = {
                    0: [(1, 0, 0, 0)],
                    10: [(0.7071068, 0, 0, 0.7071068)],
                }
                half3[] scales.timeSamples = {
                    0: [(1, 1, 1)],
                    10: [(1, 1, 1)],
                }
            }
        }
    }
}
"""


class TestVehicleClips(BlenderTestCase):
    """A body's .anm clips (converted into <stem>_clips) as actions of the vehicle's armature."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.folder.name, "objects", "tank_clips"))
        self.write("objects/tank.usda", TANK_USDA)
        self.write("objects/tank.cga", "cga")
        self.write("objects/tank_clips/tank_anim_spin.usda", SPIN_CLIP)
        script = self.write("Tank.xml", TURRET_SCRIPT)
        self.root = import_vehicle(script, "Tank", self.collection, self.folder.name, ImportReport())
        self.hatch = next(o for o in self.root.children if o.name.startswith("hatch"))

    def test_a_node_a_clip_keys_gets_a_bone(self):
        self.assertEqual("turret", self.root.data.bones["hatch"].parent.name)
        self.assertEqual(("BONE", "hatch"), (self.hatch.parent_type, self.hatch.parent_bone))

    def test_the_clip_plays_on_the_rig(self):
        action = bpy.data.actions["spin"]
        self.assertIsNone(self.root.animation_data.action)  # Left at rest
        self.root.animation_data.action = action
        bpy.context.scene.frame_set(10)
        corner = self.hatch.matrix_world @ Vector((1, 0, 0))
        self.assertEqual((0.2, 2, 1.3), corner.to_tuple(3))  # A quarter turn about the hatch's z



PINGER_SCRIPT = """<Vehicle name="PingerMP">
 <Parts>
  <Part name="Char3P" class="AnimatedChar"><Animated filename="objects/man/man.cdf" /></Part>
 </Parts>
</Vehicle>"""


class TestCharacterVehicle(BlenderTestCase):
    """A vehicle whose body is a character (PingerMP: an AnimatedChar part naming a .cdf): the
    character's armature is the vehicle (Geoff's choice)."""

    def setUp(self):
        super().setUp()
        from test_characters_blender import BODY_JOINTS, cdf, skeleton_usda
        os.makedirs(os.path.join(self.folder.name, "objects", "man"))
        for name, text in (("man.chr", "chr"), ("man.usda", skeleton_usda("man", BODY_JOINTS, weighted="Root/Hips")),
                           ("body.skin", "skin"), ("body.usda", skeleton_usda("body", BODY_JOINTS, weighted="Root/Hips")),
                           ("man.cdf", cdf(skins=("body",)))):
            self.write(os.path.join("objects", "man", name), text)
        self.script = self.write("Pinger.xml", PINGER_SCRIPT)

    def test_the_characters_armature_is_the_vehicle(self):
        root = import_vehicle(self.script, "Pinger", self.collection, self.folder.name, ImportReport())
        self.assertEqual(("Pinger", "ARMATURE", "Pinger.xml"), (root.name, root.type, root[vehicle_import.VEHICLE_PROPERTY]))
        self.assertEqual(["body"], [o.name for o in root.children if o.type == 'MESH'])
        self.assertEqual(root, vehicle_import.vehicle_of(root.children[0]))

    def test_its_sources_are_the_characters_models(self):
        self.assertEqual(["body.skin", "man.chr"], sorted(os.path.basename(s) for s in vehicle_sources(self.script, self.folder.name)))


if __name__ == "__main__":
    result = unittest.main(argv=[sys.argv[0]], exit=False).result
    sys.exit(0 if result.wasSuccessful() else 1)
