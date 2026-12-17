"""Blender-side tests for io_cryengine_importer/instancing.py.

Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_instancing_blender.py
Fixtures are tiny .usda files written to a temp folder; no game data needed.
"""
import os
import sys
import tempfile
import unittest

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from io_cryengine_importer.instancing import load_prototype

TRIANGLE = """
        def Mesh "{name}"
        {{
            int[] faceVertexCounts = [3]
            int[] faceVertexIndices = [0, 1, 2]
            point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
        }}"""


def usda(*parts):
    """A model like the converter writes: root Xform, one Xform per node holding its mesh.
    parts: (name, (x, y, z) node translation)."""
    nodes = "".join(f"""
    def Xform "{name}_node"
    {{
        double3 xformOp:translate = {offset}
        uniform token[] xformOpOrder = ["xformOp:translate"]{TRIANGLE.format(name=name)}
    }}""" for name, offset in parts)
    return f'#usda 1.0\n(\n    defaultPrim = "root"\n    metersPerUnit = 1\n    upAxis = "Z"\n)\n\ndef Xform "root"\n{{{nodes}\n}}\n'


class BlenderTestCase(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        self.collection = bpy.data.collections.new("Prototypes")
        bpy.context.scene.collection.children.link(self.collection)

    def tearDown(self):
        self.folder.cleanup()

    def write(self, name, text):
        path = os.path.join(self.folder.name, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path


class TestLoadPrototype(BlenderTestCase):
    def test_imports_once_per_path(self):
        path = self.write("rock.usda", usda(("rock", (5, 0, 0))))
        cache = {}
        first = load_prototype(path, self.collection, cache)
        meshes = len(bpy.data.meshes)
        second = load_prototype(path, self.collection, cache)
        self.assertIs(first, second)
        self.assertEqual(len(bpy.data.meshes), meshes)
        self.assertEqual(meshes, 1)

    def test_prototype_lives_only_in_the_given_collection(self):
        path = self.write("rock.usda", usda(("rock", (5, 0, 0))))
        prototype = load_prototype(path, self.collection, {})
        self.assertEqual([c.name for c in prototype.users_collection], ["Prototypes"])

    def test_usd_hierarchy_empties_are_removed(self):
        path = self.write("rock.usda", usda(("rock", (5, 0, 0))))
        load_prototype(path, self.collection, {})
        self.assertEqual([o.type for o in bpy.data.objects], ["MESH"])

    def test_missing_file_is_none_and_remembered(self):
        cache = {}
        missing = os.path.join(self.folder.name, "missing.usda")
        self.assertIsNone(load_prototype(missing, self.collection, cache))
        self.assertIn(missing, cache)


if __name__ == "__main__":
    result = unittest.main(argv=[sys.argv[0]], exit=False).result
    sys.exit(0 if result.wasSuccessful() else 1)
