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

from io_cryengine_importer.prefabs import _parse_object, override_mtl_path

FLOODLIGHT_BRUSH = """<Object Type="Brush" Name="rivercity_military_base_building_a_11"
    Id="{B58BEEC3}" Pos="4.27,3.15,0" Rotate="1,0,0,0"
    Material="Objects/environments/city/rivercity_floodlight/rivercity_floodlight_night"
    Prefab="objects/environments/city/rivercity_floodlight/rivercity_floodlight.cgf"/>"""


class TestBrushMaterialOverride(unittest.TestCase):
    """A prefab brush can replace its model's .mtl with Material=."""
    def test_material_is_read(self):
        self.assertEqual(_parse_object(ET.fromstring(FLOODLIGHT_BRUSH)).material,
                         "Objects/environments/city/rivercity_floodlight/rivercity_floodlight_night")

    def test_no_material_means_none(self):
        self.assertIsNone(_parse_object(ET.fromstring('<Object Type="Brush" Prefab="a.cgf"/>')).material)

    def test_override_gets_the_mtl_extension(self):
        self.assertEqual(override_mtl_path("Objects/x/crate_night"), "Objects/x/crate_night.mtl")

    def test_override_with_extension_is_kept(self):
        self.assertEqual(override_mtl_path("Objects/x/crate_night.mtl"), "Objects/x/crate_night.mtl")

    def test_no_override(self):
        self.assertIsNone(override_mtl_path(None))


if __name__ == "__main__":
    unittest.main()
