"""Blender-side tests for hiding what Star Citizen's clothes cover (sc_cover.py). Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_sc_cover_blender.py
Fixtures: a made-up body of one triangle per zone; no game data needed.
"""

import os
import sys
import unittest

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from io_cryengine_importer import cast, sc_cover
from io_cryengine_importer.sc_clothing import BODY_ZONES, Clothing
from sc_fixtures import Game
from test_characters_blender import BODY_JOINTS, CharacterTestCase, skeleton_usda

BODY = Clothing("Body", {zone: 0 for zone in BODY_ZONES}, ())


class CoverTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.armature = self.link(bpy.data.objects.new("man", bpy.data.armatures.new("man")))
        self.body = self.piece("body", BODY, range(len(BODY_ZONES)))

    def link(self, obj):
        bpy.context.scene.collection.objects.link(obj)
        return obj

    def piece(self, name, clothing, places, zones=True):
        """A triangle at each of places (a zone's number: x), each its own zone, numbered its own way."""
        points = [(x + dx, dy, 0) for x in places for dx, dy in ((0, 0), (0.1, 0), (0, 0.1))]
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(points, [], [(i, i + 1, i + 2) for i in range(0, len(points), 3)])
        if zones:
            mesh.attributes.new("zone", 'INT', 'FACE').data.foreach_set("value", list(range(len(places))))
        obj = self.link(bpy.data.objects.new(name, mesh))
        obj.parent = self.armature
        sc_cover.remember(obj, clothing)
        return obj

    def shown(self, obj):
        """Where obj's visible triangles are."""
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        return sorted(round(min(evaluated.vertices[v].co.x for v in p.vertices)) for p in evaluated.polygons)

    def test_covered_zones_are_hidden_and_come_back(self):
        shirt = self.piece("shirt", Clothing("Clothing_Torso_0", {"torso01": 1, "torso03": 1}, ()),
                           [BODY_ZONES.index("torso03"), BODY_ZONES.index("torso01")])  # Its own numbers: 0 and 1
        jacket = self.piece("jacket", Clothing("Clothing_Torso_1", {"torso03": 2}, ()), [3], zones=False)
        sc_cover.cover(self.armature)
        hidden = {BODY_ZONES.index("torso01"), BODY_ZONES.index("torso03")}
        self.assertEqual([x for x in range(31) if x not in hidden], self.shown(self.body))
        self.assertEqual([BODY_ZONES.index("torso01")], self.shown(shirt))
        self.assertEqual([3], self.shown(jacket))
        for piece in (shirt, jacket):
            bpy.data.objects.remove(piece)
        sc_cover.cover(self.armature)
        self.assertEqual(list(range(31)), self.shown(self.body))
        self.assertEqual(0, len(self.body.modifiers))

    def test_an_items_piece_is_one_of_the_zones_the_item_has(self):
        # A shirt's long hem lies nearest the underwear, which trousers cover: it's still the shirt's belly
        shirt = self.piece("shirt", Clothing("Clothing_Torso_0", {"torso02": 1, "l_arm05_torso0": 1}, ()),
                           [BODY_ZONES.index("underwear")])
        self.piece("trousers", Clothing("Clothing_Legs", {"underwear": 2}, ()), [9], zones=False)
        sc_cover.cover(self.armature)
        self.assertEqual([BODY_ZONES.index("underwear")], self.shown(shirt))

    def test_an_item_hidden_whole_isnt_drawn(self):
        trousers = self.piece("trousers", Clothing("Clothing_Legs", {"l_leg01": 1}, ()), [2], zones=False)
        self.piece("suit", Clothing("Clothing_Torso_1", {"torso01": 2}, ("Clothing_Legs",)), [3], zones=False)
        sc_cover.cover(self.armature)
        self.assertEqual([], self.shown(trousers))

    def test_without_a_body_nothing_is_hidden(self):
        bpy.data.objects.remove(self.body)
        shirt = self.piece("shirt", Clothing("Clothing_Torso_0", {"torso03": 1}, ()), [0, 1])
        self.piece("jacket", Clothing("Clothing_Torso_1", {"torso03": 2}, ()), [3], zones=False)
        sc_cover.cover(self.armature)
        self.assertEqual([0, 1], self.shown(shirt))


class CastTests(CharacterTestCase):
    def test_what_is_worn_from_a_file_is_looked_up_in_the_games_database(self):
        g = Game()
        g.entity("m_body_01", None, g.model("", subs=(("Male", "objects/man/body.skin"),)), g.item_type("Char_Body"),
                 g.clothing((("torso01_zone", 0),)), folder="entities/scitem/characters/human")
        with open(os.path.join(self.game, "Game2.dcb"), "wb") as f:
            f.write(g.b.build())
        name = cast.add_character(os.path.join(self.game, "objects/man/man.chr"), report=self.report)
        self.assertTrue(cast.wear(name, os.path.join(self.game, "objects/man/body.skin"), report=self.report))
        [body] = [o for o in bpy.data.objects if o.type == 'MESH' and o.name.startswith("body")]
        self.assertEqual(Clothing("Body", {"torso01": 0}, ()), sc_cover.remembered(body))


if __name__ == "__main__":
    unittest.main(argv=[__file__])
