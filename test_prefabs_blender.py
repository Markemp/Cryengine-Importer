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
from test_characters_blender import BODY_JOINTS, skeleton_usda
from io_cryengine_importer import placements, prefabs, sc_entities, utilities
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
   <Object Type="Entity" Name="woodpicker" Id="{w}" EntityClass="GhostDummy" Pos="0,0,0">
    <Properties object_Model="objects/crate.cgf"/>
   </Object>
   <Object Type="Entity" Name="slot" Id="{s}" EntityClass="ItemSlot" HiddenInGame="1" Pos="0,0,0">
    <Properties object_Model="objects/crate.cgf"/>
   </Object>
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

    def test_editor_helpers_go_to_an_excluded_collection(self):
        for name in ("woodpicker", "slot"):
            self.assertEqual(bpy.data.objects[name].users_collection[0].name, "crates Hidden In Game")
        layer = bpy.context.view_layer.layer_collection.children["yard"].children["crates"]
        self.assertTrue(layer.children["crates Hidden In Game"].exclude)

    def test_report(self):
        self.assertEqual(sorted(self.report.imported), ["Light/lamp", "crate_a", "crate_b", "crate_c", "slot",
                                                        "woodpicker"])
        self.assertEqual([name for name, _ in self.report.skipped], ["ghost"])
        self.assertIn("USD not found", self.report.skipped[0][1])


HANGAR_LIBRARY = """<PrefabsLibrary Name="hangars/hangar">
 <Prefab Name="hangar" Id="{h}" Library="hangars/hangar">
  <Objects>
   <Object Type="Prefab" Name="pad_ref" Id="{r}" Pos="0,10,0" Rotate="1,0,0,0" PrefabGUID="{pad}" PrefabName="pads.LandingPad"/>
   <Object Type="EntityArchetype" Name="parked_ship" Id="{s}" Pos="0,0,5" Rotate="1,0,0,0" Prototype="{p350}" PrototypeName="Ships.ORIG_350r"/>
   <Object Type="EntityArchetype" Name="lost_ship" Id="{t}" Pos="0,0,0" Rotate="1,0,0,0" Prototype="{x}" PrototypeName="Gone.Ship"/>
   <Object Type="Prefab" Name="gone_ref" Id="{q}" Pos="0,0,0" Rotate="1,0,0,0" PrefabGUID="{gone}" PrefabName="pads.Gone"/>
  </Objects>
 </Prefab>
</PrefabsLibrary>
"""
PADS_LIBRARY = """<PrefabsLibrary Name="pads">
 <Prefab Name="LandingPad" Id="{pad}" Library="pads">
  <Objects><Object Type="Brush" Name="pad_crate" Id="{a}" Pos="1,0,0" Prefab="objects/crate.cgf"/></Objects>
 </Prefab>
</PrefabsLibrary>
"""
FAKE_CONVERTER = """
import os, shutil, sys
listfile = next(a[1:] for a in sys.argv[1:] if a.startswith("@"))
for line in open(listfile, encoding="utf-8"):
    source = line.strip()
    fixture = os.path.splitext(source)[0] + ".fixture"
    if source and os.path.isfile(fixture):
        shutil.copyfile(fixture, os.path.splitext(source)[0] + ".usda")
        print("Converted: " + source, flush=True)
"""


class TestNestedPrefabImport(BlenderTestCase):
    """A Star Citizen library whose prefab places one from another library, and one that's gone."""
    def setUp(self):
        super().setUp()
        bpy.data.collections.remove(self.collection)
        os.makedirs(os.path.join(self.folder.name, "objects"))
        os.makedirs(os.path.join(self.folder.name, "Prefabs", "hangars"))
        os.makedirs(os.path.join(self.folder.name, "Libs", "EntityArchetypes"))
        self.write("Libs/EntityArchetypes/Ships.xml", '<EntityPrototypeLibrary Name="Ships">'
                   '<EntityPrototype Name="ORIG_350r" Id="{p350}" Class="ORIG_350r"/></EntityPrototypeLibrary>')
        self.write("objects/crate.cgf", "cgf")
        self.write("objects/crate.usda", usda(("crate", (0, 0, 0))))
        self.write("Prefabs/pads.xml", PADS_LIBRARY)
        self.xml = self.write("Prefabs/hangars/hangar.xml", HANGAR_LIBRARY)
        self.report = ImportReport()

    def run_import(self, **options):
        prefabs.import_prefab_library(self.xml, self.folder.name, self.report, **options)
        bpy.context.view_layer.update()

    def test_a_referenced_prefab_comes_in_under_an_empty_for_its_reference(self):
        self.run_import()
        crate = bpy.data.objects["pad_crate"]
        self.assertEqual(("pad_ref", 'EMPTY'), (crate.parent.name, crate.parent.type))
        self.assertEqual((1, 10, 0), tuple(round(v, 4) for v in crate.matrix_world.translation))

    def test_a_reference_to_a_prefab_that_is_gone_is_reported(self):
        self.run_import()
        self.assertIn(("pads.Gone", "prefab not found"), self.report.skipped)

    def test_an_entity_archetype_places_its_dataforge_class_model(self):
        model = sc_entities.EntityModel(geometry="objects/crate.cgf", material="", tint_palette="")
        with mock.patch.object(sc_entities, "entity_model",
                               side_effect=lambda dcb, cls: model if cls == "ORIG_350r" else None):
            self.run_import(dcb=object())
        self.assertEqual((0, 0, 5), tuple(round(v, 4) for v in bpy.data.objects["parked_ship"].matrix_world.translation))
        self.assertIn(("Gone.Ship", "entity archetype not found"), self.report.skipped)

    def test_without_dataforge_archetypes_are_reported(self):
        self.run_import()
        self.assertNotIn("parked_ship", bpy.data.objects)
        self.assertIn("parked_ship", [name for name, _ in self.report.skipped])

    def test_a_big_library_comes_in_as_instances(self):
        with mock.patch.object(placements, "INSTANCES_THRESHOLD", 0):
            self.run_import()
        points = [o for o in bpy.data.collections["hangar"].objects if o.type == 'MESH']
        self.assertEqual(1, len(points))
        self.assertEqual('NODES', points[0].modifiers[0].type)
        self.assertEqual((1, 10, 0), tuple(round(v, 4) for v in points[0].data.vertices[0].co))

    def test_a_skinned_model_is_read_from_its_keepext_usda(self):
        # The converter writes a .chr's model as door.chr.usda (-keepext)
        os.replace(os.path.join(self.folder.name, "objects", "crate.usda"),
                   os.path.join(self.folder.name, "objects", "crate.chr.usda"))
        for name in ("pads.xml",):
            path = os.path.join(self.folder.name, "Prefabs", name)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace("objects/crate.cgf", "objects/crate.chr"))
        self.run_import()
        self.assertIn("pad_crate", bpy.data.objects)

    def test_a_cdf_comes_in_as_a_character(self):
        os.makedirs(os.path.join(self.folder.name, "objects", "man"))
        self.write("objects/man/man.cdf", '<CharacterDefinition><Model File="objects/man/man.chr"/></CharacterDefinition>')
        self.write("objects/man/man.chr", "chr")
        self.write("objects/man/man.chr.usda", skeleton_usda("man", BODY_JOINTS))
        self.write("Prefabs/pads.xml", PADS_LIBRARY.replace(
            "</Objects>", '<Object Type="Entity" Name="guard" Id="{m}" EntityClass="AnimObject" Pos="2,0,0">'
                          '<Properties object_Model="objects/man/man.cdf"/></Object></Objects>'))
        for instances in (0, 10_000):
            with mock.patch.object(placements, "INSTANCES_THRESHOLD", instances):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                self.run_import()
            guard = bpy.data.objects["guard"]
            self.assertEqual('ARMATURE', guard.type)
            self.assertEqual((2, 10, 0), guard.matrix_world.translation.to_tuple(4))  # Under the reference at (0, 10, 0)

    def test_an_archetype_entity_comes_in_as_its_character(self):
        # Crysis 3's soldiers: no model of their own, the archetype's Properties name it
        os.makedirs(os.path.join(self.folder.name, "objects", "man"))
        self.write("objects/man/man.cdf", '<CharacterDefinition><Model File="objects/man/man.chr"/><AttachmentList>'
                   '<Attachment Type="CA_BONE" AName="weapon" BoneName="Hips" Position="0,0,1" Rotation="1,0,0,0"/>'
                   '</AttachmentList></CharacterDefinition>')
        self.write("objects/man/man.chr", "chr")
        self.write("objects/man/man.chr.usda", skeleton_usda("man", BODY_JOINTS))
        self.write("Libs/EntityArchetypes/Characters.xml", '<EntityPrototypeLibrary Name="Characters">'
                   '<EntityPrototype Name="CELL\\Trooper" Class="Human"><Properties fileModel="objects/man/man.cdf" '
                   'equip_EquipmentPack="CELL_Trooper"/></EntityPrototype></EntityPrototypeLibrary>')
        # Its weapon: the pack's primary item, whose script names its third-person model
        os.makedirs(os.path.join(self.folder.name, "Libs", "EquipmentPacks"))
        os.makedirs(os.path.join(self.folder.name, "Scripts", "Entities", "Items"))
        self.write("Libs/EquipmentPacks/CELL_Trooper.xml", '<EquipPack name="CELL_Trooper" primary="Rifle"/>')
        self.write("Scripts/Entities/Items/Rifle.xml", '<item name="Rifle"><geometry>'
                   '<thirdperson name="objects/crate.cgf"/></geometry></item>')
        self.write("Prefabs/pads.xml", PADS_LIBRARY.replace(
            "</Objects>", '<Object Type="Entity" Name="grunt" Id="{m}" EntityClass="Human" Archetype="Characters.CELL\\Trooper" '
                          'Pos="2,0,0"/></Objects>'))
        self.run_import()
        grunt = bpy.data.objects["grunt"]
        self.assertEqual(('ARMATURE', (2, 10, 0)), (grunt.type, grunt.matrix_world.translation.to_tuple(4)))
        weapon = bpy.data.objects["weapon"]
        self.assertEqual((grunt, "Hips"), (weapon.parent, weapon.parent_bone))
        self.assertEqual((2, 10, 1), weapon.matrix_world.translation.to_tuple(4))

    def test_a_vehicle_entity_is_built_from_its_script(self):
        from test_vehicles_blender import write_vehicle
        write_vehicle(self.folder.name)
        self.write("Prefabs/pads.xml", PADS_LIBRARY.replace(
            "</Objects>", '<Object Type="Entity" Name="turret" Id="{v}" EntityClass="Buggy" Pos="2,0,0"/></Objects>'))
        self.run_import()
        turret = bpy.data.objects["turret"]
        self.assertEqual((2, 10, 0), turret.matrix_world.translation.to_tuple(4))  # Under the reference at (0, 10, 0)
        self.assertIn("pod", {o.name.split(".")[0] for o in turret.children_recursive})

    def test_its_models_are_converted_first(self):
        os.replace(os.path.join(self.folder.name, "objects", "crate.usda"),
                   os.path.join(self.folder.name, "objects", "crate.fixture"))
        script = self.write("fake_converter.py", FAKE_CONVERTER)
        self.run_import(converter=[sys.executable, script])
        self.assertIn("pad_crate", bpy.data.objects)

    def test_the_operator_converts_a_librarys_models_unless_told_not_to(self):
        import io_cryengine_importer as addon
        from io_cryengine_importer import Cryengine_Importer
        addon.register()
        self.addCleanup(addon.unregister)
        for convert in (True, False):
            with mock.patch.object(prefabs, "import_prefab_library", return_value="hangars/hangar") as run, \
                    mock.patch.object(Cryengine_Importer, "converter_command", return_value=["cgf-converter"]):
                bpy.ops.import_scene.prefab(filepath=self.xml, convert_models=convert, auto_save_file=False)
            self.assertEqual(["cgf-converter"] if convert else None, run.call_args.kwargs["converter"])


if __name__ == "__main__":
    result = unittest.main(argv=[sys.argv[0]], exit=False).result
    sys.exit(0 if result.wasSuccessful() else 1)
