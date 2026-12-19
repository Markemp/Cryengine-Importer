"""Blender-side tests for material sets (material_sets.py): a host's alternative .mtl files.
Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_material_sets_blender.py
Fixtures: an Atlas-like mech body .mtl and one camo in a temp game folder; no game data needed.
"""

import os
import sys
import tempfile
import unittest

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from io_cryengine_importer import constants, material_sets, materials

BODY = "Objects/mechs/atlas/body/atlas_body.mtl"
CAMO = "objects/mechs/skins/applejack_a/atlas_applejack_a.mtl"


def mech_mtl(prefix, last):
    """A mech body .mtl: its painted body, then a window (named last: the camo renames it)."""
    return f"""<Material MtlFlags="256"><SubMaterials>
 <Material Name="atlas_body" Shader="Mech" StringGenMask="%CUSTOMIZEDSKIN">
  <Textures>
   <Texture Map="Diffuse" File="{prefix}_body_dif.tif"/>
   <Texture Map="SubSurface" File="{prefix}_body_rgb.tif"/>
  </Textures>
  <PublicParams SkinColorPrimary="0,1,0" SkinColorSecondary="0,1,0" SkinColorTertiary="0,1,0"/>
 </Material>
 <Material Name="{last}" Shader="Illum"/>
</SubMaterials></Material>"""


class MaterialSetsTestCase(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        self.game = self.folder.name
        constants.basedir = self.game
        self.write(BODY, mech_mtl("objects/mechs/atlas/body/atlas", "atlas_eyes"))
        self.write(CAMO, mech_mtl("objects/mechs/skins/applejack_a/atlas_applejack_a", "atlas_window"))
        for texture in ("Objects/mechs/atlas/body/atlas_body_dif", "Objects/mechs/atlas/body/atlas_body_rgb",
                        "objects/mechs/skins/applejack_a/atlas_applejack_a_body_dif",
                        "objects/mechs/skins/applejack_a/atlas_applejack_a_body_rgb"):
            self.write(texture + ".dds", "dds")
        # As the Mech importer does: the body .mtl's materials, assigned by name, slots recorded
        built = materials.create_materials(os.path.join(self.game, BODY), self.game)
        mesh = bpy.data.meshes.new("torso")
        mesh.materials.append(built["atlas_body"])
        mesh.materials.append(built["atlas_eyes"])
        self.part = bpy.data.objects.new("torso", mesh)
        self.host = bpy.data.objects.new("atlas", bpy.data.armatures.new("atlas"))
        self.part.parent = self.host
        for obj in (self.host, self.part):
            bpy.context.scene.collection.objects.link(obj)
        material_sets.record_slots(self.part, BODY, built)
        material_sets.store(self.host, [("Applejack", {BODY: CAMO})], self.game)

    def tearDown(self):
        self.folder.cleanup()

    def write(self, name, text):
        path = os.path.join(self.game, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def slots(self):
        return [m.name for m in self.part.data.materials]


class TestMaterialSets(MaterialSetsTestCase):
    def test_a_host_lists_default_then_its_sets(self):
        self.assertEqual(["Default", "Applejack"], material_sets.names(self.host))
        self.assertEqual("Default", material_sets.current(self.host))

    def test_a_part_finds_its_host(self):
        self.assertEqual(self.host, material_sets.host_of(self.part))
        self.assertIsNone(material_sets.host_of(bpy.data.objects.new("loose", None)))

    def test_applying_a_set_swaps_the_slots_its_mtl_has(self):
        # The camo calls the window atlas_window: neither index nor name match, so the slot keeps its own
        material_sets.apply(self.host, "Applejack")
        self.assertEqual(["atlas_applejack_a_mtl_atlas_body", "atlas_body_mtl_atlas_eyes"], self.slots())
        self.assertEqual("Applejack", material_sets.current(self.host))

    def test_default_brings_back_the_models_own_materials(self):
        own = self.part.data.materials[0]
        material_sets.apply(self.host, "Applejack")
        material_sets.apply(self.host, "Default")
        self.assertIs(own, self.part.data.materials[0])

    def test_a_sets_materials_are_built_once(self):
        material_sets.apply(self.host, "Applejack")
        material_sets.apply(self.host, "Default")
        material_sets.apply(self.host, "Applejack")
        self.assertEqual(["atlas_applejack_a_mtl_atlas_body"],
                         [m.name for m in bpy.data.materials if m.name.startswith("atlas_applejack_a")])

    def test_a_camo_keeps_the_mechs_paint_colours(self):
        bpy.data.node_groups["atlas Paint"].nodes["Primary"].outputs[0].default_value = (1, 0, 0, 1)
        material_sets.apply(self.host, "Applejack")
        camo = self.part.data.materials[0]
        groups = {n.node_tree.name for n in camo.node_tree.nodes if n.type == 'GROUP'}
        self.assertIn("atlas Paint", groups)
        self.assertEqual((1, 0, 0, 1), tuple(bpy.data.node_groups["atlas Paint"].nodes["Primary"].outputs[0].default_value))
        self.assertNotIn("atlas_applejack_a Paint", bpy.data.node_groups)

    def test_the_camos_textures_are_its_own(self):
        material_sets.apply(self.host, "Applejack")
        images = {os.path.basename(n.image.filepath) for n in self.part.data.materials[0].node_tree.nodes
                  if n.type == 'TEX_IMAGE' and n.image}
        self.assertIn("atlas_applejack_a_body_dif.dds", images)

    def test_the_models_own_materials_outlive_a_set(self):
        material_sets.apply(self.host, "Applejack")
        self.assertTrue(bpy.data.materials["atlas_body_mtl_atlas_body"].use_fake_user)


class TestPaint(MaterialSetsTestCase):
    def setUp(self):
        super().setUp()
        material_sets.store_paint(self.host, "atlas Paint", [("Basic Free Red", (0x70 / 255, 0x37 / 255, 0x37 / 255)),
                                                             ("Snow", (1.0, 1.0, 1.0))])

    def zone(self, name):
        return bpy.data.node_groups["atlas Paint"].nodes[name].outputs[0].default_value

    def test_a_host_gives_its_three_paint_zones(self):
        self.assertEqual(["Primary", "Secondary", "Tertiary"], [z for z, _ in material_sets.paint_zones(self.host)])
        self.assertEqual(bpy.data.node_groups["atlas Paint"].nodes["Primary"].outputs[0], material_sets.paint_zones(self.host)[0][1])

    def test_a_host_lists_its_preset_colours(self):
        self.assertEqual(["Basic Free Red", "Snow"], material_sets.presets(self.host))

    def test_a_preset_colours_a_zone_in_linear_light(self):
        material_sets.set_paint(self.host, "Secondary", "Basic Free Red")
        for actual, expected in zip(self.zone("Secondary"), (0.162, 0.0382, 0.0382, 1.0)):
            self.assertAlmostEqual(expected, actual, places=3)
        self.assertEqual((0.0, 1.0, 0.0), tuple(self.zone("Primary"))[:3])

    def test_a_camo_keeps_a_preset(self):
        material_sets.set_paint(self.host, "Primary", "Snow")
        material_sets.apply(self.host, "Applejack")
        self.assertEqual((1.0, 1.0, 1.0), tuple(self.zone("Primary"))[:3])

    def test_a_host_without_paint_has_no_zones(self):
        other = bpy.data.objects.new("crate", None)
        self.assertEqual([], material_sets.paint_zones(other))
        self.assertEqual([], material_sets.presets(other))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
