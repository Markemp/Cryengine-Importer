"""Blender-side tests for Illum materials (materials.py): blend layers. Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_materials_blender.py
Fixtures: an MWO-like snow wall .mtl in a temp game folder; no game data needed.
"""

import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from io_cryengine_importer import constants, materials


def wall(shader="Illum", flags="%BLENDLAYER%BLENDLAYER_BLENDALONGZ"):
    """militarizedzone_wall_a_snow's concrete: a second (snow) layer in Custom, its normals in [1] Custom."""
    return ET.fromstring(f"""<Material Name="concrete" Shader="{shader}" StringGenMask="{flags}"><Textures>
  <Texture Map="Diffuse" File="objects/wall/concrete_dff.tif"/>
  <Texture Map="Bumpmap" File="objects/wall/concrete_ddn.tif"/>
  <Texture Map="Custom" File="objects/ice/snow_sdf.tif"/>
  <Texture Map="[1] Custom" File="objects/ice/snow_ddn.tif"/>
 </Textures><PublicParams BlendFactor="8" BlendFalloff="32" BlendLayer2Tiling="2"/></Material>""")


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


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
