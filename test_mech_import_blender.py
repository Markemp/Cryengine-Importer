"""Blender-side tests for the Mech importer in a scene that already has things in it.
Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_mech_import_blender.py
Fixtures: a mech folder with one variant .mdf in a temp folder, and objects built in Blender.

The importer once looked the mech's armature up as the file's first armature and sorted every
object in the file by name: an Adder imported beside a Star Citizen ship took the ship's cooler
as its rig and moved the ship's laser barrels into its Weapons collection.
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from io_cryengine_importer import Cryengine_Importer as ci, collections, constants


def mesh(name, collection):
    obj = bpy.data.objects.new(name, bpy.data.meshes.new(name))
    collection.objects.link(obj)
    return obj


class MechSceneTestCase(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        self.mech_dir = os.path.join(self.folder.name, "Objects", "mechs", "adder")
        os.makedirs(self.mech_dir)
        open(os.path.join(self.mech_dir, "adr-a.mdf"), "w").close()
        self.cdf = os.path.join(self.mech_dir, "adder.cdf")

        # What was there before: a ship with a cooler armature, laser barrels and a damaged car
        self.ship = bpy.data.collections.new("Ship")
        bpy.context.scene.collection.children.link(self.ship)
        self.cooler = bpy.data.objects.new("COOL_AEGS_S01", bpy.data.armatures.new("COOL_AEGS_S01"))
        self.ship.objects.link(self.cooler)
        self.barrel = mesh("KLWE_LaserRepeater_S1_barrel_01", self.ship)
        self.car = mesh("rivercity_car_damaged", self.ship)
        self.stranger = mesh("adr_right_arm_laser", self.ship)

        # The mech
        self.armature, self.laser, self.damaged = self.add_mech()
        self.mech_objects = {self.armature, self.laser, self.damaged}

    def add_mech(self):
        """A mech as the importer has it before sorting: armature, a weapon and a damaged part."""
        armature = bpy.data.objects.new("Skeleton", bpy.data.armatures.new("Skeleton"))
        bpy.context.scene.collection.objects.link(armature)
        collections.set_up_collections(self.cdf, armature)
        laser = mesh("adr_right_arm_laser", bpy.context.scene.collection)   # .001: the stranger has the name
        damaged = mesh("adr_left_torso_damaged", bpy.context.scene.collection)
        return armature, laser, damaged

    def tearDown(self):
        self.folder.cleanup()

    def collections_of(self, obj):
        return {c.name for c in obj.users_collection}


class TestMechImportLeavesTheSceneAlone(MechSceneTestCase):
    def test_sorting_moves_only_the_mechs_objects(self):
        ci.add_objects_to_collections(self.armature, self.mech_objects)
        for obj in (self.cooler, self.barrel, self.car, self.stranger):
            self.assertEqual({"Ship"}, self.collections_of(obj), obj.name)
        self.assertEqual({"Adder"}, self.collections_of(self.armature))
        self.assertEqual({"Adder Weapons"}, self.collections_of(self.laser))
        self.assertEqual({"Adder Damaged Parts"}, self.collections_of(self.damaged))

    def test_the_armature_is_named_after_the_mech_and_its_collection_after_it(self):
        self.assertEqual("Adder", self.armature.name)
        mechs = bpy.data.collections[constants.MECHS_COLLECTION]
        self.assertEqual(["Adder"], [c.name for c in mechs.children])
        self.assertIn(mechs, list(bpy.context.scene.collection.children))

    def test_a_variant_links_the_mechs_own_weapon_not_one_of_the_same_name(self):
        resolved = {"right_arm": {"attachments": ["adr_right_arm_laser"], "unresolved": []}}
        with mock.patch.object(ci.loadouts, "resolve_variant", return_value=resolved):
            ci.apply_loadouts(self.mech_dir, self.folder.name, objects=self.mech_objects, armature=self.armature)
        self.assertIn("Adder ADR-A", self.collections_of(self.laser))
        self.assertNotIn("Adder ADR-A", self.collections_of(self.stranger))

    def test_the_collections_hidden_after_import_stay_out_of_renders(self):
        """The outliner eye hides a collection in the viewport only: a render drew every
        weapon, variant and damaged part (an Atlas rendered with all 211 weapons)."""
        for kind in (constants.WIDGETS_COLLECTION, constants.EMPTIES_COLLECTION, constants.WEAPONS_COLLECTION,
                     constants.DAMAGED_PARTS_COLLECTION, constants.COCKPIT_COLLECTION):
            self.assertTrue(collections.mech_part(self.armature, kind).hide_render, kind)
        self.assertTrue(collections.mech_variant(self.armature, "ADR-A").hide_render)
        self.assertFalse(collections.mech_root(self.armature).hide_render)
        self.assertFalse(collections.mech_part(self.armature, constants.VARIANTS_COLLECTION).hide_render)


class TestTwoMechs(MechSceneTestCase):
    """Two Adders in one scene: the second import used to crash on the first's Mech collection."""

    def setUp(self):
        super().setUp()
        ci.add_objects_to_collections(self.armature, self.mech_objects)
        self.second = self.add_mech()
        ci.add_objects_to_collections(self.second[0], set(self.second))

    def test_each_mech_has_its_own_collections_under_mechs(self):
        mechs = bpy.data.collections[constants.MECHS_COLLECTION]
        self.assertEqual(["Adder", "Adder.001"], sorted(c.name for c in mechs.children))
        self.assertEqual("Adder.001", self.second[0].name)
        self.assertEqual({"Adder.001 Weapons"}, self.collections_of(self.second[1]))

    def test_a_part_named_like_the_first_mechs_is_still_sorted(self):
        self.assertTrue(self.second[2].name.endswith(".001"))
        self.assertEqual({"Adder.001 Damaged Parts"}, self.collections_of(self.second[2]))

    def test_mechs_is_found_again_after_being_renamed(self):
        bpy.data.collections[constants.MECHS_COLLECTION].name = "My Mechs"
        armature, *_ = self.add_mech()
        self.assertEqual(3, len(bpy.data.collections["My Mechs"].children))
        self.assertNotIn(constants.MECHS_COLLECTION, bpy.data.collections)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
