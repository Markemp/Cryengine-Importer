"""Blender-side tests for the prefab importer on the shared instancing backend.

Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_prefabs_blender.py
"""
import os
import sys
import unittest
from unittest import mock

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_instancing_blender import BlenderTestCase, usda
from io_cryengine_importer import prefabs, utilities
from io_cryengine_importer.import_report import ImportReport

PREFABS = """<PrefabsLibrary Name="yard">
 <Prefab Name="crates" Id="{p1}" Library="yard">
  <Objects>
   <Object Type="Group" Name="stack" Id="{g}" Pos="10,0,0" Rotate="0.70710678,0,0,0.70710678">
    <Objects>
     <Object Type="Brush" Name="crate_a" Id="{a}" Pos="1,0,0" Prefab="objects/crate.cgf"/>
     <Object Type="Brush" Name="crate_b" Id="{b}" Pos="0,1,0" Prefab="objects/crate.cgf"/>
     <Object Type="Entity" Name="lamp" Id="{l}" EntityClass="Light" Pos="0,0,3">
      <Properties Radius="5"><Color clrDiffuse="1,0.5,0" fDiffuseMultiplier="2"/></Properties>
     </Object>
    </Objects>
   </Object>
   <Object Type="Brush" Name="crate_c" Id="{c}" Pos="0,0,7" Prefab="objects/crate.cgf"/>
   <Object Type="Brush" Name="ghost" Id="{x}" Pos="0,0,0" Prefab="objects/missing.cgf"/>
  </Objects>
 </Prefab>
</PrefabsLibrary>
"""


class TestPrefabImport(BlenderTestCase):
    def setUp(self):
        super().setUp()
        bpy.data.collections.remove(self.collection)  # The importer makes its own
        os.makedirs(os.path.join(self.folder.name, "objects"))
        self.write("objects/crate.usda", usda(("crate", (0, 0, 0))))
        xml = self.write("yard.xml", PREFABS)
        self.imports = []
        real = utilities.import_usd

        def counting(path, **options):
            self.imports.append(path)
            return real(path, **options)

        with mock.patch.object(utilities, "import_usd", counting):
            self.report = ImportReport()
            prefabs.import_prefab_library(xml, self.folder.name, self.report)
        bpy.context.view_layer.update()

    def position(self, name):
        return tuple(round(v, 4) for v in bpy.data.objects[name].matrix_world.translation)

    def test_one_import_for_three_copies(self):
        self.assertEqual(len(self.imports), 1)
        crates = [bpy.data.objects[n] for n in ("crate_a", "crate_b", "crate_c")]
        self.assertEqual(len({o.data for o in crates}), 1)

    def test_group_hierarchy_and_world_positions(self):
        self.assertEqual(bpy.data.objects["crate_a"].parent.name, "stack")
        self.assertEqual(bpy.data.objects["lamp"].parent.name, "stack")
        self.assertIsNone(bpy.data.objects["crate_c"].parent)
        self.assertEqual(self.position("stack"), (10, 0, 0))
        self.assertEqual(self.position("crate_a"), (10, 1, 0))   # Group turned a quarter about Z
        self.assertEqual(self.position("crate_b"), (9, 0, 0))
        self.assertEqual(self.position("lamp"), (10, 0, 3))
        self.assertEqual(self.position("crate_c"), (0, 0, 7))

    def test_collections(self):
        self.assertEqual(bpy.data.objects["crate_a"].users_collection[0].name, "crates")
        self.assertEqual(bpy.data.objects["lamp"].users_collection[0].name, "crates Lights")
        prototypes = [c for c in bpy.data.collections if c.name.endswith("Prototypes")]
        self.assertEqual(len(prototypes), 1)
        layer = bpy.context.view_layer.layer_collection.children["yard"].children[prototypes[0].name]
        self.assertTrue(layer.exclude)

    def test_report(self):
        self.assertEqual(sorted(self.report.imported), ["Light/lamp", "crate_a", "crate_b", "crate_c"])
        self.assertEqual([name for name, _ in self.report.skipped], ["ghost"])
        self.assertIn("USD not found", self.report.skipped[0][1])


if __name__ == "__main__":
    result = unittest.main(argv=[sys.argv[0]], exit=False).result
    sys.exit(0 if result.wasSuccessful() else 1)
