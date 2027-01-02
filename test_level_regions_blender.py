"""Blender-side tests for level_regions.py: parts of a KCD2 map added to its terrain and removed.

Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_level_regions_blender.py
"""
import os
import sys
import unittest
import zipfile
from unittest import mock

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_levels_blender as levels_tests
from terrain_fixtures import dds_bytes as dds, decal_bytes, hlods_bytes, kcd2_terrain_bytes, model_bytes, plant_bytes, road_piece_bytes
from test_instancing_blender import usda

import io_cryengine_importer as addon
from io_cryengine_importer import constants, level_regions, regions
from io_cryengine_importer.placements import trs_matrix


def model(index, x, y):
    return model_bytes(index, trs_matrix((x, y, 0), None, None))


def around(x, y, radius=20):
    return regions.around((x, y), radius)


class RegionTestCase(levels_tests.LevelTestCase):
    """A 128 m map: a rock and a house (its shed 20 m east) in the west, a barrel in the east, grass in both."""
    ENTITIES = """<Entity Name="cup" EntityClass="GeomEntity" EntityId="1" EditorLayer="Main/inn" Pos="12,10,1" Geometry="objects/rock.cgf"/>
        <Entity Name="mug" EntityClass="GeomEntity" EntityId="2" EditorLayer="Main/inn" Pos="100,10,1" Geometry="objects/rock.cgf"/>
        <Entity Name="prop" EntityClass="GeomEntity" EntityId="3" EditorLayer="cinematics/a" Pos="12,10,1" Geometry="objects/rock.cgf"/>
        <Entity Name="lamp" EntityClass="Light" EntityId="4" EditorLayer="Main/inn" Pos="12,10,2"><Properties Radius="4"/></Entity>
        <Entity Name="town" EntityClass="SmartAreaShape" EntityId="5" EditorLayer="Main/ttac_tachov/_script" Pos="5,5,0"><Properties guidLocationId="1a"/>
          <Area><Points><Point Pos="0,0,0"/><Point Pos="10,0,0"/><Point Pos="10,10,0"/><Point Pos="0,10,0"/></Points></Area></Entity>"""

    HORIZON = []

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(constants, "basedir", self.game)
        patch.start()
        self.addCleanup(patch.stop)
        os.makedirs(os.path.join(self.game, "objects/panorama"))
        for name in ("house", "barrel", "panorama/hill"):
            self.write(f"objects/{name}.usda", usda((os.path.basename(name), (0, 0, 0))))
        os.makedirs(os.path.join(self.game, "materials"))
        self.write("materials/dirt.mtl", '<Material Shader="Illum" StringGenMask="%DECAL" Diffuse="1,1,1" Opacity="0.5"/>')
        tree, data = hlods_bytes(("root", [], [
            ("Main", [model(0, 10, 10), model(2, 100, 10)], [("house_a:Prefab", [model(1, 30, 10), model(1, 50, 10)], [])]),
            ("horizon", self.HORIZON, []),
            ("vegetation_0", [plant_bytes(0, 10, 12), plant_bytes(0, 100, 12)], [])]))
        road = [(0, 20, 5), (0, 24, 5), (128, 20, 5), (128, 24, 5)]
        os.makedirs(os.path.join(self.game, "Libs/Tables/rpg"))
        self.write("Libs/Tables/rpg/location.xml", '<database><location location_id="1a" location_name="location_tachov"/></database>')
        self.level_pak(kcd2_terrain_bytes([(20 * i, 0) for i in range(4)], b"\x00", side=2, vegetation=["objects/grass.cgf"], materials=["materials/dirt"],
                                          brushes=["objects/rock.cgf", "objects/house.cgf", "objects/barrel.cgf", "Objects/panorama/hill.cgf"],
                                          records=[road_piece_bytes(road, version=29), decal_bytes((10, 14, 2.5), 2, version=29),
                                                   decal_bytes((100, 14, 3.5), 2, version=29)]),
                       extra={"terrain/hlods.xml": tree, "terrain/hlods.dat": data, "layers/a.xml": f"<Objects>{self.ENTITIES}</Objects>"},
                       mission="<Mission><Objects/></Mission>")

    def terrain_only(self, **options):
        self.run_import(**{"mode": 'OBJECTS', "terrain_spacing": 32, "contents": False, "layers": ["Main", "Main/inn"], **options})
        self.assertIsNone(self.report.error)
        return bpy.data.collections["testlevel"]

    def add(self, root, region):
        added = level_regions.add(root, region, self.game, self.report)
        bpy.context.view_layer.update()
        return added

    def names(self, collection):
        return sorted(o.name.split(".")[0] for o in collection.all_objects)

    def quads(self):
        return len(bpy.data.objects["Terrain"].data.polygons)


class TestBackdrop(RegionTestCase):
    HORIZON = [model(3, 10, 10), model(3, -2000, 10)]

    def test_it_comes_with_the_terrain_not_with_a_region(self):
        root = self.terrain_only()
        self.assertEqual(["hill", "hill"], self.names(root.children["Layers"].children["horizon"]))
        self.assertNotIn("hill", self.names(self.add(root, around(10, 10))))


class TestAdd(RegionTestCase):
    def test_a_level_can_come_in_empty(self):
        root = self.terrain_only()
        self.assertEqual(["Terrain"], self.names(root))
        self.assertEqual(16, self.quads())

    def test_only_what_is_there_comes_in_with_buildings_whole(self):
        root = self.terrain_only()
        west = self.add(root, around(10, 10))
        self.assertEqual(["Terrain detail", "cup", "dirt", "dirt", "grass instances", "house", "house", "lamp", "rock"], self.names(west))
        self.assertEqual({(30, 10), (50, 10)}, {tuple(o.location)[:2] for o in west.all_objects if o.name.startswith("house")})
        self.assertEqual(["cup", "lamp"], self.names(next(c for c in west.children_recursive if c.name.startswith("inn"))))

    def test_the_ground_under_it_is_the_games_own(self):
        root = self.terrain_only()
        west = self.add(root, around(10, 10))
        self.assertEqual(12, self.quads())
        self.assertEqual(64 * 64, len(next(o for o in west.all_objects if o.name.startswith("Terrain detail")).data.polygons))
        ground = bpy.data.objects["Terrain"]
        self.assertEqual(1, len(ground.data.materials))

    def test_the_road_ends_with_its_ground(self):
        west = self.add(self.terrain_only(), around(10, 10))
        [road] = next(c for c in west.children_recursive if c.name.startswith("No Layer Roads")).objects
        self.assertEqual((0, 64), (min(v.co.x for v in road.data.vertices), max(v.co.x for v in road.data.vertices)))

    def test_a_second_region_adds_only_what_the_first_has_not(self):
        root = self.terrain_only()
        self.add(root, around(10, 10))
        models = len(bpy.data.meshes)
        again = self.add(root, around(20, 10, 40))
        self.assertEqual([], self.names(again))
        self.assertEqual(models, len(bpy.data.meshes))
        east = self.add(root, around(100, 10))
        self.assertEqual(["Terrain detail", "barrel", "dirt", "dirt", "grass instances", "mug"], self.names(east))
        self.assertEqual(8, self.quads())

    def test_models_are_loaded_once(self):
        root = self.terrain_only()
        west, east = self.add(root, around(10, 10)), self.add(root, around(100, 10))
        cup, mug = (next(o for o in c.all_objects if o.name == name) for c, name in ((west, "cup"), (east, "mug")))
        self.assertEqual(cup.data, mug.data)

    def test_it_is_named_and_hangs_under_the_level(self):
        root = self.terrain_only()
        added = self.add(root, regions.Region("Tachov", centres=((10, 10),), reach=20))
        self.assertEqual("Tachov", added.name)
        self.assertEqual([added], list(root.children["Regions"].children))
        self.assertEqual([added], [collection for collection, _ in level_regions.regions_of(root)])

    def test_one_off_the_map_changes_nothing(self):
        root = self.terrain_only()
        self.assertIsNone(self.add(root, around(-500, 0)))
        self.assertIn("outside the 128 m level", self.report.error)
        self.assertEqual([], level_regions.regions_of(root))

    def test_the_import_dialogs_region_is_one(self):
        self.run_import(mode='OBJECTS', terrain_spacing=32, layers=["Main"], region_centre=(10, 10), region_radius=20)
        root = bpy.data.collections["testlevel"]
        [(collection, region)] = level_regions.regions_of(root)
        self.assertEqual(around(10, 10), region)
        self.assertIn("house", self.names(collection))
        self.assertNotIn("cup", self.names(collection))  # On a layer not picked

    def test_its_options_are_the_levels(self):
        west = self.add(self.terrain_only(vegetation=False, decals=False, entities=False), around(10, 10))
        self.assertEqual(["Terrain detail", "house", "house", "rock"], self.names(west))

    def test_without_terrain_it_has_none(self):
        root = self.terrain_only(terrain_spacing=None)
        self.assertEqual(["cup", "grass instances", "house", "house", "lamp", "rock"], self.names(self.add(root, around(10, 10))))


class TestRemove(RegionTestCase):
    def test_it_goes_with_what_only_it_used(self):
        root = self.terrain_only()
        west, east = self.add(root, around(10, 10)), self.add(root, around(100, 10))
        level_regions.remove(root, west)
        self.assertEqual(12, self.quads())
        self.assertEqual([east], [collection for collection, _ in level_regions.regions_of(root)])
        self.assertFalse([m.name for m in bpy.data.meshes if m.name.startswith("house")])
        self.assertIn("mug", bpy.data.objects)
        self.assertEqual(["Regions", "Terrain", "testlevel Prototypes"], sorted(c.name for c in root.children))

    def test_it_can_come_back_beside_one_that_overlaps_it(self):
        root = self.terrain_only()
        west = self.add(root, around(10, 10))
        self.add(root, around(20, 10, 30))
        level_regions.remove(root, west)
        self.assertNotIn("house", self.names(root))
        self.assertIn("house", self.names(self.add(root, around(10, 10))))

    def test_what_the_user_put_there_stays_if_it_is_elsewhere_too(self):
        root = self.terrain_only()
        west = self.add(root, around(10, 10))
        cup = bpy.data.objects["cup"]
        bpy.context.scene.collection.objects.link(cup)
        level_regions.remove(root, west)
        self.assertEqual([bpy.context.scene.collection], list(cup.users_collection))

    def test_instances_keep_their_models(self):
        root = self.terrain_only(mode='INSTANCES')
        west, east = self.add(root, around(10, 10)), self.add(root, around(100, 10))
        level_regions.remove(root, west)
        bpy.context.view_layer.update()
        shown = {i.object.name for i in bpy.context.evaluated_depsgraph_get().object_instances if i.is_instance}
        self.assertEqual({"rock (prototype)", "barrel (prototype)"}, {name for name in shown if "grass" not in name})

    def test_one_the_user_deleted_is_forgotten(self):
        root = self.terrain_only()
        west = self.add(root, around(10, 10))
        for collection in [*west.children_recursive, west]:
            for obj in list(collection.objects):
                bpy.data.objects.remove(obj)
            bpy.data.collections.remove(collection)
        self.assertEqual([], level_regions.regions_of(root))
        self.assertIn("house", self.names(self.add(root, around(10, 10))))


class TestPanel(RegionTestCase):
    @classmethod
    def setUpClass(cls):
        addon.register()

    @classmethod
    def tearDownClass(cls):
        addon.unregister()

    def import_from_dialog(self, **options):
        zipfile.ZipFile(os.path.join(self.level_dir, "terrain.pak"), "w").close()  # Every KCD2 map has one
        bpy.ops.import_scene.cryengine_level(filepath=self.pak, mode='OBJECTS', terrain='32', convert_models=False, auto_save_file=False, **options)
        return bpy.data.collections["testlevel"]

    def test_the_dialog_brings_in_a_kcd2_maps_terrain_alone(self):
        self.assertEqual(["Terrain"], self.names(self.import_from_dialog()))

    def test_or_with_a_region(self):
        root = self.import_from_dialog(region_radius=20, region_x=10, region_y=10)
        self.assertEqual(1, len(level_regions.regions_of(root)))

    def test_the_buttons_add_what_is_around_the_cursor_and_remove_it(self):
        root = self.import_from_dialog()
        bpy.context.scene.cursor.location = (10, 10, 0)
        bpy.context.window_manager.cryengine_region_radius = 20
        with mock.patch.object(addon.Cryengine_Importer, "converter_command", return_value=None):
            self.assertEqual({'FINISHED'}, bpy.ops.scene.cryengine_add_region(level="testlevel"))
        [(collection, region)] = level_regions.regions_of(root)
        self.assertEqual(around(10, 10), region)
        self.assertIn("cup", self.names(collection))
        self.assertEqual({'FINISHED'}, bpy.ops.scene.cryengine_remove_region(level="testlevel", region=collection.name))
        self.assertEqual(["Terrain"], self.names(root))

    def test_a_place_can_be_picked_by_name(self):
        root = self.import_from_dialog()
        for text, found in (("", ["Tachov"]), ("cho TA", ["Tachov"]), ("ta semin", [])):
            self.assertEqual(found, addon.place_names(root, None, text))
        root.cryengine_region_place = "Tachov"
        self.assertEqual("10 x 10 m, 1 model", addon.place_size(root))
        bpy.context.window_manager.cryengine_region_margin = 5
        with mock.patch.object(addon.Cryengine_Importer, "converter_command", return_value=None):
            bpy.ops.scene.cryengine_add_region(level="testlevel", place="Tachov")
        [(collection, region)] = level_regions.regions_of(root)
        self.assertEqual(("Tachov", 5), (collection.name, region.reach))
        self.assertEqual(["Terrain detail", "cup", "dirt", "dirt", "grass instances", "lamp", "rock"], self.names(collection))

    def test_textures_can_be_made_smaller_and_whole_again(self):
        root = self.import_from_dialog()
        os.makedirs(os.path.join(self.game, "textures"))
        for name in ("dirt_diff", "dirt_ddna"):
            with open(os.path.join(self.game, "textures", f"{name}.dds"), "wb") as f:
                f.write(dds(1024, 1024, 11))
        self.write("materials/dirt.mtl", """<Material Shader="Illum" Diffuse="1,1,1" Opacity="0.5"><Textures>
            <Texture Map="Diffuse" File="textures/dirt_diff.dds"/><Texture Map="Bumpmap" File="textures/dirt_ddna.dds"/></Textures></Material>""")
        bpy.context.scene.cursor.location = (10, 10, 0)

        def shown():
            return {(os.path.basename(i.filepath), tuple(i.size), i.colorspace_settings.name, i.alpha_mode)
                    for i in bpy.data.images if "dirt_d" in i.filepath}

        whole = {("dirt_diff.dds", (1024, 1024), "sRGB", 'CHANNEL_PACKED'), ("dirt_ddna.dds", (1024, 1024), "Non-Color", 'CHANNEL_PACKED')}
        half = {("dirt_diff.half.dds", (512, 512), "sRGB", 'CHANNEL_PACKED'), ("dirt_ddna.half.dds", (512, 512), "Non-Color", 'CHANNEL_PACKED')}
        with mock.patch.object(addon.Cryengine_Importer, "converter_command", return_value=None):
            bpy.ops.scene.cryengine_add_region(level="testlevel")
            self.assertEqual(whole, shown())
            root.cryengine_texture_size = 'HALF'
            self.assertEqual(half, shown())
            bpy.context.scene.cursor.location = (100, 10, 0)
            bpy.ops.scene.cryengine_add_region(level="testlevel")  # What comes in later is as small
        self.assertEqual(half, shown())
        root.cryengine_texture_size = 'FULL'
        self.assertEqual(whole, shown())

    def test_the_models_instances_share_are_as_small(self):
        root = self.terrain_only(mode='INSTANCES')
        root.cryengine_texture_size = 'HALF'
        with mock.patch.object(level_regions.texture_size, "apply") as apply:
            self.add(root, around(10, 10))
        apply.assert_called_once_with(root, 'HALF')

    def test_a_place_not_on_the_map_is_an_error(self):
        self.import_from_dialog()
        with self.assertRaisesRegex(RuntimeError, "no place called Nowhere"):
            bpy.ops.scene.cryengine_add_region(level="testlevel", place="Nowhere")

    def test_adding_one_off_the_map_is_an_error(self):
        self.import_from_dialog()
        bpy.context.scene.cursor.location = (-500, 0, 0)
        with mock.patch.object(addon.Cryengine_Importer, "converter_command", return_value=None), self.assertRaisesRegex(RuntimeError, "outside"):
            bpy.ops.scene.cryengine_add_region(level="testlevel")


if __name__ == "__main__":
    result = unittest.main(argv=[sys.argv[0]], exit=False).result
    sys.exit(0 if result.wasSuccessful() else 1)
