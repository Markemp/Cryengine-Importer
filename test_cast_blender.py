"""Blender-side tests for the Cast (cast.py): a scene's characters, placed around a scene-origin
empty and recorded in a JSON recipe the scene can be rebuilt from. Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_cast_blender.py
Fixtures: test_characters_blender's man (.chr with body and head skins); no game data needed.
"""

import json
import math
import os
import sys
import unittest

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from io_cryengine_importer import cast
from test_characters_blender import CharacterTestCase, cdf


class CastTestCase(CharacterTestCase):
    def setUp(self):
        super().setUp()
        self.man = self.write("objects/man/man.cdf", cdf())

    def add(self, **options):
        return cast.add_character(self.man, report=self.report, **options)

    def recipe(self):
        return json.loads(bpy.data.texts[cast.RECIPE].as_string())


class TestAddCharacter(CastTestCase):
    def test_a_character_hangs_on_the_scene_origin(self):
        name = self.add()
        armature = bpy.data.objects[name]
        self.assertEqual('ARMATURE', armature.type)
        self.assertEqual(bpy.data.objects[cast.ORIGIN], armature.parent)
        self.assertEqual(["man"], cast.characters())

    def test_it_is_placed_where_asked(self):
        armature = bpy.data.objects[self.add(location=(1, 2, 0), rotation=(0, 0, 90))]
        bpy.context.view_layer.update()
        self.assertEqual((1.0, 2.0, 0.0), tuple(round(v, 5) for v in armature.matrix_world.translation))
        self.assertAlmostEqual(math.radians(90), armature.matrix_world.to_euler().z, places=5)

    def test_the_recipe_records_it_game_relative(self):
        self.add(location=(1, 2, 0), rotation=(0, 0, 90))
        self.assertEqual({"version": 1, "characters": [{"name": "man", "model": "objects/man/man.cdf", "game": self.game,
                                                         "location": [1, 2, 0], "rotation": [0, 0, 90]}]},
                         self.recipe())

    def test_the_same_model_twice_gives_two_characters(self):
        first, second = self.add(), self.add()
        self.assertNotEqual(first, second)
        self.assertEqual([first, second], cast.characters())

    def test_a_model_that_cant_be_imported_adds_nothing(self):
        self.assertIsNone(cast.add_character(os.path.join(self.game, "objects/man/missing.cdf"), report=self.report))
        self.assertEqual([], cast.characters())


class TestEditCast(CastTestCase):
    def test_placing_moves_it_and_updates_the_recipe(self):
        name = self.add()
        cast.place(name, location=(3, 0, 0), rotation=(0, 0, 45))
        self.assertEqual((3.0, 0.0, 0.0), tuple(bpy.data.objects[name].location))
        self.assertEqual(([3, 0, 0], [0, 0, 45]), (self.recipe()["characters"][0]["location"],
                                                   self.recipe()["characters"][0]["rotation"]))

    def test_removing_deletes_its_objects_and_recipe_entry(self):
        name = self.add()
        cast.remove(name)
        self.assertEqual([], cast.characters())
        self.assertEqual([], [o.name for o in bpy.data.objects if o.name != cast.ORIGIN])

    def test_rebuilding_brings_the_cast_back_from_the_recipe(self):
        name = self.add(location=(1, 2, 0))
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj)
        cast.rebuild(report=self.report)
        self.assertEqual(["man"], cast.characters())
        self.assertEqual((1.0, 2.0, 0.0), tuple(bpy.data.objects[name].location))

    def test_rebuilding_replaces_the_characters_already_there(self):
        self.add()
        cast.rebuild(report=self.report)
        self.assertEqual(1, len([o for o in bpy.data.objects if o.type == 'ARMATURE']))


class TestCastOperators(CastTestCase):
    @classmethod
    def setUpClass(cls):
        import io_cryengine_importer as addon
        addon.register()
        cls.addon = addon

    @classmethod
    def tearDownClass(cls):
        cls.addon.unregister()

    def test_a_character_is_added_from_the_panel(self):
        self.assertEqual({'FINISHED'}, bpy.ops.object.cryengine_cast_add(filepath=self.man, convert_models=False))
        self.assertEqual(["man"], cast.characters())

    def test_selecting_makes_its_armature_active(self):
        name = self.add()
        bpy.ops.object.cryengine_cast_select(name=name)
        self.assertEqual(name, bpy.context.view_layer.objects.active.name)

    def test_removing_and_rebuilding_from_the_panel(self):
        name = self.add()
        bpy.ops.object.cryengine_cast_rebuild(convert_models=False)
        self.assertEqual([name], cast.characters())
        bpy.ops.object.cryengine_cast_remove(name=name)
        self.assertEqual([], cast.characters())

    def test_the_panel_is_registered(self):
        self.assertTrue(hasattr(bpy.types, "CRYENGINE_PT_cast"))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
