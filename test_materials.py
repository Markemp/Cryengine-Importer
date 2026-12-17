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

from io_cryengine_importer.materials import read_material, DEFAULT_SKIN_COLOR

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


if __name__ == "__main__":
    unittest.main()
