"""Blender-side tests for Illum materials (materials.py): blend layers and KCD2 clothing. Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_materials_blender.py
Fixtures: an MWO-like snow wall .mtl in a temp game folder; no game data needed.
"""

import math
import os
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_instancing_blender import rendered_middle
from io_cryengine_importer import clothing_materials, constants, materials, wardrobe
from io_cryengine_importer.import_report import ImportReport


def wall(shader="Illum", flags="%BLENDLAYER%BLENDLAYER_BLENDALONGZ"):
    """militarizedzone_wall_a_snow's concrete: a second (snow) layer in Custom, its normals in [1] Custom."""
    return ET.fromstring(f"""<Material Name="concrete" Shader="{shader}" StringGenMask="{flags}"><Textures>
  <Texture Map="Diffuse" File="objects/wall/concrete_dff.tif"/>
  <Texture Map="Bumpmap" File="objects/wall/concrete_ddn.tif"/>
  <Texture Map="Custom" File="objects/ice/snow_sdf.tif"/>
  <Texture Map="[1] Custom" File="objects/ice/snow_ddn.tif"/>
 </Textures><PublicParams BlendFactor="8" BlendFalloff="32" BlendLayer2Tiling="2"/></Material>""")


class TestMonitor(unittest.TestCase):
    """Monitor (Crysis 3 screens, MWO neon signs): the diffuse image as is, lit from within."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        constants.basedir = self.folder.name
        path = os.path.join(self.folder.name, "objects/props/chair_display.dds")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("dds")

    def tearDown(self):
        self.folder.cleanup()

    def test_the_screen_shows_its_image_with_emission_strength_one(self):
        xml = ET.fromstring("""<Material Name="display" Shader="Monitor" Diffuse="0.46,0.46,0.46" GlowAmount="2">
 <Textures><Texture Map="Diffuse" File="objects/props/chair_display.tif"/></Textures></Material>""")
        material = bpy.data.materials.new("display")
        self.assertTrue(materials._build_from_mtl(material, xml, "objects/props/chair.mtl", ".dds"))
        bsdf = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        image = bsdf.inputs['Emission Color'].links[0].from_node
        self.assertEqual("chair_display.dds", os.path.basename(image.image.filepath))
        self.assertEqual(image, bsdf.inputs['Base Color'].links[0].from_node)
        self.assertEqual(1.0, bsdf.inputs['Emission Strength'].default_value)


class TestHighlight(unittest.TestCase):
    """MWO's and Crysis 3's reflections, as Crysis 3's shaders have them (DeferredShading.cfx, CommonZPass.cfi):
    Specular x the mask x (FresnelBias + FresnelScale x (1 - facing)^5), measured on a black surface in a white world."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        constants.basedir = self.folder.name
        self.texture("spec", (0.5, 0.25, 1.0, 0.5))
        self.texture("diff", (0.0, 0.0, 0.0, 0.25))
        self.texture("grey", (0.5, 0.5, 0.5, 1.0))
        scene = bpy.context.scene
        scene.world = bpy.data.worlds.new("White")
        scene.world.use_nodes = True
        background = next(n for n in scene.world.node_tree.nodes if n.type == 'BACKGROUND')
        background.inputs[0].default_value = (1, 1, 1, 1)
        scene.render.engine = 'CYCLES'
        scene.cycles.samples = 16
        scene.view_settings.view_transform = 'Raw'
        scene.render.resolution_x = scene.render.resolution_y = 8
        scene.render.image_settings.file_format = 'OPEN_EXR'
        scene.render.filepath = os.path.join(self.folder.name, "middle.exr")

    def tearDown(self):
        self.folder.cleanup()

    def texture(self, name, linear):
        """An sRGB texture of these linear values (alpha as it is)."""
        image = bpy.data.images.new(name, 4, 4, alpha=True)
        srgb = [12.92 * v if v < 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055 for v in linear[:3]]
        image.pixels = (*srgb, linear[3]) * 16
        image.filepath_raw, image.file_format = os.path.join(self.folder.name, name + ".dds"), 'PNG'
        image.save()
        bpy.data.images.remove(image)

    def reflected(self, tilt=0, flags="", maps=(), attributes='Specular="0.4,0.4,0.4" Opacity="1"', params='FresnelBias="1" FresnelScale="1"'):
        """What the surface reflects seen tilt degrees off head-on."""
        textures = "".join(f'<Texture Map="{kind}" File="{name}.tif"/>' for kind, name in maps)
        xml = ET.fromstring(f"""<Material Name="m" Shader="Illum" StringGenMask="{flags}" Diffuse="0,0,0" Shininess="255" {attributes}>
 <Textures>{textures}</Textures><PublicParams {params}/></Material>""")
        material = bpy.data.materials.new("m")
        self.assertTrue(materials._build_from_mtl(material, xml, "m.mtl", ".dds"))
        bpy.ops.mesh.primitive_plane_add(size=1000, rotation=(math.radians(tilt), 0, 0))
        plane = bpy.context.object
        plane.data.materials.append(material)
        camera = bpy.data.objects.new("Eye", bpy.data.cameras.new("Eye"))
        camera.location.z, camera.data.angle = 10, 0.01
        bpy.context.scene.collection.objects.link(camera)
        bpy.context.scene.camera = camera
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(bpy.context.scene.render.filepath)
        red = image.pixels[(4 * 8 + 4) * 4]
        bpy.data.images.remove(image)
        bpy.data.objects.remove(plane)
        return red

    def test_head_on_it_is_specular_by_the_bias_and_grazing_adds_the_scale(self):
        shallow = (1 - math.cos(math.radians(75))) ** 5
        for bias, scale in ((1, 1), (0.15, 0.5), (0.5, 2)):
            with self.subTest(bias=bias, scale=scale):
                params = f'FresnelBias="{bias}" FresnelScale="{scale}"'
                self.assertAlmostEqual(0.4 * bias, self.reflected(params=params), delta=0.01)
                self.assertAlmostEqual(0.4 * (bias + scale * shallow), self.reflected(75, params=params), delta=0.02)

    def test_the_mask_is_the_specular_map_the_diffuse_alpha_or_made_from_the_diffuse(self):
        both = (("Diffuse", "diff"), ("Specular", "spec"))
        fresnel = 'FresnelBias="1" FresnelScale="1" '
        for name, mask, options in (
                ("map", 0.5, dict(flags="%GLOSS_MAP", maps=both)),
                ("one channel of the map", 0.25, dict(flags="%GLOSS_MAP", maps=both, params=fresnel + 'SpecMapChannelG="1"')),
                ("diffuse alpha", 0.25, dict(flags="%GLOSS_DIFFUSEALPHA", maps=both[:1])),
                ("none", 1.0, dict(maps=both[:1])),
                ("half from the diffuse", 1 - 0.5 + 0.5 * 1.5 * 0.333, dict(maps=(("Diffuse", "grey"),), params=fresnel + 'GlossFromDiffuseAmount="0.5"'))):
            with self.subTest(name):
                self.assertAlmostEqual(0.4 * mask, self.reflected(**options), delta=0.01)

    def test_cut_out_pixels_reflect_nothing(self):
        self.assertAlmostEqual(1.0, self.reflected(maps=(("Diffuse", "diff"),), attributes='Specular="0.4,0.4,0.4" Opacity="1" AlphaTest="0.5"'), delta=0.05)

    def test_sharpness_is_shininess_by_the_gloss_in_the_maps_alpha(self):
        for flags, gloss in (("%GLOSS_MAP", 1.0), ("%GLOSS_MAP%SPECULARPOW_GLOSSALPHA", 0.5)):
            xml = ET.fromstring(f"""<Material Name="m" Shader="Illum" StringGenMask="{flags}" Shininess="255"><Textures>
              <Texture Map="Specular" File="spec.tif"/></Textures><PublicParams FresnelBias="1"/></Material>""")
            material = bpy.data.materials.new("m")
            materials._build_from_mtl(material, xml, "m.mtl", ".dds")
            group = next(n for n in material.node_tree.nodes if n.type == 'GROUP' and n.node_tree.name == "CryEngine Highlight")
            self.assertEqual(gloss == 0.5, group.inputs["Gloss"].is_linked)

    def test_other_materials_keep_their_specular(self):
        xml = ET.fromstring('<Material Name="m" Shader="Illum" Shininess="255"><Textures><Texture Map="Specular" File="spec.tif"/></Textures></Material>')
        material = bpy.data.materials.new("m")
        materials._build_from_mtl(material, xml, "m.mtl", ".dds")
        self.assertIn("CryEngine Specular", [n.node_tree.name for n in material.node_tree.nodes if n.type == 'GROUP'])


class TestFrozenLayer(unittest.TestCase):
    """MWO's snowed-on FrozenLayerPGI/FrozenLayerWip: Illum without the snow, and without the glow the
    converter's preview material takes from the .mtl's Emissive."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        constants.basedir = self.folder.name

    def tearDown(self):
        self.folder.cleanup()

    def build(self, shader, attributes=""):
        xml = ET.fromstring(f"""<Material Name="concrete" Shader="{shader}" Emissive="0.13,0.13,0.13" {attributes}>
 <Textures><Texture Map="Diffuse" File="objects/ice/wall_dff.tif"/></Textures></Material>""")
        material = bpy.data.materials.new("concrete")
        material.use_nodes = True
        preview = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        preview.inputs['Emission Color'].default_value = (0.13, 0.13, 0.13, 1)
        preview.inputs['Emission Strength'].default_value = 1.0
        self.assertTrue(materials._build_from_mtl(material, xml, "objects/ice/wall.mtl", ".dds"))
        return next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')

    def test_it_shows_its_diffuse_without_a_glow(self):
        for shader in ("FrozenLayerPGI", "FrozenLayerWip"):
            with self.subTest(shader):
                bsdf = self.build(shader, 'Opacity="1"')
                self.assertTrue(bsdf.inputs['Base Color'].is_linked)
                self.assertEqual(0.0, bsdf.inputs['Emission Strength'].default_value)
                self.assertFalse(bsdf.inputs['Alpha'].is_linked)

    def test_grates_are_cut_out(self):  # ap_drill_platform.mtl's grate_a
        self.assertTrue(self.build("FrozenLayerWip", 'Opacity="1" AlphaTest="0.5"').inputs['Alpha'].is_linked)


class TestSkyModels(unittest.TestCase):
    """DistanceClouds (sky domes, distant mountains): the image as is, unlit, faded by its alpha and Opacity."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        constants.basedir = self.folder.name

    def tearDown(self):
        self.folder.cleanup()

    def build(self, params):
        xml = ET.fromstring(f"""<Material Name="clouds" Shader="Distanceclouds" Diffuse="1,0.5,0.5" Opacity="1">
 <Textures><Texture Map="Diffuse" File="objects/skyboxes/clouds.tif"/></Textures><PublicParams {params}/></Material>""")
        material = bpy.data.materials.new("clouds")
        self.assertTrue(materials._build_from_mtl(material, xml, "objects/skyboxes/clouds.mtl", ".dds"))
        return material.node_tree.nodes

    def test_it_is_unlit(self):
        nodes = self.build('Opacity="0.75"')
        self.assertEqual([], [n for n in nodes if n.type == 'BSDF_PRINCIPLED'])
        self.assertTrue(next(n for n in nodes if n.type == 'EMISSION').inputs['Color'].is_linked)
        fade = next(n for n in nodes if n.type == 'MIX_SHADER').inputs[0].links[0].from_node
        self.assertEqual(('MULTIPLY', 0.75), (fade.operation, round(fade.inputs[1].default_value, 4)))

    def test_shaded_clouds_take_their_alpha_from_their_height(self):  # River City's dome
        nodes = self.build('AlphaMultiplier="0.25" AlphaSaturation="2"')
        self.assertEqual('POWER', next(n for n in nodes if n.type == 'MIX_SHADER').inputs[0].links[0].from_node.operation)


class TestTextureAlpha(unittest.TestCase):
    """Cryengine textures' alpha is data (gloss, glow, a cut-out), never colour coverage: Blender's default
    premultiplies it, and the old Marauder's diffuse (alpha 0 everywhere) rendered black, paint and camos too."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        constants.basedir = self.folder.name
        os.makedirs(os.path.join(self.folder.name, "objects"))
        with open(os.path.join(self.folder.name, "objects", "body_dif.dds"), "w") as f:
            f.write("dds")

    def tearDown(self):
        self.folder.cleanup()

    def test_textures_are_channel_packed(self):
        tree = bpy.data.materials.new("body").node_tree
        node = materials.create_image_texture_node(tree, os.path.join(self.folder.name, "objects", "body_dif.tif"), ".dds")
        self.assertEqual("CHANNEL_PACKED", node.image.alpha_mode)


class TestWholeFirstPiece(unittest.TestCase):
    """Crysis 3's engine defaults (textures/defaults/black.dds) are so small that the split file's
    first piece (black.dds.0) holds all of it, and no .dds exists."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        constants.basedir = self.folder.name
        os.makedirs(os.path.join(self.folder.name, "textures", "defaults"))

    def tearDown(self):
        self.folder.cleanup()

    def load(self, *pieces):
        for piece in pieces:
            with open(os.path.join(self.folder.name, "textures", "defaults", piece), "w") as f:
                f.write("dds")
        tree = bpy.data.materials.new("glass").node_tree
        return os.path.basename(materials.create_image_texture_node(tree, "textures/defaults/black.dds", ".dds").image.filepath)

    def test_a_lone_first_piece_is_the_texture(self):
        self.assertEqual("black.dds.0", self.load("black.dds.0"))

    def test_not_when_the_texture_is_split_over_more(self):
        # The mips are elsewhere: the converter combines those (-ut)
        self.assertNotEqual("black.dds.0", self.load("black.dds.0", "black.dds.1"))


class TestBlendLayer(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        constants.basedir = self.folder.name
        for name in ("objects/wall/concrete_dff", "objects/wall/concrete_ddn", "objects/ice/snow_sdf", "objects/ice/snow_ddn"):
            path = os.path.join(self.folder.name, name + ".dds")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write("dds")

    def tearDown(self):
        self.folder.cleanup()

    def build(self, xml):
        material = bpy.data.materials.new("wall")
        self.assertTrue(materials._build_from_mtl(material, xml, "objects/wall/wall_snow.mtl", ".dds"))
        return material

    def images(self, material):
        return sorted(os.path.basename(n.image.filepath) for n in material.node_tree.nodes if n.type == 'TEX_IMAGE')

    def blend(self, material):
        return next((n for n in material.node_tree.nodes if n.type == 'GROUP' and n.node_tree.name == "CryEngine Blend Layer"),
                    None)

    def test_the_second_layers_maps_are_used(self):
        self.assertEqual(["concrete_ddn.dds", "concrete_dff.dds", "snow_ddn.dds", "snow_sdf.dds"], self.images(self.build(wall())))

    def test_one_shared_group_blends_by_vertex_alpha_with_the_mtls_settings(self):
        group = self.blend(self.build(wall()))
        self.assertEqual("displayOpacity", group.inputs["Mask"].links[0].from_node.attribute_name)
        self.assertEqual((8.0, 32.0, 1.0), tuple(group.inputs[k].default_value for k in ("Factor", "Falloff", "Along Z")))

    def test_without_blend_along_z_the_surfaces_facing_doesnt_count(self):
        self.assertEqual(0.0, self.blend(self.build(wall(flags="%BLENDLAYER"))).inputs["Along Z"].default_value)

    def test_the_second_layer_is_tiled(self):
        mapping = [n for n in self.build(wall()).node_tree.nodes if n.type == 'MAPPING']
        self.assertEqual([(2.0, 2.0, 2.0)], [tuple(m.inputs["Scale"].default_value) for m in mapping])

    def test_a_mechs_blend_layer_is_left_out(self):
        # The Mech shader's is a runtime damage/dirt layer, not a second surface
        material = self.build(wall(shader="Mech", flags="%BLENDLAYER"))
        self.assertIsNone(self.blend(material))
        self.assertNotIn("snow_sdf.dds", self.images(material))


class TestSurfaceColours(unittest.TestCase):
    """KCD2's recoloured textures and masked blend layers (Crysis 3's too), as their shaders have them
    (WHColorizing.cfi, shadeLib.cfi), read off a plane that glows in the material's base colour."""
    GREY, GREEN = (0.5, 0.4, 0.2), (0.1, 0.6, 0.1)

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        constants.basedir = self.folder.name

    def tearDown(self):
        self.folder.cleanup()

    def image(self, name, colour):
        image = bpy.data.images.new(name, 4, 4, alpha=True, float_buffer=True)
        image.colorspace_settings.name = 'Non-Color'
        image.pixels = (*colour, 1)[:4] * 16
        image.filepath_raw, image.file_format = os.path.join(self.folder.name, name + ".dds"), 'OPEN_EXR'
        image.save()
        bpy.data.images.remove(image)

    def colour(self, flags, params="", mask=None, spec=None, alpha=1.0, diffuse="1,1,1",
               painted=(1.0, 1.0, 1.0), socket='Base Color'):
        maps = {"Diffuse": ("wall", self.GREY), "Custom": ("moss", self.GREEN), "Opacity": ("mask", mask and (mask, 0, 0)),
                "Specular": ("spec", spec)}
        for name, colour in maps.values():
            if colour:
                self.image(name, colour)
        textures = "".join(f'<Texture Map="{slot}" File="{name}.tif"/>' for slot, (name, colour) in maps.items() if colour)
        material = bpy.data.materials.new("wall")
        self.assertTrue(materials._build_from_mtl(material, ET.fromstring(
            f'''<Material Shader="Illum" Opacity="1" Diffuse="{diffuse}" StringGenMask="{flags}"><Textures>{textures}</Textures>
            <PublicParams {params}/></Material>'''), "objects/wall.mtl", ".dds"))
        for image in bpy.data.images:  # The fixtures' colours are linear already
            image.colorspace_settings.name = 'Non-Color'
        tree = material.node_tree
        glow = tree.nodes.new('ShaderNodeEmission')
        shader = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')
        tree.links.new(shader.inputs[socket].links[0].from_socket, glow.inputs[0])
        tree.links.new(glow.outputs[0], next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL').inputs['Surface'])
        bpy.ops.mesh.primitive_plane_add(size=10)
        plane = bpy.context.object
        plane.data.attributes.new("displayOpacity", 'FLOAT', 'POINT').data.foreach_set("value", [alpha] * 4)
        plane.data.attributes.new("displayColor", 'FLOAT_COLOR', 'POINT').data.foreach_set("color", (*painted, 1.0) * 4)
        plane.data.materials.append(material)
        middle = rendered_middle(self.folder.name, (0, 0, 5), 0.1)
        bpy.data.objects.remove(plane)
        return middle

    def assertColour(self, expected, found):
        for a, b in zip(expected, found):
            self.assertAlmostEqual(a, b, delta=0.01, msg=f"{expected} {found}")

    def recoloured(self, *tint):
        return [min(max(sum(m * c for m, c in zip(row, self.GREY)), 0), 1) for row in clothing_materials.hsv_matrix(*tint)]

    def roughness(self, gloss, params='DecalFalloff="1" RockDarkeningStrength="0"', maps="", specular="0.25,0.25,0.25"):
        """The surface's roughness and IOR, with a gloss map of this value beside its normal map (None: without)."""
        for name, value in (("bump_ddna", 0.5), ("bump_ddna_gloss", gloss)):
            path = os.path.join(self.folder.name, name + ".dds")
            if os.path.isfile(path):
                os.remove(path)
            if value is not None:
                image = bpy.data.images.new(name, 4, 4)
                image.pixels = (value, value, value, 1.0) * 16
                image.filepath_raw, image.file_format = path, 'PNG'
                image.save()
        xml = ET.fromstring(f"""<Material Name="m" Shader="Illum" StringGenMask="" Diffuse="1,1,1" Opacity="1" Shininess="204" Specular="{specular}">
            <Textures><Texture Map="Bumpmap" File="bump_ddna.tif"/>{maps}</Textures><PublicParams {params}/></Material>""")
        material = bpy.data.materials.new("m")
        materials._build_from_mtl(material, xml, "m.mtl", ".dds")
        shader = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        return material, shader

    def test_kcd2s_gloss_is_the_map_beside_its_normals_by_shininess(self):
        material, shader = self.roughness(0.5)
        group = shader.inputs['Roughness'].links[0].from_node
        self.assertEqual(materials.specular_group(), group.node_tree)
        self.assertEqual((0.25, 0.25, 0.25), tuple(group.inputs[0].default_value)[:3])
        product = group.inputs[1].links[0].from_node
        self.assertEqual('MULTIPLY', product.operation)
        self.assertAlmostEqual(0.8, product.inputs[1].default_value)
        self.assertIn("bump_ddna_gloss", next(n for n in material.node_tree.nodes if n == product.inputs[0].links[0].from_node).image.filepath)

    def test_without_the_map_or_in_other_games_it_stays_as_it_was(self):
        for gloss, params in ((None, 'RockDarkeningStrength="0"'), (0.5, 'Other="0"')):
            _, shader = self.roughness(gloss, params)
            self.assertFalse(shader.inputs['Roughness'].is_linked)

    def test_colorizing_turns_the_diffuse(self):
        self.assertColour(self.recoloured(30, 0.5, 0.8), self.colour(
            "%COLORIZING", 'ColorizingHue="30" ColorizingSaturation="0.5" ColorizingBrightness="0.8"'))

    def test_a_specular_maps_green_picks_the_region_to_colour(self):
        params = 'ColorizingHue="10" ColorizingSaturation="1" ColorizingBrightness="1" ' + " ".join(
            f'MaskHue{i}="{40 * i}" MaskSaturation{i}="0.{i}" MaskBrightness{i}="0.{9 - i}"' for i in (1, 2, 3))
        for green, tint in ((0.1, (10, 1, 1)), (0.35, (40, 0.1, 0.8)), (0.6, (80, 0.2, 0.7)), (1.0, (120, 0.3, 0.6))):
            with self.subTest(green):
                self.assertColour(self.recoloured(*tint), self.colour(
                    "%COLORIZING_WITH_MASK%SPECULAR_MAP", params, spec=(0.2, green, 0.0)))

    def test_a_region_mask_reflects_only_by_its_maps_red(self):
        tint = self.colour("%COLORIZING_WITH_MASK%SPECULAR_MAP", spec=(0.2, 1.0, 0.0), socket='Specular Tint')
        self.assertColour(tint[:1] * 3, tint)  # Its green, the region's number, showed as a lime sheen

    def test_kcd2_paints_shade_on_vertices_with_a_half_as_neutral(self):
        shade, kcd2 = (0.5, 0.25, 0.1), 'RockDarkeningPrePostDetail="1"'
        self.assertColour([2 * a * b for a, b in zip(self.GREY, shade)], self.colour("%VERTCOLORS", kcd2, painted=shade))
        for flags, params in (("", kcd2), ("%VERTCOLORS%SNDUVS", kcd2), ("%VERTCOLORS", "")):  # The last: other games'
            with self.subTest(flags=flags, params=params):
                self.assertColour(self.GREY, self.colour(flags, params, painted=shade))

    def test_kcd2_decals_are_see_through_by_their_own_settings(self):
        self.GREY = (0.5, 0.4, 0.2, 0.6)  # Its alpha
        params = 'DecalAlphaMult="1.5" DecalFalloff="2" DecalDiffuseOpacity="0.5" RockDarkeningStrength="0"'
        for flags, vertex, shown in (("%DECAL", 0.5, 0.81 / 2), ("%DECAL%VERTCOLORS", 0.5, 0.2025 / 2)):  # (0.6 x 1.5)^2; with the vertex's
            with self.subTest(flags):
                self.assertColour([shown] * 3, self.colour(flags, params, alpha=vertex, socket='Alpha'))

    def blended(self, factor):
        return [a + (b - a) * factor for a, b in zip(self.GREY, self.GREEN)]

    def test_a_mask_says_where_the_second_layer_shows(self):
        params = 'BlendFactor="{}" BlendFalloff="2" BlendLayer2Tiling="1" BlendMaskTiling="1"'
        for factor, mask, alpha, shown in ((1, 0.3, 1.0, 0.36), (1, 0.6, 0.5, 0.36), (1, 0.9, 1.0, 1.0),
                                           (-1, 0.3, 1.0, 0.64), (-1, 0.9, 1.0, 0.0)):  # Negative: the mask inverted
            with self.subTest(factor=factor, mask=mask):
                self.assertColour(self.blended(shown), self.colour("%BLENDLAYER", params.format(factor), mask=mask, alpha=alpha))

    def test_kcd2_layers_without_a_mask_show_everywhere(self):
        self.assertColour(self.GREEN, self.colour("%BLENDLAYER", 'BlendFactor="1" BlendFalloff="2" BlendMaskTiling="1"'))

    def test_the_materials_colour_tints_both_layers(self):
        self.assertColour([c * 0.5 for c in self.GREEN], self.colour(
            "%BLENDLAYER", 'BlendFactor="1" BlendFalloff="2" BlendMaskTiling="1"', diffuse="0.5,0.5,0.5"))


ATLAS = "EngineAssets/Textures/MaterialAtlas/"
CLOTHING_MTL = """<Material Shader="Illum" StringGenMask="%CLOTHING_SYSTEM%NORMAL_MAP%SPECULAR_MAP"><Textures>
  <Texture Map="Diffuse" File="objects/coat/coat_diff.tif"/>
  <Texture Map="Bumpmap" File="objects/coat/coat_ddna.tif"/>
  <Texture Map="Detail" File="objects/coat/coat_id.tif"/>
 </Textures><PublicParams MacroDiffuseScale="1.47" MacroBumpScale="1.6"/>
 <FeatureSlots Slot02="BeltBase" Slot05="CoatBase" Slot07="Missing"/></Material>"""
WOOL = clothing_materials.Tint(31, 245.0, 0.1, 1.5, (0.09, 0.09, 0.09), 1.0, (30.0, 22.5), 90.0, (0.25, 0.0))
LEATHER = clothing_materials.Tint(1, 348.0, 1.54, 0.75, (0.04, 0.04, 0.04), 0.5, (10.0, 10.0), 0.0, (0.0, 0.0))


def car(flags="%DIRTLAYER%GLOSS_MAP", shader="Illum"):
    """civil_car_a_red's body: its paint is the dirt layer, Custom being the diffuse again, DirtTint the colour."""
    return ET.fromstring(f"""<Material Name="body" Shader="{shader}" StringGenMask="{flags}" Diffuse="0.5,0.5,0.5"><Textures>
  <Texture Map="Diffuse" File="objects/car/car_diff.tif"/>
  <Texture Map="Specular" File="objects/car/car_spec.tif"/>
  <Texture Map="Custom" File="objects/car/car_diff.tif"/>
 </Textures><PublicParams DirtTint="0.16,0.1,0.1" DirtStrength="1" DirtMapAlphaInfluence="0" DirtTiling="2"
  DirtGlossFactor="0.5"/></Material>""")


class TestDirtLayer(unittest.TestCase):
    """Illum's dirt layer (%DIRTLAYER; Crysis 3 paints its cars with it), the game's own maths
    (CommonZPass.cfi): diffuse = lerp(diffuse map, Custom × DirtTint, blend) × Diffuse, specular colour ×
    lerp(1, DirtGlossFactor, blend), blend = DirtStrength × lerp(1, Custom alpha, DirtMapAlphaInfluence) × (1 − vertex alpha)."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        constants.basedir = self.folder.name
        os.makedirs(os.path.join(self.folder.name, "objects", "car"))
        for name in ("car_diff", "car_spec"):
            with open(os.path.join(self.folder.name, "objects", "car", name + ".dds"), "w") as f:
                f.write("dds")

    def tearDown(self):
        self.folder.cleanup()

    def build(self, xml):
        material = bpy.data.materials.new("car")
        self.assertTrue(materials._build_from_mtl(material, xml, "objects/car/car_red.mtl", ".dds"))
        return material

    def dirt(self, material):
        return next((n for n in material.node_tree.nodes if n.type == 'GROUP' and n.node_tree.name == "CryEngine Dirt Layer"),
                    None)

    def test_one_shared_group_with_the_mtls_settings_masked_by_vertex_alpha(self):
        group = self.dirt(self.build(car()))
        self.assertEqual("displayOpacity", group.inputs["Mask"].links[0].from_node.attribute_name)
        self.assertEqual((0.16, 0.1, 0.1), tuple(round(v, 3) for v in group.inputs["Tint"].default_value[:3]))
        self.assertEqual((1.0, 0.0, 0.5), tuple(round(group.inputs[k].default_value, 3)
                                                for k in ("Strength", "Alpha Influence", "Gloss Factor")))

    def test_it_colours_the_diffuse_map_before_the_diffuse_tint_and_scales_the_specular(self):
        material = self.build(car())
        group = self.dirt(material)
        bsdf = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        tint = bsdf.inputs["Base Color"].links[0].from_node
        self.assertEqual(("MULTIPLY", group), (tint.blend_type, tint.inputs[6].links[0].from_node))
        self.assertEqual((0.5, 0.5, 0.5), tuple(tint.inputs[7].default_value[:3]))
        specular = next(n for n in material.node_tree.nodes if n.type == 'GROUP' and n.node_tree.name == materials.specular_group().name)
        scale = specular.inputs[0].links[0].from_node
        self.assertEqual((group, "Specular Scale"), (scale.inputs["Scale"].links[0].from_node, scale.inputs["Scale"].links[0].from_socket.name))

    def test_the_dirt_map_is_tiled(self):
        image = group_input = self.dirt(self.build(car())).inputs["Dirt"].links[0].from_node
        mapping = image.inputs["Vector"].links[0].from_node
        self.assertEqual((2.0, 2.0, 2.0), tuple(mapping.inputs["Scale"].default_value))

    def test_only_illum_with_the_flag(self):
        self.assertIsNone(self.dirt(self.build(car(flags="%GLOSS_MAP"))))


class TestOpacity(unittest.TestCase):
    """An Illum material with Opacity below 1 is alpha-blended in the game, alpha = diffuse alpha ×
    Opacity (CommonZPass.cfi): glass, decals, signs. Where the diffuse alpha is gloss, Opacity alone."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        constants.basedir = self.folder.name
        os.makedirs(os.path.join(self.folder.name, "objects"))
        with open(os.path.join(self.folder.name, "objects", "decal.dds"), "w") as f:
            f.write("dds")

    def tearDown(self):
        self.folder.cleanup()

    def build(self, opacity="0.85", flags="", shader="Illum", alpha_test="0"):
        xml = ET.fromstring(f'<Material Name="glass" Shader="{shader}" StringGenMask="{flags}" Opacity="{opacity}" '
                            f'AlphaTest="{alpha_test}"><Textures>'
                            '<Texture Map="Diffuse" File="objects/decal.tif"/></Textures></Material>')
        material = bpy.data.materials.new("glass")
        material.surface_render_method = 'BLENDED'  # As the USD import leaves many
        self.assertTrue(materials._build_from_mtl(material, xml, "objects/car.mtl", ".dds"))
        return material, next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')

    def test_blended_by_diffuse_alpha_times_opacity(self):
        material, bsdf = self.build()
        self.assertEqual('BLENDED', material.surface_render_method)
        times = bsdf.inputs["Alpha"].links[0].from_node
        self.assertEqual("MULTIPLY", times.operation)
        self.assertEqual(("Alpha", 0.85), (times.inputs[0].links[0].from_socket.name, round(times.inputs[1].default_value, 3)))

    def test_kcd2s_by_its_painted_alpha_too(self):  # CommonZPass.cfi: its panorama's haze fades upward
        xml = ET.fromstring('<Material Name="haze" Shader="Illum" StringGenMask="%VERTCOLORS" Opacity="0.25"><Textures/><PublicParams RockDarkeningStrength="0"/></Material>')
        material = bpy.data.materials.new("haze")
        self.assertTrue(materials._build_from_mtl(material, xml, "haze.mtl", ".dds"))
        alpha = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED').inputs['Alpha']
        times = alpha.links[0].from_node
        self.assertEqual((0.25, "displayOpacity"), (times.inputs[0].default_value, times.inputs[1].links[0].from_node.attribute_name))

    def test_opacity_alone_where_the_diffuse_alpha_is_gloss(self):
        material, bsdf = self.build(flags="%GLOSS_DIFFUSEALPHA")
        self.assertEqual((False, 0.85), (bsdf.inputs["Alpha"].is_linked, round(bsdf.inputs["Alpha"].default_value, 3)))

    def test_opaque_at_1(self):
        material, bsdf = self.build(opacity="1")
        self.assertEqual((False, 1.0), (bsdf.inputs["Alpha"].is_linked, bsdf.inputs["Alpha"].default_value))
        self.assertNotEqual('BLENDED', material.surface_render_method)


class TestVegetation(unittest.TestCase):
    """Plants (Vegetation.cfx): always cut out, their merged map's channels a reflection mask, how much light leaves
    let through and the gloss; vertex colours are for the wind."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        constants.basedir = folder.name
        for name in ("leaf_diff", "leaf_spec", "leaf_ddna", "leaf_ddna_gloss", "leaf_sss"):
            with open(os.path.join(folder.name, name + ".dds"), "w") as f:
                f.write("dds")

    def build(self, flags="%LEAVES", params='', maps=(("Diffuse", "diff"),), attributes='Opacity="1" AlphaTest="0.5"'):
        textures = "".join(f'<Texture Map="{kind}" File="leaf_{name}.tif"/>' for kind, name in maps)
        xml = ET.fromstring(f'<Material Name="leaf" Shader="Vegetation" StringGenMask="%TEMP_VEGETATION%VERTCOLORS{flags}" Diffuse="0.5,0.5,0.5" '
                            f'Specular="0.1,0.1,0.1" {attributes}><Textures>{textures}</Textures><PublicParams {params}/></Material>')
        material = bpy.data.materials.new("leaf")
        material.surface_render_method = 'BLENDED'
        self.assertTrue(materials._build_from_mtl(material, xml, "leaf.mtl", ".dds"))
        self.assertEqual([], [n.attribute_name for n in material.node_tree.nodes if n.type == 'ATTRIBUTE'])
        return material

    def node(self, material, kind):
        return next((n for n in material.node_tree.nodes if n.type == kind), None)

    def behind(self, socket):
        """The names of every image and operation a socket is fed by."""
        found = set()
        for link in socket.links:
            node = link.from_node
            found.add(os.path.basename(node.image.filepath) if node.type == 'TEX_IMAGE' else getattr(node, "operation", node.type))
            for other in node.inputs:
                found |= self.behind(other)
        return found

    def test_it_is_cut_out(self):
        material = self.build()
        self.assertEqual({"GREATER_THAN", "leaf_diff.dds"}, self.behind(self.node(material, 'BSDF_PRINCIPLED').inputs['Alpha']))
        self.assertEqual('DITHERED', material.surface_render_method)

    def test_one_without_opacity_is_never_drawn(self):  # KCD2's trees: a second canopy, for shadows
        alpha = self.node(self.build(attributes='AlphaTest="0.5"'), 'BSDF_PRINCIPLED').inputs['Alpha']
        times = alpha.links[0].from_node
        self.assertIn(0.0, [i.default_value for n in (times, *(l.from_node for i in times.inputs for l in i.links)) for i in n.inputs if not i.is_linked])

    def test_leaves_let_light_through(self):
        through = self.node(self.build(params='BackDiffuseMultiplier="0.5" BackDiffuse="1,0.5,0"'), 'BSDF_TRANSLUCENT')
        self.assertIn("leaf_diff.dds", self.behind(through.inputs['Color']))
        self.assertEqual({"GREATER_THAN", "leaf_diff.dds"}, self.behind(through.inputs['Color']) & {"GREATER_THAN", "leaf_diff.dds"})  # Where it isn't cut

    def test_as_much_as_their_map_says(self):
        merged = self.build(flags="%LEAVES%MERGED_TEXTURES", params='BackDiffuseMultiplier="1" FresnelBias="1" FresnelScale="0"',
                            maps=(("Diffuse", "diff"), ("Specular", "spec")))
        self.assertIn("leaf_spec.dds", self.behind(self.node(merged, 'BSDF_TRANSLUCENT').inputs['Color']))
        own = self.build(flags="%LEAVES%OPACITY_MAP", params='BackDiffuseMultiplier="1" TransmittanceColor="1,1,0.6"',
                         maps=(("Diffuse", "diff"), ("Opacity", "sss")))
        self.assertIn("leaf_sss.dds", self.behind(self.node(own, 'BSDF_TRANSLUCENT').inputs['Color']))

    def test_bark_does_not(self):
        self.assertIsNone(self.node(self.build(flags=""), 'BSDF_TRANSLUCENT'))

    def test_kcd2s_without_a_gloss_map_is_as_matt_as_its_shininess(self):
        rough = self.node(self.build(params='TransmittanceColor="1,1,1"', attributes='Opacity="1" AlphaTest="0.5" Shininess="51"'), 'BSDF_PRINCIPLED').inputs['Roughness']
        self.assertAlmostEqual(0.2, rough.links[0].from_node.inputs['Gloss'].default_value, places=5)

    def test_kcd2s_gloss_is_beside_its_normal_map(self):
        material = self.build(params='TransmittanceColor="1,1,1" BackDiffuseMultiplier="1"', maps=(("Diffuse", "diff"), ("Bumpmap", "ddna")))
        self.assertIn("leaf_ddna_gloss.dds", self.behind(self.node(material, 'BSDF_PRINCIPLED').inputs['Roughness']))
        self.assertTrue(self.node(material, 'BSDF_TRANSLUCENT').outputs[0].is_linked)


class TestTiling(unittest.TestCase):
    """The diffuse's TexMod is every map's (ModificatorTC.cfi's _TCModify): repeats and offsets, or from above, by the metre."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        constants.basedir = folder.name
        for name in ("rock_diff", "rock_ddn", "moss_diff"):
            with open(os.path.join(folder.name, name + ".dds"), "w") as f:
                f.write("dds")

    def build(self, mod, flags="", more=""):
        xml = ET.fromstring(f'<Material Name="rock" Shader="Illum" StringGenMask="{flags}" Opacity="1"><Textures><Texture Map="Diffuse" File="rock_diff.tif">{mod}</Texture>'
                            f'<Texture Map="Bumpmap" File="rock_ddn.tif"/>{more}</Textures></Material>')
        material = bpy.data.materials.new("rock")
        self.assertTrue(materials._build_from_mtl(material, xml, "rock.mtl", ".dds"))
        return [n for n in material.node_tree.nodes if n.type == 'TEX_IMAGE']

    def mapping(self, image):
        node = image.inputs['Vector'].links[0].from_node
        return node, [round(v, 3) for v in (*node.inputs['Scale'].default_value[:2], *node.inputs['Location'].default_value[:2])]

    def test_every_map_repeats_with_it(self):
        for image in self.build('<TexMod TileU="2" TileV="0.5" OffsetV="0.1"/>'):
            node, values = self.mapping(image)
            self.assertEqual([2, 0.5, 0, 0.4], values)  # The game's v runs down: 1 - (0.5 (1 - v) + 0.1)
            self.assertEqual("UV", node.inputs['Vector'].links[0].from_socket.name)

    def test_nothing_to_do(self):
        for mod in ("", '<TexMod TexMod_RotateType="0"/>', '<TexMod TileU="1" TileV="0"/>'):  # 0 is 1
            self.assertFalse(any(i.inputs['Vector'].is_linked for i in self.build(mod)))

    def test_from_above_by_the_metre(self):
        for image in self.build('<TexMod TexMod_TexGenType="3" TileU="0.25" TileV="0.25"/>'):
            node, values = self.mapping(image)
            self.assertEqual([0.25, 0.25, 0, 1], values)
            self.assertEqual("Position", node.inputs['Vector'].links[0].from_socket.name)

    def test_a_second_layer_repeats_within_it(self):
        images = self.build('<TexMod TileU="2" TileV="2"/>', "%BLENDLAYER", '<Texture Map="Custom" File="moss_diff.tif"/>')
        moss = next(i for i in images if "moss" in i.image.filepath)
        own = moss.inputs['Vector'].links[0].from_node
        self.assertEqual([2, 2], list(own.inputs['Vector'].links[0].from_node.inputs['Scale'].default_value[:2]))


class TestFarTrees(unittest.TestCase):
    """KCD2's distant trees (WHBillboardQuads.cfi): cards shrunk to a point, their colours saying how far each corner goes."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        constants.basedir = self.folder = folder.name

    def card(self):
        xml = ET.fromstring('<Material Name="far" Shader="Vegetation" StringGenMask="%LEAVES%BILLBOARD_ATLAS" Opacity="1" AlphaTest="0.35"><Textures/>'
                            '<VertexDeform Type="15" DividerX="200"/></Material>')
        material = bpy.data.materials.new("far")
        self.assertTrue(materials._build_from_mtl(material, xml, "far.mtl", ".dds"))
        mesh = bpy.data.meshes.new("trees")
        mesh.from_pydata([(5, 6, 7)] * 3 + [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2), (3, 4, 5)])
        mesh.materials.append(material)
        mesh.materials.append(bpy.data.materials.new("hill"))
        mesh.polygons[1].material_index = 1
        color, alpha = mesh.attributes.new("displayColor", 'FLOAT_COLOR', 'POINT'), mesh.attributes.new("displayOpacity", 'FLOAT', 'POINT')
        for i, (x, y) in enumerate(((0.45, 0.5), (0.55, 0.5), (0.55, 0.6))):
            color.data[i].color, alpha.data[i].value = (x, x, y, 1), y
        obj = bpy.data.objects.new("trees", mesh)
        materials.raise_cards([obj])
        return material, mesh

    def test_they_stand_crossed_in_the_atlas_picture(self):
        os.makedirs(os.path.join(self.folder, "EngineAssets/Textures/BillboardAtlas/Diffuse"))
        with open(os.path.join(self.folder, "EngineAssets/Textures/BillboardAtlas/Diffuse/uberlods_facing_1_diff.dds"), "w") as f:
            f.write("dds")
        material, mesh = self.card()
        self.assertTrue(any(n.type == 'TEX_IMAGE' and "uberlods_facing_1_diff" in n.image.filepath for n in material.node_tree.nodes))
        corners = sorted(tuple(round(c) for c in v.co) for v in mesh.vertices if v.co.z > 1)
        self.assertEqual(sorted([(-15, 6, 7), (25, 6, 7), (25, 6, 47), (5, -14, 7), (5, 26, 7), (5, 26, 47)]), corners)
        self.assertEqual(3, len(mesh.polygons))

    def test_without_the_atlas_they_are_left_alone(self):
        _, mesh = self.card()
        self.assertEqual((2, 6), (len(mesh.polygons), len(mesh.vertices)))


class TestDecalSurfaces(unittest.TestCase):
    """A model's own decals lie exactly on the surface under them: the game pushes them out 1 mm as it draws them (ModificatorVT.cfi)."""
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def wall(self, flags="%DECAL%VERTCOLORS", shader="Illum", textures=""):
        """A wall facing -y and, in the same place, the same wall in the material in question."""
        decal = bpy.data.materials.new("decal")
        materials._build_from_mtl(decal, ET.fromstring(f'<Material Name="decal" Shader="{shader}" StringGenMask="{flags}" Opacity="1"><Textures>{textures}</Textures></Material>'), "a.mtl", ".dds")
        mesh = bpy.data.meshes.new("wall")
        corners = [(0, 0, 0), (1, 0, 0), (1, 0, 1)]
        mesh.from_pydata(corners * 2, [], [(0, 1, 2), (3, 4, 5)])
        mesh.materials.append(bpy.data.materials.new("plaster"))
        mesh.materials.append(decal)
        mesh.polygons[1].material_index = 1
        return bpy.data.objects.new("wall", mesh)

    def depths(self, obj):
        return [round(v.co.y, 5) for v in obj.data.vertices]

    def test_they_stand_a_millimetre_out(self):
        obj = self.wall()
        materials.lift_decals([obj, bpy.data.objects.new("wall again", obj.data)])
        self.assertEqual([0, 0, 0, -0.001, -0.001, -0.001], self.depths(obj))

    def test_only_once(self):
        obj = self.wall()
        materials.lift_decals([obj])
        materials.lift_decals([obj])
        self.assertEqual(-0.001, self.depths(obj)[3])

    def test_star_citizens_too(self):
        for shader, flags in (("Illum", "%DECAL"), ("MeshDecal", "")):
            obj = self.wall(flags, shader, '<Texture Map="TexSlot1" File="a.tif"/>')
            materials.lift_decals([obj])
            self.assertEqual([0, 0, 0, -0.001, -0.001, -0.001], self.depths(obj))

    def test_other_materials_stay(self):
        for kind in ({"flags": "%VERTCOLORS"}, {"shader": "Glass"}, {"shader": "GlassPBR"}):
            obj = self.wall(**kind)
            materials.lift_decals([obj])
            self.assertEqual([0] * 6, self.depths(obj))

    def test_a_usd_import_lifts_them(self):
        obj = self.wall()
        with tempfile.TemporaryDirectory() as folder:
            usda = os.path.join(folder, "wall.usda")
            with open(usda, "w") as f:
                f.write("#usda 1.0")
            materials.rebuild_usd_materials(usda, [obj], ".dds")
        self.assertEqual(-0.001, self.depths(obj)[3])


class TestAlphaTest(TestOpacity):
    """Illum's AlphaTest throws away pixels whose diffuse alpha is below it (shadeLib.cfi:
    clip(alpha - AlphaTest)): fences, grates, wires stay opaque where they're kept."""
    def cut(self, socket):
        node = socket.links[0].from_node
        self.assertEqual("GREATER_THAN", node.operation)
        return node.inputs[0].links[0].from_socket.name, round(node.inputs[1].default_value, 3)

    def test_cut_by_diffuse_alpha(self):
        material, bsdf = self.build(opacity="1", alpha_test="0.3")
        self.assertEqual(("Alpha", 0.3), self.cut(bsdf.inputs["Alpha"]))
        self.assertNotEqual('BLENDED', material.surface_render_method)

    def test_cut_even_where_the_diffuse_alpha_is_gloss(self):
        material, bsdf = self.build(opacity="1", alpha_test="0.3", flags="%GLOSS_DIFFUSEALPHA")
        self.assertEqual(("Alpha", 0.3), self.cut(bsdf.inputs["Alpha"]))

    def test_cut_then_blended_by_opacity(self):
        material, bsdf = self.build(opacity="0.85", alpha_test="0.3")
        self.assertEqual('BLENDED', material.surface_render_method)
        times = bsdf.inputs["Alpha"].links[0].from_node
        self.assertEqual("MULTIPLY", times.operation)
        self.assertEqual(("Alpha", 0.3), self.cut(times.inputs[0]))
        self.assertEqual("MULTIPLY", times.inputs[1].links[0].from_node.operation)


class TestClothing(unittest.TestCase):
    """A KCD2 clothing-system piece: regions numbered by vertex colour or its _id map, each an atlas material."""

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        constants.basedir = self.folder.name
        for name in ("objects/coat/coat_diff", "objects/coat/coat_ddna", "objects/coat/coat_ddna_gloss", "objects/coat/coat_id"):
            self.write(name + ".dds")
        for kind, suffix in (("Diffuse", "diff"), ("Normal", "ddna"), ("Specular", "spec")):
            for layer in ("031_wool", "001_leather"):
                self.write(f"{ATLAS}{kind}/{layer}_{suffix}.dds")

    def tearDown(self):
        self.folder.cleanup()

    def write(self, name):
        path = os.path.join(self.folder.name, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("dds")

    def build(self, regions=None):
        material = bpy.data.materials.new("coat")
        xml = ET.fromstring(CLOTHING_MTL)
        materials.build_clothing(material, materials.read_material(xml, "objects/coat/coat.mtl"),
                                 clothing_materials.clothing_mtl(xml), regions or {5: WOOL, 2: LEATHER},
                                 self.folder.name, ".dds")
        return material

    def nodes(self, material, kind):
        return [n for n in material.node_tree.nodes if n.type == kind]

    def images(self, material):
        return sorted(os.path.basename(n.image.filepath) for n in self.nodes(material, 'TEX_IMAGE'))

    def test_each_region_uses_its_atlas_layer_and_the_pieces_own_maps(self):
        self.assertEqual(["001_leather_ddna.dds", "001_leather_diff.dds", "001_leather_spec.dds",
                          "031_wool_ddna.dds", "031_wool_diff.dds", "031_wool_spec.dds",
                          "coat_ddna.dds", "coat_ddna_gloss.dds", "coat_diff.dds", "coat_id.dds"], self.images(self.build()))

    def test_without_its_atlas_gloss_smoothness_is_the_features_times_an_assumed_one(self):
        # DDS-Unsplitter before 1.3.0 drops the gloss attached to each atlas _ddna
        values = {round(n.inputs[3].default_value, 4) for n in self.nodes(self.build({5: WOOL}), 'MIX') if n.data_type == 'FLOAT'}
        self.assertIn(round(WOOL.smoothness * materials.ATLAS_SMOOTHNESS, 4), values)

    def test_smoothness_is_the_features_times_its_atlas_gloss(self):
        self.write(f"{ATLAS}Normal/031_wool_ddna_gloss.dds")
        material = self.build({5: WOOL})
        gloss = next(n for n in self.nodes(material, 'TEX_IMAGE') if n.image.filepath.endswith("031_wool_ddna_gloss.dds"))
        self.assertEqual('Non-Color', gloss.image.colorspace_settings.name)
        scaled = next(link.to_node for link in material.node_tree.links if link.from_node == gloss)
        self.assertEqual(('MATH', 'MULTIPLY'), (scaled.type, scaled.operation))
        self.assertAlmostEqual(WOOL.smoothness, scaled.inputs[1].default_value, places=5)
        self.assertEqual(gloss.inputs['Vector'].links[0].from_node.type, 'MAPPING')  # tiled like the region's other maps

    def test_a_regions_atlas_is_tiled_rotated_and_offset(self):
        mappings = {tuple(round(v, 3) for v in m.inputs["Scale"].default_value): m for m in self.nodes(self.build(), 'MAPPING')}
        wool = mappings[(30.0, 22.5, 1.0)]
        self.assertAlmostEqual(math.radians(90), wool.inputs["Rotation"].default_value[2], places=5)
        self.assertEqual((0.25, 0.0), tuple(wool.inputs["Location"].default_value)[:2])
        self.assertIn((10.0, 10.0, 1.0), mappings)

    def test_its_colour_is_the_games_hsv_matrix(self):
        rows = {tuple(round(v, 4) for v in n.inputs[1].default_value) for n in self.nodes(self.build(), 'VECT_MATH')
                if n.operation == 'DOT_PRODUCT'}
        for row in clothing_materials.hsv_matrix(245.0, 0.1, 1.5) + clothing_materials.hsv_matrix(348.0, 1.54, 0.75):
            self.assertIn(tuple(round(v, 4) for v in row), rows)

    def alpha(self, material):
        bsdf = self.nodes(material, 'BSDF_PRINCIPLED')[0]
        return bsdf.inputs['Alpha']

    def test_without_alpha_tests_alpha_is_left_alone(self):
        self.assertFalse(self.alpha(self.build()).is_linked)

    def test_a_feature_alpha_test_of_one_or_more_hides_its_region(self):
        material = self.build({5: WOOL, 2: LEATHER._replace(alpha_test=2.0)})
        self.assertTrue(self.alpha(material).is_linked)
        self.assertIn(0.0, [n.inputs[3].default_value for n in self.nodes(material, 'MIX') if n.data_type == 'FLOAT'
                            and n.inputs[0].is_linked and not n.inputs[3].is_linked])

    def test_a_feature_alpha_test_below_one_cuts_out_its_atlas_alpha(self):
        material = self.build({5: WOOL._replace(alpha_test=0.35)})
        diffuse = next(n for n in self.nodes(material, 'TEX_IMAGE') if n.image.filepath.endswith("031_wool_diff.dds"))
        cut = next(link.to_node for link in material.node_tree.links if link.from_socket == diffuse.outputs['Alpha'])
        self.assertEqual(('MATH', 'GREATER_THAN'), (cut.type, cut.operation))
        self.assertAlmostEqual(0.35, cut.inputs[1].default_value, places=5)
        self.assertTrue(self.alpha(material).is_linked)

    def test_regions_are_picked_by_number(self):
        compared = sorted(n.inputs[1].default_value for n in self.nodes(self.build(), 'MATH') if n.operation == 'COMPARE')
        self.assertEqual([2.0, 5.0], compared)  # One mask per region, for all its maps

    def test_the_region_number_comes_from_vertex_colour_and_the_id_map(self):
        material = self.build()
        self.assertEqual(["displayColor"], [n.attribute_name for n in self.nodes(material, 'ATTRIBUTE')])
        self.assertEqual('Closest', next(n for n in self.nodes(material, 'TEX_IMAGE') if "coat_id" in n.image.filepath).interpolation)

    def test_without_an_id_map_only_vertex_colour_counts(self):
        material = bpy.data.materials.new("plain")
        xml = ET.fromstring(CLOTHING_MTL.replace('<Texture Map="Detail" File="objects/coat/coat_id.tif"/>', ""))
        materials.build_clothing(material, materials.read_material(xml, "objects/coat/coat.mtl"),
                                 clothing_materials.clothing_mtl(xml), {5: WOOL}, self.folder.name, ".dds")
        self.assertNotIn("coat_id.dds", self.images(material))


SNORM_FIXER = """import struct, sys
with open(sys.argv[1], "r+b") as f:
    f.seek(128)
    f.write(struct.pack("<I", 83))
"""


class TestDress(TestClothing):
    """A worn piece's clothing-system slots get its regions' materials."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.folder.name, "objects/coat/coat.mtl"), "w") as f:
            f.write(CLOTHING_MTL)
        self.mesh = bpy.data.objects.new("coat", bpy.data.meshes.new("coat"))
        own = bpy.data.materials.new("coat_mtl_coat")
        own["cryengine_mtl"] = "objects/coat/coat.mtl"
        self.mesh.data.materials.append(own)
        self.features = {"CoatBase": wardrobe.Feature("Wool", (2.0, 2.0), (0.0, 0.0), 0.0),
                         "BeltBase": wardrobe.Feature("Gone", (1.0, 1.0), (0.0, 0.0), 0.0)}
        self.report = ImportReport()

    def dress(self, command=None):
        materials.dress([self.mesh], "Coat_m01", self.features, {"Wool": WOOL}, self.folder.name, command, self.report)

    def test_slots_get_the_pieces_material(self):
        self.dress()
        material = self.mesh.data.materials[0]
        self.assertEqual("coat_mtl_coat (Coat_m01)", material.name)
        self.assertEqual("objects/coat/coat.mtl", material["cryengine_mtl"])
        self.assertIn("031_wool_diff.dds", self.images(material))

    def test_features_without_a_known_material_are_reported(self):
        self.dress()
        self.assertTrue(any("BeltBase" in w and "Missing" in w for w in self.report.warnings), self.report.warnings)

    def test_textures_blender_cant_read_go_through_dds_unsplitter(self):
        snorm = os.path.join(self.folder.name, ATLAS + "Normal/031_wool_ddna.dds")
        with open(snorm, "wb") as f:
            f.write(b"DDS " + bytes(80) + b"DX10" + bytes(40) + struct.pack("<I", 84) + bytes(16))
        fixer = os.path.join(self.folder.name, "fixer.py")
        with open(fixer, "w") as f:
            f.write(SNORM_FIXER)
        self.dress([sys.executable, fixer])
        with open(snorm, "rb") as f:
            self.assertEqual(83, struct.unpack("<I", f.read()[128:132])[0])

    def test_without_dds_unsplitter_the_report_says_where_to_get_it(self):
        snorm = os.path.join(self.folder.name, ATLAS + "Normal/031_wool_ddna.dds")
        with open(snorm, "wb") as f:
            f.write(b"DDS " + bytes(80) + b"DX10" + bytes(40) + struct.pack("<I", 84) + bytes(16))
        self.dress(None)
        self.assertTrue(any("github.com/Markemp/DDS-Unsplitter" in w for w in self.report.warnings), self.report.warnings)

    def test_other_mtls_are_left_alone(self):
        with open(os.path.join(self.folder.name, "objects/coat/coat.mtl"), "w") as f:
            f.write('<Material Shader="Illum" StringGenMask="%NORMAL_MAP"/>')
        self.dress()
        self.assertEqual("coat_mtl_coat", self.mesh.data.materials[0].name)


class TestTint(unittest.TestCase):
    """A hair colour: a copy of each material, its base colour multiplied by the colour."""

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.material = bpy.data.materials.new("hair_mtl_haircap")
        self.material.use_nodes = True
        tree = self.material.node_tree
        self.image = tree.nodes.new('ShaderNodeTexImage')
        tree.links.new(self.image.outputs['Color'], self.bsdf(self.material).inputs['Base Color'])
        self.meshes = []
        for name in ("hair", "other_hair"):
            mesh = bpy.data.objects.new(name, bpy.data.meshes.new(name))
            mesh.data.materials.append(self.material)
            self.meshes.append(mesh)

    @staticmethod
    def bsdf(material):
        return next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')

    def test_the_meshes_get_a_tinted_copy(self):
        materials.tint(self.meshes, "#14100C")
        copy = self.meshes[0].material_slots[0].material
        self.assertEqual("hair_mtl_haircap (#14100C)", copy.name)
        self.assertIs(copy, self.meshes[1].material_slots[0].material)
        mix = self.bsdf(copy).inputs['Base Color'].links[0].from_node
        self.assertEqual(('MIX', 'MULTIPLY'), (mix.type, mix.blend_type))
        self.assertEqual('TEX_IMAGE', mix.inputs[6].links[0].from_node.type)
        expected = [materials._srgb_to_linear(v / 255) for v in (0x14, 0x10, 0x0C)]
        for a, b in zip(mix.inputs[7].default_value[:3], expected):
            self.assertAlmostEqual(a, b, places=5)

    def test_the_original_is_left_alone(self):
        materials.tint(self.meshes, "#14100C")
        self.assertEqual('TEX_IMAGE', self.bsdf(self.material).inputs['Base Color'].links[0].from_node.type)

    def test_tinting_again_reuses_the_copy(self):
        materials.tint(self.meshes[:1], "#14100C")
        materials.tint(self.meshes[1:], "#14100C")
        self.assertEqual(2, len(bpy.data.materials))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
