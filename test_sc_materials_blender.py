"""Blender-side tests for Star Citizen HardSurface materials (materials.py).

Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_sc_materials_blender.py
Fixtures: text .mtl files and placeholder .dds files in a temp game folder; no game data needed.
"""
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from io_cryengine_importer import constants, materials
from io_cryengine_importer.sc_entities import TintEntry, TintPalette

SHIP_MTL = """<Material MtlFlags="256" DefaultPalette="Libs/Foundry/Records/TintPalettes/brand/aegs/Gladius/aegs_gladius_default">
 <SubMaterials>
  <Material Name="primary_hardsurface" Shader="HardSurface" StringGenMask="%VERTCOLORS%WEAR_LAYER">
   <MatLayers>
    <Layer Name="Primary" Path="Materials/layers/painted_base.mtl" TintColor="0.75,0.75,0.75" GlossMult="1" UVTiling="1" PaletteTint="1"/>
    <Layer Name="Wear" Path="Materials/layers/painted_wear.mtl" TintColor="0.6,0.5,0.5" GlossMult="0.64" UVTiling="1" PaletteTint="0"/>
   </MatLayers>
   <PublicParams WearBlendBase="0"/>
  </Material>
  <Material Name="metal_steel" Shader="HardSurface" StringGenMask="%VERTCOLORS">
   <MatLayers>
    <Layer Name="Primary" Path="Materials/layers/steel.mtl" TintColor="1,1,1" UVTiling="2" PaletteTint="0"/>
   </MatLayers>
  </Material>
  <Material Name="glass_ext" Shader="GlassPBR" StringGenMask="%NORMAL_MAP%USE_TINT_PALETTE" Diffuse="0.82,0.55,0.25">
   <Textures><Texture Map="TexSlot2" File="Textures/glass/canopy_ddna.tif"/></Textures>
  </Material>
  <Material Name="headlight_glass" Shader="GlassPBR" StringGenMask="%NORMAL_MAP" Diffuse="0.03,0.03,0.03"/>
  <Material Name="decals" Shader="MeshDecal" StringGenMask="%DIFFUSE_MAP%VERTDATA" Diffuse="0.5,0.5,0.5">
   <Textures><Texture Map="TexSlot1" File="Textures/decals/text_diff.tif"/></Textures>
  </Material>
  <Material Name="pom" Shader="MeshDecal" StringGenMask="%DIFFUSE_MAP%VERTDATA" Diffuse="1,1,1">
   <Textures><Texture Map="TexSlot1" File="Textures/decals/lines_diff.tif"/>
    <Texture Map="TexSlot3" File="Textures/decals/lines_ddna.tif"/></Textures>
  </Material>
  <Material Name="dark_metal" Shader="LayerBlend_V2" StringGenMask="%BLEND_MAP%WEAR_DIRT_AO_VERTEX">
   <MatLayers>
    <Layer Name="BaseLayer1" Path="Materials/layers/painted_base.mtl" TintColor="0.3,0.3,0.3" UVTiling="4" PaletteTint="0"/>
    <Layer Name="BaseLayer2" Path="Materials/layers/steel.mtl" TintColor="1,1,1" UVTiling="4" PaletteTint="0"/>
    <Layer Name="WearLayer1" Path="Materials/layers/painted_wear.mtl" TintColor="1,1,1" UVTiling="4" PaletteTint="0"/>
   </MatLayers>
  </Material>
  <Material Name="outfit" Shader="LayerBlend_V2" StringGenMask="%NORMAL_MAP%BLEND_MAP%DECALS">
   <Textures><Texture Map="TexSlot9" File="Textures/decals/text_diff.tif"/></Textures>
   <MatLayers><Layer Name="BaseLayer1" Path="Materials/layers/painted_base.mtl" TintColor="0.3,0.3,0.3" UVTiling="4" PaletteTint="0"/></MatLayers>
  </Material>
  <Material Name="stencil" Shader="MeshDecal" StringGenMask="%VERTDATA%STENCIL_MAP">
   <Textures><Texture Map="TexSlot7" File="$TintPaletteDecal"/></Textures>
  </Material>
  <Material Name="strands" Shader="HairPBR" StringGenMask="%HAIR_CARDS%CARD_ID_MAP" Diffuse="1,1,1" Opacity="1">
   <Textures><Texture Map="TexSlot1" File="Textures/hair/strands_opac.tif"/>
    <Texture Map="TexSlot4" File="Textures/hair/strands_id.tif"/></Textures>
   <PublicParams BaseMelanin="0.5" BaseMelaninRedness="0" BaseMelaninVariation="0.8" BaseTintColor="1,1,1" DyeAmount="0.25" DyeColor="1,0,0" Smoothness="0.4"/>
  </Material>
  <Material Name="brow" Shader="HairPBR" StringGenMask="%HAIR_CARDS%MELANIN_MODEL" Diffuse="0.1,0.1,0.1" Opacity="1">
   <PublicParams MelaninBase="1" MelaninRedness="0" TintColor="1,1,1"/>
  </Material>
  <Material Name="scalp" Shader="HairPBR" StringGenMask="%HAIR_CAP" Diffuse="0.1,0.05,0" Opacity="1">
   <Textures><Texture Map="TexSlot1" File="Textures/hair/scalp.tif"/></Textures>
  </Material>
  <Material Name="lashes" Shader="Hair" StringGenMask="%ANISO_SPECULAR" Diffuse="0.2,0.1,0.1" Opacity="0.5" AlphaTest="1">
   <Textures><Texture Map="TexSlot1" File="Textures/hair/lashes_diff.tif"/></Textures>
   <PublicParams AlphaBlendMultiplier="1.6"/>
  </Material>
  <Material Name="other_games_hair" Shader="Hair" Diffuse="1,1,1" Opacity="1">
   <Textures><Texture Map="Diffuse" File="Textures/hair/lashes_diff.tif"/></Textures>
  </Material>
  <Material Name="skin" Shader="HumanSkin_V2" StringGenMask="%DECAL_MAP%TONE_ADJUSTMENT" Diffuse="1,1,1" Specular="0.03,0.03,0.03" Opacity="1">
   <Textures><Texture Map="TexSlot1" File="Textures/skin/face_diff.tif"/><Texture Map="TexSlot2" File="Textures/skin/face_ddna.tif"/>
    <Texture Map="TexSlot4" File="Textures/skin/face_spec.tif"/><Texture Map="TexSlot9" File="Textures/skin/paint.tif"/></Textures>
   <PublicParams SourceAverageColor="0.4,0.2,0.1" FinalSkinTone="0.2,0.1,0.1"/>
  </Material>
  <Material Name="eyeInner" Shader="Eye" StringGenMask="%NORMAL_MAP%VERTCOLORS" Diffuse="1,1,1" Opacity="1">
   <Textures><Texture Map="TexSlot1" File="Textures/eyes/eye_diff.tif"/>
    <Texture Map="TexSlot2" File="Textures/eyes/iris_ddna.tif"/><Texture Map="TexSlot3" File="Textures/eyes/cornea_ddna.tif"/></Textures>
   <PublicParams IrisColor="0.1,0.2,0.7" CorneaSmoothness="0.95"/>
  </Material>
  <Material Name="eyeWet" Shader="Eye" StringGenMask="%EYE_SPECULAR_OVERLAY%VERTCOLORS" Diffuse="1,1,1" Opacity="1"/>
  <Material Name="eyeAO" Shader="Eye" StringGenMask="%EYE_AO_OVERLAY%VERTCOLORS" Diffuse="0,0,0" Opacity="1">
   <Textures><Texture Map="TexSlot1" File="Textures/eyes/eyeao_diff.tif"/></Textures>
  </Material>
 </SubMaterials>
</Material>"""


def layer_mtl(stem, slots=(("TexSlot1", "diff"), ("TexSlot2", "ddna"), ("TexSlot8", "blend")), diffuse="1,1,1"):
    textures = "".join(f'<Texture Map="{slot}" File="Textures/layers/{stem}_{suffix}.tif"/>' for slot, suffix in slots)
    return (f'<Material Shader="Layer" Diffuse="{diffuse}"><Textures>{textures}</Textures>'
            '<PublicParams LayerTiling="1"/></Material>')


GLADIUS_PALETTE = TintPalette("aegs_gladius_default",
                              (TintEntry((124 / 255, 134 / 255, 112 / 255), (59 / 255,) * 3, 195 / 255),
                               TintEntry((72 / 255, 76 / 255, 66 / 255), (59 / 255,) * 3, 131 / 255),
                               TintEntry((163 / 255, 135 / 255, 83 / 255), (59 / 255,) * 3, 178 / 255)),
                              (234 / 255, 195 / 255, 136 / 255))


class HardSurfaceTestCase(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        self.game = self.folder.name
        constants.basedir = self.game
        self.write("Objects/ship/ship.mtl", SHIP_MTL)
        self.write("Materials/layers/painted_base.mtl", layer_mtl("painted_base"))
        self.write("Materials/layers/painted_wear.mtl", layer_mtl("painted_wear"))
        self.write("Materials/layers/steel.mtl", layer_mtl("steel", (("TexSlot2", "ddna"), ("TexSlot6", "spec")), "0,0,0"))
        for stem in ("painted_base", "painted_wear", "steel"):
            for suffix in ("diff", "ddna", "blend", "spec"):
                self.write(f"Textures/layers/{stem}_{suffix}.dds", "dds")
        self.write("Textures/glass/canopy_ddna.dds", "dds")
        for name in ("hair/strands_opac", "hair/strands_id", "hair/scalp", "hair/lashes_diff",
                     "skin/face_diff", "skin/face_ddna", "skin/face_spec", "skin/paint", "eyes/eye_diff", "eyes/iris_ddna", "eyes/cornea_ddna", "eyes/eyeao_diff"):
            self.write(f"Textures/{name}.dds", "dds")
        for name in ("text_diff", "lines_diff", "lines_ddna"):
            self.write(f"Textures/decals/{name}.dds", "dds")

    def tearDown(self):
        self.folder.cleanup()

    def write(self, name, text):
        path = os.path.join(self.game, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def build(self, name):
        material = bpy.data.materials.new(f"ship_mtl_{name}")
        xml = next(m for m in ET.fromstring(SHIP_MTL).iter("Material") if m.get("Name") == name)
        self.assertTrue(materials._build_from_mtl(material, xml, "Objects/ship/ship.mtl", ".dds"))
        return material

    def images(self, material):
        return sorted(os.path.basename(n.image.filepath) for n in material.node_tree.nodes if n.type == 'TEX_IMAGE')

    def nodes(self, material, kind):
        return [n for n in material.node_tree.nodes if n.type == kind]


class TestHardSurface(HardSurfaceTestCase):
    def test_each_layers_maps_are_used(self):
        material = self.build("primary_hardsurface")
        self.assertEqual(["painted_base_blend.dds", "painted_base_ddna.dds", "painted_base_diff.dds",
                          "painted_wear_blend.dds", "painted_wear_ddna.dds", "painted_wear_diff.dds"],
                         self.images(material))
        self.assertEqual("Objects/ship/ship.mtl", material["cryengine_mtl"])
        self.assertEqual(1, len(self.nodes(material, 'BSDF_PRINCIPLED')))

    def test_the_wear_layer_shows_where_vertex_alpha_says(self):
        material = self.build("primary_hardsurface")
        self.assertEqual({"displayColor", "displayOpacity"},
                         {n.attribute_name for n in self.nodes(material, 'ATTRIBUTE')})

    def test_palette_tinted_materials_share_their_ships_palette_group(self):
        material = self.build("primary_hardsurface")
        [group] = [n for n in self.nodes(material, 'GROUP') if n.node_tree.name.startswith("SC Palette")]
        self.assertEqual("SC Palette aegs_gladius_default", group.node_tree.name)
        self.assertTrue(any(link.from_socket.name == "Tint A" for link in material.node_tree.links))

    def test_a_one_layer_material_without_palette_tint(self):
        material = self.build("metal_steel")
        self.assertEqual(["steel_ddna.dds", "steel_spec.dds"], self.images(material))
        self.assertFalse(any(link.from_node.type == 'GROUP' and link.from_node.node_tree.name.startswith("SC Palette")
                             and link.from_socket.name.startswith("Tint") for link in material.node_tree.links))


class TestWearBlend(unittest.TestCase):
    """The SC Wear Blend group's factor, worked out from its Math nodes."""

    def factor(self, **given):
        group = materials.sc_wear_group()
        ops = {'ADD': lambda a, b: a + b, 'SUBTRACT': lambda a, b: a - b, 'MULTIPLY': lambda a, b: a * b,
               'MINIMUM': min, 'MAXIMUM': max}

        def value(socket):
            if not socket.is_linked:
                return socket.default_value
            source = socket.links[0].from_node
            if source.type == 'GROUP_INPUT':
                return given[socket.links[0].from_socket.name]
            result = ops[source.operation](value(source.inputs[0]), value(source.inputs[1]))
            return min(max(result, 0.0), 1.0) if source.use_clamp else result
        [output] = [n for n in group.nodes if n.type == 'GROUP_OUTPUT']
        return value(output.inputs["Factor"])

    def test_a_clean_paint_shows_no_wear_even_on_a_fully_masked_edge(self):
        # The Carrack's Lunar New Year paint (Wear 0): its front and rear meshes' masks are mostly 1
        self.assertEqual(0.0, self.factor(Mask=1.0, Wear=0.0, **{"Base Height": 0.2, "Wear Height": 0.5}))

    def test_a_worn_paint_wears_through_on_masked_edges(self):
        self.assertEqual(1.0, self.factor(Mask=1.0, Wear=0.5, **{"Base Height": 0.5, "Wear Height": 0.5}))

    def test_a_worn_paint_stays_clean_off_the_edges(self):
        self.assertEqual(0.0, self.factor(Mask=0.0, Wear=0.5, **{"Base Height": 0.5, "Wear Height": 0.5}))


class TestBareMetal(HardSurfaceTestCase):
    def test_a_layer_without_a_diffuse_map_takes_its_mtls_diffuse(self):
        # The Gladius's intake fins: raw steel is black, its look is in its spec map.
        material = self.build("metal_steel")
        colors = [n.inputs[6].default_value[:3] for n in self.nodes(material, 'MIX')
                  if n.data_type == 'RGBA' and not n.inputs[6].links]
        self.assertEqual([(0.0, 0.0, 0.0)], [tuple(round(c, 5) for c in color) for color in colors])


class TestGloss(HardSurfaceTestCase):
    def test_gloss_comes_from_the_ddna_gloss_file_the_texture_combiner_writes(self):
        self.write("Textures/layers/steel_ddna_gloss.dds", "dds")
        material = self.build("metal_steel")
        self.assertEqual(["steel_ddna.dds", "steel_ddna_gloss.dds", "steel_spec.dds"], self.images(material))


class TestGlassPBR(HardSurfaceTestCase):
    def test_glass_is_see_through_tinted_by_the_palettes_glass_colour(self):
        material = self.build("glass_ext")
        [clear] = self.nodes(material, 'BSDF_TRANSPARENT')
        [link] = clear.inputs['Color'].links
        self.assertEqual(("SC Palette aegs_gladius_default", "Glass"),
                         (link.from_node.node_tree.name, link.from_socket.name))
        self.assertEqual(["canopy_ddna.dds"], self.images(material))
        self.assertEqual('BLENDED', material.surface_render_method)

    def test_glass_without_the_palette_is_tinted_by_its_diffuse(self):
        material = self.build("headlight_glass")
        [clear] = self.nodes(material, 'BSDF_TRANSPARENT')
        self.assertFalse(clear.inputs['Color'].links)
        self.assertAlmostEqual(0.03, clear.inputs['Color'].default_value[0], places=5)


class TestMeshDecal(HardSurfaceTestCase):
    def test_a_decal_is_its_diffuse_map_blended_over_by_its_alpha(self):
        material = self.build("decals")
        [bsdf] = self.nodes(material, 'BSDF_PRINCIPLED')
        [alpha] = bsdf.inputs['Alpha'].links
        self.assertEqual(("text_diff.dds", "Alpha"), (os.path.basename(alpha.from_node.image.filepath),
                                                      alpha.from_socket.name))
        self.assertEqual('BLENDED', material.surface_render_method)

    def test_a_decal_uses_its_normal_map(self):
        material = self.build("pom")
        self.assertEqual(["lines_ddna.dds", "lines_diff.dds"], self.images(material))
        [bsdf] = self.nodes(material, 'BSDF_PRINCIPLED')
        self.assertTrue(bsdf.inputs['Normal'].links)

    def test_a_decal_drawn_from_a_runtime_texture_is_invisible(self):
        material = self.build("stencil")
        self.assertEqual([], self.images(material))
        [bsdf] = self.nodes(material, 'BSDF_PRINCIPLED')
        self.assertEqual(0.0, bsdf.inputs['Alpha'].default_value)


class TestLayerBlend(HardSurfaceTestCase):
    def test_layer_blend_draws_its_first_layer_for_now(self):
        material = self.build("dark_metal")
        self.assertEqual(["painted_base_blend.dds", "painted_base_ddna.dds", "painted_base_diff.dds"],
                         self.images(material))
        self.assertEqual(1, len(self.nodes(material, 'BSDF_PRINCIPLED')))

    def test_an_outfits_decals_lie_on_their_own_uv_map(self):
        material = self.build("outfit")
        [decal] = [n for n in self.nodes(material, 'TEX_IMAGE') if n.image.name.startswith("text_diff")]
        self.assertEqual("st_decal", decal.inputs['Vector'].links[0].from_node.uv_map)
        [bsdf] = self.nodes(material, 'BSDF_PRINCIPLED')
        mix = bsdf.inputs['Base Color'].links[0].from_node
        self.assertEqual(decal.outputs['Alpha'], mix.inputs[0].links[0].from_socket)
        self.assertEqual(decal.outputs['Color'], mix.inputs[7].links[0].from_socket)


class TestHairAndEyes(HardSurfaceTestCase):
    def bsdf(self, name):
        return self.nodes(self.build(name), 'BSDF_PRINCIPLED')[0]

    def test_hair_colour_comes_from_its_melanin(self):
        black, brown, blonde = (materials.melanin_colour(m, 0.0) for m in (1.0, 0.55, 0.15))
        for darker, lighter in ((black, brown), (brown, blonde)):
            self.assertLess(sum(darker), sum(lighter))
        self.assertGreater(blonde[0], blonde[2] * 2)  # Yellowish, not grey
        red = materials.melanin_colour(0.15, 1.0)
        self.assertGreater(red[0] / red[1], blonde[0] / blonde[1])  # Redder

    def test_hair_strands_are_cut_out_by_their_opacity_maps_red(self):
        material = self.build("strands")
        bsdf = self.nodes(material, 'BSDF_PRINCIPLED')[0]
        channel = bsdf.inputs['Alpha'].links[0].from_node
        self.assertEqual('SEPARATE_COLOR', channel.type)
        self.assertIn("strands_opac", channel.inputs[0].links[0].from_node.image.filepath)
        self.assertEqual('DITHERED', material.surface_render_method)

    def test_each_strand_has_its_own_melanin(self):
        material = self.build("strands")
        self.assertTrue(any("strands_id" in f for f in self.images(material)))
        ramp = next(n for n in material.node_tree.nodes if n.type == 'VALTORGB')
        dark, light = ramp.color_ramp.elements[-1].color, ramp.color_ramp.elements[0].color
        self.assertLess(sum(dark[:3]), sum(light[:3]))

    def test_hair_without_maps_is_plain_strands_of_its_melanins_colour(self):
        bsdf = self.bsdf("brow")
        self.assertFalse(bsdf.inputs['Alpha'].links)
        self.assertEqual(1.0, bsdf.inputs['Alpha'].default_value)
        self.assertLess(max(bsdf.inputs['Base Color'].default_value[:3]), 0.02)  # Black, not the .mtl's grey

    def test_a_hair_cap_is_its_diffuse_colour_by_its_maps_alpha(self):
        bsdf = self.bsdf("scalp")
        self.assertEqual("Alpha", bsdf.inputs['Alpha'].links[0].from_socket.name)
        for got, want in zip(bsdf.inputs['Base Color'].default_value, (0.1, 0.05, 0)):
            self.assertAlmostEqual(want, got, places=4)

    def test_older_hair_is_its_diffuse_map_by_its_alpha(self):
        bsdf = self.bsdf("lashes")
        alpha = bsdf.inputs['Alpha'].links[0].from_node
        self.assertEqual('MATH', alpha.type)
        self.assertAlmostEqual(0.8, alpha.inputs[1].default_value, places=4)  # Opacity x AlphaBlendMultiplier
        self.assertEqual('MIX', bsdf.inputs['Base Color'].links[0].from_node.type)

    def test_other_games_hair_keeps_the_converters_material(self):
        xml = next(m for m in ET.fromstring(SHIP_MTL).iter("Material") if m.get("Name") == "other_games_hair")
        self.assertFalse(materials._build_from_mtl(bpy.data.materials.new("x"), xml, "Objects/ship.mtl", ".dds"))

    def test_skin_is_its_map_toned_under_its_decal(self):
        bsdf = self.bsdf("skin")
        decal = bsdf.inputs['Base Color'].links[0].from_node
        self.assertIn("paint", decal.inputs[7].links[0].from_node.image.filepath)
        self.assertEqual("Alpha", decal.inputs[0].links[0].from_socket.name)
        tone = decal.inputs[6].links[0].from_node
        for got, want in zip(tone.inputs[7].default_value, (0.5, 0.5, 1.0)):  # Final / source
            self.assertAlmostEqual(want, got, places=4)
        self.assertIn("face_diff", tone.inputs[6].links[0].from_node.image.filepath)
        self.assertTrue(bsdf.inputs['Normal'].links)

    def test_skins_shine_is_its_specular_by_the_maps_mask(self):
        tint = self.bsdf("skin").inputs['IOR'].links[0].from_node.inputs[0].links[0].from_node
        self.assertIn("face_spec", tint.inputs[6].links[0].from_node.image.filepath)
        self.assertAlmostEqual(0.03, tint.inputs[7].default_value[0], places=4)

    def test_an_eye_tints_its_iris_under_a_clear_cornea(self):
        material = self.build("eyeInner")
        bsdf = self.nodes(material, 'BSDF_PRINCIPLED')[0]
        mix = bsdf.inputs['Base Color'].links[0].from_node
        self.assertEqual("Alpha", mix.inputs[0].links[0].from_socket.name)  # The iris's mask
        self.assertEqual(1.0, bsdf.inputs['Coat Weight'].default_value)
        self.assertAlmostEqual(0.05, bsdf.inputs['Coat Roughness'].default_value, places=4)
        self.assertTrue(bsdf.inputs['Coat Normal'].links)

    def test_an_eyes_wet_edge_only_reflects(self):
        material = self.build("eyeWet")
        self.assertEqual(1, len(self.nodes(material, 'BSDF_TRANSPARENT')))
        self.assertEqual('BLENDED', material.surface_render_method)

    def test_an_eyes_shadow_is_dark_by_its_maps_alpha(self):
        material = self.build("eyeAO")
        bsdf = self.nodes(material, 'BSDF_PRINCIPLED')[0]
        self.assertEqual("Alpha", bsdf.inputs['Alpha'].links[0].from_socket.name)
        self.assertEqual((0, 0, 0), tuple(bsdf.inputs['Base Color'].default_value)[:3])
        self.assertEqual('BLENDED', material.surface_render_method)


class TestPalette(HardSurfaceTestCase):
    def test_palette_colours_are_set_in_linear(self):
        group = materials.sc_palette_group("aegs_gladius_default")
        materials.set_sc_palette(group, GLADIUS_PALETTE)
        tint_a = group.nodes["Tint A"].outputs[0].default_value
        self.assertAlmostEqual(0.2016, tint_a[0], places=3)  # sRGB 124 in linear
        self.assertAlmostEqual(195 / 255, group.nodes["Gloss A"].outputs[0].default_value, places=4)
        self.assertAlmostEqual(0.8228, group.nodes["Glass"].outputs[0].default_value[0], places=3)

    def test_the_group_is_made_once(self):
        self.assertIs(materials.sc_palette_group("p"), materials.sc_palette_group("p"))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
