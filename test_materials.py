import os
import sys
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import MagicMock

# Mock Blender modules so we can import materials without Blender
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

from io_cryengine_importer.materials import (
    read_material, read_material_sources, placeholder_sources, MaterialSource, material_source_file, find_submaterial, is_hidden_material, override_targets, slot_sources_info, blender_material_name,
    DEFAULT_SKIN_COLOR)
import struct
import zlib
from io_cryengine_importer.utilities import (
    ui_element_name, ui_element_gfx, gfx_bitmaps, gfx_frame_rate, flipbook_grid, is_flipbook)

MECH_BODY = """
<Material Name="raven_body" Shader="Mech"
    StringGenMask="%BLENDLAYER%CUSTOMIZEDSKIN%DAMAGEGLOW%GLOSS_MAP%SPECULARPOW_GLOSSALPHA%TESSELLATION">
  <Textures>
    <Texture Map="Diffuse" File="objects/mechs/raven/body/raven_body_dif.tif"/>
    <Texture Map="Specular" File="objects/mechs/raven/body/raven_body_spc.tif"/>
    <Texture Map="Bumpmap" File="objects/mechs/raven/body/raven_body_ddn.tif"/>
    <Texture Map="SubSurface" File="objects/mechs/raven/body/raven_body_rgb.tif"/>
    <Texture Map="Custom" File="textures/mechs/defaults/mech_damage_gdf.tif"/>
    <Texture Map="Custom" File="textures/mechs/defaults/mech_damage_ddn.tif"/>
  </Textures>
  <PublicParams SkinColorPrimary="0.13609855,0.15415226,0.078056589"
      SkinColorSecondary="0.000000, 1.000000, 0.000000"
      SkinColorTertiary="0,0,1" IndirectColor="0.25,0.25,0.25"/>
</Material>
"""


class TestReadMaterial(unittest.TestCase):
    def read(self, xml):
        return read_material(ET.fromstring(xml))

    def test_a_blend_layers_factor_falloff_and_tiling(self):
        info = self.read('<Material Shader="Illum" StringGenMask="%BLENDLAYER"><PublicParams BlendFactor="8" '
                         'BlendFalloff="32" BlendLayer2Tiling="4"/></Material>')
        self.assertEqual((8.0, 32.0, 4.0, None), info.blend)
        self.assertEqual((1.0, 1.0, 1.0, None), self.read('<Material Shader="Illum"/>').blend)

    def test_a_dirt_layers_tint_strength_alpha_influence_tiling_and_gloss(self):
        info = self.read('<Material Shader="Illum" StringGenMask="%DIRTLAYER"><PublicParams DirtTint="0.5,0.25,0.125" '
                         'DirtStrength="0.9" DirtMapAlphaInfluence="0.5" DirtTiling="2" DirtGlossFactor="0.3"/></Material>')
        self.assertEqual(((0.5, 0.25, 0.125), 0.9, 0.5, 2.0, 0.3), info.dirt)
        self.assertEqual(((1.0, 1.0, 1.0), 1.0, 1.0, 1.0, 1.0), self.read('<Material Shader="Illum"/>').dirt)  # The shader's defaults

    def test_opacity(self):
        self.assertEqual(0.85, self.read('<Material Shader="Illum" Opacity="0.85"/>').opacity)
        # The editor leaves out defaults, and Opacity="1" is written out: left out, it's 0. Those
        # materials are meant unseen (shadow proxies, MWO's cc_car_invisible.mtl, Civ_Car's taxi decals)
        self.assertEqual(0.0, self.read('<Material Shader="Illum"/>').opacity)

    def test_alpha_test(self):
        self.assertEqual(0.3, self.read('<Material Shader="Illum" AlphaTest="0.3"/>').alpha_test)
        self.assertEqual(0.0, self.read('<Material Shader="Illum"/>').alpha_test)

    def test_shader_name_is_lowercased(self):
        for name in ("MechCockpit", "Mechcockpit", "mechcockpit"):
            self.assertEqual(self.read(f'<Material Shader="{name}"/>').shader, "mechcockpit")

    def test_flags_from_string_gen_mask(self):
        flags = self.read(MECH_BODY).flags
        self.assertIn("CUSTOMIZEDSKIN", flags)
        self.assertIn("SPECULARPOW_GLOSSALPHA", flags)
        self.assertNotIn("", flags)

    def test_no_gen_mask_means_no_flags(self):
        self.assertEqual(self.read('<Material Shader="Illum"/>').flags, frozenset())

    def test_textures_by_map_keep_the_first_of_a_repeated_map(self):
        textures = self.read(MECH_BODY).textures
        self.assertEqual(textures["Diffuse"], "objects/mechs/raven/body/raven_body_dif.tif")
        self.assertEqual(textures["SubSurface"], "objects/mechs/raven/body/raven_body_rgb.tif")
        self.assertEqual(textures["Custom"], "textures/mechs/defaults/mech_damage_gdf.tif")

    def test_star_citizen_slot_names_are_also_read_as_the_classic_maps(self):
        textures = self.read('<Material Shader="Illum"><Textures>'
                             '<Texture Map="TexSlot1" File="d.tif"/><Texture Map="TexSlot2" File="n.tif"/>'
                             '<Texture Map="TexSlot4" File="s.tif"/><Texture Map="TexSlot9" File="d2.tif"/>'
                             '</Textures></Material>').textures
        self.assertEqual(("d.tif", "n.tif", "s.tif"), (textures["Diffuse"], textures["Bumpmap"], textures["Specular"]))
        self.assertEqual(("d.tif", "n.tif"), (textures["TexSlot1"], textures["TexSlot2"]))

    def test_skin_colors_primary_secondary_tertiary(self):
        primary, secondary, tertiary = self.read(MECH_BODY).skin_colors
        self.assertAlmostEqual(primary[1], 0.15415226)
        self.assertEqual(secondary, (0.0, 1.0, 0.0))
        self.assertEqual(tertiary, (0.0, 0.0, 1.0))

    def test_color_multipliers_and_glow(self):
        info = self.read('<Material Shader="mechcockpit" Diffuse="0.5989418,0.5989418,0.5989418" '
                         'Specular="0.46,0.46,0.46" GlowAmount="2"/>')
        self.assertAlmostEqual(info.diffuse[0], 0.5989418)
        self.assertEqual(info.specular, (0.46, 0.46, 0.46))
        self.assertEqual(info.glow, 2.0)

    def test_the_older_shaders_highlight_settings(self):
        """MWO and Crysis 3, told apart from KCD2's shader by their Fresnel settings."""
        info = self.read('<Material Shader="Illum" Shininess="51"><PublicParams FresnelBias="0.15" FresnelScale="0.5" '
                         'SpecMapChannelG="1" GlossMapChannelB="1" GlossFromDiffuseAmount="0.5"/></Material>')
        self.assertEqual((0.15, 0.5, 0.2, (0.0, 1.0, 0.0), 1.0, (0.333, 0.0, 1.0, 0.5)), info.highlight)
        self.assertIsNone(self.read('<Material Shader="Illum" Shininess="51"><PublicParams/></Material>').highlight)
        self.assertIsNone(self.read('<Material Shader="Illum" Shininess="51"/>').highlight)

    def test_a_colour_with_a_channel_left_blank_has_none_of_it(self):
        """MWO's shadow_a.mtl, which Canyon Network's terrain shadow models wear."""
        self.assertEqual((0.0, 0.5, 0.0), self.read('<Material Shader="Illum" Diffuse="0,0.5,"/>').diffuse)

    def test_color_multipliers_default_to_white_and_glow_to_off(self):
        info = self.read('<Material Shader="Illum"/>')
        self.assertEqual((info.diffuse, info.specular, info.glow), ((1.0, 1.0, 1.0), (1.0, 1.0, 1.0), 0.0))

    def test_missing_skin_colors_default_to_olive(self):
        self.assertEqual(self.read('<Material Shader="Mech"/>').skin_colors, (DEFAULT_SKIN_COLOR,) * 3)

    def test_glass_tint_color(self):
        glass = self.read('<Material Shader="Glass"><PublicParams TintColor="0.29321617,0.52344316,0.2801244"/></Material>')
        self.assertEqual(glass.tint, (0.29321617, 0.52344316, 0.2801244))

    def test_tint_defaults_to_clear(self):
        self.assertEqual(self.read('<Material Shader="Glass"/>').tint, (1.0, 1.0, 1.0))


def usd_material(prim, attributes=""):
    """A material prim as the converter writes it."""
    return f'''
        def Material "{prim}"
        {{
            token outputs:surface.connect = </x/_materials/{prim}/Principled_BSDF.outputs:surface>
{attributes}
            def Shader "Principled_BSDF"
            {{
                uniform token info:id = "UsdPreviewSurface"
            }}
        }}
'''


GLASS_ATTRIBUTES = '''
            uniform string cryengine:mtl = "D:/depot/MWO/Objects/mechs/raven/cockpit_standard/raven_a_cockpit_standard.mtl"
            uniform int cryengine:submaterialIndex = 11
            uniform string cryengine:submaterialName = "glass"'''


class TestPlaceholderSources(unittest.TestCase):
    def test_materials_made_up_for_a_missing_mtl_take_their_index_in_the_given_one(self):
        # Star Citizen's KLWE repeater asks for KLWE_las_rep_s1_3.mtl; DataForge names KLWE_las_rep_s1-3.mtl.
        usda = (usd_material("KLWE_las_rep_s1_3_mtl_material2", '''
            uniform int cryengine:submaterialIndex = 2
            uniform string cryengine:submaterialName = "material2"''')
                + usd_material("raven_a_cockpit_standard_mtl_glass", GLASS_ATTRIBUTES)
                + usd_material("crate_mtl_crate"))
        self.assertEqual({"KLWE_las_rep_s1_3_mtl_material2": MaterialSource("weapons/klwe.mtl", 2, None)},
                         placeholder_sources(usda, "weapons/klwe.mtl"))


class TestReadMaterialSources(unittest.TestCase):
    def test_reads_mtl_index_and_name(self):
        usda = usd_material("raven_a_cockpit_standard_mtl_glass", GLASS_ATTRIBUTES)
        self.assertEqual(read_material_sources(usda), {
            "raven_a_cockpit_standard_mtl_glass": MaterialSource(
                "D:/depot/MWO/Objects/mechs/raven/cockpit_standard/raven_a_cockpit_standard.mtl",
                11, "glass")})

    def test_material_without_mtl_is_skipped(self):
        usda = usd_material("mechDefault_mtl_material3", '''
            uniform int cryengine:submaterialIndex = 3
            uniform string cryengine:submaterialName = "material3"''')
        self.assertEqual(read_material_sources(usda), {})

    def test_usda_from_older_converter_gives_nothing(self):
        self.assertEqual(read_material_sources(usd_material("crate_mtl_crate")), {})

    def test_each_material_keeps_its_own_attributes(self):
        usda = (usd_material("mechDefault_mtl_material0", '''
            uniform int cryengine:submaterialIndex = 0''')
                + usd_material("raven_a_cockpit_standard_mtl_glass", GLASS_ATTRIBUTES))
        self.assertEqual(list(read_material_sources(usda)), ["raven_a_cockpit_standard_mtl_glass"])

    def test_unescapes_backslashes_and_quotes(self):
        usda = usd_material("odd_mtl_odd", r'''
            uniform string cryengine:mtl = "C:\\games\\odd.mtl"
            uniform int cryengine:submaterialIndex = 0
            uniform string cryengine:submaterialName = "say \"hi\""''')
        source = read_material_sources(usda)["odd_mtl_odd"]
        self.assertEqual(source.mtl, "C:\\games\\odd.mtl")
        self.assertEqual(source.name, 'say "hi"')


class TestMaterialSourceFile(unittest.TestCase):
    """Converter 2.1.1 writes cryengine:mtl relative to the game directory (the
    same in a pack file), or absolute when it had no game directory."""
    def test_relative_path_is_under_the_game_dir(self):
        self.assertEqual(material_source_file("Objects/mechs/raven/raven_body.mtl", r"D:\depot\MWO"),
                         os.path.normpath(r"D:\depot\MWO\Objects\mechs\raven\raven_body.mtl"))

    def test_absolute_path_is_used_as_is(self):
        self.assertEqual(material_source_file("C:/games/crate.mtl", r"D:\depot\MWO"), os.path.normpath("C:/games/crate.mtl"))

    def test_relative_path_without_a_game_dir_is_unknown(self):
        self.assertIsNone(material_source_file("Objects/crate.mtl", None))


COCKPIT_MTL = ET.fromstring("""
<Material MtlFlags="524544">
  <SubMaterials>
    <Material Name="raven_a_cockpit_standard" Shader="Illum"/>
    <Material Name="monitor_1" Shader="Illum"/>
    <Material Name="glass" Shader="Glass"/>
  </SubMaterials>
</Material>
""")


class TestFindSubmaterial(unittest.TestCase):
    def name_of(self, index, name):
        found = find_submaterial(COCKPIT_MTL, index, name)
        return found.get("Name") if found is not None else None

    def test_by_index(self):
        self.assertEqual(self.name_of(2, "glass"), "glass")

    def test_name_wins_when_index_disagrees(self):
        self.assertEqual(self.name_of(0, "glass"), "glass")

    def test_index_out_of_range_falls_back_to_name(self):
        self.assertEqual(self.name_of(9, "monitor_1"), "monitor_1")

    def test_index_alone(self):
        self.assertEqual(self.name_of(1, None), "monitor_1")

    def test_no_match_gives_none(self):
        self.assertIsNone(self.name_of(9, "steel"))

    def test_mtl_without_submaterials_is_its_own_material(self):
        single = ET.fromstring('<Material Name="crate" Shader="Illum"/>')
        self.assertIs(find_submaterial(single, 0, "crate"), single)


class TestHiddenMaterial(unittest.TestCase):
    """CryEngine never draws materials flagged collision proxy (0x2000) or
    no-draw (0x400), whatever their shader."""
    def test_collision_proxy_flag(self):
        self.assertTrue(is_hidden_material(ET.fromstring('<Material MtlFlags="532512" Shader="Illum"/>')))

    def test_nodraw_flag(self):
        self.assertTrue(is_hidden_material(ET.fromstring('<Material MtlFlags="1024" Shader="Illum"/>')))

    def test_ordinary_material(self):
        self.assertFalse(is_hidden_material(ET.fromstring('<Material MtlFlags="524416" Shader="Illum"/>')))

    def test_no_flags(self):
        self.assertFalse(is_hidden_material(ET.fromstring('<Material Shader="Illum"/>')))


NIGHT_MTL = ET.fromstring("""
<Material MtlFlags="524544">
  <SubMaterials>
    <Material Name="Hanger_Doors" Shader="Illum"/>
    <Material Name="Hanger_PanelsA" Shader="Illum"/>
    <Material Name="proxy" Shader="Nodraw"/>
  </SubMaterials>
</Material>
""")
NIGHT = "Objects/environments/city/rivercity_floodlight/rivercity_floodlight_night.mtl"
DAY = "Objects/environments/city/rivercity_floodlight/rivercity_floodlight.mtl"


class TestRelativeTextures(unittest.TestCase):
    """KCD2 writes most texture paths from the .mtl's own folder: ./rock_tiling_03_diff.tif."""
    ROCK = ET.fromstring('<Material Name="rock" Shader="Illum"><Textures>'
                         '<Texture Map="Diffuse" File="./rock_tiling_03_diff.tif"/>'
                         '<Texture Map="Bumpmap" File=".\\rock_tiling_03_ddna.tif"/>'
                         '<Texture Map="Detail" File="objects/natural/rocks/rock_dt.tif"/></Textures></Material>')

    def test_a_dot_slash_path_is_relative_to_the_mtl(self):
        textures = read_material(self.ROCK, "objects/natural/rocks/kutnohorsko_rocks/rock_cliff_kh_a.mtl").textures
        self.assertEqual("objects/natural/rocks/kutnohorsko_rocks/rock_tiling_03_diff.tif", textures["Diffuse"])
        self.assertEqual("objects/natural/rocks/kutnohorsko_rocks/rock_tiling_03_ddna.tif", textures["Bumpmap"])
        self.assertEqual("objects/natural/rocks/rock_dt.tif", textures["Detail"])

    def test_an_absolute_mtl_works_too(self):
        # Old converter output and .cdf overrides give the .mtl as a full path
        textures = read_material(self.ROCK, "D:\\depot\\KCD2\\objects\\rocks\\rock.mtl").textures
        self.assertEqual("D:/depot/KCD2/objects/rocks/rock_tiling_03_diff.tif", textures["Diffuse"])

    def test_without_the_mtl_paths_are_left_as_they_are(self):
        self.assertEqual("./rock_tiling_03_diff.tif", read_material(self.ROCK).textures["Diffuse"])


class TestOverrideTargets(unittest.TestCase):
    """A prefab brush's Material= swaps each slot for the override .mtl's
    submaterial at the same index (or with the same name)."""
    def names(self, sources, root, mtl):
        return [t[0] if t else None for t in override_targets(sources, root, mtl)]

    def test_each_slot_takes_the_override_submaterial(self):
        sources = [MaterialSource(DAY, 0, "Hanger_Doors"), MaterialSource(DAY, 2, "proxy")]
        self.assertEqual(self.names(sources, NIGHT_MTL, NIGHT),
                         ["rivercity_floodlight_night_mtl_Hanger_Doors", "rivercity_floodlight_night_mtl_proxy"])

    def test_target_carries_its_submaterial(self):
        target = override_targets([MaterialSource(DAY, 1, "Hanger_PanelsA")], NIGHT_MTL, NIGHT)[0]
        self.assertEqual(target[1].get("Name"), "Hanger_PanelsA")

    def test_slot_without_a_source_is_kept(self):
        self.assertEqual(self.names([None], NIGHT_MTL, NIGHT), [None])

    def test_a_name_the_override_lacks_takes_its_index(self):
        # The game applies overrides by index: Crysis 3's Psycho's skins are tagged with the
        # skeleton's human_bones, which his psycho_face.mtl doesn't have
        target = override_targets([MaterialSource(DAY, 1, "human_bones")], NIGHT_MTL, NIGHT)[0]
        self.assertEqual("Hanger_PanelsA", target[1].get("Name"))

    def test_slot_the_override_lacks_is_kept(self):
        self.assertEqual(self.names([MaterialSource(DAY, 7, "glass")], NIGHT_MTL, NIGHT), [None])

    def test_single_material_override_covers_every_slot(self):
        proxy = ET.fromstring('<Material MtlFlags="532512" Shader="Illum"/>')
        mtl = "Materials/designtools/collision_proxy_entitiesonly.mtl"
        self.assertEqual(self.names([MaterialSource(DAY, 0, "a"), MaterialSource(DAY, 1, "b")], proxy, mtl),
                         ["collision_proxy_entitiesonly_mtl_collision_proxy_entitiesonly"] * 2)


class TestSlotSourcesInfo(unittest.TestCase):
    """What each slot of an imported object is in its model's .mtl, kept on the
    object so a material-set switcher can swap in another .mtl later."""
    SOURCES = {"rivercity_floodlight_mtl_Hanger_Doors": MaterialSource(DAY, 0, "Hanger_Doors"),
               "rivercity_floodlight_mtl_proxy": MaterialSource(DAY, 2, "proxy")}

    def test_each_slot_records_mtl_index_and_name(self):
        self.assertEqual(slot_sources_info(["rivercity_floodlight_mtl_Hanger_Doors", "rivercity_floodlight_mtl_proxy"],
                                           self.SOURCES),
                         [{"mtl": DAY, "index": 0, "name": "Hanger_Doors"}, {"mtl": DAY, "index": 2, "name": "proxy"}])

    def test_unknown_slot_is_empty(self):
        self.assertEqual(slot_sources_info(["Material", None], self.SOURCES), [{}, {}])

    def test_missing_index_or_name(self):
        sources = {"crate_mtl_crate": MaterialSource("Objects/crate.mtl", None, None)}
        self.assertEqual(slot_sources_info(["crate_mtl_crate"], sources),
                         [{"mtl": "Objects/crate.mtl", "index": -1, "name": ""}])


class TestBlenderMaterialName(unittest.TestCase):
    """Same as the converter's USD material names, so mech, asset and prefab
    imports agree and materials from different .mtl files never collide."""
    def test_mtl_stem_then_submaterial(self):
        self.assertEqual(blender_material_name(r"D:\depot\MWO\Objects\mechs\raven\body\raven_body.mtl", "raven_window"),
                         "raven_body_mtl_raven_window")

    def test_cockpit(self):
        self.assertEqual(blender_material_name("objects/mechs/raven/cockpit_standard/raven_a_cockpit_standard.mtl", "glass"),
                         "raven_a_cockpit_standard_mtl_glass")


UI_ELEMENTS = ET.fromstring(r"""
<UIElements name="HUDMonitors">
  <UIElement name="BaseMonitor"><GFx file="HUD\Monitors\BaseMonitor.gfx" layer="99"/></UIElement>
  <UIElement name="KillCountMonitor"><GFx file="HUD\Monitors\KillCount.gfx" layer="102"/></UIElement>
</UIElements>
""")


class TestUiTextures(unittest.TestCase):
    """Cockpit monitors use Scaleform UI elements (<element>@<instance>.ui) as
    textures; their bitmaps sit next to the .gfx as <movie>_I<hex id>.dds."""
    def test_element_name(self):
        self.assertEqual(ui_element_name("KillCountMonitor@1002.ui"), "KillCountMonitor")

    def test_ordinary_texture_is_not_a_ui_element(self):
        self.assertIsNone(ui_element_name("objects/mechs/raven/body/raven_body_dif.tif"))

    def test_element_gfx(self):
        self.assertEqual(ui_element_gfx([UI_ELEMENTS], "KillCountMonitor"), r"HUD\Monitors\KillCount.gfx")

    def test_unknown_element_has_no_gfx(self):
        self.assertIsNone(ui_element_gfx([UI_ELEMENTS], "SquareMonitor01"))

    def test_bitmaps_in_hex_id_order(self):
        files = ["KillCount.gfx", "KillCount_IF.dds", "KillCount_IB.dds", "KillCount_I11.dds", "KillCount_I3.dds",
                 "Ammunition_I1.dds"]
        self.assertEqual(gfx_bitmaps("KillCount.gfx", files),
                         ["KillCount_I3.dds", "KillCount_IB.dds", "KillCount_IF.dds", "KillCount_I11.dds"])

    def test_bitmap_match_ignores_case(self):
        self.assertEqual(gfx_bitmaps("killcount.gfx", ["KillCount_I1.DDS"]), ["KillCount_I1.DDS"])

    def test_movie_without_bitmaps(self):
        self.assertEqual(gfx_bitmaps("Empty.gfx", ["KillCount_I1.dds"]), [])


def gfx_bytes(signature, fps, compress):
    """A .gfx/.swf header: signature, version, length, then a 1x1 RECT,
    frame rate (8.8 fixed point) and frame count."""
    body = bytes([0x08, 0x00]) + bytes([int(fps % 1 * 256), int(fps)]) + struct.pack("<H", 1)
    return signature + bytes([17]) + struct.pack("<I", 8 + len(body)) + (zlib.compress(body) if compress else body)


class TestFlipbooks(unittest.TestCase):
    """Monitor movies whose bitmaps are same-size frames play as flipbooks."""
    def test_frame_rate_of_compressed_scaleform(self):
        self.assertEqual(gfx_frame_rate(gfx_bytes(b"CFX", 15.0, True)), 15.0)

    def test_frame_rate_of_uncompressed_swf(self):
        self.assertEqual(gfx_frame_rate(gfx_bytes(b"FWS", 29.5, False)), 29.5)

    def test_frame_rate_of_garbage_is_none(self):
        self.assertIsNone(gfx_frame_rate(b"not a movie"))

    def test_grid_is_near_square(self):
        self.assertEqual(flipbook_grid(17), (5, 4))
        self.assertEqual(flipbook_grid(3), (2, 2))
        self.assertEqual(flipbook_grid(16), (4, 4))

    def test_same_size_frames_are_a_flipbook(self):
        self.assertTrue(is_flipbook([(512, 512)] * 17))

    def test_mixed_sizes_are_pieces_not_frames(self):
        self.assertFalse(is_flipbook([(512, 512), (128, 256), (128, 128)]))

    def test_one_bitmap_is_a_still(self):
        self.assertFalse(is_flipbook([(128, 256)]))


if __name__ == "__main__":
    unittest.main()
