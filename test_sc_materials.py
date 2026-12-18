"""Tests for io_cryengine_importer/sc_materials.py: Star Citizen HardSurface materials. No bpy."""
import os
import sys
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import MagicMock

# Mock Blender modules so the package imports without Blender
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


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from io_cryengine_importer.sc_materials import HardSurface, Layer, default_palette, read_hard_surface

SHIP_MTL = """<Material MtlFlags="256" DefaultPalette="Libs/Foundry/Records/TintPalettes/brand/aegs/Gladius/aegs_gladius_default">
 <SubMaterials>
  <Material Name="primary_hardsurface" Shader="HardSurface" StringGenMask="%VERTCOLORS%WEAR_LAYER%MACRO_NORMAL_MAP">
   <Textures>
    <Texture Map="TexSlot3" File="Objects/Spaceships/Ships/AEGS/Gladius/textures/gladius_macro_ddna.tif"/>
   </Textures>
   <MatLayers>
    <Layer Name="Primary" Path="Materials/vehicles/layers/painted_base.mtl" Submtl="" TintColor="0.75,0.75,0.75"
           WearTint="1,1,1" GlossMult="1" WearGloss="1" UVTiling="2" HeightBias="0" HeightScale="1" PaletteTint="1"/>
    <Layer Name="Wear" Path="Materials/vehicles/layers/painted_wear.mtl" Submtl="" TintColor="0.6,0.5,0.5"
           WearTint="1,1,1" GlossMult="0.64" WearGloss="1" UVTiling="1" HeightBias="0.1" HeightScale="0.5" PaletteTint="0"/>
   </MatLayers>
   <PublicParams WearBlendBase="0.25" MacroTiling="1" DirtColor="0.2,0.15,0.1"/>
  </Material>
 </SubMaterials>
</Material>"""

LAYERS = {
    "materials/vehicles/layers/painted_base.mtl": """<Material Shader="Layer">
      <Textures>
       <Texture Map="TexSlot1" File="Textures/vehicles/painted_base_diff.tif"/>
       <Texture Map="TexSlot2" File="Textures/vehicles/painted_base_ddna.tif"/>
       <Texture Map="TexSlot8" File="Textures/vehicles/painted_base_blend.tif"/>
      </Textures>
      <PublicParams LayerTiling="4"/>
     </Material>""",
    "materials/vehicles/layers/raw_steel.mtl": """<Material Shader="Layer" Diffuse="0,0,0">
      <Textures><Texture Map="TexSlot6" File="Textures/vehicles/raw_steel_spec.tif"/></Textures>
     </Material>""",
}


def read_layer(game_path):
    text = LAYERS.get(game_path.lower())
    return ET.fromstring(text) if text else None


def hard_surface():
    return ET.fromstring(SHIP_MTL).find("SubMaterials")[0]


class ReadHardSurfaceTests(unittest.TestCase):
    def test_layers_with_their_textures_tints_and_tiling(self):
        primary, wear = read_hard_surface(hard_surface(), read_layer).layers
        self.assertEqual(Layer(name="Primary", textures={"TexSlot1": "Textures/vehicles/painted_base_diff.tif",
                                                         "TexSlot2": "Textures/vehicles/painted_base_ddna.tif",
                                                         "TexSlot8": "Textures/vehicles/painted_base_blend.tif"},
                               tint=(0.75, 0.75, 0.75), palette_tint=1, gloss_mult=1.0, tiling=8.0,
                               height_bias=0.0, height_scale=1.0), primary)

    def test_a_layers_colour_is_its_mtls_diffuse(self):
        # Bare metal layers have no diffuse map: their Diffuse is black, their look is in the spec map.
        material = ET.fromstring('<Material Shader="HardSurface"><MatLayers>'
                                 '<Layer Name="Primary" Path="Materials/vehicles/layers/raw_steel.mtl"/>'
                                 '</MatLayers></Material>')
        self.assertEqual((0.0, 0.0, 0.0), read_hard_surface(material, read_layer).layers[0].diffuse)
        self.assertEqual((1.0, 1.0, 1.0), read_hard_surface(hard_surface(), read_layer).layers[0].diffuse)

    def test_a_layer_whose_mtl_is_missing_keeps_its_tint_without_textures(self):
        wear = read_hard_surface(hard_surface(), read_layer).layers[1]
        self.assertEqual(("Wear", {}, (0.6, 0.5, 0.5), 0, 0.64, 1.0, 0.1, 0.5),
                         (wear.name, wear.textures, wear.tint, wear.palette_tint, wear.gloss_mult, wear.tiling,
                          wear.height_bias, wear.height_scale))

    def test_the_materials_own_maps_flags_and_params(self):
        material = read_hard_surface(hard_surface(), read_layer)
        self.assertEqual({"TexSlot3": "Objects/Spaceships/Ships/AEGS/Gladius/textures/gladius_macro_ddna.tif"},
                         material.textures)
        self.assertIn("WEAR_LAYER", material.flags)
        self.assertEqual((0.25, (0.2, 0.15, 0.1)), (material.wear_blend_base, material.dirt_color))

    def test_defaults_when_params_are_missing(self):
        material = read_hard_surface(ET.fromstring('<Material Shader="HardSurface"/>'), read_layer)
        self.assertEqual(HardSurface(layers=(), textures={}, flags=frozenset(), wear_blend_base=0.0,
                                     dirt_color=None), material)


class DefaultPaletteTests(unittest.TestCase):
    def test_the_palette_record_name_from_the_mtl(self):
        self.assertEqual("aegs_gladius_default", default_palette(ET.fromstring(SHIP_MTL)))

    def test_no_palette(self):
        self.assertEqual("", default_palette(ET.fromstring("<Material/>")))


if __name__ == "__main__":
    unittest.main()
