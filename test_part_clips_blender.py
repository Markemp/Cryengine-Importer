"""Blender tests for part clips: a part's keyed nodes become bones of the mech armature it hangs on,
its clips actions of that armature (MWO weapon recoil, <part>_fire.anm through converter 2.2's -anim).
Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_part_clips_blender.py
"""

import os
import sys
import unittest

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from io_cryengine_importer import part_clips


def armature(name, bones):
    """bones: [(name, head, tail, parent)]"""
    obj = bpy.data.objects.new(name, bpy.data.armatures.new(name))
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode='EDIT')
    for bone, head, tail, parent in bones:
        eb = obj.data.edit_bones.new(bone)
        eb.head, eb.tail = head, tail
        if parent:
            eb.parent = obj.data.edit_bones[parent]
    bpy.ops.object.mode_set(mode='OBJECT')
    return obj


def mesh(name, centre, group):
    me = bpy.data.meshes.new(name)
    x, y, z = centre
    me.from_pydata([(x, y, z), (x + 0.1, y, z), (x, y + 0.1, z)], [], [(0, 1, 2)])
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    obj.vertex_groups.new(name=group).add([0, 1, 2], 1.0, 'REPLACE')
    return obj


def centre(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    e = obj.evaluated_get(dg)
    return sum((e.matrix_world @ v.co for v in e.data.vertices), Vector()) / len(e.data.vertices)


class TestPartClips(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.mech = armature("Adder", [("Forearm", (1, 0, 2), (1, 0, 3), None)])
        # The part as its -anim .usda comes in: its own armature (a joint per node), meshes bound to them
        self.part = armature("Skeleton", [("root", (0, 0, 0), (0, 0.2, 0), None),
                                          ("gun", (0.5, 0, 0), (0.5, 0.2, 0), "root")])
        self.root = mesh("adr_arm_ac10", (0.2, 0, 0), "root")
        self.barrel = mesh("barrel", (0.6, 0, 0), "gun")
        self.barrel.parent = self.root
        bpy.data.actions.new("fire")   # Another part's: this part's clip comes in as fire.001
        fire = bpy.data.actions.new("fire")
        self.part.animation_data_create().action = fire
        for frame, y in ((0, 0), (2, -0.3)):
            self.part.pose.bones["gun"].location = (0, y, 0)
            self.part.pose.bones["gun"].keyframe_insert("location", frame=frame)
        self.part.animation_data.action = fire

        record = part_clips.record(self.part, [self.root, self.barrel], self.root, Matrix.Identity(4),
                                   "Forearm", "adr_arm_ac10.usda")
        bpy.data.objects.remove(self.part)   # As the mech import does
        # The part placed on its mech bone
        self.root.parent, self.root.parent_type, self.root.parent_bone = self.mech, 'BONE', "Forearm"
        self.root.matrix_world = Matrix.Translation((1, 0, 2))
        bpy.context.view_layer.update()
        self.barrel_rest, self.root_rest = centre(self.barrel), centre(self.root)
        self.actions = part_clips.add(self.mech, [record])

    def test_keyed_nodes_become_bones_under_the_parts_bone(self):
        bone = self.mech.data.bones["adr_arm_ac10:gun"]
        self.assertEqual(bone.parent.name, "Forearm")
        self.assertAlmostEqual((bone.head_local - Vector((1.5, 0, 2))).length, 0, places=5)
        self.assertNotIn("adr_arm_ac10:root", self.mech.data.bones)   # Not keyed
        self.assertEqual([c.name for c in bone.collections], [part_clips.COLLECTION])
        self.assertFalse(self.mech.data.collections[part_clips.COLLECTION].is_visible)

    def test_their_meshes_ride_the_new_bones_where_they_were(self):
        self.assertEqual((self.barrel.parent, self.barrel.parent_type, self.barrel.parent_bone),
                         (self.mech, 'BONE', "adr_arm_ac10:gun"))
        self.assertAlmostEqual((centre(self.barrel) - self.barrel_rest).length, 0, places=5)
        self.assertEqual(self.root.parent_bone, "Forearm")

    def test_clips_are_actions_of_the_mech_named_after_the_part(self):
        self.assertEqual([a.name for a in self.actions], ["adr_arm_ac10_fire"])
        self.assertNotIn("fire.001", bpy.data.actions)
        self.assertTrue(self.actions[0].use_fake_user)

        self.mech.animation_data_create().action = self.actions[0]
        bpy.context.scene.frame_set(2)
        self.assertAlmostEqual((centre(self.barrel) - self.barrel_rest - Vector((0, -0.3, 0))).length, 0, places=4)
        self.assertAlmostEqual((centre(self.root) - self.root_rest).length, 0, places=4)   # Not keyed


class TestNoClips(unittest.TestCase):
    def test_a_part_without_clips_records_nothing(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        part = armature("Skeleton", [("root", (0, 0, 0), (0, 0.2, 0), None)])
        root = mesh("part", (0, 0, 0), "root")
        self.assertIsNone(part_clips.record(part, [root], root, Matrix.Identity(4), "Forearm", "part.usda"))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]] + (sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []))
