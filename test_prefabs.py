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

import tempfile
from io_cryengine_importer.prefabs import (ParsedPrefab, _parse_object, archetype_classes, expand_references,
                                         override_mtl_path, parse_prefabs_library, resolve_archetypes)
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


SHIP_ARCHETYPE = ('<Object Type="EntityArchetype" Name="ANVL.ANVL_Hornet_F7CM-002" Id="{E1}" Pos="58,55,36.5" '
                  'Rotate="1,0,0,0" Prototype="{201F6921}" PrototypeName="DefaultSpaceShips.ORIG.ORIG_350r"/>')
ARCHETYPE_LIBRARY = """<EntityPrototypeLibrary Name="DefaultSpaceShips">
 <EntityPrototype Name="ORIG.ORIG_350r" Id="{201F6921}" Library="DefaultSpaceShips" Class="ORIG_350r"/>
 <EntityPrototype Name="AEGS.AEGS_Gladius" Id="{743552FD}" Library="DefaultSpaceShips" Class="AEGS_Gladius"/>
</EntityPrototypeLibrary>"""


class TestKCD2Prefabs(unittest.TestCase):
    """KCD2 writes one prefab per file, <Prefab> the root, and places nested prefabs by PrefabTemplate (the
    placed file's root Id) and PrefabTemplateName (its path under Prefabs, no .xml)."""
    RANGE = """<Prefab Id="d4e8a865">
  <Objects>
    <Object Type="Brush" Name="target_stand4" Id="626e53f5" Pos="0.4,-0.1,0" Rotate="1,0,0,0"
        Prefab="Objects/manmade/task_specific_props/combat/archery/target_stand.cgf"/>
    <Object Type="Prefab" Name="special/deterrentArea1" Id="1d2c71eb" Pos="8,0.5,-1" Rotate="1,0,0,0"
        PrefabTemplate="6fc20267" PrefabTemplateName="special/deterrentArea"/>
  </Objects>
</Prefab>"""

    def test_a_file_holding_one_prefab(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "shootingRange.xml")
            with open(path, "w") as f:
                f.write(self.RANGE)
            _, prefabs = parse_prefabs_library(path)
        self.assertEqual([("d4e8a865", "shootingRange")], [(p.id, p.name) for p in prefabs])
        self.assertEqual(["Brush", "Prefab"], [o.type for o in prefabs[0].objects])

    def test_an_entity_model_in_any_of_the_model_properties(self):
        # objModel (MWO), object_Model (Crysis 3's BasicEntity), fileModel (its InteractiveEntity)
        text = '<Prefab Id="p"><Objects>' + "".join(
            f'<Object Type="Entity" Name="{k}" Id="{k}" EntityClass="X"><Properties {k}="objects/{k}.cgf"/></Object>'
            for k in ("objModel", "object_Model", "fileModel")) + "</Objects></Prefab>"
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "props.xml")
            with open(path, "w") as f:
                f.write(text)
            _, prefabs = parse_prefabs_library(path)
        self.assertEqual(["objects/objModel.cgf", "objects/object_Model.cgf", "objects/fileModel.cgf"],
                         [o.geometry_path for o in prefabs[0].objects])

    def test_a_template_reference_loads_the_file_it_names(self):
        shooting_range = prefab("Prefabs", "shootingRange", "d4e8a865",
                                *[ET.tostring(o, encoding="unicode") for o in ET.fromstring(self.RANGE).find("Objects")])
        area = prefab("Prefabs", "deterrentArea", "6fc20267", CRATE)
        loaded = []
        expanded, missing = expand_references([shooting_range], lambda name: loaded.append(name) or [area])
        self.assertEqual((["special/deterrentArea"], []), (loaded, missing))
        placements, _ = flatten(expanded[0].objects)
        self.assertEqual(["Objects/manmade/task_specific_props/combat/archery/target_stand.cgf", "objects/crate.cgf"],
                         [p.mesh for p in placements])
        self.assertEqual((9, 0.5, -1), placements[1].matrix[3::4])


class TestEntityArchetypes(unittest.TestCase):
    """SC prefabs place DataForge entities through archetypes: Libs/EntityArchetypes/<library>.xml
    names each one's entity class; the class's model is placed."""

    def test_a_library_maps_ids_and_full_names_to_classes(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "DefaultSpaceShips.xml"), "w", encoding="utf-8") as f:
                f.write(ARCHETYPE_LIBRARY)
            classes = archetype_classes(folder)
        self.assertEqual("ORIG_350r", classes["{201f6921}"])
        self.assertEqual("AEGS_Gladius", classes["defaultspaceships.aegs.aegs_gladius"])

    def test_no_folder_means_no_classes(self):
        self.assertEqual({}, archetype_classes(os.path.join(tempfile.gettempdir(), "no_such_folder")))

    def test_an_archetype_gets_its_class_model(self):
        ship = prefab("Hangar", "hangar", "{H}", SHIP_ARCHETYPE)
        resolved, missing = resolve_archetypes([ship], {"{201f6921}": "ORIG_350r"},
                                               {"ORIG_350r": "objects/ships/orig_350r.cga"}.get)
        placements, _ = flatten(resolved[0].objects)
        self.assertEqual((["objects/ships/orig_350r.cga"], []), ([p.mesh for p in placements], missing))
        self.assertEqual((58, 55, 36.5), placements[0].matrix[3::4])

    def test_the_full_name_finds_the_class_when_the_id_does_not(self):
        ship = prefab("Hangar", "hangar", "{H}", SHIP_ARCHETYPE)
        resolved, _ = resolve_archetypes([ship], {"defaultspaceships.orig.orig_350r": "ORIG_350r"},
                                         {"ORIG_350r": "ship.cga"}.get)
        self.assertEqual(["ship.cga"], [p.mesh for p in flatten(resolved[0].objects)[0]])

    def test_archetypes_inside_groups_and_references_are_resolved(self):
        group = ('<Object Type="Group" Name="g" Id="{G}"><Objects>' + SHIP_ARCHETYPE + '</Objects></Object>')
        resolved, _ = resolve_archetypes([prefab("Hangar", "hangar", "{H}", group)], {"{201f6921}": "ORIG_350r"},
                                         {"ORIG_350r": "ship.cga"}.get)
        self.assertEqual(["ship.cga"], [p.mesh for p in flatten(resolved[0].objects)[0]])

    def test_an_archetype_without_a_class_or_model_is_named_as_missing(self):
        nameless = '<Object Type="EntityArchetype" Name="x" Id="{E2}" Prototype="{0}" PrototypeName=""/>'
        resolved, missing = resolve_archetypes([prefab("Hangar", "hangar", "{H}", SHIP_ARCHETYPE, nameless)],
                                               {"{201f6921}": "ORIG_350r"}, lambda cls: None)
        self.assertEqual(["DefaultSpaceShips.ORIG.ORIG_350r", "x"], missing)
        self.assertEqual([], flatten(resolved[0].objects)[0])


if __name__ == "__main__":
    unittest.main()
