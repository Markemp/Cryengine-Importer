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
from test_characters_blender import BODY_JOINTS, CharacterTestCase, cdf, skeleton_usda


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


MALE = "objects/characters/humans/male/"
CLOTHES = MALE + "clothing/"
COMPONENTS = """<database><CharacterComponents version="6">
 <Component Name="Male" Race="Human" Gender="Male">
  <Component Name="Clothing" FilePath="humans/male/clothing/">
   <Clothing Name="Coat05_m01"><Elements>
    <SkinElement Model="coat05_torso.skin" Material="coat05.mtl" />
    <VClothElement Model="coat05_waist.skin" Material="coat05.mtl" />
   </Elements>
    <DerivedComponents><Clothing Name="Coat05_m02" /></DerivedComponents>
   </Clothing>
   <Clothing Name="Coat06_m01"><Elements><SkinElement Model="coat06.skin" Material="coat05.mtl" /></Elements></Clothing>
   <Clothing Name="KettleHat01_m01"><Elements><SkinElement Model="kettlehat.skin" Material="coat05.mtl" /></Elements></Clothing>
   <Clothing Name="Gone_m01"><Elements><SkinElement Model="gone.skin" Material="coat05.mtl" /></Elements></Clothing>
  </Component>
 </Component>
</CharacterComponents></database>"""
SLOTS = """<database><EquipmentSlots version="1">
 <EquipmentSlot Name="body_coat" />
 <EquipmentSlot ArmorTypes="CoifMail" Name="head_coif_padded" />
 <EquipmentSlot ArmorTypes="KettleHat" Name="head_helmet" RequiresFilledSlot="head_coif_padded" />
</EquipmentSlots></database>"""


class WardrobeTestCase(CastTestCase):
    """A KCD2-like male (objects/characters/humans/male/man.cdf) and his game's clothing tables."""

    def setUp(self):
        super().setUp()
        self.write(MALE + "man.chr", "chr")
        self.write(MALE + "man.usda", skeleton_usda("man", BODY_JOINTS, weighted="Root/Hips"))
        self.man = self.write(MALE + "man.cdf", f'<CharacterDefinition><Model File="{MALE}man.chr"/></CharacterDefinition>')
        for skin in ("coat05_torso", "coat05_waist", "coat06", "kettlehat"):
            self.write(CLOTHES + skin + ".skin", "skin")
            self.write(CLOTHES + skin + ".usda", skeleton_usda(skin, BODY_JOINTS + [("Root/Hips/coat_cloth", (0, 0, 0.8))],
                                                                 weighted="Root/Hips"))
        self.write("Libs/Tables/Character/CharacterComponent.xml", COMPONENTS)
        self.write("Libs/Tables/item/equipment_slot.xml", SLOTS)
        self.name = self.add()

    def worn(self):
        return sorted(o.name for o in bpy.data.objects if o.get(cast.SLOT_PROPERTY))


class TestWardrobe(WardrobeTestCase):
    def test_clothing_by_name_brings_all_its_skins_bound_to_the_character(self):
        cast.wear(self.name, "Coat05_m01", report=self.report)
        self.assertEqual(["Coat05_m01_coat05_torso", "Coat05_m01_coat05_waist"], self.worn())
        armature = bpy.data.objects[self.name]
        for mesh in (bpy.data.objects[n] for n in self.worn()):
            self.assertEqual("body_coat", mesh[cast.SLOT_PROPERTY])
            self.assertEqual(armature, next(m.object for m in mesh.modifiers if m.type == 'ARMATURE'))
            self.assertEqual(armature.users_collection, mesh.users_collection)
        self.assertIn("coat_cloth", armature.data.bones)  # Its extra bones are merged in

    def test_clothing_follows_a_placed_character(self):
        cast.place(self.name, location=(2, 0, 0), rotation=(0, 0, 90))
        cast.wear(self.name, "Coat06_m01", report=self.report)
        bpy.context.view_layer.update()
        armature, mesh = bpy.data.objects[self.name], bpy.data.objects["Coat06_m01_coat06"]
        for a, b in zip(armature.matrix_world, mesh.matrix_world):
            self.assertTrue(all(abs(x - y) < 1e-5 for x, y in zip(a, b)), (armature.matrix_world, mesh.matrix_world))

    def test_the_recipe_records_the_outfit(self):
        cast.wear(self.name, "Coat05_m01", report=self.report)
        self.assertEqual({"body_coat": "Coat05_m01"}, self.recipe()["characters"][0]["outfit"])
        self.assertEqual({"body_coat": "Coat05_m01"}, cast.outfit(self.name))

    def test_one_item_per_slot(self):
        cast.wear(self.name, "Coat05_m01", report=self.report)
        cast.wear(self.name, "Coat06_m01", report=self.report)
        self.assertEqual(["Coat06_m01_coat06"], self.worn())
        self.assertEqual({"body_coat": "Coat06_m01"}, cast.outfit(self.name))

    def test_taking_off_removes_the_slot(self):
        cast.wear(self.name, "Coat05_m01", report=self.report)
        cast.take_off(self.name, "body_coat")
        self.assertEqual([], self.worn())
        self.assertEqual({}, cast.outfit(self.name))

    def test_a_variant_wears_its_base_and_says_its_tint_is_missing(self):
        cast.wear(self.name, "Coat05_m02", report=self.report)
        self.assertEqual(["Coat05_m02_coat05_torso", "Coat05_m02_coat05_waist"], self.worn())
        self.assertTrue(any("Coat05_m02" in w and "tint" in w for w in self.report.warnings))

    def test_a_broken_slot_rule_is_reported_but_worn(self):
        cast.wear(self.name, "KettleHat01_m01", report=self.report)
        self.assertEqual(["KettleHat01_m01_kettlehat"], self.worn())
        self.assertIn("head_helmet needs head_coif_padded filled", self.report.warnings)

    def test_a_skin_file_goes_in_the_slot_named_or_its_own(self):
        cast.wear(self.name, os.path.join(self.game, CLOTHES + "coat06.skin"), report=self.report)
        cast.wear(self.name, os.path.join(self.game, CLOTHES + "kettlehat.skin"), slot="hat", report=self.report)
        self.assertEqual({"coat06": CLOTHES + "coat06.skin", "hat": CLOTHES + "kettlehat.skin"}, cast.outfit(self.name))

    def test_unknown_clothing_wears_nothing(self):
        cast.wear(self.name, "NoSuchCoat", report=self.report)
        cast.wear(self.name, "Gone_m01", report=self.report)
        self.assertEqual([], self.worn())
        self.assertEqual({}, cast.outfit(self.name))
        self.assertEqual(2, len(self.report.warnings))

    def test_the_clothing_a_character_can_wear(self):
        self.assertEqual(["Coat05_m01", "Coat05_m02", "Coat06_m01", "Gone_m01", "KettleHat01_m01"],
                         sorted(cast.wearable(self.name)))

    def test_rebuilding_dresses_the_cast_again(self):
        cast.wear(self.name, "Coat05_m01", report=self.report)
        cast.rebuild(report=self.report)
        self.assertEqual(["Coat05_m01_coat05_torso", "Coat05_m01_coat05_waist"], self.worn())



class TestWardrobeOperators(WardrobeTestCase):
    @classmethod
    def setUpClass(cls):
        import io_cryengine_importer as addon
        addon.register()
        cls.addon = addon

    @classmethod
    def tearDownClass(cls):
        cls.addon.unregister()

    def test_wearing_clothing_from_the_panel(self):
        self.assertEqual({'FINISHED'}, bpy.ops.object.cryengine_cast_wear(name=self.name, item="Coat05_m01",
                                                                          convert_models=False))
        self.assertEqual({"body_coat": "Coat05_m01"}, cast.outfit(self.name))

    def test_wearing_a_file_from_the_panel(self):
        bpy.ops.object.cryengine_cast_wear_file(name=self.name, filepath=os.path.join(self.game, CLOTHES + "coat06.skin"),
                                                slot="cloak", convert_models=False)
        self.assertEqual({"cloak": CLOTHES + "coat06.skin"}, cast.outfit(self.name))

    def test_taking_off_from_the_panel(self):
        cast.wear(self.name, "Coat05_m01", report=self.report)
        bpy.ops.object.cryengine_cast_take_off(name=self.name, slot="body_coat")
        self.assertEqual({}, cast.outfit(self.name))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
