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


    def test_skeleton_converted_with_keepext_is_read(self):
        # Converter 2.2 with -keepext writes <mech>.chr.usda for the skeleton.
        keepext = os.path.join(self.mech_dir, "body", "madcatmkii.chr.usda")
        open(keepext, "w").close()
        with patch.object(ci.collections, "set_up_collections"), \
             patch.object(ci.bones, "import_armature", return_value=False) as import_armature, \
             patch.object(ci, "set_viewport_shading"):
            self._import()
        self.assertEqual(import_armature.call_args.args[0], keepext)


class TestImportMechConvertsItsFolders(unittest.TestCase):
    """The whole body and cockpit folders (Geoff's choice: less thinking for the user), with -anim for clips
    and weapon recoil, before the skeleton is looked for."""
    def setUp(self):
        self.root = tempfile.mkdtemp()
        mech_dir = os.path.join(self.root, "Objects", "mechs", "adder")
        self.models = [os.path.join(mech_dir, "body", "adder.chr"), os.path.join(mech_dir, "body", "adr_arm.cga"),
                       os.path.join(mech_dir, "cockpit_standard", "adder_a_cockpit_standard.cga")]
        for path in self.models:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").close()
        self.cdf = os.path.join(mech_dir, "adder.cdf")
        open(self.cdf, "w").close()

    def tearDown(self):
        shutil.rmtree(self.root)

    def _import(self, **options):
        with patch.object(ci, "converter_command", return_value=["cgf-converter"]), \
             patch.object(ci.conversion, "convert_models") as convert, \
             patch.object(ci.bones, "import_armature") as import_armature:
            ci.import_mech(bpy_mock.context, auto_save_file=False, path=self.cdf, **options)
        return convert, import_armature

    def test_converts_the_body_and_cockpit_folders_with_their_clips(self):
        convert, _ = self._import()
        todo, basedir, command = convert.call_args.args[:3]
        self.assertEqual(todo, self.models)
        self.assertEqual(basedir, self.root)
        self.assertEqual(command, ["cgf-converter"])
        self.assertEqual(convert.call_args.kwargs["arguments"], ("-anim",))

    def test_convert_models_off_converts_nothing(self):
        convert, import_armature = self._import(convert_models=False)
        convert.assert_not_called()
        import_armature.assert_not_called()  # Still no skeleton: the import stops as before


class TestImportMechUsesItsOwnArmature(unittest.TestCase):
    """Every step gets the armature import_armature built, never the file's first armature
    (an Adder imported beside a Star Citizen ship took the ship's cooler as its rig)."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        mech_dir = os.path.join(self.root, "Objects", "mechs", "adder")
        os.makedirs(os.path.join(mech_dir, "body"))
        open(os.path.join(mech_dir, "body", "adder.usda"), "w").close()
        self.cdf = os.path.join(mech_dir, "adder.cdf")
        open(self.cdf, "w").close()

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_the_built_armature_reaches_every_step(self):
        armature = MagicMock(name="adder armature")
        steps = {name: patch.object(ci, name) for name in
                 ("import_mech_geometry", "add_objects_to_collections", "apply_loadouts", "create_IKs",
                  "set_viewport_shading")}
        with patch.object(ci.collections, "set_up_collections"), \
             patch.object(ci.bones, "import_armature", return_value=armature), \
             patch.object(ci.bones, "find_armature_in_objects", side_effect=AssertionError("looked up")), \
             patch.object(ci.animations, "apply_usd_fps"), patch.object(ci.materials, "create_materials"), \
             patch.object(ci.materials, "remove_unlinked_materials"), patch.object(ci, "CryXmlSerializer"), \
             patch.object(ci.cockpit, "find_cockpit_attachment", return_value=None), \
             patch.object(ci.mwo_paints, "camo_sets", return_value=[]), patch.object(ci.mwo_paints, "colors"), \
             patch.object(ci.material_sets, "variants", return_value=[]), \
             patch.object(ci.material_sets, "store") as store, patch.object(ci.material_sets, "store_paint"):
            mocks = {name: p.start() for name, p in steps.items()}
            try:
                report = ci.import_mech(bpy_mock.context, auto_save_file=False, path=self.cdf)
            finally:
                for p in steps.values():
                    p.stop()
        self.assertNotEqual('ERROR', report.severity, report.summary())
        self.assertIs(armature, mocks["import_mech_geometry"].call_args.kwargs["armature"])
        self.assertIs(armature, mocks["add_objects_to_collections"].call_args.args[0])
        self.assertIs(armature, mocks["create_IKs"].call_args.args[1])
        self.assertIs(armature, store.call_args.args[0])

class TestMechImporterOperator(unittest.TestCase):
    def test_saved_file_with_relative_paths_does_not_pass_relpath(self):
        # import_mech takes no relpath; passing it raised TypeError whenever the
        # .blend was saved and relative paths were enabled.
        addon = sys.modules["io_cryengine_importer"]
        op = addon.MechImporter()
        op.texture_type = 'ON'
        op.auto_save_file = False
        op.add_control_bones = True
        op.import_animations = False
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        cdf = os.path.join(root, "adder.cdf")
        open(cdf, "w").close()
        op.properties = MagicMock(filepath=cdf)
        op.as_keywords = lambda ignore: {"auto_save_file": False}
        op.report = MagicMock()
        context = MagicMock()
        context.preferences.filepaths.use_relative_paths = True
        bpy_mock.data.is_saved = True
        with patch.object(ci, "import_mech", return_value=None) as import_mech:
            op.execute(context)
        self.assertNotIn("relpath", import_mech.call_args.kwargs)


class TestImportersRequireAFile(unittest.TestCase):
    """Blender's file browser can't disable its Import button, so with nothing
    selected the operator gets '<folder>\\.cdf' (or a folder). Each importer
    must cancel before touching the scene."""
    CASES = [("MechImporter", ".cdf", "import_mech"),
             ("PrefabImporter", ".xml", "import_prefab"),
             ("AssetImporter", ".usda", "import_asset_geometry")]

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addon = sys.modules["io_cryengine_importer"]

    def tearDown(self):
        shutil.rmtree(self.root)

    def _run(self, op_name, entry, path):
        op = getattr(self.addon, op_name)()
        op.properties = MagicMock(filepath=path)
        op.report = MagicMock()
        with patch.object(ci, entry) as importer:
            result = op.execute(MagicMock())
        return result, importer, op.report

    def _check_rejected(self, path_for):
        for op_name, ext, entry in self.CASES:
            with self.subTest(op_name):
                result, importer, report = self._run(op_name, entry, path_for(ext))
                self.assertEqual(result, {'CANCELLED'})
                importer.assert_not_called()
                self.assertEqual(report.call_args.args[0], {'ERROR'})
                self.assertIn(ext, report.call_args.args[1])

    def test_nothing_selected_is_rejected(self):
        self._check_rejected(lambda ext: os.path.join(self.root, ext))

    def test_folder_is_rejected(self):
        self._check_rejected(lambda ext: self.root)

    def test_wrong_file_type_is_rejected(self):
        other = os.path.join(self.root, "notes.txt")
        open(other, "w").close()
        self._check_rejected(lambda ext: other)


class TestGetBaseDir(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.root)

    def _file(self, *parts):
        path = os.path.join(self.root, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        return path

    def test_returns_game_root_above_objects(self):
        cdf = self._file("Game", "Objects", "mechs", "adder", "adder.cdf")
        self.assertEqual(ci.get_base_dir(cdf), os.path.join(self.root, "Game"))

    def test_returns_game_root_above_prefabs(self):
        xml = self._file("Game", "Prefabs", "lib.xml")
        self.assertEqual(ci.get_base_dir(xml), os.path.join(self.root, "Game"))

    def test_returns_game_root_above_object_containers(self):
        # Star Citizen's .socpak files live under Data/ObjectContainers
        socpak = self._file("Data", "ObjectContainers", "PU", "hangar.socpak")
        self.assertEqual(ci.get_base_dir(socpak), os.path.join(self.root, "Data"))

    def test_returns_none_outside_a_game_tree(self):
        cdf = self._file("Desktop", "adder.cdf")
        self.assertIsNone(ci.get_base_dir(cdf))

    def test_import_mech_outside_a_game_tree_stops_before_touching_scene(self):
        cdf = self._file("Desktop", "adder.cdf")
        with patch.object(ci.collections, "set_up_collections") as setup:
            report = ci.import_mech(bpy_mock.context, auto_save_file=False, path=cdf)
        self.assertEqual(report.severity, 'ERROR')
        self.assertIn("Objects", report.summary())
        setup.assert_not_called()

    def test_import_prefab_outside_a_game_tree_stops(self):
        xml = self._file("Desktop", "lib.xml")
        with patch.object(ci.prefabs, "import_prefab_library") as library:
            report = ci.import_prefab(bpy_mock.context, auto_save_file=False, path=xml)
        self.assertEqual(report.severity, 'ERROR')
        self.assertIn("Prefabs", report.summary())
        library.assert_not_called()

class TestFindMechAnimations(unittest.TestCase):
    WALK = r"D:\body\adder_anim_walk_fwd.usda"
    RUN = r"D:\body\adder_anim_run_fwd.usda"

    def _find(self, pattern="", skeleton="adder"):
        with patch.object(ci.animations, "get_skeleton_name_from_cdf", return_value=skeleton), \
             patch.object(ci.animations, "discover_animation_files",
                          return_value=[self.WALK, self.RUN]) as discover:
            files = ci.find_mech_animations("adder.cdf", r"D:\body", pattern)
        return files, discover

    def test_finds_skeleton_clips_in_body_directory(self):
        files, discover = self._find()
        discover.assert_called_once_with(r"D:\body", "adder")
        self.assertEqual(files, [self.WALK, self.RUN])

    def test_filter_limits_clips(self):
        files, _ = self._find(pattern="walk")
        self.assertEqual(files, [self.WALK])

    def test_falls_back_to_mech_name_when_cdf_has_no_model(self):
        _, discover = self._find(skeleton=None)
        discover.assert_called_once_with(r"D:\body", "adder")


if __name__ == "__main__":
    unittest.main()
