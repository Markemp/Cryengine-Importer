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

from io_cryengine_importer.prefabs import ParsedPrefab, _parse_object, expand_references, override_mtl_path
from io_cryengine_importer.placements import flatten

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




def prefab(library, name, guid, *objects):
    return ParsedPrefab(id=guid, name=name, library=library, objects=[_parse_object(ET.fromstring(o)) for o in objects])


def reference(name, guid, pos="0,0,0", ident="{REF1}"):
    return (f'<Object Type="Prefab" Name="ref" Id="{ident}" Pos="{pos}" Rotate="1,0,0,0" PrefabGUID="{guid}" '
            f'PrefabName="{name}"/>')


CRATE = '<Object Type="Brush" Name="crate" Id="{C1}" Pos="1,0,0" Rotate="1,0,0,0" Prefab="objects/crate.cgf"/>'
PAD = prefab("ACLandingPad", "LandingPad.base", "{PAD}", CRATE)


class TestNestedPrefabs(unittest.TestCase):
    """SC prefabs place other prefabs: Type="Prefab" with PrefabGUID and PrefabName (<library>.<prefab>)."""

    def no_library(self, name):
        self.fail(f"loaded {name}")

    def test_a_reference_places_the_prefab_it_names_relative_to_itself(self):
        hangar = prefab("ACLandingPad", "hangar", "{H}", reference("ACLandingPad.LandingPad.base", "{PAD}", "0,10,0"))
        expanded, _ = expand_references([hangar, PAD], self.no_library)
        placements, _ = flatten(expanded[0].objects)
        self.assertEqual(["objects/crate.cgf"], [p.mesh for p in placements])
        self.assertEqual((1, 10, 0), placements[0].matrix[3::4])

    def test_a_prefab_in_another_library_is_loaded_by_the_name_its_reference_gives(self):
        hangar = prefab("Hangars", "hangar", "{H}", reference("ACLandingPad.LandingPad.base", "{PAD}"))
        loaded = []
        expanded, missing = expand_references([hangar], lambda name: loaded.append(name) or [PAD])
        self.assertEqual((["ACLandingPad"], []), (loaded, missing))
        self.assertEqual(1, len(flatten(expanded[0].objects)[0]))

    def test_a_reference_whose_guid_is_unknown_is_found_by_name(self):
        hangar = prefab("ACLandingPad", "hangar", "{H}", reference("ACLandingPad.LandingPad.base", "{STALE}"))
        expanded, missing = expand_references([hangar, PAD], self.no_library)
        self.assertEqual(1, len(flatten(expanded[0].objects)[0]))

    def test_a_prefab_placed_twice_keeps_its_objects_apart(self):
        hangar = prefab("ACLandingPad", "hangar", "{H}", reference("ACLandingPad.LandingPad.base", "{PAD}", "0,10,0"),
                        reference("ACLandingPad.LandingPad.base", "{PAD}", "0,20,0", ident="{REF2}"))
        expanded, _ = expand_references([hangar, PAD], self.no_library)
        self.assertEqual([(1, 10, 0), (1, 20, 0)], [p.matrix[3::4] for p in flatten(expanded[0].objects)[0]])

    def test_references_nest(self):
        outer = prefab("ACLandingPad", "outer", "{O}", reference("ACLandingPad.hangar", "{H}", "100,0,0"))
        hangar = prefab("ACLandingPad", "hangar", "{H}", reference("ACLandingPad.LandingPad.base", "{PAD}", "0,10,0"))
        expanded, _ = expand_references([outer, hangar, PAD], self.no_library)
        self.assertEqual([(101, 10, 0)], [p.matrix[3::4] for p in flatten(expanded[0].objects)[0]])

    def test_a_reference_that_cannot_be_found_or_loops_is_reported_and_left_empty(self):
        loop = prefab("ACLandingPad", "loop", "{L}", reference("ACLandingPad.loop", "{L}"))
        lost = prefab("ACLandingPad", "lost", "{X}", reference("Gone.thing", "{GONE}"))
        expanded, missing = expand_references([loop, lost], lambda name: [])
        self.assertEqual(["ACLandingPad.loop", "Gone.thing"], missing)
        self.assertEqual([[], []], [flatten(p.objects)[0] for p in expanded])


if __name__ == "__main__":
    unittest.main()
