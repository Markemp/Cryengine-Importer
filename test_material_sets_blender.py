"""Blender-side tests for material sets (material_sets.py): a host's alternative .mtl files.
Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_material_sets_blender.py
Fixtures: an Atlas-like mech body .mtl and one camo in a temp game folder; no game data needed.
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from io_cryengine_importer import constants, material_sets, materials, unsplitter
from io_cryengine_importer.sc_entities import TintEntry, TintPalette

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


class TestTwoMechsPaint(MaterialSetsTestCase):
    """Two Atlases, as the Mech importer leaves them: each with its own paint group."""

    def setUp(self):
        super().setUp()
        self.mechs = []
        for name in ("Atlas", "Atlas.001"):
            built = materials.create_materials(os.path.join(self.game, BODY), self.game, paint_name=f"{name} Paint")
            host = bpy.data.objects.new(name, bpy.data.armatures.new(name))
            part = bpy.data.objects.new(f"{name} torso", bpy.data.meshes.new(f"{name} torso"))
            part.data.materials.append(built["atlas_body"])
            part.parent = host
            for obj in (host, part):
                bpy.context.scene.collection.objects.link(obj)
            material_sets.record_slots(part, BODY, built)
            material_sets.store(host, [("Applejack", {BODY: CAMO})], self.game)
            material_sets.store_paint(host, f"{name} Paint", [("Basic Free Red", (0x70 / 255, 0x37 / 255, 0x37 / 255))])
            self.mechs.append((host, part))

    def groups(self, material):
        return {n.node_tree.name for n in material.node_tree.nodes if n.type == 'GROUP'}

    def primary(self, host):
        return tuple(dict(material_sets.paint_zones(host))["Primary"].default_value)

    def test_each_mech_has_its_own_paint(self):
        (first, first_part), (second, second_part) = self.mechs
        material_sets.set_paint(second, "Primary", "Basic Free Red")
        self.assertNotEqual(self.primary(first), self.primary(second))
        self.assertEqual({"Atlas.001 Paint"}, self.groups(second_part.data.materials[0]))

    def test_a_camo_on_one_mech_is_its_own(self):
        (first, first_part), (second, second_part) = self.mechs
        material_sets.apply(first, "Applejack")
        material_sets.apply(second, "Applejack")
        self.assertIsNot(first_part.data.materials[0], second_part.data.materials[0])
        self.assertEqual({"Atlas.001 Paint"}, self.groups(second_part.data.materials[0]))

    def test_default_brings_back_each_mechs_own_materials(self):
        (first, first_part), (second, second_part) = self.mechs
        own = second_part.data.materials[0]
        material_sets.apply(second, "Applejack")
        material_sets.apply(second, "Default")
        self.assertIs(own, second_part.data.materials[0])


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


ROCK_USDA = """#usda 1.0
(
    defaultPrim = "root"
    metersPerUnit = 1
    upAxis = "Z"
)

def Xform "root"
{
    def Xform "rock_node"
    {
        def Mesh "rock" (
            prepend apiSchemas = ["MaterialBindingAPI"]
        )
        {
            int[] faceVertexCounts = [3]
            int[] faceVertexIndices = [0, 1, 2]
            point3f[] points = [(0, 0, 0), (0.1, 0, 0), (0, 0.1, 0)]
            rel material:binding = </root/_materials/rock_mtl_stone>
        }
    }
    def Scope "_materials"
    {
        def Material "rock_mtl_stone"
        {
            uniform string cryengine:mtl = "Objects/rocks/rock.mtl"
            uniform int cryengine:submaterialIndex = 0
            uniform string cryengine:submaterialName = "stone"
        }
    }
}
"""


class TestVariants(unittest.TestCase):
    """Sibling .mtl variants (rock_wet.mtl beside rock.mtl) as material sets, found at import."""

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        self.game = self.folder.name
        stone = '<Material><SubMaterials><Material Name="stone" Shader="Illum"/></SubMaterials></Material>'
        for name, text in (("Objects/rocks/rock.mtl", stone), ("Objects/rocks/rock_wet.mtl", stone),
                           ("Objects/rocks/rock.usda", ROCK_USDA), ("Objects/rocks/rock.cgf", "cgf")):
            path = os.path.join(self.game, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

    def tearDown(self):
        self.folder.cleanup()

    def test_an_imported_asset_offers_its_mtls_variants(self):
        from io_cryengine_importer import Cryengine_Importer
        Cryengine_Importer.import_asset_geometry(os.path.join(self.game, "Objects", "rocks", "rock.usda"))
        rock = bpy.data.objects["rock"]
        self.assertEqual(["Default", "Wet"], material_sets.names(material_sets.host_of(rock)))
        material_sets.apply(material_sets.host_of(rock), "Wet")
        self.assertEqual("rock_wet_mtl_stone", rock.data.materials[0].name)

    def test_an_asset_without_variants_has_no_sets(self):
        os.remove(os.path.join(self.game, "Objects", "rocks", "rock_wet.mtl"))
        from io_cryengine_importer import Cryengine_Importer
        Cryengine_Importer.import_asset_geometry(os.path.join(self.game, "Objects", "rocks", "rock.usda"))
        self.assertIsNone(material_sets.host_of(bpy.data.objects["rock"]))


class TestOverrideSlots(unittest.TestCase):
    """A .cdf or prefab Material= override: its slots then come from the override .mtl, and say so,
    so material sets swap that .mtl's variants rather than the model's own .mtl's."""

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        self.game = constants.basedir = self.folder.name
        self.usda = os.path.join(self.game, "rock.usda")
        with open(self.usda, "w", encoding="utf-8") as f:
            f.write('def Material "rock_mtl_stone"\n{\n uniform string cryengine:mtl = "Objects/rock.mtl"\n'
                    ' uniform int cryengine:submaterialIndex = 1\n uniform string cryengine:submaterialName = "stone"\n}\n')
        os.makedirs(os.path.join(self.game, "Objects"))
        with open(os.path.join(self.game, "Objects", "rock_preview.mtl"), "w", encoding="utf-8") as f:
            f.write('<Material><SubMaterials><Material Name="moss" Shader="Illum"/><Material Name="stone" Shader="Illum"/>'
                    '</SubMaterials></Material>')
        mesh = bpy.data.meshes.new("rock")
        mesh.materials.append(bpy.data.materials.new("rock_mtl_stone"))
        mesh.materials.append(bpy.data.materials.new("untagged"))
        self.rock = bpy.data.objects.new("rock", mesh)
        self.rock["cryengine_slots"] = [{"mtl": "Objects/rock.mtl", "index": 1, "name": "stone"}, {}]

    def tearDown(self):
        self.folder.cleanup()

    def test_overridden_slots_record_the_override_mtl_game_relative(self):
        override = os.path.join(self.game, "Objects", "rock_preview.mtl")
        self.assertTrue(materials.apply_mtl_override(self.usda, [self.rock], override, ".dds"))
        self.assertEqual("rock_preview_mtl_stone", self.rock.data.materials[0].name)
        self.assertEqual([{"mtl": "Objects/rock_preview.mtl", "index": 1, "name": "stone"}, {}],
                         [dict(s) for s in self.rock["cryengine_slots"]])

    def test_an_overrides_split_textures_are_combined(self):
        # The converter combines (-ut) only the textures of the model's own .mtl (Crysis 3's SCAR: the
        # weapon .cdf's override names scar_cell_tp, split into .dds.0-.6 with no .dds)
        with open(os.path.join(self.game, "Objects", "rock_preview.mtl"), "w", encoding="utf-8") as f:
            f.write('<Material><SubMaterials><Material Name="moss" Shader="Illum"/><Material Name="stone" Shader="Illum">'
                    '<Textures><Texture Map="Diffuse" File="Objects/stone_diff.tif"/></Textures></Material>'
                    '</SubMaterials></Material>')
        for piece in (".0", ".1"):
            with open(os.path.join(self.game, "Objects", "stone_diff.dds" + piece), "wb") as f:
                f.write(bytes(10))
        override = os.path.join(self.game, "Objects", "rock_preview.mtl")
        with mock.patch.object(materials, "unsplitter_command", return_value=["unsplitter"]), \
                mock.patch.object(unsplitter, "run", return_value=[]) as run:
            materials.apply_mtl_override(self.usda, [self.rock], override, ".dds")
        run.assert_called_once_with(["unsplitter"], [os.path.join(self.game, "Objects", "stone_diff.dds")])

    def test_an_override_fills_the_slots_of_a_model_whose_own_mtl_is_missing(self):
        # MWO's rivercity_blocks_nuclearplant_01 names a .mtl that isn't there, so the converter wrote
        # placeholders (material<i>, an index, no cryengine:mtl); the level's Material= is the real one.
        with open(self.usda, "w", encoding="utf-8") as f:
            f.write('def Material "material0"\n{\n uniform int cryengine:submaterialIndex = 0\n'
                    ' uniform string cryengine:submaterialName = "material0"\n}\n'
                    'def Material "material1"\n{\n uniform int cryengine:submaterialIndex = 1\n'
                    ' uniform string cryengine:submaterialName = "material1"\n}\n')
        mesh = bpy.data.meshes.new("plant")
        for name in ("material1", "material0"):
            mesh.materials.append(bpy.data.materials.new(name))
        plant = bpy.data.objects.new("plant", mesh)
        override = os.path.join(self.game, "Objects", "rock_preview.mtl")
        self.assertTrue(materials.apply_mtl_override(self.usda, [plant], override, ".dds"))
        self.assertEqual(["rock_preview_mtl_stone", "rock_preview_mtl_moss"], [m.name for m in plant.data.materials])


SHIP = "Objects/Spaceships/Ships/AEGS/Gladius/AEGS_Gladius.mtl"
SHIP_CAMO = "Objects/Spaceships/Ships/AEGS/Gladius/aegs_gladius_camo_fw21.mtl"


def ship_mtl(palette):
    return f"""<Material MtlFlags="256" DefaultPalette="Libs/Foundry/Records/TintPalettes/{palette}"><SubMaterials>
 <Material Name="primary_hardsurface" Shader="HardSurface" StringGenMask="%VERTCOLORS">
  <MatLayers><Layer Name="Primary" Path="Materials/layers/painted_base.mtl" TintColor="1,1,1" UVTiling="1" PaletteTint="1"/></MatLayers>
 </Material>
</SubMaterials></Material>"""


def palette(name, red):
    entry = TintEntry((red, 0.0, 0.0), (0.2, 0.2, 0.2), 0.5)
    return TintPalette(name, (entry, entry, entry), (0.5, 0.5, 0.5))


class TestShipPaint(unittest.TestCase):
    """A Star Citizen ship's paints: a palette each, sometimes their own .mtl."""

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        self.game = constants.basedir = self.folder.name
        for name, text in ((SHIP, ship_mtl("aegs_gladius")), (SHIP_CAMO, ship_mtl("fleetweek_level2_camo")),
                           ("Materials/layers/painted_base.mtl", '<Material Shader="Layer"/>')):
            path = os.path.join(self.game, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        # As the ship import does: the hull's material from its .mtl, its slots recorded, its palette filled
        self.own = bpy.data.materials.new(materials.blender_material_name(SHIP, "primary_hardsurface"))
        root = materials._read_mtl(os.path.join(self.game, SHIP))
        materials._build_from_mtl(self.own, materials.find_submaterial(root, 0, "primary_hardsurface"), SHIP, ".dds")
        materials.set_sc_palette(materials.sc_palette_group("aegs_gladius"), palette("aegs_gladius", 0.3), 0.25)
        mesh = bpy.data.meshes.new("hull")
        mesh.materials.append(self.own)
        self.hull = bpy.data.objects.new("hull", mesh)
        self.hull["cryengine_slots"] = [{"mtl": SHIP, "index": 0, "name": "primary_hardsurface"}]
        self.ship = bpy.data.objects.new("AEGS_Gladius", bpy.data.armatures.new("AEGS_Gladius"))
        self.hull.parent = self.ship
        material_sets.store(self.ship, [("Valiant", {SHIP: SHIP}, palette("aegs_gladius", 0.9), 0.5),
                                        ("FW White Camo", {SHIP: SHIP}, palette("fleetweek_level2_camo", 1.0), 0.0),
                                        ("FW Camo", {SHIP: SHIP_CAMO}, palette("fleetweek_level2_camo", 1.0), 0.0)],
                            self.game)

    def tearDown(self):
        self.folder.cleanup()

    def palette_of(self, material):
        return next(n.node_tree.name for n in material.node_tree.nodes
                    if n.type == 'GROUP' and n.node_tree.name.startswith("SC Palette"))

    def test_a_paint_points_the_hull_at_its_palette(self):
        material_sets.apply(self.ship, "FW White Camo")
        material = self.hull.data.materials[0]
        self.assertEqual("SC Palette fleetweek_level2_camo", self.palette_of(material))
        tint = bpy.data.node_groups["SC Palette fleetweek_level2_camo"].nodes["Tint A"].outputs[0].default_value
        self.assertAlmostEqual(1.0, tint[0])
        self.assertEqual("SC Palette aegs_gladius", self.palette_of(self.own))  # untouched, for other ships

    def test_default_brings_back_the_hulls_own_material(self):
        material_sets.apply(self.ship, "FW White Camo")
        material_sets.apply(self.ship, "Default")
        self.assertIs(self.own, self.hull.data.materials[0])

    def test_a_paint_may_swap_the_mtl_too(self):
        material_sets.apply(self.ship, "FW Camo")
        material = self.hull.data.materials[0]
        self.assertEqual(SHIP_CAMO, material["cryengine_mtl"])
        self.assertEqual("SC Palette fleetweek_level2_camo", self.palette_of(material))

    def test_slots_no_set_swaps_are_left_alone(self):
        # An item on the ship: its .mtl isn't the hull's, so a paint doesn't touch it
        gats = os.path.join(self.game, "Objects/Spaceships/Weapons/gats.mtl")
        os.makedirs(os.path.dirname(gats))
        with open(gats, "w", encoding="utf-8") as f:
            f.write('<Material MtlFlags="256"><SubMaterials><Material Name="gun" Shader="Illum"/></SubMaterials></Material>')
        mine = bpy.data.materials.new("my own")
        gun = bpy.data.objects.new("gun", bpy.data.meshes.new("gun"))
        gun.data.materials.append(mine)
        gun["cryengine_slots"] = [{"mtl": "Objects/Spaceships/Weapons/gats.mtl", "index": 0, "name": "gun"}]
        gun.parent = self.ship
        material_sets.apply(self.ship, "FW White Camo")
        material_sets.apply(self.ship, "Default")
        self.assertIs(mine, gun.data.materials[0])

    def test_a_host_shows_its_title(self):
        self.assertEqual("AEGS_Gladius", material_sets.title(self.ship))
        material_sets.store(self.ship, [], self.game, title="Gladius")
        self.assertEqual("Gladius", material_sets.title(self.ship))

    def test_a_palette_already_in_the_file_is_left_as_it_is(self):
        # Valiant names the ship's own palette: other ships may wear it, so its colours and wear stay
        material_sets.apply(self.ship, "Valiant")
        nodes = bpy.data.node_groups["SC Palette aegs_gladius"].nodes
        self.assertAlmostEqual(0.25, nodes["Wear"].outputs[0].default_value)
        self.assertAlmostEqual(materials._srgb_to_linear(0.3), nodes["Tint A"].outputs[0].default_value[0], places=5)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
