"""Blender-side tests for io_cryengine_importer/instancing.py.

Run inside Blender:
    blender -b --factory-startup --python-exit-code 1 --python test_instancing_blender.py
Fixtures are tiny .usda files written to a temp folder; no game data needed.
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from io_cryengine_importer.instancing import load_prototype, place_instances, place_matrices, place_objects
from io_cryengine_importer.placements import Placement, trs_matrix

TRIANGLE = """
        def Mesh "{name}"
        {{
            int[] faceVertexCounts = [3]
            int[] faceVertexIndices = [0, 1, 2]
            point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
        }}"""


def usda(*parts):
    """A model like the converter writes: root Xform, one Xform per node holding its mesh.
    parts: (name, (x, y, z) node translation)."""
    nodes = "".join(f"""
    def Xform "{name}_node"
    {{
        double3 xformOp:translate = {offset}
        uniform token[] xformOpOrder = ["xformOp:translate"]{TRIANGLE.format(name=name)}
    }}""" for name, offset in parts)
    return f'#usda 1.0\n(\n    defaultPrim = "root"\n    metersPerUnit = 1\n    upAxis = "Z"\n)\n\ndef Xform "root"\n{{{nodes}\n}}\n'


def rendered_middle(folder, eye, angle):
    """The colour in the middle of the view straight down from eye."""
    camera = bpy.data.objects.new("Eye", bpy.data.cameras.new("Eye"))
    camera.location = eye
    camera.data.clip_end, camera.data.angle = 100000, angle
    scene = bpy.context.scene
    scene.collection.objects.link(camera)
    scene.camera, scene.view_settings.view_transform = camera, 'Raw'
    scene.render.resolution_x = scene.render.resolution_y = 8
    scene.render.image_settings.file_format = 'OPEN_EXR'
    scene.render.filepath = os.path.join(folder, "middle.exr")
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(scene.render.filepath)
    middle = tuple(image.pixels[(4 * 8 + 4) * 4:][:3])
    bpy.data.images.remove(image)
    return middle


class BlenderTestCase(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.folder = tempfile.TemporaryDirectory()
        self.collection = bpy.data.collections.new("Prototypes")
        bpy.context.scene.collection.children.link(self.collection)

    def tearDown(self):
        self.folder.cleanup()

    def write(self, name, text):
        path = os.path.join(self.folder.name, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path


class TestLoadPrototype(BlenderTestCase):
    def test_imports_once_per_path(self):
        path = self.write("rock.usda", usda(("rock", (5, 0, 0))))
        cache = {}
        first = load_prototype(path, self.collection, cache)
        meshes = len(bpy.data.meshes)
        second = load_prototype(path, self.collection, cache)
        self.assertIs(first, second)
        self.assertEqual(len(bpy.data.meshes), meshes)
        self.assertEqual(meshes, 1)

    def test_prototype_lives_only_in_the_given_collection(self):
        path = self.write("rock.usda", usda(("rock", (5, 0, 0))))
        prototype = load_prototype(path, self.collection, {})
        self.assertEqual([c.name for c in prototype.users_collection], ["Prototypes"])

    def test_usd_hierarchy_empties_are_removed(self):
        path = self.write("rock.usda", usda(("rock", (5, 0, 0))))
        load_prototype(path, self.collection, {})
        self.assertEqual([o.type for o in bpy.data.objects], ["MESH"])

    def test_missing_file_is_none_and_remembered(self):
        cache = {}
        missing = os.path.join(self.folder.name, "missing.usda")
        self.assertIsNone(load_prototype(missing, self.collection, cache))
        self.assertIn(missing, cache)


class TestPrototypeCleanup(BlenderTestCase):
    def test_single_mesh_ignores_its_node_transform(self):
        # A single-node .cgf's node transform is where it sat in the artist's scene; CryEngine ignores it
        path = self.write("rock.usda", usda(("rock", (5, 0, 0))))
        prototype = load_prototype(path, self.collection, {})
        self.assertEqual(prototype.type, 'MESH')
        self.assertEqual(tuple(prototype.matrix_world.translation), (0, 0, 0))

    def test_mesh_named_like_its_root_keeps_the_plain_name(self):
        # The converter names the root Xform, the node and the mesh alike; Blender gives the
        # root empty the plain name, so the mesh arrives as "skydome.001"
        path = self.write("skydome.usda", usda(("skydome", (0, 0, 0))).replace('def Xform "root"', 'def Xform "skydome"')
                          .replace('defaultPrim = "root"', 'defaultPrim = "skydome"'))
        prototype = load_prototype(path, self.collection, {})
        self.assertEqual((prototype.name, prototype["cryengine_name"]), ("skydome (prototype)", "skydome"))

    def test_multi_mesh_keeps_model_local_positions_under_a_container(self):
        path = self.write("crane.usda", usda(("arm", (5, 0, 0)), ("base", (0, 3, 0))))
        prototype = load_prototype(path, self.collection, {})
        self.assertEqual((prototype.type, prototype.name), ('EMPTY', "crane (prototype)"))
        self.assertEqual(tuple(prototype.matrix_world.translation), (0, 0, 0))
        parts = {c["cryengine_name"]: tuple(c.matrix_local.translation) for c in prototype.children}
        self.assertEqual(parts, {"arm": (5, 0, 0), "base": (0, 3, 0)})
        self.assertEqual({c.users_collection[0].name for c in prototype.children}, {"Prototypes"})

    def test_occluder_is_dropped_but_still_counts_as_a_node(self):
        # Converted models like cv_boulder_a carry an _occlusion_* mesh the game never draws.
        # The model is still multi-node in the game, so the kept mesh keeps its node transform.
        path = self.write("boulder.usda", usda(("boulder", (-128, 98, -3)), ("_occlusion_boulder", (0, 0, 0))))
        prototype = load_prototype(path, self.collection, {})
        self.assertEqual([c.name for c in prototype.children], ["boulder (prototype)"])
        self.assertEqual(tuple(prototype.children[0].matrix_local.translation), (-128, 98, -3))
        self.assertNotIn("_occlusion_boulder", bpy.data.objects)
        self.assertEqual(len(bpy.data.meshes), 1)

    def test_shadow_proxy_is_dropped(self):
        # KCD2 buildings carry a shadowproxy_* mesh, drawn only into shadow maps, on top of the real one.
        path = self.write("house.usda", usda(("WH_MergeNode017", (0, 0, 0)), ("shadowproxy_house", (0, 0, 0))))
        prototype = load_prototype(path, self.collection, {})
        self.assertEqual([c.name for c in prototype.children], ["WH_MergeNode017 (prototype)"])
        self.assertNotIn("shadowproxy_house", bpy.data.objects)

    def test_an_asset_import_hides_meshes_the_game_never_draws(self):
        from io_cryengine_importer import Cryengine_Importer
        path = self.write("house.usda", usda(("house", (0, 0, 0)), ("shadowproxy_house", (0, 0, 0)),
                                             ("_occlusion_house", (0, 0, 0))))
        Cryengine_Importer.import_asset_geometry(path)
        hidden = {o.name for o in bpy.data.objects if o.type == 'MESH' and o.hide_get() and o.hide_render}
        self.assertEqual({"shadowproxy_house", "_occlusion_house"}, hidden)
        self.assertTrue(bpy.data.objects["house"].visible_get())

    def test_occluder_only_model_is_none(self):
        path = self.write("occluder.usda", usda(("_occlusion_box", (0, 0, 0))))
        self.assertIsNone(load_prototype(path, self.collection, {}))
        self.assertEqual(len(bpy.data.objects), 0)


QUARTER_TURN_Z = (0.7071068, 0.0, 0.0, 0.7071068)


def placement(name, pos, rotate=None, mesh="rock.cgf"):
    return Placement(mesh=mesh, matrix=trs_matrix(pos, rotate, None), kind="brush", name=name)


class TestPlaceObjects(BlenderTestCase):
    def setUp(self):
        super().setUp()
        self.target = bpy.data.collections.new("Brushes")
        bpy.context.scene.collection.children.link(self.target)

    def assertWorld(self, obj, matrix):
        for r in range(3):
            for c in range(4):
                self.assertAlmostEqual(obj.matrix_world[r][c], matrix[r * 4 + c], places=5)

    def test_placed_objects_get_the_plain_names(self):
        prototype = load_prototype(self.write("crane.usda", usda(("arm", (5, 0, 0)), ("base", (0, 3, 0)))),
                                   self.collection, {})
        [(_, container)], _ = place_objects([placement("crane", (0, 0, 0))], self.target, lambda _: prototype)
        self.assertEqual((container.name, sorted(c.name for c in container.children)), ("crane", ["arm", "base"]))

    def test_copies_share_the_prototype_mesh(self):
        prototype = load_prototype(self.write("rock.usda", usda(("rock", (5, 0, 0)))), self.collection, {})
        places = [placement("rock_a", (1, 0, 0)), placement("rock_b", (0, 2, 0), QUARTER_TURN_Z),
                  placement("rock_c", (0, 0, 3))]
        placed, missing = place_objects(places, self.target, lambda p: prototype)
        self.assertEqual(missing, [])
        self.assertEqual([o.name for _, o in placed], ["rock_a", "rock_b", "rock_c"])
        self.assertEqual({o.data for _, o in placed}, {prototype.data})
        for p, obj in placed:
            self.assertWorld(obj, p.matrix)
            self.assertEqual([c.name for c in obj.users_collection], ["Brushes"])
        self.assertEqual(len(self.collection.objects), 1)

    def test_multi_mesh_copy_is_a_container_with_shared_parts(self):
        prototype = load_prototype(self.write("crane.usda", usda(("arm", (5, 0, 0)), ("base", (0, 3, 0)))),
                                   self.collection, {})
        p = placement("crane_1", (100, 0, 0), QUARTER_TURN_Z)
        [(_, container)], _ = place_objects([p], self.target, lambda _: prototype)
        self.assertEqual((container.type, container.name), ('EMPTY', "crane_1"))
        self.assertWorld(container, p.matrix)
        bpy.context.view_layer.update()  # Children's world matrices are evaluated lazily
        arm = next(c for c in container.children if c.name == "arm")
        self.assertAlmostEqual(arm.matrix_world.translation.x, 100, places=4)  # (5, 0, 0) turned onto +Y
        self.assertAlmostEqual(arm.matrix_world.translation.y, 5, places=4)
        self.assertEqual({c.users_collection[0].name for c in container.children}, {"Brushes"})

    def test_placements_without_a_prototype_are_returned(self):
        p = placement("ghost", (0, 0, 0))
        placed, missing = place_objects([p], self.target, lambda _: None)
        self.assertEqual((placed, missing), ([], [p]))


class TestOverridePrototypes(BlenderTestCase):
    """materials.apply_mtl_override itself is tested in test_materials and was checked
    on real prefabs (#59); here it is replaced to test the prototype wiring around it."""

    def setUp(self):
        super().setUp()
        self.override_material = bpy.data.materials.new("night_mtl_doors")
        self.calls = []
        self.found = True

        def apply(usd_file, objects, override_mtl, file_extension):
            self.calls.append((usd_file, sorted(o.name for o in objects), override_mtl))
            for obj in objects:
                obj.data.materials.clear()
                obj.data.materials.append(self.override_material)
            return self.found

        patcher = mock.patch("io_cryengine_importer.materials.apply_mtl_override", apply)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.warnings = []
        self.report = mock.Mock(add_warning=self.warnings.append)

    def load(self, path, override, cache):
        return load_prototype(path, self.collection, cache, override=override, report=self.report)

    def test_override_gets_its_own_mesh_and_leaves_the_base_alone(self):
        path = self.write("rock.usda", usda(("rock", (5, 0, 0))))
        cache = {}
        base = self.load(path, None, cache)
        night = self.load(path, "objects/rock_night.mtl", cache)
        self.assertIsNot(night, base)
        self.assertIsNot(night.data, base.data)
        self.assertEqual(list(night.data.materials), [self.override_material])
        self.assertNotIn(self.override_material, list(base.data.materials))
        self.assertEqual(self.calls, [(path, [night.name], "objects/rock_night.mtl")])
        self.assertEqual([c.name for c in night.users_collection], ["Prototypes"])

    def test_override_is_cached_and_imports_the_model_once(self):
        path = self.write("rock.usda", usda(("rock", (5, 0, 0))))
        cache = {}
        first = self.load(path, "objects/rock_night.mtl", cache)
        self.assertIs(self.load(path, "objects/rock_night.mtl", cache), first)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(bpy.data.meshes), 2)  # Base + override copy

    def test_multi_mesh_override_copies_every_part(self):
        path = self.write("crane.usda", usda(("arm", (5, 0, 0)), ("base", (0, 3, 0))))
        cache = {}
        base = self.load(path, None, cache)
        night = self.load(path, "objects/crane_night.mtl", cache)
        self.assertEqual(night.type, 'EMPTY')
        self.assertEqual({tuple(c.matrix_local.translation) for c in night.children}, {(5, 0, 0), (0, 3, 0)})
        self.assertFalse({c.data for c in night.children} & {c.data for c in base.children})
        self.assertEqual(len(self.calls[0][1]), 2)

    def test_missing_override_mtl_keeps_the_model_and_warns(self):
        self.found = False
        path = self.write("rock.usda", usda(("rock", (5, 0, 0))))
        cache = {}
        night = self.load(path, "objects/rock_night.mtl", cache)
        self.assertIs(night, self.load(path, None, cache))
        self.assertEqual(len(bpy.data.meshes), 1)
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("objects/rock_night.mtl", self.warnings[0])


class TestPlaceInstances(BlenderTestCase):
    def setUp(self):
        super().setUp()
        self.target = bpy.data.collections.new("Brushes")
        bpy.context.scene.collection.children.link(self.target)
        bpy.context.view_layer.layer_collection.children["Prototypes"].exclude = True
        self.rock = load_prototype(self.write("rock.usda", usda(("rock", (5, 0, 0)))), self.collection, {})
        self.crane = load_prototype(self.write("crane.usda", usda(("arm", (5, 0, 0)), ("base", (0, 3, 0)))),
                                    self.collection, {})
        self.places = [
            Placement("rock.cgf", trs_matrix((1, 2, 3), None, None), "brush", "rock_a"),
            Placement("rock.cgf", trs_matrix((-4, 0, 0), QUARTER_TURN_Z, (1, 2, 3)), "brush", "rock_b"),
            Placement("crane.cgf", trs_matrix((100, 0, 0), QUARTER_TURN_Z, None), "brush", "crane_1"),
            Placement("ghost.cgf", trs_matrix((0, 0, 0), None, None), "brush", "ghost"),
        ]
        self.prototype_for = {"rock.cgf": self.rock, "crane.cgf": self.crane, "ghost.cgf": None}.get

    def evaluated_instances(self):
        """(mesh name, rounded world matrix) for every instanced mesh in the evaluated scene."""
        depsgraph = bpy.context.evaluated_depsgraph_get()
        return sorted((inst.object.data.name, tuple(round(v, 3) for row in inst.matrix_world for v in row))
                      for inst in depsgraph.object_instances if inst.is_instance and inst.object.type == 'MESH')

    def test_instances_match_objects_mode(self):
        points, missing = place_instances(self.places, self.target, lambda p: self.prototype_for(p.mesh))
        self.assertEqual(missing, [self.places[3]])
        instanced = self.evaluated_instances()

        # The same placements as real objects, in a scratch collection, give the expected matrices
        scratch = bpy.data.collections.new("Scratch")
        bpy.context.scene.collection.children.link(scratch)
        for obj in points:
            obj.hide_viewport = True
        placed, _ = place_objects(self.places, scratch, lambda p: self.prototype_for(p.mesh))
        bpy.context.view_layer.update()
        expected = sorted((o.data.name, tuple(round(v, 3) for row in o.matrix_world for v in row))
                          for _, root in placed for o in [root, *root.children] if o.type == 'MESH')
        self.assertEqual(len(instanced), 4)  # Two rocks + the crane's two parts
        self.assertEqual(instanced, expected)

    def test_one_point_object_per_prototype_and_one_node_group(self):
        points, _ = place_instances(self.places, self.target, lambda p: self.prototype_for(p.mesh))
        self.assertEqual(sorted((o.name, len(o.data.vertices)) for o in points), [("crane_1 instances", 1), ("rock_a instances", 2)])
        self.assertEqual({o.modifiers[0].node_group for o in points}, {bpy.data.node_groups["CryEngine Instances"]})
        self.assertEqual(len(bpy.data.node_groups), 1)
        self.assertEqual({c.name for o in points for c in o.users_collection}, {"Brushes"})

    def test_point_objects_are_named_after_the_placement(self):
        # Level brushes' meshes are all "Merged"; the placement name (brush/10.cgf -> "10") tells them apart
        named = [placement("10", (0, 0, 0)), placement("10", (5, 0, 0))]
        [points], _ = place_instances(named, self.target, lambda p: self.rock)
        self.assertEqual(points.name, "10 instances")

    def test_a_second_call_reuses_the_node_group(self):
        place_instances(self.places[:1], self.target, lambda p: self.rock)
        other = bpy.data.collections.new("Vegetation")
        bpy.context.scene.collection.children.link(other)
        place_instances(self.places[:1], other, lambda p: self.rock)
        self.assertEqual(len(bpy.data.node_groups), 1)

    def test_matrices_place_as_placements_do(self):
        # Crysis 3's ground cover comes as flat arrays (1.7 million instances in Fields), not placements
        place_instances(self.places[:2], self.target, lambda p: self.rock)
        expected = self.evaluated_instances()
        for obj in list(self.target.objects):
            bpy.data.objects.remove(obj)
        column_major = lambda m: [m[r * 4 + c] if r < 3 else float(c == 3) for c in range(4) for r in range(4)]
        positions = [v for p in self.places[:2] for v in p.matrix[3::4]]
        matrices = [v for p in self.places[:2] for v in column_major(p.matrix)]
        points = place_matrices("grass", positions, matrices, self.target, self.rock)
        self.assertEqual(("grass instances", 2), (points.name, len(points.data.vertices)))
        self.assertEqual(expected, self.evaluated_instances())


if __name__ == "__main__":
    result = unittest.main(argv=[sys.argv[0]], exit=False).result
    sys.exit(0 if result.wasSuccessful() else 1)
