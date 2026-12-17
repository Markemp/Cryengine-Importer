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

from io_cryengine_importer.placements import Placement, flatten, trs_matrix
from io_cryengine_importer.prefabs import ParsedObject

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
        self.assertEqual((p.mesh, p.kind, p.name, p.material, p.layer, p.groups),
                         ("objects/rock.cgf", "brush", "rock", "objects/rock_wet", None, ()))
        self.assertMatrixAlmostEqual(p.matrix, (1, 0, 0, 1, 0, 1, 0, 2, 0, 0, 1, 3))

    def test_entities_with_a_model_are_entity_placements(self):
        tree = ParsedObject(id="{t}", name="tree", type="Entity", entity_class="MWBreakable",
                            geometry_path="objects/tree.cgf")
        geom = ParsedObject(id="{g}", name="crate", type="GeomEntity", geometry_path="objects/crate.cgf")
        placements, _ = flatten([tree, geom])
        self.assertEqual([(p.name, p.kind) for p in placements], [("tree", "entity"), ("crate", "entity")])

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


if __name__ == "__main__":
    unittest.main()
