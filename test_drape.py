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

from io_cryengine_importer.drape import lay_strips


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


if __name__ == "__main__":
    unittest.main()
