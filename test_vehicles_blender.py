"""Blender-side tests for io_cryengine_importer/vehicle_import.py (Crysis 3 vehicles).

Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_vehicles_blender.py
"""

import os
import sys
import unittest

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_instancing_blender import BlenderTestCase, TRIANGLE  # noqa: E402

from io_cryengine_importer.import_report import ImportReport  # noqa: E402
from io_cryengine_importer.vehicle_import import import_vehicle, vehicle_sources  # noqa: E402

SCRIPT = """<Vehicle name="Buggy">
 <Parts>
  <Part name="body" class="Animated">
   <Parts>
    <Part name="monitor" class="AnimatedJoint" isHidden="1" />
    <Part name="pods" class="AnimatedJoint"><AnimatedJoint filename="objects/pods.cgf" id="idPods" /></Part>
    <Part name="wheel1" class="SubPartWheel"><SubPart filename="objects/tire.cga" geometryname="wheel" /></Part>
    <Part name="gone" class="AnimatedJoint"><AnimatedJoint filename="objects/missing.cgf" /></Part>
   </Parts>
   <Animated filename="objects/buggy.cga" />
  </Part>
 </Parts>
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


class TestImportVehicle(BlenderTestCase):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.folder.name, "objects"))
        self.script = self.write("Buggy.xml", SCRIPT)
        self.write("objects/buggy.usda", model(("body", (0, 0, 0), True), ("monitor", (0, 1, 1), True),
                                               ("wheel1", (1, 2, 0), False), ("pods", (0, 0, 1), False),
                                               ("gone", (0, 0, 2), False)))
        self.write("objects/tire.usda", model(("wheel", (5, 5, 5), True), ("damper", (0, 0, 0), True)))
        self.write("objects/pods.usda", model(("pod", (0.5, 0, 0), True)))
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
        self.assertEqual(("buggy_1", 'EMPTY'), (root.name, root.type))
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


if __name__ == "__main__":
    result = unittest.main(argv=[sys.argv[0]], exit=False).result
    sys.exit(0 if result.wasSuccessful() else 1)
