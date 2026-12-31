"""Blender-side tests for the level importer (levels.py).

Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_levels_blender.py
"""
import io
import math
import os
import sys
import unittest
import zipfile

import bpy
import mathutils
from mathutils import Matrix
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_instancing_blender import BlenderTestCase, rendered_middle, usda
from test_characters_blender import BODY_JOINTS, skeleton_usda
from test_vehicles_blender import write_vehicle
from terrain_fixtures import (decal_bytes, bc3_tile, brush_bytes, cover_bytes, grass_block, header_bytes, hlods_bytes, kcd2_terrain_bytes,
                              merged_sector_block as block, model_bytes, node_bytes, plant_bytes, road_piece_bytes, terrain_dat_bytes, vegetation_bytes, water_volume_bytes)
from types import SimpleNamespace
from unittest import mock

import io_cryengine_importer as addon
from io_cryengine_importer import constants, instancing, level_pak, merged_meshes, sky, terrain_cover, terrain_material, time_of_day
from io_cryengine_importer.import_report import ImportReport
from io_cryengine_importer.levels import import_level
from io_cryengine_importer.placements import trs_matrix

ROCK_A = trs_matrix((100, 200, 30), None, None)
ROCK_B = trs_matrix((-50, 0, 0), (0.7071068, 0, 0, 0.7071068), (2, 2, 2))
LEVEL_BRUSH = trs_matrix((10, 10, 0), None, None)
MISSING_BOUNDS = (0.0, 0.0, 0.0, 4.0, 6.0, 2.0)
PROXY_MTL = "Materials/designtools/collision_proxy_entitiesonly.mtl"
MISSION = b"""<Mission><Objects>
  <Entity Name="crate" EntityClass="GeomEntity" EntityId="1" Layer="Main" Pos="5,0,0" Geometry="objects/rock.cgf"/>
  <Entity Name="tree" EntityClass="MWBreakable" EntityId="2" Layer="incursion" Pos="0,5,0">
    <Properties objModel="objects/grass.cgf"/></Entity>
  <Entity Name="tower" EntityClass="MWDestructable" EntityId="3" Layer="Main" Pos="0,0,7">
    <Properties objModel="objects/rock.cgf" objModelDestroyed="objects/grass.cgf"/></Entity>
  <Entity Name="wall" EntityClass="MWCollisionWall" EntityId="4" Layer="Main" Material="Objects/editor/nodraw">
    <Properties object_Model="objects/rock.cgf"/></Entity>
  <Entity Name="marker" EntityClass="GeomEntity" EntityId="5" Layer="Main" HiddenInGame="1" Geometry="objects/grass.cgf"/>
  <Entity Name="lamp" EntityClass="Light" EntityId="6" Layer="Main" Pos="0,0,2" ParentId="1">
    <Properties Radius="8"><Color clrDiffuse="1,0.5,0" fDiffuseMultiplier="2"/><Options bAmbientLight="0"/></Properties></Entity>
  <Entity Name="fill" EntityClass="Light" EntityId="7" Layer="Main" Pos="0,0,9">
    <Properties Radius="150"><Options bAmbientLight="1"/></Properties></Entity>
  <Entity Name="spawn_a" EntityClass="MWOSpawnPoint" EntityId="8" Layer="assault" Pos="1,1,1"/>
  <Entity Name="spawn_b" EntityClass="MWOSpawnPoint" EntityId="9" Layer="assault" Pos="2,2,2"/>
</Objects></Mission>"""
LEVELDATA = b'<LevelData><Layers><Layer Name="assault" Id="0"/><Layer Name="main" Id="1"/></Layers></LevelData>'


def proxy_usda(name):
    """A level brush like the converter writes for a designer collision volume:
    its one material tagged with the collision_proxy .mtl."""
    return f'''#usda 1.0
(
    defaultPrim = "root"
    metersPerUnit = 1
    upAxis = "Z"
)

def Xform "root"
{{
    def Xform "Merged"
    {{
        def Mesh "{name}" (
            prepend apiSchemas = ["MaterialBindingAPI"]
        )
        {{
            int[] faceVertexCounts = [3]
            int[] faceVertexIndices = [0, 1, 2]
            point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
            rel material:binding = </root/_materials/collision_proxy_mtl>
        }}
    }}
    def Scope "_materials"
    {{
        def Material "collision_proxy_mtl"
        {{
            uniform string cryengine:mtl = "{PROXY_MTL}"
        }}
    }}
}}
'''


def terrain_leaf(heights, holes=()):
    """The level's one 64 m sector as a 3 x 3 leaf (samples 32 m apart), heights in metres."""
    samples = [(round(h / 0.05) << 4) | (15 if (i, j) in holes else 0)
               for i, row in enumerate(heights) for j, h in enumerate(row)]
    return node_bytes(size=3, surface_types=b"\x00", bounds=(0, 0, 0, 64, 64, 100), offset=0.0,
                      height_range=0.001, samples=samples)


HEIGHTS = [[10, 12, 14], [20, 22, 24], [30, 32, 34]]  # Some below the 16 m ocean


class LevelTestCase(BlenderTestCase):
    def setUp(self):
        super().setUp()
        bpy.data.collections.remove(self.collection)  # The importer makes its own
        self.game = self.folder.name
        os.makedirs(os.path.join(self.game, "objects"))
        self.write("objects/rock.usda", usda(("rock", (0, 0, 0))))
        self.write("objects/grass.usda", usda(("grass", (0, 0, 0))))
        self.level_dir = os.path.join(self.game, "Levels", "testlevel")
        os.makedirs(os.path.join(self.level_dir, "brush"))
        self.write("Levels/testlevel/brush/1.usda", usda(("brush_1", (0, 0, 0))))
        self.write("Levels/testlevel/brush/2.usda", proxy_usda("Merged"))
        self.terrain = terrain_dat_bytes(
            vegetation=["objects/grass.cgf"],
            brushes=["objects/rock.cgf", "%level%/Brush/1.cgf", "objects/missing.cgf", "%level%/Brush/2.cgf"],
            records=[brush_bytes(0, matrix=ROCK_A, layer=1), brush_bytes(0, matrix=ROCK_B, layer=1),
                     brush_bytes(1, matrix=LEVEL_BRUSH, layer=1),
                     brush_bytes(2, matrix=LEVEL_BRUSH, bounds=MISSING_BOUNDS, layer=1),
                     brush_bytes(3, matrix=ROCK_A, layer=1), brush_bytes(3, matrix=ROCK_B, layer=1),
                     vegetation_bytes(0, position=(1, 2, 3)), vegetation_bytes(0, position=(4, 5, 6)),
                     vegetation_bytes(0, position=(7, 8, 9))],
            terrain=terrain_leaf(HEIGHTS))
        self.pak = self.level_pak(self.terrain)
        self.report = ImportReport()

    def level_pak(self, terrain, extra=None, mission=None, leveldata=LEVELDATA):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("terrain/terrain.dat", terrain)
            for name, data in (extra or {}).items():
                z.writestr(name, data)
            z.writestr("leveldata.xml", leveldata)
            z.writestr("mission_mission0.xml", mission or MISSION)
        path = os.path.join(self.level_dir, "level.pak")
        with open(path, "wb") as f:
            f.write(buffer.getvalue())
        return path

    def run_import(self, **options):
        result = import_level(self.pak, self.game, self.report, **options)
        bpy.context.view_layer.update()
        return result

    def layer(self, name):
        return bpy.context.view_layer.layer_collection.children["testlevel"].children[name]

    def assertWorld(self, obj, matrix):
        for r in range(3):
            for c in range(4):
                self.assertAlmostEqual(obj.matrix_world[r][c], matrix[r * 4 + c], places=4)


class TestImportLevelObjects(LevelTestCase):
    def test_brushes_with_their_world_matrices(self):
        self.assertEqual(self.run_import(mode='OBJECTS', entities=False), "testlevel")
        brushes = bpy.data.collections["main"]
        by_name = {o.name: o for o in brushes.objects}
        self.assertEqual(sorted(by_name), ["1", "rock", "rock.001"])
        self.assertWorld(by_name["rock"], ROCK_A)
        self.assertWorld(by_name["rock.001"], ROCK_B)
        self.assertWorld(by_name["1"], LEVEL_BRUSH)  # %level%/Brush/1.cgf from the level's own folder

    def test_vegetation_is_imported_but_excluded(self):
        self.run_import(mode='OBJECTS')
        self.assertEqual(len(bpy.data.collections["Vegetation"].objects), 3)
        self.assertTrue(self.layer("Vegetation").exclude)
        self.assertFalse(self.layer("Layers").exclude)
        self.assertTrue(self.layer("testlevel Prototypes").exclude)

    def test_collision_proxies_go_to_an_excluded_collection(self):
        self.run_import(mode='OBJECTS')
        hidden = bpy.data.collections["Hidden In Game"]
        self.assertEqual(sorted(o.name for o in hidden.objects if o.name.startswith("2")), ["2", "2.001"])
        self.assertWorld(hidden.objects["2"], ROCK_A)
        self.assertTrue(self.layer("Hidden In Game").exclude)
        self.assertNotIn("2", bpy.data.collections["main"].objects)

    def test_terrain_shadow_casters_are_hidden_in_game(self):
        # MWO's ap_terrainshadow_a1.cgf...: rough terrain copies drawn only into shadow maps, white shards if shown
        path = "objects/skyboxes/ap_terrainshadow/ap_terrainshadow_a1"
        os.makedirs(os.path.join(self.game, os.path.dirname(path)))
        self.write(path + ".usda", usda(("ap_terrainshadow_a1", (0, 0, 0))))
        self.pak = self.level_pak(terrain_dat_bytes(brushes=[path + ".cgf"], records=[brush_bytes(0, matrix=ROCK_A, layer=1)],
                                                    terrain=terrain_leaf(HEIGHTS)))
        self.run_import(mode='OBJECTS', entities=False)
        self.assertIn("ap_terrainshadow_a1", bpy.data.collections["Hidden In Game"].objects)
        self.assertTrue(self.layer("Hidden In Game").exclude)

    def test_editor_only_entities_are_hidden_in_game(self):
        # HiddenInGame="1", and models drawn with the editor's nodraw material
        self.run_import(mode='OBJECTS')
        names = {o.name for o in bpy.data.collections["Hidden In Game"].objects}
        self.assertTrue({"wall", "marker"} <= names)


class TestViewDistances(LevelTestCase):
    """Blender's default clipping hides a level's far side and makes distant surfaces flicker."""
    def views(self):
        return [a.spaces.active for s in bpy.data.screens for a in s.areas if a.type == 'VIEW_3D']

    def setUp(self):
        super().setUp()
        self.camera = bpy.data.cameras.new("Camera")
        camera = bpy.data.objects.new("Camera", self.camera)
        bpy.context.scene.collection.objects.link(camera)
        bpy.context.scene.camera = camera
        self.assertTrue(self.views())
        for view in self.views():
            view.clip_start, view.clip_end = 0.01, 1000

    def test_the_views_and_the_camera_see_the_whole_level(self):
        for default_end in (100, 1000):  # The startup scene's camera, and one added later
            with self.subTest(default_end):
                self.camera.clip_start, self.camera.clip_end = 0.1, default_end
                self.run_import(mode='OBJECTS')
                self.assertEqual({(1, 100000)}, {(v.clip_start, v.clip_end) for v in self.views() + [self.camera]})

    def test_distances_the_user_set_are_kept(self):
        self.camera.clip_start, self.camera.clip_end = 0.5, 2000
        for view in self.views():
            view.clip_end = 500
        self.run_import(mode='OBJECTS')
        self.assertEqual((0.5, 2000), (self.camera.clip_start, self.camera.clip_end))
        self.assertEqual({(1, 500)}, {(v.clip_start, v.clip_end) for v in self.views()})

    def test_cameras_added_later_can_be_matched(self):
        added = [bpy.data.cameras.new("Added") for _ in range(2)]
        for camera in added:
            bpy.context.scene.collection.objects.link(bpy.data.objects.new("Added", camera))
        added[1].clip_end = 300
        bpy.utils.register_class(addon.MatchCameras)
        self.addCleanup(bpy.utils.unregister_class, addon.MatchCameras)
        self.assertEqual({'FINISHED'}, bpy.ops.scene.cryengine_match_cameras())
        self.assertEqual([(1, 100000), (1, 300)], [(c.clip_start, c.clip_end) for c in added])

    def test_a_scene_without_a_camera(self):
        bpy.context.scene.camera = None
        self.assertEqual("testlevel", self.run_import(mode='OBJECTS'))


SKY_MISSION = """<Mission><Environment><Lighting SunRotation="0" Longitude="90"/></Environment>
 <TimeOfDay Time="15" TimeStart="15" TimeEnd="15">
  <Variable Name="Sun color"><Spline Keys="0:(1:0.5:0.25):36,"/></Variable>
  <Variable Name="Sun color multiplier"><Spline Keys="0:2:36,"/></Variable>
  <Variable Name="Sky color"><Spline Keys="0:(0.1:0.2:0.3):36,"/></Variable>
  <Variable Name="Ambient ground color"><Spline Keys="0:(0.3:0.2:0.1):36,"/></Variable>
  <Variable Name="Night sky: Horizon color"><Spline Keys="0:(1:0:0):36,"/></Variable>
  <Variable Name="Night sky: Zenith color"><Spline Keys="0:(0:0:1):36,"/></Variable>
 </TimeOfDay><Objects/></Mission>"""


class TestSky(LevelTestCase):
    """The level's sun and sky at its start time, where the scene still has Blender's default world."""
    def setUp(self):
        super().setUp()
        self.pak = self.level_pak(self.terrain, mission=SKY_MISSION)
        bpy.context.scene.world = None

    def test_the_sun_shines_from_where_the_level_has_it(self):
        self.run_import(mode='OBJECTS')
        sun = bpy.data.collections["testlevel"].objects["testlevel Sun"]
        self.assertEqual('SUN', sun.data.type)
        to_sun = sun.matrix_world.to_3x3() @ mathutils.Vector((0, 0, 1))
        self.assertLess((to_sun - mathutils.Vector((0.70711, 0, 0.70711))).length, 1e-4)
        self.assertEqual([1, 0.5, 0.25], [round(c, 4) for c in sun.data.color])
        exposure = time_of_day.read(SKY_MISSION.encode()).exposure(15)
        self.assertAlmostEqual(2 * math.pi * exposure, sun.data.energy, places=4)
        background = next(n for n in bpy.context.scene.world.node_tree.nodes if n.type == 'BACKGROUND')
        self.assertAlmostEqual(exposure, background.inputs['Strength'].default_value, places=4)

    def test_the_sky_is_the_world(self):
        self.run_import(mode='OBJECTS')
        world = bpy.context.scene.world
        self.assertEqual("testlevel Sky", world.name)
        images = {n.image for n in world.node_tree.nodes if n.type == 'TEX_IMAGE'}
        self.assertEqual(2, len(images))
        self.assertTrue(all(image.packed_file for image in images))

    def rendered_sky(self, upwards):
        """The world's colour looking straight up, or a little above level."""
        scene = bpy.context.scene
        for obj in list(bpy.data.objects):
            if obj.type == 'MESH':
                bpy.data.objects.remove(obj)
        camera = bpy.data.objects.new("Eye", bpy.data.cameras.new("Eye"))
        camera.data.angle = 0.01
        camera.rotation_euler = (math.pi if upwards else math.pi / 2 + 0.2, 0, 0)
        scene.collection.objects.link(camera)
        scene.camera = camera
        scene.render.engine = 'CYCLES'
        scene.cycles.samples = 1
        scene.render.resolution_x = scene.render.resolution_y = 4
        scene.view_settings.view_transform = 'Raw'
        scene.render.image_settings.file_format = 'OPEN_EXR'
        scene.render.filepath = os.path.join(self.game, "sky.exr")
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(scene.render.filepath, check_existing=False)
        return np.array(image.pixels[:]).reshape(-1, 4)[:, :3].mean(axis=0)

    def test_the_world_looks_as_the_sky_is_worked_out(self):
        self.pak = self.level_pak(self.terrain, mission=SKY_MISSION.replace("</TimeOfDay>", """
  <Variable Name="Sky light: Sun intensity"><Spline Keys="0:(1:0.9:0.8):36,"/></Variable>
  <Variable Name="Sky light: Sun intensity multiplier"><Spline Keys="0:20:36,"/></Variable></TimeOfDay>"""))
        self.run_import(mode='OBJECTS')
        world = bpy.context.scene.world
        tod = time_of_day.read(level_pak.open_level(self.pak).mission)
        for hour in (15.0, 32.25):  # At a picture of the sky, and between two (the day after)
            sky.sun_of(world)[sky.HOUR] = hour
            sky.sun_of(world).update_tag()
            for upwards, direction in ((True, (0, 0, 1)), (False, (0, math.cos(0.2), math.sin(0.2)))):
                with self.subTest(hour=hour, upwards=upwards):
                    expected = tod.sky(np.array([direction], dtype=float), hour % 24)[0] * tod.exposure(hour % 24)
                    self.assertTrue(np.allclose(expected, self.rendered_sky(upwards), rtol=0.08, atol=0.01),
                                    (expected, self.rendered_sky(upwards)))

    def test_the_hour_moves_the_sun(self):
        self.run_import(mode='OBJECTS')
        sun = sky.sun_of(bpy.context.scene.world)
        self.assertEqual(15, sun[sky.HOUR])
        for hour, east, up in ((9.0, -0.70711, 0.70711), (36.0, 0, 1), (15.0, 0.70711, 0.70711)):
            sun[sky.HOUR] = hour
            sun.update_tag()
            bpy.context.view_layer.update()
            to_sun = sun.matrix_world.to_3x3() @ mathutils.Vector((0, 0, 1))
            self.assertLess((to_sun - mathutils.Vector((east, 0, up))).length, 1e-3, hour)
        sun[sky.HOUR] = 18 + 5 / 60  # Dusk: the sun has gone, the moon isn't out
        sun.update_tag()
        bpy.context.view_layer.update()
        self.assertAlmostEqual(0, sun.data.energy, places=3)

    def test_a_world_the_user_set_up_is_kept_and_no_sun_added(self):
        world = bpy.data.worlds.new("Mine")
        world.use_nodes = True
        next(n for n in world.node_tree.nodes if n.type == 'BACKGROUND').inputs[0].default_value = (1, 0, 0, 1)
        bpy.context.scene.world = world
        self.run_import(mode='OBJECTS')
        self.assertEqual(world, bpy.context.scene.world)
        self.assertNotIn("testlevel Sun", bpy.data.objects)

    def test_shadows_are_halved_to_fit_eevees_memory(self):  # At full size a level's sun loses its shadows
        eevee = bpy.context.scene.eevee
        eevee.shadow_resolution_scale = 1
        self.run_import(mode='OBJECTS')
        self.assertEqual(0.5, eevee.shadow_resolution_scale)
        eevee.shadow_resolution_scale = 0.75  # The user's own
        bpy.context.scene.world = None
        self.run_import(mode='OBJECTS')
        self.assertEqual(0.75, eevee.shadow_resolution_scale)

    def test_blenders_default_world_is_replaced(self):
        bpy.context.scene.world = bpy.data.worlds.new("World")
        self.run_import(mode='OBJECTS')
        self.assertEqual("testlevel Sky", bpy.context.scene.world.name)

    def test_a_level_with_no_time_of_day(self):
        self.pak = self.level_pak(self.terrain)
        self.run_import(mode='OBJECTS')
        self.assertIsNone(bpy.context.scene.world)

    def test_sky_models_cast_no_shadow(self):
        path = "objects/environments/skyboxes/dome"
        os.makedirs(os.path.join(self.game, os.path.dirname(path)))
        self.write(path + ".usda", usda(("dome", (0, 0, 0))))
        self.pak = self.level_pak(terrain_dat_bytes(brushes=[path + ".cgf", "objects/rock.cgf"],
                                                    records=[brush_bytes(0, matrix=ROCK_A, layer=1), brush_bytes(1, matrix=ROCK_B, layer=1)],
                                                    terrain=terrain_leaf(HEIGHTS)))
        self.run_import(mode='INSTANCES')
        dome = bpy.data.collections["main"].objects["dome"]  # A real object, even among instances
        self.assertFalse(dome.visible_shadow)
        self.assertFalse(dome.visible_diffuse)


class TestImportLevelEntities(LevelTestCase):
    def entities(self, layer):
        return {o.name: o for o in bpy.data.collections[layer].objects}

    def test_brushes_and_entities_by_layer(self):
        self.run_import(mode='OBJECTS')
        layers = self.layer("Layers")
        # One collection per layer, though the mission says "Main" and leveldata.xml "main"
        self.assertEqual(sorted(c.name for c in layers.children), ["incursion", "main"])
        self.assertFalse(any(c.exclude for c in layers.children))  # Imported because they were picked
        self.assertEqual(sorted(self.entities("main")), ["1", "crate", "lamp", "rock", "rock.001", "tower"])
        self.assertEqual(sorted(self.entities("incursion")), ["tree"])
        self.assertWorld(self.entities("main")["crate"], trs_matrix((5, 0, 0), None, None))

    def test_only_the_layers_picked(self):
        self.run_import(mode='OBJECTS', layers=["main"])  # Case-insensitive: CapitolCity says "Main"
        self.assertEqual(["main"], [c.name for c in self.layer("Layers").children])
        self.assertNotIn("tree", bpy.data.objects)

    def test_destroyed_models_are_placed_hidden(self):
        self.run_import(mode='OBJECTS')
        [destroyed] = bpy.data.collections["Destroyed"].objects
        self.assertEqual(destroyed.name, "tower destroyed")
        self.assertWorld(destroyed, trs_matrix((0, 0, 7), None, None))
        self.assertTrue(self.layer("Destroyed").exclude)

    def test_light_follows_its_parent_and_layer(self):
        self.run_import(mode='OBJECTS')
        lamp = self.entities("main")["lamp"]
        self.assertEqual(lamp.type, 'LIGHT')
        self.assertWorld(lamp, trs_matrix((5, 0, 2), None, None))  # ParentId="1": 2 m above the crate
        self.assertEqual(tuple(round(c, 3) for c in lamp.data.color), (1, 0.5, 0))

    def test_ambient_lights_and_entities_without_a_model_are_reported(self):
        self.run_import(mode='OBJECTS')
        self.assertNotIn("fill", bpy.data.objects)
        reasons = dict(self.report.skipped)
        self.assertIn("1 ambient light", reasons["Light"])
        self.assertIn("2 entities", reasons["MWOSpawnPoint"])

    def test_entities_can_be_left_out(self):
        self.run_import(mode='OBJECTS', entities=False)
        self.assertNotIn("crate", bpy.data.objects)
        self.assertNotIn("Destroyed", bpy.data.collections)

    def test_level_without_a_mission(self):
        with zipfile.ZipFile(self.pak, "w") as z:
            z.writestr("terrain/terrain.dat", self.terrain)
        self.assertEqual(self.run_import(mode='OBJECTS'), "testlevel")
        self.assertEqual(["No Layer"], [c.name for c in self.layer("Layers").children])  # No leveldata.xml either

    def test_vegetation_can_be_left_out(self):
        self.run_import(mode='OBJECTS', vegetation=False)
        self.assertNotIn("Vegetation", bpy.data.collections)

    def test_missing_model_gets_a_placeholder_box_and_a_report_line(self):
        self.run_import(mode='OBJECTS')
        [box] = bpy.data.collections["testlevel Missing"].objects
        self.assertEqual(tuple(round(v, 4) for v in box.matrix_world.translation), (2, 3, 1))
        self.assertEqual(tuple(round(v, 4) for v in box.dimensions), (4, 6, 2))
        self.assertEqual(box.display_type, 'WIRE')
        self.assertTrue(box.hide_render)  # Renders draw a wire object solid
        reasons = dict(self.report.skipped)
        self.assertIn("1 placement", reasons["missing"])


class TestImportLevelInstances(LevelTestCase):
    def test_instances_mode(self):
        self.run_import(mode='INSTANCES')
        points = {o.name: len(o.data.vertices) for o in bpy.data.collections["main"].objects if o.type == 'MESH'}
        self.assertEqual(points, {"rock instances": 4, "1 instances": 1})  # The crate and tower are rocks too
        hidden = {o.name: len(o.data.vertices) for o in bpy.data.collections["Hidden In Game"].objects}
        self.assertEqual(hidden["2 instances"], 2)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        # 3 brushes, crate and tower on Main, tree on incursion; vegetation, hidden and destroyed are excluded
        self.assertEqual(sum(1 for i in depsgraph.object_instances if i.is_instance), 6)

    def test_auto_uses_objects_for_a_small_level(self):
        self.run_import(entities=False)
        self.assertEqual(sorted(o.type for o in bpy.data.collections["main"].objects), ['MESH'] * 3)


class TestNestedLayers(LevelTestCase):
    """Crysis 3 nests its layers (AB3 > AB3_Art); brushes are on layers too."""
    def setUp(self):
        super().setUp()
        terrain = terrain_dat_bytes(brushes=["objects/rock.cgf", "objects/grass.cgf"],
                                    records=[brush_bytes(0, matrix=ROCK_A, layer=1), brush_bytes(1, matrix=ROCK_B, layer=2),
                                             brush_bytes(0, matrix=LEVEL_BRUSH, layer=0)],
                                    terrain=terrain_leaf(HEIGHTS))
        self.level_pak(terrain, leveldata=b"""<LevelData><Layers><Layer Name="AB3_Art" Parent="AB3" Id="1"/>
            <Layer Name="AB3" Id="3"/><Layer Name="Cine_10" Parent="Cinematics" Id="2"/><Layer Name="Cinematics" Id="4"/>
            </Layers></LevelData>""", mission=b"""<Mission><Objects>
          <Entity Name="crate" EntityClass="GeomEntity" EntityId="1" Layer="AB3_Art" Pos="5,0,0" Geometry="objects/rock.cgf"/>
          </Objects></Mission>""")

    def test_brushes_and_entities_under_their_parent_layer(self):
        self.run_import(mode='OBJECTS', terrain_spacing=None)
        layers = self.layer("Layers")
        self.assertEqual(["crate", "rock"], sorted(o.name for o in layers.children["AB3"].children["AB3_Art"].collection.objects))
        self.assertEqual(["grass"], [o.name for o in layers.children["Cinematics"].children["Cine_10"].collection.objects])
        self.assertEqual(["rock.001"], [o.name for o in layers.children["No Layer"].collection.objects])

    def test_a_layer_named_as_one_of_our_collections_stays_a_layer(self):
        terrain = terrain_dat_bytes(brushes=["objects/rock.cgf"], records=[brush_bytes(0, matrix=ROCK_A, layer=1)],
                                    terrain=terrain_leaf(HEIGHTS))
        self.level_pak(terrain, leveldata=b'<LevelData><Layers><Layer Name="Vegetation" Id="1"/></Layers></LevelData>')
        self.run_import(mode='OBJECTS', terrain_spacing=None, entities=False)
        [layer] = self.layer("Layers").children
        self.assertEqual((False, ["rock"]), (layer.exclude, [o.name for o in layer.collection.objects]))

    def test_layer_list_counts_entities_and_brushes(self):
        from io_cryengine_importer.levels import layer_list
        # Brushes: one on AB3_Art, one on Cine_10, one on no layer (not listed)
        self.assertEqual([("AB3", 0, 2), ("AB3_Art", 1, 2), ("Cinematics", 0, 1), ("Cine_10", 1, 1)], layer_list(self.pak))

    def test_brushes_on_a_layer_not_picked_are_left_out(self):
        self.run_import(mode='OBJECTS', terrain_spacing=None, layers=["AB3", "AB3_Art"])
        self.assertEqual(["AB3", "No Layer"], sorted(c.name for c in self.layer("Layers").children))  # Unlayered: always
        self.assertNotIn("Cine_10", bpy.data.collections)


class TestImportLevelFailures(LevelTestCase):
    def test_unsupported_terrain_version_fails_the_import(self):
        terrain = terrain_dat_bytes(brushes=["objects/rock.cgf"], records=[brush_bytes(0)])
        self.level_pak(header_bytes(version=28, chunk_size=0)[:1] + terrain[1:])
        self.assertIsNone(self.run_import())
        self.assertIn("28", self.report.error)

    def test_level_without_terrain_fails_the_import(self):
        with zipfile.ZipFile(self.pak, "w") as z:
            z.writestr("leveldata.xml", LEVELDATA)
        self.assertIsNone(self.run_import())
        self.assertIn("terrain.dat", self.report.error)


class TestImportLevelTerrain(LevelTestCase):
    def terrain_objects(self):
        return bpy.data.collections["Terrain"].objects

    def test_a_spacing_finer_than_the_heightmaps_gives_the_heightmaps(self):
        self.run_import(mode='OBJECTS', entities=False, terrain_spacing=1)
        self.assertIsNone(self.report.error)
        self.assertEqual(32 * 32, len(self.terrain_objects()["Terrain"].data.polygons))  # 2 m over 64 m

    def test_terrain_mesh_at_the_chosen_spacing(self):
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        mesh = self.terrain_objects()["Terrain"].data
        self.assertEqual((len(mesh.vertices), len(mesh.polygons)), (9, 4))
        corners = {tuple(round(c, 3) for c in v.co) for v in mesh.vertices}
        self.assertIn((32.0, 32.0, 22.0), corners)  # Grid point (1, 1): x 32 m, y 32 m
        self.assertIn((64.0, 0.0, 30.0), corners)   # [x][y]: x is the slow index
        self.assertTrue(all(p.normal.z > 0 for p in mesh.polygons))

    def test_quads_touching_a_hole_are_dropped(self):
        self.level_pak(terrain_dat_bytes(terrain=terrain_leaf(HEIGHTS, holes={(2, 2)})))
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        mesh = self.terrain_objects()["Terrain"].data
        self.assertEqual((len(mesh.vertices), len(mesh.polygons)), (8, 3))

    def test_ocean_plane_when_terrain_dips_below_it(self):
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        ocean = self.terrain_objects()["Ocean"]
        self.assertAlmostEqual(ocean.matrix_world.translation.z, 16.0)
        xs = [(ocean.matrix_world @ v.co).x for v in ocean.data.vertices]
        self.assertEqual([-50000, 50064], [round(min(xs)), round(max(xs))])  # To the horizon, as in the game

    def water(self, params='NormalsScale="1" Tilling="20" ReflectionScale="0.8" FresnelBias="0.1"', texture=True):
        """The Ocean's nodes, for a level whose mission names an ocean material."""
        for folder in ("textures", "materials/ocean"):
            os.makedirs(os.path.join(self.game, folder), exist_ok=True)
        self.write("materials/ocean/pier.mtl", f"""<Material Shader="Water"><Textures>
 <Texture Map="Bumpmap" File="textures/waves_ddn.dds"/></Textures><PublicParams {params}/></Material>""")
        if texture:
            self.write("textures/waves_ddn.dds", "dds")
        self.level_pak(self.terrain, mission="""<Mission><Environment><Ocean Material="Materials/Ocean/pier"/></Environment>
 <TimeOfDay TimeStart="12" TimeEnd="12"><Variable Name="Sky color"><Spline Keys="0:(1:1:1):36,"/></Variable>
  <Variable Name="Ocean fog color"><Spline Keys="0:(0.1:0.2:0.3):36,"/></Variable></TimeOfDay><Objects/></Mission>""")
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        (material,) = self.terrain_objects()["Ocean"].data.materials
        return material.node_tree.nodes

    def test_the_ocean_is_water_in_the_levels_colour(self):
        nodes = self.water()
        depths = next(n for n in nodes if n.type == 'EMISSION').inputs['Color'].default_value
        self.assertEqual([0.1, 0.2, 0.3], [round(c, 4) for c in depths[:3]])
        mirror = next(n for n in nodes if n.type == 'BSDF_GLOSSY')
        self.assertAlmostEqual(0.8 * 0.75 * 0.65, mirror.inputs['Color'].default_value[0], places=5)
        self.assertTrue(mirror.inputs['Normal'].is_linked)
        scales = sorted(round(n.inputs['Scale'].default_value[0], 4) for n in nodes if n.type == 'MAPPING')
        self.assertEqual([0.025, 0.1, 0.5], scales)  # Waves of 40 m, 10 m and 2 m
        facing = next(n for n in nodes if n.type == 'LAYER_WEIGHT')
        flatter = mirror.inputs['Normal'].links[0].from_node  # The mirror sees flatter waves (ReflectionBumpScale)
        self.assertNotEqual(facing.inputs['Normal'].links[0].from_node, flatter)

    def test_an_ocean_without_its_wave_texture_is_smooth(self):
        self.assertFalse(next(n for n in self.water(texture=False) if n.type == 'BSDF_GLOSSY').inputs['Normal'].is_linked)

    def test_an_ocean_with_no_material_is_still_water(self):
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        (material,) = self.terrain_objects()["Ocean"].data.materials
        self.assertIn('BSDF_GLOSSY', [n.type for n in material.node_tree.nodes])

    def test_no_ocean_when_terrain_is_above_it(self):
        self.level_pak(terrain_dat_bytes(terrain=terrain_leaf(HEIGHTS), ocean=5.0))
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        self.assertEqual([o.name for o in self.terrain_objects()], ["Terrain"])

    def test_all_holes_gives_no_terrain(self):
        self.level_pak(terrain_dat_bytes(terrain=terrain_leaf(HEIGHTS, holes={(i, j) for i in range(3) for j in range(3)})))
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        self.assertNotIn("Terrain", bpy.data.collections)

    def ground_nodes(self, name="Terrain"):
        """The terrain mesh's material's nodes by type."""
        (material,) = self.terrain_objects()[name].data.materials
        return {node.type: node for node in material.node_tree.nodes}

    def test_terrain_wears_the_levels_colour_map(self):
        red, green = 0xF800, 0x07E0
        self.level_pak(self.terrain, extra={"terrain/cover.ctc": cover_bytes([0, -1, -1, -1, -1], [bc3_tile(((red, red), (green, green)))], 0.125)})
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        nodes = self.ground_nodes()
        image = nodes['TEX_IMAGE'].image
        self.assertEqual((256, 256), tuple(image.size))
        self.assertIsNotNone(image.packed_file)
        self.assertEqual([1, 0, 0, 1], [round(v) for v in image.pixels[:4]])            # x = 0
        self.assertEqual([0, 1, 0, 1], [round(v) for v in image.pixels[255 * 4:256 * 4]])  # x = 64 m
        self.assertAlmostEqual(1 / 64, nodes['MAPPING'].inputs['Scale'].default_value[0])
        self.assertAlmostEqual(0.125, nodes['MIX'].inputs[7].default_value[0])
        self.assertEqual("", self.report.error or "")

    def test_terrain_without_a_colour_map_is_earth(self):
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        nodes = self.ground_nodes()
        self.assertNotIn('TEX_IMAGE', nodes)
        self.assertLess(max(nodes['BSDF_PRINCIPLED'].inputs['Base Color'].default_value[:3]), 0.5)

    SURFACES = b"""<LevelData><SurfaceTypes>
        <SurfaceType SurfaceTypeID="0" DetailMaterial="Materials/mud"/><SurfaceType SurfaceTypeID="1" DetailMaterial="Materials/rock"/>
        <SurfaceType SurfaceTypeID="2" DetailMaterial="Materials/unused"/></SurfaceTypes></LevelData>"""

    def ground_layers(self, rock='<Material Shader="Terrain.Layer"><Textures><Texture Map="Diffuse" File="textures/rock.tif"/></Textures></Material>'):
        """Import a terrain of mud (x below 32 m) and rock; its material's nodes."""
        self.write_ground_textures(rock)
        surfaces = [[0, 0, 0], [1, 1, 1], [1, 1, 1]]
        samples = [h << 4 | surfaces[i][j] for i, row in enumerate(HEIGHTS) for j, h in enumerate(row)]
        self.level_pak(terrain_dat_bytes(terrain=node_bytes(3, bytes((0, 1)), samples=samples)), leveldata=self.SURFACES)
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        (material,) = self.terrain_objects()["Terrain"].data.materials
        return material.node_tree.nodes

    def write_ground_textures(self, rock="<Material/>"):
        for name, xml in (("mud", """<Material Shader="Terrain.Layer" Diffuse="0.5,0.25,1"><Textures>
                <Texture Map="Diffuse" File="textures/mud.tif"><TexMod TileU="0.4" TileV="0.2"/></Texture>
                <Texture Map="Bumpmap" File="textures/mud_ddn.tif"/></Textures>
                <PublicParams DetailTextureStrength="0.3" SecondPassDistance="1.5"/></Material>"""), ("rock", rock)):
            os.makedirs(os.path.join(self.game, "Materials"), exist_ok=True)
            with open(os.path.join(self.game, "Materials", name + ".mtl"), "w") as f:
                f.write(xml)
        for folder in ("textures", "materials/ocean"):
            os.makedirs(os.path.join(self.game, folder), exist_ok=True)
        for name in ("mud", "mud_ddn", "rock"):
            image = bpy.data.images.new(name, 4, 4)
            image.filepath_raw, image.file_format = os.path.join(self.game, "textures", name + ".dds"), 'PNG'
            image.save()
            bpy.data.images.remove(image)

    def test_terrain_wears_its_surface_types_detail(self):
        nodes = self.ground_layers()
        layers = {n.label: n for n in nodes if n.type == 'GROUP' and n.label}
        self.assertEqual({"mud", "rock"}, set(layers))
        self.assertAlmostEqual(0.3, layers["mud"].inputs["Strength"].default_value)
        self.assertEqual([0.5, 0.25, 1.0], [round(v, 3) for v in layers["mud"].inputs["Tint"].default_value[:3]])
        images = {os.path.basename(n.image.filepath): n for n in nodes if n.type == 'TEX_IMAGE' and not n.image.packed_file}
        self.assertEqual({"mud.dds", "mud_ddn.dds", "rock.dds"}, set(images))
        self.assertEqual('Non-Color', images["mud.dds"].image.colorspace_settings.name)
        scale = images["mud.dds"].inputs[0].links[0].from_node.inputs['Scale'].default_value
        self.assertEqual([0.4, 0.2], [round(v, 3) for v in scale[:2]])
        (weights,) = [n.image for n in nodes if n.type == 'TEX_IMAGE' and n.image.name.endswith("Weights")]
        n = weights.size[0]
        self.assertEqual({(0, 1), (1, 0)}, {tuple(round(v) for v in weights.pixels[i * 4:i * 4 + 2]) for i in (0, n - 1)})

    def test_ground_textures_left_in_pieces(self):
        """One small enough for its first piece to hold it all is used; without DDS-Unsplitter the others are left out."""
        split = '<Material Shader="Terrain.Layer"><Textures><Texture Map="Diffuse" File="textures/{}.tif"/></Textures></Material>'
        self.write_ground_textures(split.format("white"))
        texture = lambda name: os.path.join(self.game, "textures", name)
        os.rename(texture("rock.dds"), texture("white.dds.0"))
        for piece in ("grass.dds.0", "grass.dds.1"):
            self.write(f"textures/{piece}", "")
        self.write("Materials/grass.mtl", split.format("grass"))
        with mock.patch.object(terrain_material, "unsplitter_command", return_value=None):
            material = terrain_material.build("Ground", None, 100, np.arange(3, dtype=np.uint8).repeat(3).reshape(3, 3), 25,
                                              {0: "Materials/mud", 1: "Materials/rock", 2: "Materials/grass"}, self.game, self.report)
        self.assertEqual({"mud", "rock"}, {n.label for n in material.node_tree.nodes if n.type == 'GROUP' and n.label})
        self.assertTrue(any("DDS-Unsplitter" in w for w in self.report.warnings), self.report.warnings)

    SIDE = """<Material Name="{}" Shader="Terrain.Layer"><Textures><Texture Map="Diffuse" File="textures/{}.tif">
        <TexMod TileU="{}" TileV="{}"/></Texture></Textures></Material>"""

    def test_cliffs_wear_their_own_side_of_a_material(self):
        sides = self.SIDE.format("x", "rock", 0.01, 0.01) + self.SIDE.format("y", "rock", 0.01, 0.01) + self.SIDE.format("z", "mud", 0.05, 0.05)
        nodes = self.ground_layers(f"<Material><SubMaterials>{sides}</SubMaterials></Material>")
        layers = {n.label: n for n in nodes if n.type == 'GROUP' and n.label}
        self.assertEqual({"mud", "rock", "rock Cliff"}, set(layers))
        textures = {label: layer.inputs["Detail"].links[0].from_node for label, layer in layers.items()}
        self.assertEqual({"mud": ("mud.dds", 'FLAT'), "rock": ("mud.dds", 'FLAT'), "rock Cliff": ("rock.dds", 'BOX')},
                         {label: (os.path.basename(n.image.filepath), n.projection) for label, n in textures.items()})
        self.assertAlmostEqual(0.01, textures["rock Cliff"].inputs[0].links[0].from_node.inputs['Scale'].default_value[0])

    def ground_colour(self, tilt, height, ratio=1.0):
        """The colour a 10 m square of a made-up ground renders in from height metres above it:
        green detail where flat, blue on cliffs, red where only the colour map shows."""
        os.makedirs(os.path.join(self.game, "Materials"), exist_ok=True)
        os.makedirs(os.path.join(self.game, "textures"), exist_ok=True)
        with open(os.path.join(self.game, "Materials", "rock.mtl"), "w") as f:
            f.write("<Material><SubMaterials>" + self.SIDE.format("x", "blue", 1, 1) + self.SIDE.format("y", "blue", 1, 1)
                    + self.SIDE.format("z", "green", 1, 1) + "</SubMaterials></Material>")
        for name, colour in (("blue", (0, 0.5, 1, 1)), ("green", (0, 1, 0.5, 1))):
            image = bpy.data.images.new(name, 4, 4)
            image.pixels = colour * 16
            image.filepath_raw, image.file_format = os.path.join(self.game, "textures", name + ".dds"), 'PNG'
            image.save()
            bpy.data.images.remove(image)
        cover = terrain_cover.Cover(np.full((4, 4, 3), (255, 0, 0), np.uint8), 1.0)
        material = terrain_material.build("Ground", cover, 100, np.zeros((4, 4), np.uint8), 25, {0: "Materials/rock"},
                                          self.game, self.report, detail_ratio=ratio)
        shader = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        output = next(n for n in material.node_tree.nodes if n.type == 'OUTPUT_MATERIAL')
        glow = material.node_tree.nodes.new('ShaderNodeEmission')
        material.node_tree.links.new(shader.inputs['Base Color'].links[0].from_socket, glow.inputs[0])
        material.node_tree.links.new(glow.outputs[0], output.inputs['Surface'])
        bpy.ops.mesh.primitive_plane_add(size=10)
        plane = bpy.context.object
        plane.data.transform(Matrix.Translation((50, 50, 0)) @ Matrix.Rotation(tilt, 4, 'Y'))
        plane.data.materials.append(material)
        middle = tuple(round(v, 1) for v in rendered_middle(self.game, (50, 50, height), 2 / height))
        bpy.data.objects.remove(plane)
        return middle

    def test_ground_detail_goes_by_slope_and_fades_with_distance(self):
        flat, steep = 0, math.radians(60)
        near, cliff = self.ground_colour(flat, 20), self.ground_colour(steep, 20)
        self.assertGreater(near[1], near[2])
        self.assertGreater(cliff[2], cliff[1])
        self.assertEqual((1.0, 0.0, 0.0), self.ground_colour(flat, 200))       # Flat ground's ends at 128 m
        self.assertEqual(near, self.ground_colour(flat, 200, ratio=10))        # times the level's ratio
        self.assertEqual(cliff, self.ground_colour(steep, 200))                # Cliffs' at 2048 m
        self.assertEqual((1.0, 0.0, 0.0), self.ground_colour(steep, 3000))

    def test_a_missing_ground_material_is_reported(self):
        self.level_pak(self.terrain, leveldata=self.SURFACES)
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        self.assertIn("mud", " ".join(self.report.warnings))

    def test_kcd2_terrain(self):
        self.write_ground_textures()
        self.level_pak(kcd2_terrain_bytes([(20 * i, 0) for i in range(4)], b"\x00"), leveldata=self.SURFACES)
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        z = sorted({round(v.co.z, 2) for v in self.terrain_objects()["Terrain"].data.vertices})
        self.assertEqual((2.0, 5.0), (z[0], z[-1]))
        self.assertIsNone(self.report.error)
        (material,) = self.terrain_objects()["Terrain"].data.materials
        (layer,) = [n for n in material.node_tree.nodes if n.label == "mud"]
        self.assertEqual(150, layer.inputs["Fade"].default_value)  # Its SecondPassDistance, 1.5
        (mud,) = [n for n in material.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image.filepath.endswith("mud.dds")]
        self.assertEqual('sRGB', mud.image.colorspace_settings.name)

    def test_only_as_many_surface_types_as_eevee_can_draw(self):
        paths = {i: f"Materials/m{i}" for i in range(40)}
        os.makedirs(os.path.join(self.game, "Materials"), exist_ok=True)
        for path in paths.values():
            with open(os.path.join(self.game, path + ".mtl"), "w") as f:
                f.write('<Material><Textures><Texture Map="Diffuse" File="%s.tif"/><Texture Map="Bumpmap" File="n%s.tif"/></Textures></Material>' % (path, path[10:]))
        image = bpy.data.images.new("d", 4, 4)
        for file in [f"{path}.dds" for path in paths.values()] + [f"n{path[10:]}.dds" for path in paths.values()]:
            image.filepath_raw, image.file_format = os.path.join(self.game, file), 'PNG'
            image.save()
        grid = np.full((40, 40), 255, np.uint8)
        for i in paths:
            grid[i, :i + 1] = i  # The higher, the more used
        material = terrain_material.build("Ground", None, 80, grid, 2, paths, self.game, self.report)
        nodes = material.node_tree.nodes
        self.assertLessEqual(len({n.image for n in nodes if n.type == 'TEX_IMAGE'}), terrain_material.MAX_IMAGES)
        self.assertIn("m39", {n.label for n in nodes})
        self.assertNotIn("m0", {n.label for n in nodes})

    def test_an_unreadable_colour_map_is_reported(self):
        self.level_pak(self.terrain, extra={"terrain/cover.ctc": b"nonsense"})
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        self.assertNotIn('TEX_IMAGE', self.ground_nodes())
        self.assertIn("cover.ctc", str(vars(self.report)))

    def test_terrain_can_be_left_out(self):
        self.run_import(mode='OBJECTS', terrain_spacing=None)
        self.assertNotIn("Terrain", bpy.data.collections)

    def test_spacing_that_does_not_fit_fails_the_import(self):
        self.assertIsNone(self.run_import(mode='OBJECTS', terrain_spacing=3))
        self.assertIn("spacing", self.report.error)


def curved_leaf(x, y):
    """A 5 x 5 leaf (samples 16 m apart) whose heights curve: z = 10 + (i^2 + j^2) / 2."""
    samples = [(round((10 + (i * i + j * j) / 2) / 0.05) << 4) for i in range(5) for j in range(5)]
    return node_bytes(size=5, surface_types=b"\x00", bounds=(x, y, 0, x + 64, y + 64, 100), offset=0.0,
                      height_range=0.001, samples=samples)


def region_level_terrain(materials=(), water=()):
    """A 128 m level of 2 x 2 curved sectors with a rock in the first and the last."""
    quadtree = node_bytes() + b"".join(curved_leaf(x, y) for x in (0, 64) for y in (0, 64))
    return terrain_dat_bytes(brushes=["objects/rock.cgf"], vegetation=["objects/grass.cgf"], materials=materials,
                             sectors_per_side=2, ocean=-100.0, terrain=quadtree,
                             records=[brush_bytes(0, matrix=trs_matrix((32, 32, 0), None, None), layer=1),
                                      brush_bytes(0, matrix=trs_matrix((96, 96, 0), None, None), layer=1), *water])


GROUND_COVER = {"terrain/merged_meshes_sectors/sector_0_0_0.dat":  # Two grass at 0-16 m, one at 96 m
                block(0, 0, 0, 0, [(0, 0, 0, 64, 0), (32768, 32768, 0, 64, 0)]) + block(6, 6, 0, 0, [(0, 0, 0, 64, 0)])}


def road(x0, x1, y0=4, y1=8, z=50.0):
    """A straight piece of road along x, its points nowhere near the ground."""
    return [(x0, y0, z), (x0, y1, z), (x1, y0, z), (x1, y1, z)]


class TestRoads(LevelTestCase):
    """Roads, lane lines and patches: strips terrain.dat keeps, laid on the terrain."""
    LAYERS = b"""<LevelData><Layers><Layer Name="main" Id="1"/><Layer Name="Lighting_AB1" Id="2"/></Layers></LevelData>"""

    def import_roads(self, records, heights=HEIGHTS, flags="%DECAL", opacity="0.5", **options):
        patch = mock.patch.object(constants, "basedir", self.game)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("dirt", "line"):
            os.makedirs(os.path.join(self.game, "materials"), exist_ok=True)
            self.write(f"materials/{name}.mtl", f'''<Material Shader="Illum" StringGenMask="{flags}" Diffuse="1,1,1" Opacity="{opacity}">
                <Textures><Texture Map="Diffuse" File="textures/{name}.tif"/></Textures></Material>''')
        self.level_pak(terrain_dat_bytes(materials=["materials/dirt", "materials/line", "materials/gone"], records=records,
                                         terrain=terrain_leaf(heights), ocean=-100.0), leveldata=self.LAYERS)
        self.run_import(**{'mode': 'OBJECTS', 'terrain_spacing': 32, 'entities': False, **options})
        self.assertIsNone(self.report.error)

    def test_pieces_of_one_material_on_a_layer_are_one_object_on_the_ground(self):
        self.import_roads([road_piece_bytes(road(0, 32)), road_piece_bytes(road(32, 64)), road_piece_bytes(road(0, 8), material=1),
                           road_piece_bytes(road(0, 8), layer=2)])
        self.assertEqual({"main Roads": ["dirt", "line"], "Lighting_AB1 Roads": ["dirt.001"]},
                         {name: sorted(o.name for o in bpy.data.collections[name].objects) for name in ("main Roads", "Lighting_AB1 Roads")})
        self.assertEqual(["main Roads"], [c.name for c in bpy.data.collections["main"].children])
        dirt = bpy.data.objects["dirt"]
        self.assertFalse(dirt.visible_shadow)
        for v in dirt.data.vertices:  # The ground rises 10 m over 32 m of x, 2 m over 32 m of y
            self.assertAlmostEqual(10 + v.co.x * 10 / 32 + v.co.y * 2 / 32, v.co.z, delta=0.1)
            self.assertGreater(v.co.z, 10 + v.co.x * 10 / 32 + v.co.y * 2 / 32 + 0.01)
        self.assertTrue(all(p.normal.z > 0 for p in dirt.data.polygons))
        slope = mathutils.Vector((-10 / 32, -2 / 32, 1)).normalized()
        self.assertTrue(all((n.vector - slope).length < 0.01 for n in dirt.data.corner_normals), dirt.data.corner_normals[0].vector)
        self.assertEqual((0, 64), (min(v.co.x for v in dirt.data.vertices), max(v.co.x for v in dirt.data.vertices)))

    def test_the_texture_runs_along_the_road(self):
        self.import_roads([road_piece_bytes(road(0, 16) + road(32, 32)[:2], (0.5, 2.5), (0.5, 2.5))])  # Two strips, half the texture each
        data = bpy.data.objects["dirt"].data
        for loop, uv in zip(data.loops, data.uv_layers.active.data):
            x, y, _ = data.vertices[loop.vertex_index].co
            self.assertAlmostEqual(0.5 + x / 16, uv.uv[0], places=4)
            self.assertAlmostEqual(1 - (y - 4) / 4, uv.uv[1], places=4)

    def test_higher_priorities_lie_over_lower_ones(self):
        self.import_roads([road_piece_bytes(road(0, 8), priority=50), road_piece_bytes(road(0, 8), priority=2, material=1)])
        height = lambda name: min(v.co.z for v in bpy.data.objects[name].data.vertices)
        self.assertGreater(height("dirt"), height("line") + 0.002)

    def test_the_ends_of_a_road_fade_where_its_material_takes_vertex_colours(self):
        points = road(0, 8) + road(16, 24)
        self.import_roads([road_piece_bytes(points, (0, 3), (0, 9))], flags="%DECAL%VERTCOLORS")  # Its start, not its end
        data = bpy.data.objects["dirt"].data
        for vertex, fade in zip(data.vertices, data.attributes["cryengine_fade"].data):
            self.assertAlmostEqual(min(vertex.co.x / 8, 1), fade.value, places=4)
        material = data.materials[0]
        self.assertTrue(any(n.type == 'ATTRIBUTE' and n.attribute_name == "cryengine_fade" for n in material.node_tree.nodes))
        self.assertEqual('DITHERED', material.surface_render_method)

    def test_following_the_layers_picked_and_the_option(self):
        from io_cryengine_importer.levels import layer_list
        records = [road_piece_bytes(road(0, 8)), road_piece_bytes(road(8, 16), layer=2)]
        self.import_roads(records, layers=["Lighting_AB1"])
        (dirt,) = [o for o in bpy.data.objects if o.name.startswith("dirt")]
        self.assertEqual(8, min(v.co.x for v in dirt.data.vertices))
        self.assertIn(("Lighting_AB1", 0, 1), layer_list(self.pak))
        self.setUp()
        self.import_roads(records, decals=False)
        self.assertEqual([], [o for o in bpy.data.objects if o.name.startswith("dirt")])

    def test_split_textures_are_joined_once_for_all_roads(self):
        os.makedirs(os.path.join(self.game, "textures"), exist_ok=True)
        for name in ("dirt.dds.0", "dirt.dds.1", "line.dds.0", "line.dds.1"):
            self.write(f"textures/{name}", "")
        with mock.patch("io_cryengine_importer.materials.unsplitter.run", return_value=[]) as run, \
             mock.patch("io_cryengine_importer.decals.unsplitter_command", return_value=["unsplitter"]):
            self.import_roads([road_piece_bytes(road(0, 8)), road_piece_bytes(road(0, 8), material=1), road_piece_bytes(road(0, 8), layer=2)])
        run.assert_called_once()
        self.assertEqual(["dirt.dds", "line.dds"], [os.path.basename(f) for f in run.call_args.args[1]])
        self.setUp()
        for name in ("dirt.dds.0", "dirt.dds.1"):
            os.makedirs(os.path.join(self.game, "textures"), exist_ok=True)
            self.write(f"textures/{name}", "")
        with mock.patch("io_cryengine_importer.decals.unsplitter_command", return_value=None):
            self.import_roads([road_piece_bytes(road(0, 8))])
        self.assertTrue(any("DDS-Unsplitter" in w for w in self.report.warnings), self.report.warnings)

    def test_a_missing_material_and_no_terrain_are_reported(self):
        self.import_roads([road_piece_bytes(road(0, 8), material=2)])
        self.assertTrue(any("materials/gone" in str(s) for s in self.report.skipped), self.report.skipped)
        self.setUp()
        self.import_roads([road_piece_bytes(road(0, 8))], terrain_spacing=None)
        self.assertTrue(any("roads" in w for w in self.report.warnings), self.report.warnings)


class TestGroundImage(BlenderTestCase):
    def test_pixels_become_an_image_kept_in_the_blend(self):
        rows, columns = 300, 7  # More rows than are written at a time
        pixels = np.random.default_rng(1).integers(0, 256, (rows, columns, 3), np.uint8)
        with mock.patch.object(terrain_material, "PNG_ROWS", 128):
            image = terrain_material._image("Ground", pixels)
        self.assertEqual(("Ground", (columns, rows), False, 'sRGB'),
                         (image.name, tuple(image.size), image.is_float, image.colorspace_settings.name))
        image.use_fake_user = True  # Nothing uses it: it wouldn't be saved
        path = os.path.join(self.folder.name, "kept.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with bpy.data.libraries.load(path) as (there, here):
            here.images = ["Ground"]
        (image,) = here.images
        self.assertIsNotNone(image.packed_file)
        kept = np.array(image.pixels[:]).reshape(rows, columns, 4)
        np.testing.assert_array_equal(pixels, np.rint(kept[..., :3] * 255))


class TestDecals(LevelTestCase):
    """Decals: images terrain.dat projects through a box onto whatever is there."""
    LAYERS = TestRoads.LAYERS
    FLAT = [[10.0] * 3] * 3

    def import_decals(self, records, heights=FLAT, opacity="0.5", params="", **options):
        patch = mock.patch.object(constants, "basedir", self.game)
        patch.start()
        self.addCleanup(patch.stop)
        os.makedirs(os.path.join(self.game, "materials"), exist_ok=True)
        for name in ("crack", "leaves"):
            self.write(f"materials/{name}.mtl", f'''<Material Shader="Illum" StringGenMask="%DECAL" Diffuse="1,1,1" Opacity="{opacity}" AlphaTest="0.5">
                <Textures><Texture Map="Diffuse" File="textures/{name}.tif"/></Textures><PublicParams {params}/></Material>''')
        self.level_pak(terrain_dat_bytes(brushes=["objects/rock.cgf", "objects/glass.cgf"], materials=["materials/crack", "materials/leaves"],
                                         records=records, terrain=terrain_leaf(heights), ocean=-100.0), leveldata=self.LAYERS)
        self.run_import(**{'mode': 'OBJECTS', 'terrain_spacing': 32, 'entities': False, **options})
        self.assertIsNone(self.report.error)

    def heights(self, obj):
        return sorted({round(v.co.z) for v in obj.data.vertices})

    def test_wrapped_round_the_ground_and_models_alike(self):
        rock = brush_bytes(0, matrix=trs_matrix((16, 16, 11), None, None), layer=1)
        for mode in ('OBJECTS', 'INSTANCES'):
            with self.subTest(mode=mode):
                self.setUp()
                self.import_decals([rock, decal_bytes((16, 16, 10.5), 4)], mode=mode)
                (crack,) = bpy.data.collections["main Decals"].objects
                self.assertEqual("crack", crack.name)
                self.assertEqual([10, 11], self.heights(crack))
                self.assertTrue(all(10.015 < v.co.z < 10.1 or 11.015 < v.co.z < 11.1 for v in crack.data.vertices))
                self.assertFalse(crack.visible_shadow)
                places = [tuple(p.vector) for p in crack.data.attributes["cryengine_place"].data]
                self.assertLess(len(places), len(crack.data.loops))  # Neighbours share their vertices
                for loop, uv in zip(crack.data.loops, crack.data.uv_layers.active.uv):
                    vertex, place = crack.data.vertices[loop.vertex_index], places[loop.vertex_index]
                    self.assertAlmostEqual((vertex.co.x - 16) / 4, place[0], places=4)
                    self.assertAlmostEqual(place[0] / 2 + 0.5, uv.vector[0], places=4)
                    self.assertAlmostEqual(place[1] / 2 + 0.5, uv.vector[1], places=4)

    def test_one_object_per_material_and_layer(self):
        self.import_decals([decal_bytes((10, 10, 10), 2), decal_bytes((30, 30, 10), 2), decal_bytes((10, 10, 10), 2, material=1),
                            decal_bytes((10, 10, 10), 2, layer=2)])
        self.assertEqual({"main Decals": ["crack", "leaves"], "Lighting_AB1 Decals": ["crack.001"]},
                         {name: sorted(o.name for o in bpy.data.collections[name].objects) for name in ("main Decals", "Lighting_AB1 Decals")})

    def test_flat_ones_are_cards_that_keep_their_alpha_test(self):
        self.import_decals([decal_bytes((16, 16, 30), 4, projected=False)])
        crack = bpy.data.objects["crack"]
        self.assertEqual((1, 64), (len(crack.data.polygons), round(sum(p.area for p in crack.data.polygons))))
        self.assertEqual([30], self.heights(crack))
        self.assertNotIn("cryengine_place", crack.data.attributes)
        self.assertTrue(any(n.type == 'MATH' and n.operation == 'GREATER_THAN' for n in crack.data.materials[0].node_tree.nodes))

    def test_not_on_what_the_user_has_in_the_scene_nor_on_glass(self):
        mine = bpy.data.objects.new("Mine", bpy.data.meshes.new("Mine"))
        mine.data.from_pydata([(10, 10, 11), (20, 10, 11), (10, 20, 11)], [], [(0, 1, 2)])
        bpy.context.scene.collection.objects.link(mine)
        see_through = bpy.data.materials.new("Glass")
        see_through.use_nodes = True
        see_through.node_tree.nodes["Principled BSDF"].inputs['Alpha'].default_value = 0.5
        load = instancing.load_prototype

        def glazed(path, *args, **kwargs):
            prototype = load(path, *args, **kwargs)
            if prototype is not None and not prototype.data.materials:
                prototype.data.materials.append(see_through)
            return prototype

        with mock.patch.object(instancing, "load_prototype", glazed):
            self.import_decals([brush_bytes(0, matrix=trs_matrix((16, 16, 11), None, None), layer=1), decal_bytes((16, 16, 10.5), 4)])
        self.assertEqual([10], self.heights(bpy.data.objects["crack"]))

    def test_seen_only_within_its_box_and_fading_with_depth(self):
        """A white, glowing decal over black ground: what shows of it straight down."""
        def seen(x=16.0, z=10.0, params=""):
            self.setUp()
            self.import_decals([decal_bytes((16, 16, z), 4)], params=params)
            bpy.data.objects["Terrain"].data.materials[0] = self.glow(0)
            tree = bpy.data.objects["crack"].data.materials[0].node_tree
            mix = next(n for n in tree.nodes if n.type == 'MIX_SHADER')
            white = tree.nodes.new('ShaderNodeEmission')
            tree.links.new(white.outputs[0], mix.inputs[2])
            return rendered_middle(self.game, (x, 16, 60), 0.01)[0]
        for name, share, options in (("at its middle", 0.956, {}), ("past its edge", 0, {'x': 20.5}), ("within it", 0.956, {'x': 19.5}),
                                     ("2 m behind it", 0.09, {'z': 12.0}), ("1 m in front of it", 0.53, {'z': 9.0}),
                                     ("KCD2's", 0.5 * 0.956 * 0.4, {'params': 'DecalDiffuseOpacity="0.4"'}),
                                     ("KCD2's behind it", 0.0025, {'z': 12.0, 'params': 'DecalDiffuseOpacity="1" DecalFalloff="2"'})):
            with self.subTest(name):
                self.assertAlmostEqual(share, seen(**options), delta=0.06)

    def glow(self, strength):
        material = bpy.data.materials.new("Glow")
        material.use_nodes = True
        nodes = material.node_tree.nodes
        nodes.clear()
        glow, output = (nodes.new(kind) for kind in ('ShaderNodeEmission', 'ShaderNodeOutputMaterial'))
        glow.inputs[1].default_value = strength
        material.node_tree.links.new(glow.outputs[0], output.inputs[0])
        return material

    def test_following_the_layers_and_the_option_and_over_the_roads(self):
        from io_cryengine_importer.levels import layer_list
        records = [decal_bytes((10, 10, 10), 2), decal_bytes((30, 30, 10), 2, layer=2), road_piece_bytes(road(0, 60), priority=90, material=1)]
        self.import_decals(records, layers=["Lighting_AB1"])
        self.assertEqual(["crack"], [o.name for o in bpy.data.objects if o.name.startswith(("crack", "leaves"))])
        self.assertIn(("Lighting_AB1", 0, 1), layer_list(self.pak))
        self.setUp()
        self.import_decals(records, decals=False)
        self.assertEqual([], [o.name for o in bpy.data.objects if o.name.startswith(("crack", "leaves"))])
        self.setUp()
        self.import_decals(records, layers=["main"])
        height = lambda name: min(v.co.z for v in bpy.data.objects[name].data.vertices)
        self.assertGreater(height("crack"), height("leaves") + 0.002)


def quad(x0, y0, x1, y1, z):
    return [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]


class TestWaterVolumes(LevelTestCase):
    """Lakes and rivers, which terrain.dat keeps as outlines and four-cornered pieces."""
    LAYERS = b"""<LevelData><Layers><Layer Name="main" Id="1"/><Layer Name="Lighting_AB1" Id="2"/></Layers></LevelData>"""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.game, "materials"))

    def import_water(self, records, heights=HEIGHTS, holes=(), **options):
        self.write("materials/lake.mtl", """<Material Shader="Water"><PublicParams NormalsScale="0" ReflectionScale="0"
            FresnelBias="0" SoftIntersectionFactor="1"/></Material>""")
        self.write("materials/river.mtl", '<Material Shader="Watervolume"><PublicParams Tilling="0.25"/></Material>')
        self.level_pak(terrain_dat_bytes(materials=["materials/lake", "materials/river"], records=records,
                                         terrain=terrain_leaf(heights, holes), ocean=-100.0), leveldata=self.LAYERS)
        self.run_import(**{'mode': 'OBJECTS', 'terrain_spacing': 32, 'entities': False, **options})
        self.assertIsNone(self.report.error)

    def test_pieces_of_one_water_on_a_layer_are_one_object(self):
        piece = lambda x: [(x, 0, 9), (x, 4, 9), (x + 8, 0, 9), (x + 8, 4, 9)]
        self.import_water([water_volume_bytes(piece(0), 9, river=True, material=1), water_volume_bytes(piece(8), 9, river=True, material=1),
                           water_volume_bytes(quad(0, 20, 10, 30, 12)[::-1], 12), water_volume_bytes(quad(20, 20, 30, 30, 12), 12, layer=2)])
        layers = {c.name: c for c in self.layer("Layers").children}
        self.assertEqual({"main": ["lake", "river"], "Lighting_AB1": ["lake.001"]},
                         {name: sorted(o.name for o in layer.collection.objects) for name, layer in layers.items()})
        river = bpy.data.objects["river"].data
        self.assertEqual((2, 64.0), (len(river.polygons), sum(p.area for p in river.polygons)))
        for name in ("lake", "river"):
            self.assertEqual({(0, 0, 1)}, {tuple(round(c) for c in p.normal) for p in bpy.data.objects[name].data.polygons})
        self.assertEqual({12.0}, {round(v.co.z, 3) for v in bpy.data.objects["lake"].data.vertices})
        self.assertFalse(bpy.data.objects["lake"].visible_shadow)
        self.assertIs(bpy.data.objects["lake"].data.materials[0], bpy.data.objects["lake.001"].data.materials[0])

    def test_water_follows_the_layers_picked_and_is_counted_in_the_list(self):
        from io_cryengine_importer.levels import layer_list
        self.import_water([water_volume_bytes(quad(0, 0, 10, 10, 12), 12), water_volume_bytes(quad(20, 20, 30, 30, 12), 12, layer=2)],
                          layers=["Lighting_AB1"])
        (lake,) = [o for o in bpy.data.objects if o.name.startswith("lake")]
        self.assertEqual(20.0, min(v.co.x for v in lake.data.vertices))
        self.assertIn(("Lighting_AB1", 0, 1), layer_list(self.pak))

    def test_only_water_reaching_into_the_region(self):
        self.write("materials/lake.mtl", '<Material Shader="Water"/>')
        self.level_pak(region_level_terrain(materials=["materials/lake"], water=[
            water_volume_bytes(quad(0, 0, 10, 10, 12), 12), water_volume_bytes(quad(50, 50, 80, 80, 12), 12)]))
        self.run_import(mode='OBJECTS', terrain_spacing=32, region_centre=(100, 100), region_radius=10)
        (lake,) = [o for o in bpy.data.objects if o.name.startswith("lake")]
        self.assertEqual([50.0, 80.0], [f(v.co.x for v in lake.data.vertices) for f in (min, max)])

    def seen_from_above(self, density=0.5, ground=8.0, holes=()):
        """What a lake at 12 m over flat red ground shows from straight above: its own colour is blue."""
        self.import_water([water_volume_bytes(quad(0, 0, 64, 64, 12), 12, colour=(0, 0, 1), density=density)], heights=[[ground] * 3] * 3, holes=holes)
        (terrain,) = [o for o in bpy.data.objects if o.name == "Terrain"]
        red = bpy.data.materials.new("Red")
        red.use_nodes = True
        red.node_tree.nodes.clear()
        glow, output = (red.node_tree.nodes.new(kind) for kind in ('ShaderNodeEmission', 'ShaderNodeOutputMaterial'))
        glow.inputs[0].default_value = (1, 0, 0, 1)
        red.node_tree.links.new(glow.outputs[0], output.inputs[0])
        terrain.data.materials[0] = red
        return rendered_middle(self.game, (16, 16, 60), 0.01)

    def test_the_bottom_shows_by_the_depth_and_murkiness(self):
        for name, clarity, options in (("4 m deep", 0.25, {}), ("clearer", 2 ** -0.4, {'density': 0.1}),
                                       ("shallower", 2 ** -0.5, {'ground': 11.0})):
            with self.subTest(name):
                self.setUp()
                red, _, blue = self.seen_from_above(**options)
                self.assertAlmostEqual(clarity, red, delta=0.05)
                self.assertAlmostEqual(1 - clarity, blue, delta=0.05)


class TestKcd2Objects(LevelTestCase):
    """KCD2's models and plants, from hlods.xml and hlods.dat, by the game's own groups."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.game, "objects/natural/vegetation/leaves"))
        self.write("objects/natural/vegetation/leaves/leaves_a.usda", usda(("leaves_a", (0, 0, 0))))
        self.write_level(
            ("Main", [model_bytes(0, trs_matrix((5, 6, 7), None, None))], [
                ("city", [], [("gate", [model_bytes(0, trs_matrix((1, 2, 3), None, None))], [])]),
                ("fort", [], [("gate", [model_bytes(0, trs_matrix((50, 2, 3), None, None))], [])])]),
            ("vegetation_0", [plant_bytes(0, 1, 1), plant_bytes(1, 2, 2), plant_bytes(1, 3, 3)], []))

    def write_level(self, *groups, layers=()):
        """layers: {file name: its entities' XML}, as the game keeps them beside the mission."""
        tree, data = hlods_bytes(("root", [], groups))
        files = {f"layers/{name}.xml": f"<Objects>{entities}</Objects>" for name, entities in dict(layers).items()}
        self.level_pak(kcd2_terrain_bytes([(0, 0)] * 4, b"\x00", vegetation=["objects/grass.cgf", "objects/natural/vegetation/leaves/leaves_a.cgf"],
                                          brushes=["objects/rock.cgf"]),
                       extra={"terrain/hlods.xml": tree, "terrain/hlods.dat": data, **files}, mission="<Mission><Objects/></Mission>")

    def test_models_come_in_by_the_games_groups(self):
        self.run_import(mode='OBJECTS', terrain_spacing=32, layers=["main"])  # What a script naming no layers gets
        self.assertIsNone(self.report.error)
        main = bpy.data.collections["Layers"].children["Main"]
        self.assertEqual([(5, 6, 7)], [tuple(o.location) for o in main.objects])
        self.assertEqual({"city": (1, 2, 3), "fort": (50, 2, 3)},
                         {area.name: tuple(area.children[0].objects[0].location) for area in main.children})
        self.assertTrue(all(area.children[0].name.startswith("gate") for area in main.children))

    def test_plants_are_hidden_instances_with_fallen_leaves_apart(self):
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        found = {name: [(o.name, len(o.data.vertices)) for o in bpy.data.collections[name].objects]
                 for name in ("Vegetation", "Fallen Leaves")}
        self.assertEqual({"Vegetation": [("grass instances", 1)], "Fallen Leaves": [("leaves_a instances", 2)]}, found)
        self.assertTrue(self.layer("Vegetation").exclude and self.layer("Fallen Leaves").exclude)

    def test_grass_comes_from_terrain_pak(self):
        guid = "71f21aef-16ab-4c60-a1b6-f5e752a18cdc"
        self.level_pak(kcd2_terrain_bytes([(0, 0)] * 4, b"\x00"), mission="<Mission><Objects/></Mission>",
                       leveldata=f'<LevelData><Vegetation><Object GUID="{guid}" FileName="objects/grass.cgf"/></Vegetation></LevelData>')
        with zipfile.ZipFile(os.path.join(self.level_dir, "terrain.pak"), "w") as z:
            z.writestr("terrain/merged_meshes_sectors/sector_1_0_0_0.dat",
                       grass_block(1, 0, 0, merged_meshes.group_hash(guid), [(0, 0, 0, 64, (0, 0, 0, 127))] * 2))
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        [points] = bpy.data.collections["Ground Cover"].objects
        self.assertEqual([(16, 0, 0)] * 2, [tuple(v.co) for v in points.data.vertices])

    def test_plants_can_be_left_out(self):
        self.run_import(mode='OBJECTS', terrain_spacing=32, vegetation=False)
        self.assertFalse({"Vegetation", "Fallen Leaves"} & set(bpy.data.collections.keys()))

    ENTITIES = {
        "_common_1": """<Entity Name="chest" EntityClass="Stash" EntityId="1" Layer="_common_1" EditorLayer="Main/town/inn" Pos="1,2,3">
              <Properties object_Model="objects/rock.cgf"/></Entity>
            <Entity Name="cup" EntityClass="GeomEntity" EntityId="2" ParentId="1" EditorLayer="Main/town/inn" Pos="0,0,1" Geometry="objects/rock.cgf"/>
            <Entity Name="trigger" EntityClass="InteractionTrigger" EntityId="3" EditorLayer="Main/town/inn" Pos="9,9,9">
              <Properties object_Model="objects/special/box.cgf"/></Entity>""",
        "cin_1": """<Entity Name="prop" EntityClass="GeomEntity" EntityId="4" EditorLayer="cinematics/m1/intro" Geometry="objects/rock.cgf"/>"""}

    def layered(self):
        self.write_level(("Main", [model_bytes(0, trs_matrix((5, 6, 7), None, None))], []), layers=self.ENTITIES)

    def test_the_layer_files_entities_come_in_by_editor_layer(self):
        os.makedirs(os.path.join(self.game, "objects/special"))
        self.write("objects/special/box.usda", usda(("box", (0, 0, 0))))
        self.layered()
        self.run_import(mode='OBJECTS', terrain_spacing=32, layers=["Main", "Main/town", "Main/town/inn"])
        main = bpy.data.collections["Layers"].children["Main"]
        self.assertEqual({(5, 6, 7)}, {tuple(o.location) for o in main.objects})  # With the models placed by group
        self.assertEqual({"chest": (1, 2, 3), "cup": (1, 2, 4)},
                         {o.name: tuple(o.matrix_world.translation) for o in main.children["town"].children["inn"].objects})
        self.assertEqual(["trigger"], [o.name for o in bpy.data.collections["Hidden In Game"].objects])
        self.assertNotIn("prop", bpy.data.objects)

    def test_the_layer_list_is_the_editors_tree(self):
        from io_cryengine_importer.levels import layer_list
        self.layered()
        self.assertEqual([("cinematics", 0, 1), ("cinematics/m1", 1, 1), ("cinematics/m1/intro", 2, 1),
                          ("Main", 0, 3), ("Main/town", 1, 3), ("Main/town/inn", 2, 3)], layer_list(self.pak))

    def light(self, properties, blocks=""):
        """What a light 1 m over a white floor gives it, straight below."""
        self.write_level(("Main", [], []), layers={"_enviro_1": f"""<Entity Name="lamp" EntityClass="Light" EntityId="1" EditorLayer="Main"
            Pos="0,0,51" Rotate="0.7071068,0,0.7071068,0"><Properties {properties}>{blocks}</Properties></Entity>"""})  # Its x axis down
        self.run_import(mode='OBJECTS', terrain_spacing=None, layers=["Main"])
        lamp = bpy.data.objects.get("lamp")
        if lamp is None:
            return None, 0
        bpy.context.scene.world = None
        for sun in [o for o in bpy.data.objects if o.type == 'LIGHT' and o != lamp]:
            bpy.data.objects.remove(sun)
        bpy.ops.mesh.primitive_plane_add(size=2, location=(0, 0, 50))
        floor = bpy.data.materials.new("floor")
        shader = next(n for n in floor.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        shader.inputs['Base Color'].default_value, shader.inputs['Specular IOR Level'].default_value = (1, 1, 1, 1), 0
        bpy.context.object.data.materials.append(floor)
        return lamp, rendered_middle(self.game, (0, 0, 60), 0.01)[0]

    def test_lights_are_as_bright_as_the_games(self):
        """Its multiplier is the brightness 1 m away (GetPhysicalBulbLightAttenuationWH), in the sun's unit."""
        colour = '<Color clrDiffuse="1,1,1" fDiffuseMultiplier="0.5"/>'
        for kind, blocks in (('POINT', ""), ('SPOT', '<Projector texture_Texture="textures/lantern.tif" fProjectorFov="130"/>'),
                             ('AREA', '<Shape bAreaLight="1" fPlaneWidth="0.1" fPlaneHeight="0.1"/>')):
            with self.subTest(kind):
                lamp, seen = self.light('Radius="4" fAttenuationBulbSize="0.05"', colour + blocks)
                self.assertEqual(kind, lamp.data.type)
                self.assertAlmostEqual(0.5, seen, delta=0.05)
                self.assertEqual((True, 4.0), (lamp.data.use_custom_distance, lamp.data.cutoff_distance))
                self.assertFalse(lamp.data.use_shadow)
                bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_lights_that_are_no_light_are_left_out(self):
        for properties, blocks in (('bActive="0"', ""), ("", '<Options bAmbient="1"/>'), ("", '<Options bFakeLight="1"/>'),
                                   ("", '<Options bAffectsVolumetricFogOnly="1"/>')):
            with self.subTest(properties + blocks):
                self.assertIsNone(self.light(properties, blocks)[0])

    def test_unreadable_objects_leave_the_terrain(self):
        self.write_level(("Main", [b"\x09" + bytes(103)], []))
        self.run_import(mode='OBJECTS', terrain_spacing=32)
        self.assertIsNone(self.report.error)
        self.assertIn("Terrain", bpy.data.collections)
        self.assertIn("unknown type", " ".join(self.report.warnings))


class TestGroundCover(LevelTestCase):
    """Crysis 3's grass and flowers, merged by the editor into sector files in level.pak."""

    def setUp(self):
        super().setUp()
        self.level_pak(self.terrain, extra=GROUND_COVER)

    def test_instances_in_an_excluded_collection(self):
        self.run_import(mode='OBJECTS')  # Always instances: Fields has 1.7 million
        [points] = bpy.data.collections["Ground Cover"].objects
        self.assertEqual(("grass instances", 3), (points.name, len(points.data.vertices)))
        self.assertEqual("Instances", points.modifiers[0].name)
        self.assertTrue(self.layer("Ground Cover").exclude)
        self.assertEqual(3, len(bpy.data.collections["Vegetation"].objects))  # terrain.dat's own stay apart

    def test_plants_of_an_unlisted_type_are_left_out(self):
        """Canyon has 16 of a type one past its table."""
        unlisted = block(1, 0, 0, 99, [(0, 0, 0, 64, 0), (1, 1, 1, 64, 0)])
        self.level_pak(self.terrain, extra={**GROUND_COVER, "terrain/merged_meshes_sectors/sector_1_0_0.dat": unlisted})
        self.run_import(mode='OBJECTS')
        self.assertIsNone(self.report.error)
        self.assertIn("grass instances", [o.name for o in bpy.data.collections["Ground Cover"].objects])
        self.assertIn("2 ground cover plants left out", " ".join(self.report.warnings))

    def test_ground_cover_can_be_left_out(self):
        self.run_import(mode='OBJECTS', ground_cover=False)
        self.assertNotIn("Ground Cover", bpy.data.collections)

    def test_only_what_lies_in_the_region(self):
        self.level_pak(region_level_terrain(), extra=GROUND_COVER)
        self.run_import(mode='OBJECTS', terrain_spacing=32, region_centre=(100, 100), region_radius=10)
        [points] = bpy.data.collections["Ground Cover"].objects
        self.assertEqual([(96.0, 96.0, 0.0)], [tuple(v.co) for v in points.data.vertices])


VEHICLE_MISSION = """<Mission><Objects>
 <Entity Name="buggy_7" Archetype="c3_vehicles.Land.Buggy_unarmed" EntityClass="Buggy" EntityId="7" Layer="Main"
         Pos="10,20,30" Rotate="0.7071068,0,0,0.7071068"/>
</Objects></Mission>"""


class TestVehicles(LevelTestCase):
    """Crysis 3's vehicles: entities of a class with a vehicle script, built from it."""

    def test_a_vehicle_entity_is_built_in_its_layer(self):
        write_vehicle(self.game)
        self.level_pak(self.terrain, mission=VEHICLE_MISSION)
        self.run_import(mode='OBJECTS')
        root = bpy.data.objects["buggy_7"]
        self.assertEqual("main", root.users_collection[0].name.lower())
        self.assertEqual((10, 20, 30), root.matrix_world.translation.to_tuple(4))
        parts = {o.name.split(".")[0]: o for o in root.children_recursive}
        self.assertNotIn("pod", parts)  # Its archetype's unarmed modification
        self.assertEqual((8, 21, 30), parts["wheel"].matrix_world.translation.to_tuple(4))  # The body node, turned with it
        self.assertIn("buggy_7", self.report.imported)


class TestImportRegion(LevelTestCase):
    """The region is the far sector (64-128 m)."""
    def setUp(self):
        super().setUp()
        self.level_pak(region_level_terrain())

    def run_region(self, **options):
        return self.run_import(mode='OBJECTS', terrain_spacing=32, region_centre=(100, 100), region_radius=10, **options)

    def test_only_placements_inside_are_imported(self):
        self.run_region()
        [rock] = bpy.data.collections["main"].objects
        self.assertWorld(rock, trs_matrix((96, 96, 0), None, None))
        self.assertNotIn("crate", bpy.data.objects)  # Mission entities at x 0-5 m are outside too
        self.assertNotIn("lamp", bpy.data.objects)

    def test_coarse_terrain_leaves_the_region_to_the_detail_mesh(self):
        self.run_region()
        terrain = bpy.data.collections["Terrain"].objects
        coarse, detail = terrain["Terrain"].data, terrain["Terrain detail"].data
        self.assertEqual(len(coarse.polygons), 16 - 4)  # 4 x 4 quads at 32 m, less the region's 2 x 2
        self.assertEqual(len(detail.polygons), 32 * 32)  # 64 m at the heightmap's 2 m
        xs = [v.co.x for v in detail.vertices]
        self.assertEqual((min(xs), max(xs)), (64, 128))

    def test_detail_border_follows_the_coarse_edge(self):
        # Inside, the detail mesh follows the samples; on its border it takes the coarse
        # edge's straight line, so the two meshes meet without cracks
        self.run_region()
        z = {(round(v.co.x), round(v.co.y)): v.co.z for v in bpy.data.collections["Terrain"].objects["Terrain detail"].data.vertices}
        corner, far = z[(64, 64)], z[(64, 96)]
        self.assertAlmostEqual(z[(64, 80)], (corner + far) / 2, places=3)   # Border: straight
        self.assertAlmostEqual(z[(80, 80)], 10 + (1 + 1) / 2, places=3)     # Inside: the sample

    def test_no_radius_imports_everything(self):
        self.run_import(mode='OBJECTS', terrain_spacing=32, region_centre=(100, 100), region_radius=0,
                        entities=False)
        self.assertEqual(len(bpy.data.collections["main"].objects), 2)
        self.assertNotIn("Terrain detail", bpy.data.objects)

    def test_region_outside_the_level_fails_the_import(self):
        self.assertIsNone(self.run_import(region_centre=(-500, 0), region_radius=10))
        self.assertIn("outside", self.report.error)


STAMP = 'doc = "Generated by CgfConverter 9.9.9"'


def stamped(text):
    return text.replace('metersPerUnit', STAMP + '\n    metersPerUnit', 1)


FAKE_CONVERTER = """
import os, sys
listfile = next(a[1:] for a in sys.argv[1:] if a.startswith("@"))
for line in open(listfile, encoding="utf-8"):
    source = line.strip()
    if not source or "broken" in source:
        continue
    stem = os.path.splitext(os.path.basename(source))[0]
    stem = "_" + stem if stem[0].isdigit() else stem  # USD prim names can't start with a digit
    keep = source.lower().endswith((".chr", ".skin"))  # -keepext, as the importer always passes
    with open((source if keep else os.path.splitext(source)[0]) + ".usda", "w", encoding="utf-8") as out:
        out.write(TEMPLATE.replace("STEM", stem))
    print("Converted: " + source, flush=True)
"""


CHARACTER_MISSION = b"""<Mission><Objects>
  <Entity Name="guard" EntityClass="Human" EntityId="1" Layer="Main" Pos="5,0,0" Rotate="0.70710678,0,0,0.70710678">
    <Properties fileModel="x" objModel="objects/man/man.cdf"/></Entity>
  <Entity Name="guard2" EntityClass="Human" EntityId="2" Layer="Main" Pos="0,5,0">
    <Properties objModel="objects/man/man.cdf"/></Entity>
</Objects></Mission>"""
MAN_CDF = ('<CharacterDefinition><Model File="objects/man/man.chr"/><AttachmentList>'
           '<Attachment Type="CA_SKIN" AName="body" Binding="objects/man/body.skin"/></AttachmentList></CharacterDefinition>')


class TestCharacters(LevelTestCase):
    """A .cdf (a skeleton and its skins, which the converter can't take whole) placed by entities."""
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.game, "objects", "man"))
        self.write("objects/man/man.cdf", MAN_CDF)
        for name, extension in (("man", ".chr"), ("body", ".skin")):
            self.write(f"objects/man/{name}{extension}", "source")
            self.write(f"objects/man/{name}{extension}.usda",
                       stamped(skeleton_usda(name, BODY_JOINTS, weighted="Root/Hips")))
        self.pak = self.level_pak(self.terrain, mission=CHARACTER_MISSION)

    def test_each_comes_in_as_a_character_where_its_entity_stands(self):
        self.run_import(mode='OBJECTS', terrain_spacing=None)
        guard = bpy.data.objects["guard"]
        self.assertEqual('ARMATURE', guard.type)
        self.assertEqual((5, 0, 0), guard.matrix_world.translation.to_tuple(4))
        self.assertAlmostEqual(90, math.degrees(guard.matrix_world.to_euler().z), places=3)
        self.assertTrue(any(o.type == 'MESH' for o in guard.children))  # Its skin, bound to it
        self.assertEqual(guard.users_collection[0], bpy.data.objects["guard2"].users_collection[0])
        self.assertIn("guard", self.report.imported)
        self.assertNotIn("guard", dict(self.report.skipped))

    def test_they_are_objects_even_among_instances(self):
        self.run_import(mode='INSTANCES', terrain_spacing=None)
        self.assertEqual('ARMATURE', bpy.data.objects["guard2"].type)
        self.assertEqual((0, 5, 0), bpy.data.objects["guard2"].matrix_world.translation.to_tuple(4))

    def test_its_parts_are_converted_not_the_cdf(self):
        from io_cryengine_importer import conversion
        with mock.patch.object(conversion, "convert_models") as convert:
            os.remove(os.path.join(self.game, "objects", "man", "body.skin.usda"))
            self.run_import(mode='OBJECTS', converter=["converter"], terrain_spacing=None)
        todo = [os.path.relpath(p, self.game).replace("\\", "/") for p in convert.call_args[0][0]]
        self.assertEqual(["objects/man/body.skin"], todo)

    def test_they_can_be_left_out(self):
        # A long load (Crysis 3: 60-120 a level), so the dialog has a Characters option
        from io_cryengine_importer import conversion
        os.remove(os.path.join(self.game, "objects", "man", "body.skin.usda"))
        with mock.patch.object(conversion, "convert_models") as convert:
            self.run_import(mode='OBJECTS', converter=["converter"], terrain_spacing=None, characters=False)
        self.assertNotIn("guard", bpy.data.objects)
        self.assertEqual([], convert.call_args[0][0])


class TestArchetypeSoldier(LevelTestCase):
    """Crysis 3's AI: an archetype entity with no model of its own; the archetype names its .cdf and
    its equipment pack, whose primary weapon goes in the .cdf's empty "weapon" attachment."""
    def setUp(self):
        super().setUp()
        for folder in ("objects/man", "objects/rifle", "Libs/EntityArchetypes", "Libs/EquipmentPacks", "Scripts/Entities/Items"):
            os.makedirs(os.path.join(self.game, folder))
        self.write("objects/man/man.cdf", '<CharacterDefinition><Model File="objects/man/man.chr"/><AttachmentList>'
                   '<Attachment Type="CA_BONE" AName="weapon" BoneName="Hips" Position="0.4,0,1" Rotation="1,0,0,0"/>'
                   '</AttachmentList></CharacterDefinition>')
        self.write("objects/man/man.chr", "source")
        self.write("objects/man/man.chr.usda", stamped(skeleton_usda("man", BODY_JOINTS)))
        self.write("objects/rifle/rifle.cgf", "source")
        self.write("objects/rifle/rifle.usda", stamped(usda(("rifle", (0, 0, 0)))))
        self.write("Libs/EntityArchetypes/Characters.xml", '<EntityPrototypeLibrary Name="Characters">'
                   '<EntityPrototype Name="CELL\\Trooper.SCAR" Class="Human"><Properties fileModel="objects/man/man.cdf" '
                   'equip_EquipmentPack="CELL_Trooper"/></EntityPrototype></EntityPrototypeLibrary>')
        self.write("Libs/EquipmentPacks/CELL_Trooper.xml", '<EquipPack name="CELL_Trooper" primary="Rifle"/>')
        self.write("Scripts/Entities/Items/Rifle.xml",
                   '<item name="Rifle"><geometry><thirdperson name="objects/rifle/rifle.cgf"/></geometry></item>')
        self.level_pak(self.terrain, mission=b"""<Mission><Objects>
          <Entity Name="grunt" Archetype="Characters.CELL\\Trooper.SCAR" EntityClass="Human" EntityId="1" Layer="Main"
            Pos="5,0,0"><Properties2 bAlarmed="0"/></Entity></Objects></Mission>""")

    def test_it_comes_in_as_its_character_holding_its_weapon(self):
        self.run_import(mode='OBJECTS', terrain_spacing=None)
        grunt = bpy.data.objects["grunt"]
        self.assertEqual(('ARMATURE', (5, 0, 0)), (grunt.type, grunt.matrix_world.translation.to_tuple(4)))
        weapon = bpy.data.objects["weapon"]
        self.assertEqual((grunt, "Hips", (5.4, 0, 1)),
                         (weapon.parent, weapon.parent_bone, weapon.matrix_world.translation.to_tuple(4)))

    def test_its_weapon_is_converted_with_it(self):
        from io_cryengine_importer import conversion
        os.remove(os.path.join(self.game, "objects", "rifle", "rifle.usda"))
        with mock.patch.object(conversion, "convert_models") as convert:
            self.run_import(mode='OBJECTS', converter=["converter"], terrain_spacing=None)
        todo = [os.path.relpath(p, self.game).replace("\\", "/") for p in convert.call_args[0][0]]
        self.assertEqual(["objects/rifle/rifle.cgf"], todo)


class TestArchetypeProps(LevelTestCase):
    """Crysis 3's props: archetype entities whose archetype names a .cgf, here with a destroyed model."""
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.game, "Libs", "EntityArchetypes"))
        self.write("objects/barrel.usda", stamped(usda(("barrel", (0, 0, 0)))))
        self.write("objects/barrel_destroyed.usda", stamped(usda(("barrel_destroyed", (0, 0, 0)))))
        self.write("Libs/EntityArchetypes/Props.xml", '<EntityPrototypeLibrary Name="Props">'
                   '<EntityPrototype Name="barrels.explosive" Class="DestroyableObject"><Properties '
                   'object_Model="objects/barrel.cgf" object_ModelDestroyed="objects/barrel_destroyed.cgf"/>'
                   '</EntityPrototype></EntityPrototypeLibrary>')
        self.level_pak(self.terrain, mission=b"""<Mission><Objects>
          <Entity Name="barrel_1" Archetype="Props.barrels.explosive" EntityClass="DestroyableObject" EntityId="1"
            Layer="Main" Pos="5,0,0"/></Objects></Mission>""")

    def test_it_comes_in_with_its_destroyed_model_hidden(self):
        self.run_import(mode='OBJECTS', terrain_spacing=None)
        barrel = bpy.data.objects["barrel_1"]
        self.assertEqual((5, 0, 0), barrel.matrix_world.translation.to_tuple(4))
        self.assertEqual(["barrel_1 destroyed"], [o.name for o in bpy.data.collections["Destroyed"].objects])


class TestConvertModels(LevelTestCase):
    """A level whose models need converting: one with no .usda, one only in the pak,
    one whose .usda an older converter made, and one the converter fails on."""
    def setUp(self):
        super().setUp()
        self.write("objects/rock.usda", stamped(usda(("rock", (0, 0, 0)))))
        self.write("objects/fresh.cgf", "source")
        self.write("objects/old.cgf", "source")
        self.write("objects/old.usda", usda(("old", (0, 0, 0))))  # Unstamped: an older converter
        self.write("objects/broken.cgf", "source")
        self.write("objects/door.chr", "source")  # Written as door.chr.usda
        brushes = ["objects/rock.cgf", "objects/fresh.cgf", "%level%/Brush/3.cgf", "objects/old.cgf", "objects/broken.cgf",
                   "objects/door.chr"]
        terrain = terrain_dat_bytes(brushes=brushes, records=[brush_bytes(i, layer=1) for i in range(len(brushes))])
        self.level_pak(terrain, extra={"brush/3.cgf": b"level brush"})
        template = stamped(usda(("STEM", (0, 0, 0))))
        fake = self.write("fake_converter.py", f"TEMPLATE = {template!r}\n" + FAKE_CONVERTER)
        self.converter = [sys.executable, fake]

    def brushes(self):
        return sorted(o.name for o in bpy.data.collections["main"].objects)

    def test_missing_pak_only_and_outdated_models_are_converted(self):
        self.run_import(mode='OBJECTS', converter=self.converter, entities=False, terrain_spacing=None)
        self.assertEqual(self.brushes(), ["3", "door", "fresh", "old", "rock"])
        self.assertTrue(os.path.isfile(os.path.join(self.level_dir, "Brush", "3.cgf")))  # Unpacked next to the pak
        with open(os.path.join(self.game, "objects", "old.usda"), encoding="utf-8") as f:
            self.assertIn(STAMP, f.read())

    def test_failures_are_one_warning_and_a_box(self):
        self.run_import(mode='OBJECTS', converter=self.converter, entities=False, terrain_spacing=None)
        [warning] = [w for w in self.report.warnings if "convert" in w.lower()]
        self.assertIn("objects/broken.cgf", warning.replace("\\", "/"))
        self.assertIn("broken", dict(self.report.skipped))

    def test_current_models_are_not_reconverted(self):
        rock = os.path.join(self.game, "objects", "rock.usda")
        os.utime(self.write("objects/rock.cgf", "source"), (1000, 1000))
        os.utime(rock, (2000, 2000))  # Stamped and newer than its source
        self.run_import(mode='OBJECTS', converter=self.converter, entities=False, terrain_spacing=None)
        self.assertEqual(os.path.getmtime(rock), 2000)

    def test_a_current_skinned_model_is_not_reconverted(self):
        door = self.write("objects/door.chr.usda", stamped(usda(("door", (0, 0, 0)))))
        os.utime(os.path.join(self.game, "objects", "door.chr"), (1000, 1000))
        os.utime(door, (2000, 2000))
        self.run_import(mode='OBJECTS', converter=self.converter, entities=False, terrain_spacing=None)
        self.assertEqual(os.path.getmtime(door), 2000)
        self.assertIn("door", self.brushes())

    def test_without_a_converter_says_what_is_missing(self):
        self.run_import(mode='OBJECTS', converter=None, entities=False, terrain_spacing=None)
        self.assertEqual(self.brushes(), ["old", "rock"])  # old.usda is outdated but still imports
        [warning] = [w for w in self.report.warnings if "converter" in w.lower()]
        self.assertIn("5 models", warning)


class TestLevelOperator(LevelTestCase):
    @classmethod
    def setUpClass(cls):
        addon.register()

    @classmethod
    def tearDownClass(cls):
        addon.unregister()

    def test_file_import_entry(self):
        result = bpy.ops.import_scene.cryengine_level(filepath=self.pak, mode='OBJECTS', vegetation=False,
                                                      ground_cover=False, entities=False, terrain='32', auto_save_file=False)
        self.assertEqual(result, {'FINISHED'})
        self.assertEqual(os.path.normpath(constants.basedir), os.path.normpath(self.game))
        self.assertEqual(len(bpy.data.collections["main"].objects), 3)
        self.assertNotIn("Vegetation", bpy.data.collections)
        self.assertNotIn("crate", bpy.data.objects)
        self.assertEqual(len(bpy.data.collections["Terrain"].objects["Terrain"].data.vertices), 9)

    def test_a_kcd2_map_is_known_to_be_huge(self):
        self.assertFalse(addon.is_huge_level(self.pak))
        self.assertFalse(addon.is_huge_level(self.level_dir))
        open(os.path.join(self.level_dir, "terrain.pak"), "wb").close()
        self.assertTrue(addon.is_huge_level(self.pak))

    def test_layers_from_a_script(self):
        # Separated by ";": no dialog, for scripts and the MCP
        result = bpy.ops.import_scene.cryengine_level(filepath=self.pak, mode='OBJECTS', terrain='NONE',
                                                      layers="incursion", auto_save_file=False)
        self.assertEqual(result, {'FINISHED'})
        self.assertEqual(["incursion"], [c.name for c in bpy.data.collections["Layers"].children])

    def test_without_a_window_main_brings_its_children(self):
        leveldata = b'<LevelData><Layers><Layer Name="Main" Id="1"/><Layer Name="incursion" Id="2" Parent="Main"/></Layers></LevelData>'
        self.level_pak(self.terrain, leveldata=leveldata)
        bpy.ops.import_scene.cryengine_level(filepath=self.pak, mode='OBJECTS', terrain='NONE', auto_save_file=False)
        self.assertIn("incursion", bpy.data.collections)

    def test_without_a_window_or_layers_only_main(self):
        # A script that names no layers gets the dialog's default
        bpy.ops.import_scene.cryengine_level(filepath=self.pak, mode='OBJECTS', terrain='NONE', auto_save_file=False)
        self.assertEqual(["main"], [c.name for c in bpy.data.collections["Layers"].children])

    def pick_layers(self, call='INVOKE_DEFAULT', **options):
        return bpy.ops.import_scene.cryengine_level_layers(call, filepath=self.pak, mode='OBJECTS', terrain='NONE',
                                                           auto_save_file=False, **options)

    def test_the_picker_reports_an_unreadable_level(self):
        for write in (lambda: open(self.pak, "wb").write(b"encrypted"),
                      lambda: self.level_pak(self.terrain, mission=b"<Mission>"),
                      lambda: self.level_pak(self.terrain, leveldata=b"<LevelData>")):
            write()
            with self.assertRaisesRegex(RuntimeError, "^Error: testlevel: [^\\n]*$"):  # The operator's report, no traceback
                self.pick_layers()
        self.assertNotIn("testlevel", bpy.data.collections)

    def test_the_importer_passes_the_pickers_error_on(self):
        with open(self.pak, "wb") as f:
            f.write(b"encrypted")
        windowed = SimpleNamespace(app=SimpleNamespace(background=False), ops=bpy.ops)
        with mock.patch.object(addon, "bpy", windowed), self.assertRaises(RuntimeError) as caught:
            bpy.ops.import_scene.cryengine_level(filepath=self.pak, auto_save_file=False)
        self.assertRegex(str(caught.exception), "^Error: testlevel: .* is not a pak")
        self.assertNotIn("Traceback", str(caught.exception))

    def test_a_level_with_no_layers_skips_the_picker(self):
        with zipfile.ZipFile(self.pak, "w") as z:
            z.writestr("terrain/terrain.dat", self.terrain)
        self.assertEqual({'FINISHED'}, self.pick_layers())
        self.assertEqual(3, len(bpy.data.collections["No Layer"].objects))

    def test_nothing_ticked_is_a_warning(self):
        bpy.context.window_manager.cryengine_level_layers.clear()
        with mock.patch("io_cryengine_importer.LevelLayerPicker.warn_nothing_ticked") as warn:
            self.pick_layers('EXEC_DEFAULT')
            warn.assert_called_once()
            item = bpy.context.window_manager.cryengine_level_layers.add()
            item.name, item.chosen = "main", True
            self.pick_layers('EXEC_DEFAULT')
            warn.assert_called_once()

    def test_main_starts_ticked_with_its_children(self):
        items = bpy.context.window_manager.cryengine_level_layers
        addon.fill_layers(items, [("Lighting", 0, 1), ("Main", 0, 3), ("Main_Art", 1, 2)])
        self.assertEqual([("Lighting", False), ("Main", True), ("Main_Art", True)], [(i.name, i.chosen) for i in items])

    def test_ticking_a_layer_in_the_picker_ticks_its_children(self):
        items = bpy.context.window_manager.cryengine_level_layers
        items.clear()
        for name, depth in (("AB3", 0), ("AB3_Art", 1), ("AB3_Game", 1), ("Lighting", 0)):
            item = items.add()
            item.name, item.depth = name, depth
        items[0].chosen = True
        self.assertEqual([True, True, True, False], [item.chosen for item in items])
        items[1].chosen = False
        self.assertEqual([True, False, True, False], [item.chosen for item in items])

    def test_region_fields(self):
        self.level_pak(region_level_terrain())
        result = bpy.ops.import_scene.cryengine_level(filepath=self.pak, mode='OBJECTS', terrain='32',
                                                      region_x=100, region_y=100, region_radius=10,
                                                      auto_save_file=False)
        self.assertEqual(result, {'FINISHED'})
        self.assertEqual(len(bpy.data.collections["main"].objects), 1)
        self.assertIn("Terrain detail", bpy.data.objects)


class TestLevelOperatorConverts(TestConvertModels):
    """The dialog's Convert Models option, with the converter lookup pointed at the stand-in."""
    @classmethod
    def setUpClass(cls):
        addon.register()

    @classmethod
    def tearDownClass(cls):
        addon.unregister()

    def import_with(self, **options):
        with mock.patch("io_cryengine_importer.Cryengine_Importer.converter_command",
                        return_value=self.converter) as lookup:
            result = bpy.ops.import_scene.cryengine_level(filepath=self.pak, mode='OBJECTS', entities=False,
                                                          terrain='NONE', auto_save_file=False, **options)
        self.assertEqual(result, {'FINISHED'})
        return lookup

    def test_converts_by_default(self):
        self.import_with()
        self.assertEqual(self.brushes(), ["3", "door", "fresh", "old", "rock"])

    def test_option_off_leaves_the_converter_alone(self):
        lookup = self.import_with(convert_models=False)
        lookup.assert_not_called()
        self.assertEqual(self.brushes(), ["old", "rock"])


class TestInstallConverterOperator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        addon.register()

    @classmethod
    def tearDownClass(cls):
        addon.unregister()

    def run_install(self, online=True, result=(2, 1, 2), error=None):
        with mock.patch("io_cryengine_importer._online_access", return_value=online), \
             mock.patch("io_cryengine_importer.converter.install_latest_converter",
                        return_value=result, side_effect=error) as install:
            outcome = bpy.ops.preferences.cryengine_install_converter()
        return outcome, install

    def test_installs_when_online(self):
        outcome, install = self.run_install()
        self.assertEqual(outcome, {'FINISHED'})
        install.assert_called_once()

    def test_respects_blender_online_access(self):
        with self.assertRaises(RuntimeError):  # The operator's ERROR report, raised in background mode
            self.run_install(online=False)

    def test_failure_is_reported_not_raised_past_blender(self):
        with self.assertRaisesRegex(RuntimeError, "signature"):
            self.run_install(error=RuntimeError("bad signature; not installed"))


if __name__ == "__main__":
    result = unittest.main(argv=[sys.argv[0]], exit=False).result
    sys.exit(0 if result.wasSuccessful() else 1)
