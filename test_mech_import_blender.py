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


class TestMechImportLeavesTheSceneAlone(unittest.TestCase):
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
        collections.set_up_collections(self.cdf)
        mech = bpy.data.collections[constants.MECH_COLLECTION]
        self.armature = bpy.data.objects.new("Skeleton", bpy.data.armatures.new("Skeleton"))
        mech.objects.link(self.armature)
        self.laser = mesh("adr_right_arm_laser", mech)   # .001: the stranger has the name
        self.damaged = mesh("adr_left_torso_damaged", mech)
        self.mech_objects = {self.armature, self.laser, self.damaged}

    def tearDown(self):
        self.folder.cleanup()

    def collections_of(self, obj):
        return {c.name for c in obj.users_collection}

    def test_sorting_moves_only_the_mechs_objects(self):
        ci.add_objects_to_collections(self.armature, self.mech_objects)
        for obj in (self.cooler, self.barrel, self.car, self.stranger):
            self.assertEqual({"Ship"}, self.collections_of(obj), obj.name)
        self.assertEqual({constants.MECH_COLLECTION}, self.collections_of(self.armature))
        self.assertEqual({constants.WEAPONS_COLLECTION}, self.collections_of(self.laser))
        self.assertEqual({constants.DAMAGED_PARTS_COLLECTION}, self.collections_of(self.damaged))

    def test_a_variant_links_the_mechs_own_weapon_not_one_of_the_same_name(self):
        resolved = {"right_arm": {"attachments": ["adr_right_arm_laser"], "unresolved": []}}
        with mock.patch.object(ci.loadouts, "resolve_variant", return_value=resolved):
            ci.apply_loadouts(self.mech_dir, self.folder.name, objects=self.mech_objects)
        self.assertIn("ADR-A", self.collections_of(self.laser))
        self.assertNotIn("ADR-A", self.collections_of(self.stranger))


    def test_the_collections_hidden_after_import_stay_out_of_renders(self):
        """The outliner eye hides a collection in the viewport only: a render drew every
        weapon, variant and damaged part (an Atlas rendered with all 211 weapons)."""
        hidden = (constants.WIDGETS_COLLECTION, constants.EMPTIES_COLLECTION, constants.WEAPONS_COLLECTION,
                  constants.DAMAGED_PARTS_COLLECTION, constants.COCKPIT_COLLECTION, "ADR-A")
        for name in hidden:
            self.assertTrue(bpy.data.collections[name].hide_render, name)
        for name in (constants.MECH_COLLECTION, constants.VARIANTS_COLLECTION):
            self.assertFalse(bpy.data.collections[name].hide_render, name)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
