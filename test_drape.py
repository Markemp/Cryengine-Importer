import sys
import unittest
from unittest.mock import MagicMock

for name in ("bpy", "bpy.types", "bpy.utils", "bpy.props", "bpy_extras", "bpy_extras.io_utils", "mathutils", "rna_prop_ui"):
    sys.modules[name] = MagicMock()
sys.modules["bpy"].types.Operator = type("Operator", (), {})
sys.modules["bpy"].types.Panel = type("Panel", (), {})
sys.modules["bpy_extras"].io_utils.ImportHelper = type("ImportHelper", (), {})
sys.modules["bpy_extras"].io_utils.orientation_helper = lambda **kw: lambda cls: cls
sys.modules["bpy_extras.io_utils"] = sys.modules["bpy_extras"].io_utils

import numpy as np

from io_cryengine_importer import decals as decals_module
from io_cryengine_importer.drape import Faces, grid_surface, lay_strips, model, placed, wrap


def area(points, faces):
    """The faces' areas seen from above."""
    total = 0
    for face in faces:
        x, y = points[face, 0], points[face, 1]
        total += (np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2
    return total


class TestLayStrips(unittest.TestCase):
    """Roads: strips laid onto the terrain's grid."""

    def lay(self, quads, heights=lambda x, y: 0 * x, holes=(), corner=(0, 0), size=5, spacing=4):
        x, y = np.meshgrid(np.arange(size), np.arange(size), indexing="ij")
        hole = np.zeros((size, size), bool)
        for at in holes:
            hole[at] = True
        laid = lay_strips(np.array(quads, float), heights(x * spacing, y * spacing).astype(np.float32), hole, spacing, corner)
        self.faces = np.split(np.arange(len(laid.points)), np.cumsum(laid.sizes)[:-1]) if len(laid.sizes) else []
        return laid

    def test_a_strip_follows_the_grounds_folds(self):
        laid = self.lay([[(1, 1), (1, 3), (15, 1), (15, 3)]], lambda x, y: abs(x - 8) * 0.5)
        self.assertAlmostEqual(28, area(laid.points, self.faces), places=4)
        np.testing.assert_allclose(laid.points[:, 2], abs(laid.points[:, 0] - 8) * 0.5, atol=1e-5)
        self.assertEqual((1, 15, 1, 3), (*laid.points[:, 0][[laid.points[:, 0].argmin(), laid.points[:, 0].argmax()]],
                                         *laid.points[:, 1][[laid.points[:, 1].argmin(), laid.points[:, 1].argmax()]]))
        self.assertEqual({0}, set(laid.strip))

    def test_shaded_as_the_ground_is(self):
        laid = self.lay([[(1, 1), (1, 3), (15, 1), (15, 3)]], lambda x, y: abs(x - 8) * 0.5)
        flat = np.clip((laid.points[:, :1] - 4) / 4, 0, 1)  # The fold at 8 m is rounded over the quads beside it
        rising = laid.points[:, 0] <= 8
        expected = (1 - flat) * [0.5, 0, 0] + [0, 0, 1]
        np.testing.assert_allclose(laid.normals[rising], (expected / np.linalg.norm(expected, axis=1)[:, None])[rising], atol=1e-5)

    def test_the_height_of_a_hole_does_not_shade_what_is_beside_it(self):
        laid = self.lay([[(1, 5), (1, 7), (3, 5), (3, 7)]], lambda x, y: np.where(x == 8, 900.0, 0.0), holes=[(2, j) for j in range(5)])
        np.testing.assert_allclose(laid.normals, [[0, 0, 1]] * len(laid.points), atol=1e-6)

    def test_how_far_along_and_across(self):
        for name, quad, along in (("away", [(1, 1), (1, 3), (15, 1), (15, 3)], lambda x: (x - 1) / 14),
                                  ("back", [(15, 1), (15, 3), (1, 1), (1, 3)], lambda x: (15 - x) / 14)):
            with self.subTest(name):
                laid = self.lay([quad])
                np.testing.assert_allclose(laid.along, along(laid.points[:, 0]), atol=1e-5)
                np.testing.assert_allclose(laid.across, (laid.points[:, 1] - 1) / 2, atol=1e-5)
                self.assertAlmostEqual(28, area(laid.points, self.faces), places=4)  # Facing up both ways

    def test_none_over_holes_or_past_the_terrain(self):
        laid = self.lay([[(-9, 1), (-9, 3), (20, 1), (20, 3)]], holes=[(2, 0)])
        self.assertAlmostEqual(2 * (4 + 4), area(laid.points, self.faces), places=4)  # Both quads touching the hole are gone
        self.assertEqual(0, len(self.lay([[(50, 1), (50, 3), (60, 1), (60, 3)]]).points))

    def test_degenerate_pieces_are_left_out_and_the_rest_keep_their_number(self):
        laid = self.lay([[(1, 1), (1, 1), (5, 1), (5, 3)], [(101, 1), (101, 3), (103, 1), (103, 3)]], corner=(100, 0))
        self.assertEqual({1}, set(laid.strip))
        self.assertAlmostEqual(4, area(laid.points, self.faces), places=4)

    def test_the_fold_across_a_ground_quad_is_the_meshs(self):
        """Blender splits (i, j), (i+1, j), (i+1, j+1), (i, j+1) from the first corner to the third."""
        laid = self.lay([[(0, 0), (0, 4), (4, 0), (4, 4)]], lambda x, y: np.where((x == 4) & (y == 0), 1.0, 0.0), size=2)
        middle = laid.points[np.isclose(laid.points[:, 0], laid.points[:, 1])]
        np.testing.assert_allclose(middle[:, 2], 0, atol=1e-6)
        self.assertEqual(1, laid.points[:, 2].max())


class TestWrap(unittest.TestCase):
    """Decals: what lies in a decal's box, copied."""
    AXES = np.diag([2.0, 2.0, 2.0])

    def ground(self, z=0.0, tilt=0.0):
        """A 40 m square floor of 1 m quads, rising by tilt a metre of x."""
        x, y = np.meshgrid(np.arange(-20, 21), np.arange(-20, 21), indexing="ij")
        points = np.stack([x, y, z + x * tilt], 2).reshape(-1, 3).astype(float)
        i, j = (v.ravel() for v in np.meshgrid(np.arange(40), np.arange(40), indexing="ij"))
        a, b, c, d = i * 41 + j, (i + 1) * 41 + j, (i + 1) * 41 + j + 1, i * 41 + j + 1
        normal = np.array([-tilt, 0, 1]) / np.hypot(tilt, 1)
        ids = np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])
        return Faces(points[ids], np.broadcast_to(normal, (len(ids), 3, 3)), ids)

    def test_a_placed_model_gives_only_its_faces_in_the_box(self):
        """Turned a quarter about z, scaled by 2 and moved: its faces and their normals go along."""
        corners = np.array([[(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(50, 0, 0), (51, 0, 0), (50, 1, 0)]], float)
        shape = model(corners, np.broadcast_to((1.0, 0.0, 0.0), corners.shape), np.arange(6).reshape(2, 3))
        matrix = np.array([(0, -2, 0, 10), (2, 0, 0, 20), (0, 0, 2, 30), (0, 0, 0, 1)], float)
        faces = placed(shape, matrix, np.array((10.0, 20, 30)), np.eye(3))
        np.testing.assert_allclose([[(10, 20, 30), (10, 22, 30), (8, 20, 30)]], faces.corners)
        np.testing.assert_allclose([[(0, 1, 0)] * 3], faces.normals, atol=1e-9)
        self.assertEqual([[0, 1, 2]], faces.ids.tolist())
        self.assertIsNone(placed(shape, matrix, np.array((90.0, 20, 30)), np.eye(3)))

    def test_only_the_faces_reaching_into_the_box(self):
        copy = wrap(np.array([0.5, 0.5, 0]), self.AXES, self.ground())
        self.assertEqual((-2, 3), (copy.points[:, 0].min(), copy.points[:, 0].max()))  # Whole faces: the image's edge cuts them
        self.assertEqual((6 * 6, 50 * 3), (len(copy.points), len(copy.corners)))  # Neighbours share their corners
        self.assertAlmostEqual(25, np.abs(np.cross(*(np.diff(copy.points[copy.corners].reshape(-1, 3, 3), axis=1).swapaxes(0, 1)))[:, 2]).sum() / 2)
        np.testing.assert_allclose(copy.place, (copy.points - [0.5, 0.5, 0]) / 2)
        self.assertEqual({(0, 0, 1)}, {tuple(n) for n in copy.normals})

    def test_it_reaches_less_far_in_front_than_behind(self):
        for z, reached in ((0.5, True), (0.7, False), (-1.0, True), (-1.1, False)):  # 0.3 and 0.527 of 2 m
            with self.subTest(z=z):
                self.assertEqual(reached, wrap(np.zeros(3), self.AXES, self.ground(z)) is not None)

    def test_faces_turned_away_are_left_out(self):
        self.assertIsNone(wrap(np.zeros(3), self.AXES[:, [1, 0, 2]] * [1, 1, -1], self.ground()))
        self.assertIsNotNone(wrap(np.zeros(3), self.AXES, self.ground(tilt=1)))
        self.assertIsNone(wrap(np.zeros(3), self.AXES, self.ground(tilt=1.6)))  # Past where the game's fade ends
        self.assertIsNotNone(wrap(np.zeros(3), self.AXES, self.ground(tilt=1.6), facing=0.1))  # A Star Citizen decal's own

    def test_the_grounds_faces_under_a_box(self):
        x, y = np.meshgrid(np.arange(9), np.arange(9), indexing="ij")
        heights, holes = (x * 1.0).astype(np.float32), np.zeros((9, 9), bool)
        holes[4, 4] = True
        found = lambda low, high: grid_surface(heights, holes, 2, (100, 0), np.array(low, float), np.array(high, float))
        ground = found((101, 1, 0), (105, 3, 9))
        self.assertEqual((100, 106, 0, 4), (ground.corners[..., 0].min(), ground.corners[..., 0].max(), ground.corners[..., 1].min(), ground.corners[..., 1].max()))
        self.assertEqual(3 * 2 * 2, len(ground.corners))  # 3 x 2 quads
        np.testing.assert_allclose(ground.corners[..., 2], (ground.corners[..., 0] - 100) / 2)
        np.testing.assert_allclose(ground.normals, np.broadcast_to(np.array([-1, 0, 2]) / 5 ** 0.5, ground.normals.shape), atol=1e-6)
        self.assertIsNone(found((106.5, 6.5, 0), (107, 7, 9)))  # A quad touching the hole
        self.assertIsNone(found((300, 1, 0), (301, 2, 9)))
        self.assertIsNone(found((90, 1, 0), (95, 2, 9)))

    def test_a_surface_somewhere_else(self):
        self.assertIsNone(wrap(np.array([90.0, 0, 0]), self.AXES, self.ground()))


class TestStacked(unittest.TestCase):
    """How far off the ground decals go: over those they overlap, not over every one a map has."""

    def lifts(self, *decals):
        return decals_module.stacked([order for order, _ in decals], [box for _, box in decals])

    def test_only_what_overlaps_is_stacked(self):
        box = lambda x: (x, 0, 0, x + 2, 2, 2)
        alone = self.lifts(*((order, box(order * 10)) for order in range(90)))
        self.assertLess(max(alone), decals_module.LIFT + 2 * decals_module.PRIORITY)

    def test_the_higher_is_over_those_it_overlaps_in_any_order(self):
        low, middle, high = (1, (0, 0, 0, 4, 2, 2)), (5, (3, 0, 0, 7, 2, 2)), (9, (6, 0, 0, 9, 2, 2))
        for order in ((0, 1, 2), (2, 1, 0), (1, 2, 0)):
            lifts = self.lifts(*((low, middle, high)[i] for i in order))
            by = {i: lift for i, lift in zip(order, lifts)}
            self.assertTrue(by[0] < by[1] < by[2], by)

    def test_a_deep_pile_stays_close_to_the_ground(self):
        pile = self.lifts(*((order, (0, 0, 0, 1, 1, 1)) for order in range(30)))
        self.assertEqual(sorted(pile), pile)
        self.assertLessEqual(max(pile), decals_module.LIFT + decals_module.PILE + 1e-9)

    def test_two_of_one_priority_are_a_hair_apart(self):
        a, b = self.lifts((1, (0, 0, 0, 1, 1, 1)), (1, (0, 0, 0, 1, 1, 1)))
        self.assertTrue(0 < abs(a - b) < decals_module.PRIORITY)


if __name__ == "__main__":
    unittest.main()
