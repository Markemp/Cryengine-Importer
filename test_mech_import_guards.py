import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

# Mock Blender modules so the importer can be loaded without Blender.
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

from io_cryengine_importer import Cryengine_Importer as ci
from io_cryengine_importer.import_report import ImportReport


class TestImportReportFail(unittest.TestCase):
    def test_fail_sets_error_and_summary(self):
        report = ImportReport()
        report.add_imported("something")
        report.fail("Skeleton not found")
        self.assertEqual(report.severity, 'ERROR')
        self.assertEqual(report.summary(), "Skeleton not found")


class TestImportMechSkeletonGuard(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.mech_dir = os.path.join(self.root, "Objects", "mechs", "madcatmkii")
        os.makedirs(os.path.join(self.mech_dir, "body"))
        self.cdf = os.path.join(self.mech_dir, "madcatmkii.cdf")
        open(self.cdf, "w").close()

    def tearDown(self):
        shutil.rmtree(self.root)

    def _import(self):
        return ci.import_mech(bpy_mock.context, auto_save_file=False, path=self.cdf)

    def test_missing_skeleton_usda_stops_before_touching_scene(self):
        with patch.object(ci.collections, "set_up_collections") as setup, \
             patch.object(ci.bones, "import_armature") as import_armature:
            report = self._import()
        self.assertEqual(report.severity, 'ERROR')
        self.assertIn("madcatmkii.usda", report.summary())
        self.assertIn("Cryengine Converter", report.summary())
        setup.assert_not_called()
        import_armature.assert_not_called()

    def test_skeleton_without_armature_stops_before_geometry(self):
        open(os.path.join(self.mech_dir, "body", "madcatmkii.usda"), "w").close()
        with patch.object(ci.collections, "set_up_collections"), \
             patch.object(ci.bones, "import_armature", return_value=False), \
             patch.object(ci, "import_mech_geometry") as geometry, \
             patch.object(ci, "set_viewport_shading"):
            report = self._import()
        self.assertEqual(report.severity, 'ERROR')
        self.assertIn("madcatmkii.usda", report.summary())
        geometry.assert_not_called()


if __name__ == "__main__":
    unittest.main()
