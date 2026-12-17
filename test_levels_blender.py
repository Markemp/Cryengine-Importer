"""Blender-side tests for the level importer (levels.py).

Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_levels_blender.py
"""
import io
import os
import sys
import unittest
import zipfile

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_instancing_blender import BlenderTestCase, usda
from terrain_fixtures import brush_bytes, header_bytes, terrain_dat_bytes, vegetation_bytes
import io_cryengine_importer as addon
from io_cryengine_importer import constants
from io_cryengine_importer.import_report import ImportReport
from io_cryengine_importer.levels import import_level
from io_cryengine_importer.placements import trs_matrix

ROCK_A = trs_matrix((100, 200, 30), None, None)
ROCK_B = trs_matrix((-50, 0, 0), (0.7071068, 0, 0, 0.7071068), (2, 2, 2))
LEVEL_BRUSH = trs_matrix((10, 10, 0), None, None)
MISSING_BOUNDS = (0.0, 0.0, 0.0, 4.0, 6.0, 2.0)
PROXY_MTL = "Materials/designtools/collision_proxy_entitiesonly.mtl"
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
        self.pak = self.level_pak(terrain_dat_bytes(
            vegetation=["objects/grass.cgf"],
            brushes=["objects/rock.cgf", "%level%/Brush/1.cgf", "objects/missing.cgf", "%level%/Brush/2.cgf"],
            records=[brush_bytes(0, matrix=ROCK_A, layer=1), brush_bytes(0, matrix=ROCK_B, layer=1),
                     brush_bytes(1, matrix=LEVEL_BRUSH, layer=1),
                     brush_bytes(2, matrix=LEVEL_BRUSH, bounds=MISSING_BOUNDS, layer=1),
                     brush_bytes(3, matrix=ROCK_A, layer=1), brush_bytes(3, matrix=ROCK_B, layer=1),
                     vegetation_bytes(0, position=(1, 2, 3)), vegetation_bytes(0, position=(4, 5, 6)),
                     vegetation_bytes(0, position=(7, 8, 9))]))
        self.report = ImportReport()

    def level_pak(self, terrain):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("terrain/terrain.dat", terrain)
            z.writestr("leveldata.xml", LEVELDATA)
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
        self.assertEqual(self.run_import(mode='OBJECTS'), "testlevel")
        brushes = bpy.data.collections["Brushes"]
        by_name = {o.name: o for o in brushes.objects}
        self.assertEqual(sorted(by_name), ["1", "rock", "rock.001"])
        self.assertWorld(by_name["rock"], ROCK_A)
        self.assertWorld(by_name["rock.001"], ROCK_B)
        self.assertWorld(by_name["1"], LEVEL_BRUSH)  # %level%/Brush/1.cgf from the level's own folder

    def test_vegetation_is_imported_but_excluded(self):
        self.run_import(mode='OBJECTS')
        self.assertEqual(len(bpy.data.collections["Vegetation"].objects), 3)
        self.assertTrue(self.layer("Vegetation").exclude)
        self.assertFalse(self.layer("Brushes").exclude)
        self.assertTrue(self.layer("testlevel Prototypes").exclude)

    def test_collision_proxies_go_to_an_excluded_collection(self):
        self.run_import(mode='OBJECTS')
        proxies = bpy.data.collections["Collision Proxies"]
        self.assertEqual(sorted(o.name for o in proxies.objects), ["2", "2.001"])
        self.assertWorld(proxies.objects["2"], ROCK_A)
        self.assertTrue(self.layer("Collision Proxies").exclude)
        self.assertNotIn("2", bpy.data.collections["Brushes"].objects)

    def test_vegetation_can_be_left_out(self):
        self.run_import(mode='OBJECTS', vegetation=False)
        self.assertNotIn("Vegetation", bpy.data.collections)

    def test_missing_model_gets_a_placeholder_box_and_a_report_line(self):
        self.run_import(mode='OBJECTS')
        [box] = bpy.data.collections["testlevel Missing"].objects
        self.assertEqual(tuple(round(v, 4) for v in box.matrix_world.translation), (2, 3, 1))
        self.assertEqual(tuple(round(v, 4) for v in box.dimensions), (4, 6, 2))
        self.assertEqual(box.display_type, 'WIRE')
        [(name, reason)] = self.report.skipped
        self.assertEqual(name, "missing")
        self.assertIn("1 placement", reason)


class TestImportLevelInstances(LevelTestCase):
    def test_instances_mode(self):
        self.run_import(mode='INSTANCES')
        points = {o.name: len(o.data.vertices) for o in bpy.data.collections["Brushes"].objects}
        self.assertEqual(points, {"rock instances": 2, "1 instances": 1})
        proxies = {o.name: len(o.data.vertices) for o in bpy.data.collections["Collision Proxies"].objects}
        self.assertEqual(proxies, {"2 instances": 2})
        depsgraph = bpy.context.evaluated_depsgraph_get()
        self.assertEqual(sum(1 for i in depsgraph.object_instances if i.is_instance), 3)  # Vegetation and proxies are excluded

    def test_auto_uses_objects_for_a_small_level(self):
        self.run_import()
        self.assertEqual(sorted(o.type for o in bpy.data.collections["Brushes"].objects), ['MESH'] * 3)


class TestImportLevelFailures(LevelTestCase):
    def test_unsupported_terrain_version_fails_the_import(self):
        terrain = terrain_dat_bytes(brushes=["objects/rock.cgf"], records=[brush_bytes(0)])
        self.level_pak(header_bytes(version=29, chunk_size=0)[:1] + terrain[1:])
        self.assertIsNone(self.run_import())
        self.assertIn("29", self.report.error)

    def test_level_without_terrain_fails_the_import(self):
        with zipfile.ZipFile(self.pak, "w") as z:
            z.writestr("leveldata.xml", LEVELDATA)
        self.assertIsNone(self.run_import())
        self.assertIn("terrain.dat", self.report.error)


class TestLevelOperator(LevelTestCase):
    @classmethod
    def setUpClass(cls):
        addon.register()

    @classmethod
    def tearDownClass(cls):
        addon.unregister()

    def test_file_import_entry(self):
        result = bpy.ops.import_scene.cryengine_level(filepath=self.pak, mode='OBJECTS', vegetation=False,
                                                      auto_save_file=False)
        self.assertEqual(result, {'FINISHED'})
        self.assertEqual(os.path.normpath(constants.basedir), os.path.normpath(self.game))
        self.assertEqual(len(bpy.data.collections["Brushes"].objects), 3)
        self.assertNotIn("Vegetation", bpy.data.collections)


if __name__ == "__main__":
    result = unittest.main(argv=[sys.argv[0]], exit=False).result
    sys.exit(0 if result.wasSuccessful() else 1)
