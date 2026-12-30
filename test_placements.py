import math
import sys
import unittest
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

from io_cryengine_importer.placements import (INSTANCES_THRESHOLD, Placement, flatten, in_region, placements_from_terrain,
                                              region_square, trs_matrix, use_instances)
from io_cryengine_importer.terrain_dat import BrushRecord, TerrainTables, VegetationRecord, read_header
from terrain_fixtures import header_bytes
from io_cryengine_importer.placements import ParsedObject, descendants, layer_rows, with_archetype_models

IDENTITY = (1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0)
QUARTER_TURN_Z = (math.cos(math.pi / 4), 0.0, 0.0, math.sin(math.pi / 4))  # (w, x, y, z)


def brush(name="rock", pos=None, rotate=None, scale=None, **kw):
    return ParsedObject(id="{" + name + "}", name=name, type="Brush", geometry_path=f"objects/{name}.cgf",
                        pos=pos, rotate=rotate, scale=scale, **kw)


class MatrixAssertions(unittest.TestCase):
    def assertMatrixAlmostEqual(self, actual, expected):
        self.assertEqual(len(actual), 12)
        for i, (a, e) in enumerate(zip(actual, expected)):
            self.assertAlmostEqual(a, e, places=6, msg=f"element {i}: {actual}")


class TestTrsMatrix(MatrixAssertions):
    """Row-major 3x4, translation in the 4th column: the layout terrain.dat brushes use."""

    def test_nothing_is_identity(self):
        self.assertMatrixAlmostEqual(trs_matrix(None, None, None), IDENTITY)

    def test_position(self):
        self.assertMatrixAlmostEqual(trs_matrix((1, 2, 3), None, None),
                                     (1, 0, 0, 1, 0, 1, 0, 2, 0, 0, 1, 3))

    def test_quarter_turn_about_z_maps_x_to_y(self):
        self.assertMatrixAlmostEqual(trs_matrix(None, QUARTER_TURN_Z, None),
                                     (0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0))

    def test_scale_applies_before_rotation(self):
        # Columns are the rotated axes, each scaled by its own factor
        self.assertMatrixAlmostEqual(trs_matrix((5, 0, 0), QUARTER_TURN_Z, (2, 3, 4)),
                                     (0, -3, 0, 5, 2, 0, 0, 0, 0, 0, 4, 0))

    def test_zero_scale_counts_as_one(self):
        # Same rule as prefabs._apply_local_transform
        self.assertMatrixAlmostEqual(trs_matrix(None, None, (0, 2, 0)),
                                     (1, 0, 0, 0, 0, 2, 0, 0, 0, 0, 1, 0))


class TestFlattenFlatList(MatrixAssertions):
    def test_brush_becomes_a_placement(self):
        placements, others = flatten([brush("rock", pos=(1, 2, 3), material="objects/rock_wet")])
        self.assertEqual(others, [])
        self.assertEqual(len(placements), 1)
        p = placements[0]
        self.assertEqual((p.mesh, p.kind, p.name, p.material, p.layer, p.groups, p.bounds),
                         ("objects/rock.cgf", "brush", "rock", "objects/rock_wet", None, (), None))
        self.assertMatrixAlmostEqual(p.matrix, (1, 0, 0, 1, 0, 1, 0, 2, 0, 0, 1, 3))

    def test_entities_with_a_model_are_entity_placements(self):
        tree = ParsedObject(id="{t}", name="tree", type="Entity", entity_class="MWBreakable",
                            geometry_path="objects/tree.cgf")
        geom = ParsedObject(id="{g}", name="crate", type="GeomEntity", geometry_path="objects/crate.cgf")
        placements, _ = flatten([tree, geom])
        self.assertEqual([(p.name, p.kind) for p in placements], [("tree", "entity"), ("crate", "entity")])

    def test_mission_entity_keeps_its_layer_and_hidden_flag(self):
        marker = ParsedObject(id="5", name="marker", type="Entity", entity_class="GeomEntity",
                              geometry_path="objects/sphere.cgf", layer="main", hidden_in_game=True)
        [p], _ = flatten([marker])
        self.assertEqual((p.layer, p.hidden), ("main", True))
        [p], _ = flatten([brush("rock")])
        self.assertEqual((p.layer, p.hidden), (None, False))

    def test_a_ghost_dummy_is_an_editor_helper(self):
        # KCD2's pose mannequins mark where NPCs stand to work; the game never draws them
        ghost = ParsedObject(id="6", name="woodpicking1", type="Entity", entity_class="GhostDummy",
                             geometry_path="objects/intermediates/poses/woodpicking.cgf")
        [p], _ = flatten([ghost])
        self.assertTrue(p.hidden)

    def test_destroyed_model_is_a_second_placement_in_the_same_place(self):
        tower = ParsedObject(id="7", name="tower", type="Entity", entity_class="MWDestructable", pos=(1, 2, 3),
                             geometry_path="objects/tower.cgf", destroyed_path="objects/tower_dead.cgf", layer="conquest")
        intact, destroyed = flatten([tower])[0]
        self.assertEqual((intact.mesh, intact.kind, intact.name), ("objects/tower.cgf", "entity", "tower"))
        self.assertEqual((destroyed.mesh, destroyed.kind, destroyed.name, destroyed.layer),
                         ("objects/tower_dead.cgf", "destroyed", "tower destroyed", "conquest"))
        self.assertEqual(destroyed.matrix, intact.matrix)

    def test_objects_without_a_model_come_back_with_their_world_matrix(self):
        light = ParsedObject(id="{l}", name="lamp", type="Entity", entity_class="Light", pos=(0, 0, 9))
        placements, others = flatten([light])
        self.assertEqual(placements, [])
        self.assertEqual(len(others), 1)
        self.assertIs(others[0][0], light)
        self.assertMatrixAlmostEqual(others[0][1], (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 9))

    def test_order_is_kept(self):
        placements, _ = flatten([brush("a"), brush("b"), brush("c")])
        self.assertEqual([p.name for p in placements], ["a", "b", "c"])

    def test_placement_is_immutable(self):
        p = Placement(mesh="m.cgf", matrix=IDENTITY, kind="brush", name="m")
        with self.assertRaises(Exception):
            p.name = "other"


def group(name, children, pos=None, rotate=None, **kw):
    return ParsedObject(id="{" + name + "}", name=name, type="Group", pos=pos, rotate=rotate,
                        children=children, **kw)


class TestFlattenGroupsAndParents(MatrixAssertions):
    def test_group_moves_its_members_and_is_recorded(self):
        placements, others = flatten([group("g", [brush("rock", pos=(1, 0, 0))], pos=(10, 0, 0), rotate=QUARTER_TURN_Z)])
        self.assertEqual(placements[0].groups, ("{g}",))
        self.assertMatrixAlmostEqual(placements[0].matrix, (0, -1, 0, 10, 1, 0, 0, 1, 0, 0, 1, 0))
        # The Group itself comes back with its world matrix, so Objects mode can rebuild its Empty
        self.assertEqual([(o.name, g) for o, _, g in others], [("g", ())])
        self.assertMatrixAlmostEqual(others[0][1], trs_matrix((10, 0, 0), QUARTER_TURN_Z, None))

    def test_nested_groups_compose_outermost_first(self):
        inner = group("inner", [brush("rock", pos=(0, 1, 0))], pos=(0, 0, 5))
        placements, others = flatten([group("outer", [inner], pos=(10, 0, 0), rotate=QUARTER_TURN_Z)])
        self.assertEqual(placements[0].groups, ("{outer}", "{inner}"))
        self.assertMatrixAlmostEqual(placements[0].matrix, (0, -1, 0, 9, 1, 0, 0, 0, 0, 0, 1, 5))
        self.assertEqual([(o.name, g) for o, _, g in others], [("outer", ()), ("inner", ("{outer}",))])

    def test_parent_link_to_a_sibling_is_relative_to_it(self):
        # Tutorial.xml: railings parented to a brush scaled 0.6314, each scaled 1 / 0.6314
        armlift = brush("armlift", pos=(10, 0, 0), rotate=QUARTER_TURN_Z, scale=(0.6314, 0.6314, 0.6314))
        railing = brush("railing", pos=(1, 0, 0), scale=(1 / 0.6314,) * 3, parent_id="{armlift}")
        placements, _ = flatten([armlift, railing])
        self.assertMatrixAlmostEqual(placements[1].matrix, (0, -1, 0, 10, 1, 0, 0, 0.6314, 0, 0, 1, 0))

    def test_parent_listed_after_its_child(self):
        armlift = brush("armlift", pos=(10, 0, 0))
        railing = brush("railing", pos=(1, 0, 0), parent_id="{armlift}")
        placements, _ = flatten([railing, armlift])
        self.assertEqual(placements[0].name, "railing")
        self.assertMatrixAlmostEqual(placements[0].matrix, (1, 0, 0, 11, 0, 1, 0, 0, 0, 0, 1, 0))

    def test_parent_link_to_the_enclosing_group_applies_once(self):
        # mechlab.xml: all 27 Parent= links name the Group the object is nested in
        member = brush("grip", pos=(1, 0, 0), parent_id="{g}")
        placements, _ = flatten([group("g", [member], pos=(10, 0, 0))])
        self.assertMatrixAlmostEqual(placements[0].matrix, (1, 0, 0, 11, 0, 1, 0, 0, 0, 0, 1, 0))

    def test_parent_link_chain(self):
        a = brush("a", pos=(100, 0, 0))
        b = brush("b", pos=(10, 0, 0), parent_id="{a}")
        c = brush("c", pos=(1, 0, 0), parent_id="{b}")
        placements, _ = flatten([c, b, a])
        self.assertMatrixAlmostEqual(placements[0].matrix, (1, 0, 0, 111, 0, 1, 0, 0, 0, 0, 1, 0))

    def test_unknown_parent_is_ignored(self):
        placements, _ = flatten([brush("rock", pos=(1, 0, 0), parent_id="{missing}")])
        self.assertMatrixAlmostEqual(placements[0].matrix, (1, 0, 0, 1, 0, 1, 0, 0, 0, 0, 1, 0))

    def test_parent_loop_raises(self):
        a = brush("a", parent_id="{b}")
        b = brush("b", parent_id="{a}")
        with self.assertRaisesRegex(ValueError, "loop"):
            flatten([a, b])

    def test_light_inside_a_group_keeps_its_group(self):
        lamp = ParsedObject(id="{l}", name="lamp", type="Entity", entity_class="Light", pos=(0, 0, 1))
        _, others = flatten([group("g", [lamp], pos=(5, 0, 0))])
        self.assertEqual([(o.name, g) for o, _, g in others], [("g", ()), ("lamp", ("{g}",))])
        self.assertMatrixAlmostEqual(others[1][1], (1, 0, 0, 5, 0, 1, 0, 0, 0, 0, 1, 1))


TABLES = TerrainTables(vegetation=["objects/vegetation/grass_a.cgf"],
                       brushes=["objects/rocks/rock_a.cgf", "%level%/Brush/12.cgf"],
                       materials=["materials/rock_wet"], end=0)
BOX = (0.0,) * 6
BOUNDS = (90.0, 190.0, 20.0, 110.0, 210.0, 40.0)
BRUSH_MATRIX = (0.0, -1.0, 0.0, 100.0, 1.0, 0.0, 0.0, 200.0, 0.0, 0.0, 1.0, 30.0)


class TestArchetypeModels(unittest.TestCase):
    """Crysis 3's AI (soldiers, Ceph, animals) and props (crates, barrels, mines) are archetype
    entities with no model of their own: the archetype's Properties give the model, the weapon
    (equip_EquipmentPack) and the destroyed model."""
    ARCHETYPES = {"characters.cell\\trooper.scar_cqc": {"fileModel": "objects/trooper.cdf", "equip_EquipmentPack": "CELL_SCAR"},
                  "props.crates.crate": {"objModel": "objects/crate.cgf"},
                  "props.barrels.explosive": {"object_Model": "objects/barrel.cgf",
                                              "object_ModelDestroyed": "objects/barrel_destroyed.cgf"},
                  "props.ammo.crate": {"object_BoxModel": "objects/ammo_box.cgf"}}

    def entity(self, archetype, **kw):
        return ParsedObject(id="1", name="grunt", type="Entity", entity_class="Human", archetype=archetype, **kw)

    def test_character_model_and_equipment_from_the_archetype(self):
        [obj] = with_archetype_models([self.entity("Characters.CELL\\Trooper.SCAR_CQC")], self.ARCHETYPES)
        self.assertEqual("objects/trooper.cdf", obj.geometry_path)
        [placement], _ = flatten([obj])
        self.assertEqual("CELL_SCAR", placement.equipment)

    def test_own_properties_win(self):
        own = self.entity("Characters.CELL\\Trooper.SCAR_CQC", properties={"equip_EquipmentPack": "Mine"})
        [placement], _ = flatten(with_archetype_models([own], self.ARCHETYPES))
        self.assertEqual("Mine", placement.equipment)

    def test_props(self):
        [obj] = with_archetype_models([self.entity("Props.crates.crate")], self.ARCHETYPES)
        self.assertEqual("objects/crate.cgf", obj.geometry_path)

    def test_ammo_crates_keep_theirs_in_their_box_model(self):
        [obj] = with_archetype_models([self.entity("Props.ammo.crate")], self.ARCHETYPES)
        self.assertEqual("objects/ammo_box.cgf", obj.geometry_path)

    def test_destroyed_model_from_the_archetype(self):
        [obj] = with_archetype_models([self.entity("Props.barrels.explosive")], self.ARCHETYPES)
        intact, destroyed = flatten([obj])[0]
        self.assertEqual(("objects/barrel.cgf", "objects/barrel_destroyed.cgf", "destroyed"),
                         (intact.mesh, destroyed.mesh, destroyed.kind))

    def test_own_model_and_unknown_archetypes_left_alone(self):
        own = self.entity("Characters.CELL\\Trooper.SCAR_CQC", geometry_path="objects/other.cdf")
        unknown = self.entity("Characters.Gone")
        self.assertEqual(["objects/other.cdf", None],
                         [o.geometry_path for o in with_archetype_models([own, unknown], self.ARCHETYPES)])

    def test_group_members(self):
        group = ParsedObject(id="g", name="g", type="Group", children=[self.entity("Characters.CELL\\Trooper.SCAR_CQC")])
        [result] = with_archetype_models([group], self.ARCHETYPES)
        self.assertEqual("objects/trooper.cdf", result.children[0].geometry_path)

    def test_no_equipment_for_other_placements(self):
        [placement], _ = flatten([ParsedObject(id="2", name="b", type="Brush", geometry_path="a.cgf")])
        self.assertIsNone(placement.equipment)


class TestLayerRows(unittest.TestCase):
    """The level dialog's layer list: each layer under its parent, with what it and its
    children place."""
    def test_children_under_their_parent_with_totals(self):
        parents = {"AB3_Art": "AB3", "AB3": None, "Lighting": None, "AB3_Game": "AB3"}
        rows = layer_rows(parents, {"AB3_Art": 4, "AB3_Game": 2, "Lighting": 7, "AB3": 1})
        self.assertEqual([("AB3", 0, 7), ("AB3_Art", 1, 4), ("AB3_Game", 1, 2), ("Lighting", 0, 7)], rows)

    def test_layers_placing_nothing_are_left_out(self):
        self.assertEqual([("main", 0, 3)], layer_rows({"main": None, "empty": None}, {"main": 3}))

    def test_descendants_follow_a_row_until_one_as_shallow(self):
        # Ticking a layer in the dialog ticks its children
        depths = [0, 1, 2, 1, 0, 1]
        self.assertEqual([1, 2, 3], descendants(depths, 0))
        self.assertEqual([2], descendants(depths, 1))
        self.assertEqual([], descendants(depths, 2))
        self.assertEqual([5], descendants(depths, 4))

    def test_layers_leveldata_lacks_are_roots(self):
        # MWO's game-mode layers share id 0 and come only from the mission; names match in any case
        self.assertEqual([("incursion", 0, 1), ("Main", 0, 2)], layer_rows({"main": None}, {"Main": 2, "incursion": 1}))


class TestPlacementsFromTerrain(MatrixAssertions):
    def test_brush_matrix_passes_through(self):
        [p] = placements_from_terrain(TABLES, [BrushRecord(0, 1, BOX, BRUSH_MATRIX, -1)], {1: "main"})
        self.assertEqual(p, Placement(mesh="objects/rocks/rock_a.cgf", matrix=BRUSH_MATRIX, kind="brush",
                                      name="rock_a", layer="main", material=None, bounds=BOX))

    def test_record_bounds_are_kept_for_placeholders(self):
        records = [BrushRecord(0, 1, BOUNDS, BRUSH_MATRIX, -1), VegetationRecord(0, 0, BOUNDS, (1.0, 2.0, 3.0), 1.0, 0)]
        self.assertEqual([p.bounds for p in placements_from_terrain(TABLES, records, {})], [BOUNDS, BOUNDS])

    def test_brush_material_override(self):
        [p] = placements_from_terrain(TABLES, [BrushRecord(0, 1, BOX, BRUSH_MATRIX, 0)], {})
        self.assertEqual(p.material, "materials/rock_wet")

    def test_level_brush_path_is_kept(self):
        [p] = placements_from_terrain(TABLES, [BrushRecord(1, 1, BOX, BRUSH_MATRIX, -1)], {})
        self.assertEqual((p.mesh, p.name), ("%level%/Brush/12.cgf", "12"))

    def test_vegetation_position_scale_and_angle(self):
        # Angle byte 64 is 64 / 255 of a turn about Z (inferred, not checked against the game)
        [p] = placements_from_terrain(TABLES, [VegetationRecord(0, 0, BOX, (10.0, 20.0, 5.0), 2.0, 64)], {})
        a = 64 / 255 * 2 * math.pi
        self.assertEqual((p.mesh, p.kind, p.name, p.layer), ("objects/vegetation/grass_a.cgf", "vegetation", "grass_a", None))
        self.assertMatrixAlmostEqual(p.matrix, (2 * math.cos(a), -2 * math.sin(a), 0, 10,
                                                2 * math.sin(a), 2 * math.cos(a), 0, 20,
                                                0, 0, 2, 5))

    def test_layer_zero_and_unknown_ids_have_no_layer(self):
        records = [BrushRecord(0, 0, BOX, BRUSH_MATRIX, -1), BrushRecord(0, 7, BOX, BRUSH_MATRIX, -1)]
        self.assertEqual([p.layer for p in placements_from_terrain(TABLES, records, {0: "assault", 1: "main"})],
                         [None, None])

    def test_index_past_its_table_raises(self):
        with self.assertRaisesRegex(ValueError, "brush 5"):
            placements_from_terrain(TABLES, [BrushRecord(5, 1, BOX, BRUSH_MATRIX, -1)], {})
        with self.assertRaisesRegex(ValueError, "material 3"):
            placements_from_terrain(TABLES, [BrushRecord(0, 1, BOX, BRUSH_MATRIX, 3)], {})


class TestUseInstances(unittest.TestCase):
    def test_objects_and_instances_are_forced(self):
        self.assertFalse(use_instances('OBJECTS', 1_000_000))
        self.assertTrue(use_instances('INSTANCES', 1))

    def test_auto_switches_above_the_threshold(self):
        self.assertEqual(INSTANCES_THRESHOLD, 5000)
        self.assertFalse(use_instances('AUTO', 874))      # mechlab
        self.assertFalse(use_instances('AUTO', 5000))
        self.assertTrue(use_instances('AUTO', 5001))
        self.assertTrue(use_instances('AUTO', 17_919))    # forestcolony

    def test_unknown_mode_raises(self):
        with self.assertRaises(ValueError):
            use_instances('FAST', 10)


LEVEL = read_header(header_bytes(sectors_per_side=128))  # 8,192 m, 64 m sectors


class TestRegion(unittest.TestCase):
    def test_snaps_out_to_whole_sectors(self):
        # 1000 +- 100 = 900..1100 -> sectors 896..1152
        self.assertEqual(region_square((1000, 2000), 100, LEVEL), (896, 1856, 1152, 2112))

    def test_already_on_sector_lines(self):
        self.assertEqual(region_square((128, 128), 64, LEVEL), (64, 64, 192, 192))

    def test_clamped_to_the_level(self):
        self.assertEqual(region_square((10, 8150), 300, LEVEL), (0, 7808, 320, 8192))

    def test_no_radius_is_no_region(self):
        self.assertIsNone(region_square((10, 10), 0, LEVEL))

    def test_region_outside_the_level_raises(self):
        with self.assertRaises(ValueError):
            region_square((-500, 100), 50, LEVEL)

    def test_inside_by_position(self):
        square = (896, 1856, 1152, 2112)
        self.assertTrue(in_region(trs_matrix((900, 2000, 50), None, None), square))
        self.assertTrue(in_region(trs_matrix((1152, 1856, 0), None, None), square))  # Edges count
        self.assertFalse(in_region(trs_matrix((1153, 2000, 0), None, None), square))
        self.assertTrue(in_region(trs_matrix((0, 0, 0), None, None), None))  # No region: everything


if __name__ == "__main__":
    unittest.main()
