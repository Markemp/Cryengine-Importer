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
from unittest import mock

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from io_cryengine_importer import cast, character_import, constants, human_rig
from mathutils import Vector

from cutscene_fixtures import INTRO, INTRO_LAYER, write_level_pak
from test_characters_blender import BODY_JOINTS, CHRPARAMS, HEAD_JOINTS, POSES, CharacterTestCase, cdf, skeleton_usda
from test_npcs import DAVID, FILES as SOUL_FILES
from test_human_rig_blender import human_joints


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

    def test_a_named_character_keeps_its_name_through_a_rebuild(self):
        self.add(name="Chief")
        cast.rebuild(report=self.report)
        self.assertEqual(["Chief"], cast.characters())

    def test_taking_off_the_characters_own_piece_lasts_through_a_rebuild(self):
        name = self.add()
        cast.take_off(name, "body")  # The NPC's own shirt, under a new outfit
        meshes = lambda: sorted(o.name for o in bpy.data.objects if o.type == 'MESH')
        self.assertEqual(["head"], meshes())
        self.assertEqual(["body"], self.recipe()["characters"][0]["taken_off"])
        cast.rebuild(report=self.report)
        self.assertEqual(["head"], meshes())

    def test_wearing_in_a_taken_off_slot_puts_it_back_in_the_outfit_only(self):
        name = self.add()
        cast.take_off(name, "body")
        cast.wear(name, os.path.join(self.game, "objects/man/body.skin"), slot="body", report=self.report)
        entry = self.recipe()["characters"][0]
        self.assertEqual(([], {"body": "objects/man/body.skin"}), (entry.get("taken_off", []), entry["outfit"]))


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
    <Features><Feature Name="CoatBase" Material="Wool" /></Features>
    <DerivedComponents><Clothing Name="Coat05_m02"><Features><Feature Name="CoatBase" Material="Linen" /></Features></Clothing></DerivedComponents>
   </Clothing>
   <Clothing Name="Coat06_m01"><Elements><SkinElement Model="coat06.skin" Material="coat05.mtl" /></Elements></Clothing>
   <Clothing Name="KettleHat01_m01"><Elements><SkinElement Model="kettlehat.skin" Material="coat05.mtl" /></Elements></Clothing>
   <Clothing Name="Gone_m01"><Elements><SkinElement Model="gone.skin" Material="coat05.mtl" /></Elements></Clothing>
  </Component>
 </Component>
</CharacterComponents></database>"""
TINTS = """<database><ClothingMaterials version="1">
 <Material Name="Wool" TextureId="31" /><Material Name="Linen" TextureId="5" />
</ClothingMaterials></database>"""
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
        self.write("Libs/Tables/Character/ClothingMaterial.xml", TINTS)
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

    def test_its_skins_are_converted_with_their_clothing_mtl(self):
        # Converted without it, a clothing skin gets placeholder materials and uncombined textures
        log = os.path.join(self.game, "runs.txt")
        recorder = self.write("recorder.py", f"import sys\nopen({log!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n")
        cast.wear(self.name, "Coat05_m01", converter=[sys.executable, recorder], report=self.report)
        with open(log) as f:
            runs = f.read().lower().splitlines()
        self.assertEqual(1, len(runs))
        self.assertIn("-mtl " + CLOTHES + "coat05.mtl", runs[0])

    def test_skins_converted_with_their_mtl_arent_converted_again(self):
        for skin in ("coat05_torso", "coat05_waist"):
            path = os.path.join(self.game, CLOTHES + skin + ".usda")
            with open(path, encoding="utf-8") as f:
                text = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace("{\n    def SkelRoot", '{\n    custom string cryengine:mtl = "Objects/characters/humans/male/clothing/coat05.mtl"\n    def SkelRoot', 1))
        log = os.path.join(self.game, "runs.txt")
        recorder = self.write("recorder.py", f"import sys\nopen({log!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n")
        cast.wear(self.name, "Coat05_m01", converter=[sys.executable, recorder], report=self.report)
        self.assertFalse(os.path.exists(log))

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

    def test_a_variant_wears_its_bases_models(self):
        cast.wear(self.name, "Coat05_m02", report=self.report)
        self.assertEqual(["Coat05_m02_coat05_torso", "Coat05_m02_coat05_waist"], self.worn())

    def test_clothing_is_dressed_in_its_features_materials(self):
        with mock.patch("io_cryengine_importer.materials.dress") as dress:
            cast.wear(self.name, "Coat05_m02", unsplitter=["fixer"], report=self.report)
        meshes, piece, features, tints, basedir, command, _ = dress.call_args.args
        self.assertEqual(["Coat05_m02_coat05_torso", "Coat05_m02_coat05_waist"], sorted(m.name for m in meshes))
        self.assertEqual(("Coat05_m02", "Linen", self.game, ["fixer"]), (piece, features["CoatBase"].material, basedir, command))
        self.assertEqual({"Wool", "Linen"}, set(tints))

    def test_a_skin_file_keeps_its_own_materials(self):
        with mock.patch("io_cryengine_importer.materials.dress") as dress:
            cast.wear(self.name, os.path.join(self.game, CLOTHES + "coat06.skin"), report=self.report)
        dress.assert_not_called()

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

    def test_the_panel_passes_dds_unsplitter_when_found(self):
        with mock.patch("io_cryengine_importer.unsplitter.find", return_value="C:/tools/DDS-Unsplitter.exe"), \
                mock.patch("io_cryengine_importer.cast.wear") as wear:
            bpy.ops.object.cryengine_cast_wear(name=self.name, item="Coat05_m01", convert_models=False)
        self.assertEqual(["C:/tools/DDS-Unsplitter.exe"], wear.call_args.kwargs["unsplitter"])

    def test_taking_off_from_the_panel(self):
        cast.wear(self.name, "Coat05_m01", report=self.report)
        bpy.ops.object.cryengine_cast_take_off(name=self.name, slot="body_coat")
        self.assertEqual({}, cast.outfit(self.name))


NPC_COMPONENTS = """<database><CharacterComponents version="6">
 <Component Name="Male" Race="Human" Gender="Male">
  <Component Name="Clothing" FilePath="humans/male/clothing/">
   <Clothing Name="Coat05_m05"><Elements><SkinElement Model="coat05.skin" /></Elements></Clothing>
  </Component>
  <Head Name="m_head_049" FilePath="humans/male/head/m_head_049"><Elements><SkinElement Model="m_head_049.skin" /></Elements></Head>
  <Body Name="male_body_npc" FilePath="humans/male/body/"><Elements><SkinElement Model="male_body_torso.skin" /></Elements></Body>
  <Beard Name="m_beard_00" FilePath="humans/male/beard/"><Elements><SkinElement Model="dummy" /></Elements></Beard>
  <Beard Name="m_beard_06" FilePath="humans/male/beard/"><Elements><SkinElement Model="beards/m_beard_06.skin" /></Elements></Beard>
  <Hair Name="x_hair_14" FilePath="humans/male/hair/"><Elements><SkinElement Model="m_hair_14/m_hair_14.skin" /></Elements>
   <DerivedComponents><Hair Name="m_hair_014_black" Diffuse="#14100C" /></DerivedComponents></Hair>
 </Component>
</CharacterComponents></database>"""


class NPCTestCase(CastTestCase):
    """KCD2 NPCs built from their souls: test_npcs' tables, a male skeleton and David's parts."""

    def setUp(self):
        super().setUp()
        for path, text in SOUL_FILES.items():
            self.write(path, text)
        self.write("Libs/Tables/Character/CharacterComponent.xml", NPC_COMPONENTS)
        self.write("Libs/Tables/item/equipment_slot.xml", SLOTS)
        self.write(MALE + "skeleton/male.chr", "chr")
        self.write(MALE + "skeleton/male.usda", skeleton_usda("male", HEAD_JOINTS, weighted="Root/Hips"))
        parts = {"body/male_body_torso": "Root/Hips", "clothing/coat05": "Root/Hips",
                 "head/m_head_049/m_head_049": "Root/Hips/Head/FacialRoot/jaw", "hair/m_hair_14/m_hair_14": "Root/Hips/Head/FacialRoot/jaw",
                 "head/m_head_049/beards/m_beard_06": "Root/Hips/Head/FacialRoot/jaw"}
        for part, weighted in parts.items():
            self.write(MALE + part + ".skin", "skin")
            self.write(MALE + part + ".usda", skeleton_usda(os.path.basename(part), HEAD_JOINTS, weighted=weighted))
        self.write(MALE + "head/m_head_049/m_head_049_poses.xml", POSES)

    def npc(self, soul="tzel_david"):
        return cast.add_npc(self.game, soul, report=self.report)


class TestNPCs(NPCTestCase):
    def test_an_npc_is_its_souls_looks_and_outfit(self):
        self.assertEqual("tzel_david", self.npc())
        self.assertEqual({"body": "male_body_npc", "hair": "m_hair_014_black", "head": "m_head_049", "body_coat": "Coat05_m05"},
                         cast.outfit("tzel_david"))  # Clean-shaven: his beard wears nothing

    def test_it_is_found_by_its_soul_id_too(self):
        self.assertEqual("tzel_david", self.npc(DAVID))

    def test_its_hair_follows_its_face(self):
        self.npc()
        self.assertEqual(["body", "head", "hair", "body_coat"], list(cast.outfit("tzel_david")))
        for mesh in (o for o in bpy.data.objects if o.get(cast.SLOT_PROPERTY) in ("head", "hair")):
            self.assertEqual(["Basis", "L_turn", "C_jawDrop"], [k.name for k in mesh.data.shape_keys.key_blocks], mesh.name)

    def test_a_beard_is_its_heads_own_and_follows_the_face(self):
        self.npc()
        cast.wear("tzel_david", "m_beard_06", report=self.report)
        beard = bpy.data.objects["m_beard_06_m_beard_06"]
        self.assertEqual("beard", beard[cast.SLOT_PROPERTY])
        self.assertIsNotNone(beard.data.shape_keys)

    def test_its_hair_has_its_colour(self):
        with mock.patch("io_cryengine_importer.materials.tint") as tint:
            self.npc()
        meshes, colour = tint.call_args.args
        self.assertEqual("#14100C", colour)
        self.assertEqual({"hair"}, {m[cast.SLOT_PROPERTY] for m in meshes})

    def test_what_isnt_built_is_reported(self):
        self.npc()
        warnings = " ".join(self.report.warnings)
        self.assertIn("HoseSeparate01_mPattern01_m01", warnings)  # The tables name it; the catalogue hasn't it

    def test_the_recipe_records_the_soul_and_rebuilds_it(self):
        self.npc()
        self.assertEqual("tzel_david", self.recipe()["characters"][0]["soul"])
        cast.rebuild(report=self.report)
        self.assertEqual(["tzel_david"], cast.characters())
        self.assertEqual("tzel_david", bpy.data.objects["tzel_david"][cast.CAST_PROPERTY])

    def test_a_second_npc_of_one_soul_is_drawn_from_its_own_name(self):
        from io_cryengine_importer import npcs
        with mock.patch.object(npcs, "preset", wraps=npcs.preset) as preset:
            self.assertEqual("tzel_man_5", self.npc("tzel_man_5"))
            self.assertEqual("tzel_man_5.001", self.npc("tzel_man_5"))
        self.assertEqual(["tzel_man_5", "tzel_man_5.001"], [c.kwargs["seed"] for c in preset.call_args_list])

    def test_a_soul_that_isnt_a_human_builds_nothing(self):
        self.assertIsNone(self.npc("kmal_dog_3"))
        self.assertIsNotNone(self.report.error)
        self.assertEqual([], cast.characters())


class TestNPCOperators(TestNPCs):
    """The Cast panel's Add NPC: a game folder and a soul."""

    @classmethod
    def setUpClass(cls):
        import io_cryengine_importer as addon
        addon.register()
        cls.addon = addon

    @classmethod
    def tearDownClass(cls):
        cls.addon.unregister()

    def test_the_soul_field_suggests_the_games_named_souls(self):
        self.assertEqual(["tzel_david"], self.addon._soul_search(mock.Mock(game=self.game), bpy.context, "david"))
        self.assertEqual([], self.addon._soul_search(mock.Mock(game=os.path.join(self.game, "nowhere")), bpy.context, ""))

    def test_an_npc_is_added_from_the_panel(self):
        self.assertEqual({'FINISHED'}, bpy.ops.object.cryengine_cast_add_npc(game=self.game, soul="tzel_david", convert_models=False))
        self.assertEqual(["tzel_david"], cast.characters())

    def test_an_unknown_soul_is_refused(self):
        with self.assertRaises(RuntimeError):  # The operator reports an error
            bpy.ops.object.cryengine_cast_add_npc(game=self.game, soul="nobody", convert_models=False)
        self.assertEqual([], cast.characters())

    def test_the_game_folder_defaults_to_the_casts(self):
        self.assertEqual("", self.addon._cast_game())
        self.add()
        self.assertEqual(self.game, self.addon._cast_game())

    def test_the_panel_offers_add_npc(self):
        panel = mock.MagicMock()
        self.addon.CRYENGINE_PT_cast.draw(panel, bpy.context)
        operators = [c.args[0] for c in panel.layout.mock_calls if c[0].endswith("operator")]
        self.assertIn("object.cryengine_cast_add_npc", operators)


def crowd_layer(souls):
    """A cutscene called crowd whose actors ({name: soul id}) each play a clip of their own name."""
    entities = "".join(f'<Entity Name="{a}" Pos="0,0,0" Rotate="1,0,0,0" EntityClass="AnimChar" EntityGuid="{a}">'
                       f'<Properties><Body guidBodyPresetId="{s}"/></Properties></Entity>' for a, s in souls.items())
    nodes = "".join(f'<Node Id="{i}" Type="Entity" Name="{a}" EntityGUID="{a}"><Track paramType="Animation">'
                    f'<Key time="0" anim="{a}"/></Track></Node>' for i, a in enumerate(souls, 1))
    return (f'<Objects>{entities}<Entity Name="crowd" EntityClass="SequenceObject" EntityGuid="seq">'
            f'<Sequence Name="crowd" EndTime="1"><Nodes>{nodes}</Nodes></Sequence></Entity></Objects>')


GENERIC = "00000000-0000-0000-0000-00000000000b"  # tzel_man_5: no rule names him
DOG = "00000000-0000-0000-0000-00000000000d"


class AutoCastTestCase(NPCTestCase):
    """A cutscene in a KCD2 level (Levels/<level>/level.pak) whose actors are David, a generic man, a dog
    and someone with no soul."""

    def setUp(self):
        super().setUp()
        folder = os.path.join(self.game, "Levels", "zhelejov")
        os.makedirs(folder)
        self.pak = write_level_pak(folder, {"cin_crowd.xml": crowd_layer(
            {"david": DAVID, "man": GENERIC, "dog": DOG, "ghost": "no-such-soul"})})

    def auto_cast(self, actors=None, **options):
        return cast.auto_cast(self.pak, "crowd", actors or {}, report=self.report, **options)


class TestAutoCast(AutoCastTestCase):
    def test_named_souls_are_built_as_npcs_and_cast(self):
        self.assertEqual({"david": "tzel_david"}, self.auto_cast())
        self.assertEqual(["tzel_david"], cast.characters())
        self.assertEqual("tzel_david", self.recipe()["characters"][0]["soul"])

    def test_generic_souls_are_built_too_when_asked(self):
        self.assertEqual({"david": "tzel_david", "man": "tzel_man_5"}, self.auto_cast(named_only=False))

    def test_what_is_left_out_is_reported(self):
        self.auto_cast()
        warnings = " ".join(self.report.warnings)
        for actor in ("man", "dog", "ghost"):
            self.assertIn(actor, warnings)

    def test_the_tables_problems_are_reported_once(self):
        self.auto_cast(named_only=False)
        unreadable = [w for w in self.report.warnings if "unreadable" in w]
        self.assertTrue(unreadable)
        self.assertEqual(len(set(unreadable)), len(unreadable))

    def test_actors_already_mapped_are_kept(self):
        name = self.add()
        self.assertEqual({"david": name}, self.auto_cast({"david": name}))
        self.assertEqual([name], cast.characters())

    def test_an_npc_already_in_the_cast_is_reused(self):
        self.npc()
        self.assertEqual({"david": "tzel_david"}, self.auto_cast())
        self.assertEqual(["tzel_david"], cast.characters())

    def test_two_actors_of_one_soul_get_a_character_each(self):
        write_level_pak(os.path.dirname(self.pak), {"cin_crowd.xml": crowd_layer({"a": GENERIC, "b": GENERIC})})
        filled = self.auto_cast(named_only=False)
        self.assertEqual(2, len(set(filled.values())))
        self.assertEqual(2, len(cast.characters()))

    def test_a_level_pak_outside_a_games_levels_casts_nothing(self):
        pak = write_level_pak(self.game, {"cin_crowd.xml": crowd_layer({"david": DAVID})})
        self.assertEqual({}, cast.auto_cast(pak, "crowd", {}, report=self.report))
        self.assertIsNotNone(self.report.error)


class TestAutoCastOperators(AutoCastTestCase):
    """The Cast panel's Auto-cast: fills the chosen cutscene's empty actor fields."""

    @classmethod
    def setUpClass(cls):
        import io_cryengine_importer as addon
        addon.register()
        cls.addon = addon

    @classmethod
    def tearDownClass(cls):
        cls.addon.unregister()

    def test_auto_cast_fills_the_empty_actor_fields(self):
        bpy.ops.object.cryengine_cast_pick_cutscene(filepath=self.pak, cutscene="crowd")
        self.assertEqual({'FINISHED'}, bpy.ops.object.cryengine_cast_auto_cast(convert_models=False))
        pending = bpy.context.scene.cryengine_cutscene
        self.assertEqual({"david": "tzel_david", "man": "", "dog": "", "ghost": ""},
                         {a.actor: a.character for a in pending.actors})

    def test_the_panel_offers_auto_cast_beside_play(self):
        bpy.ops.object.cryengine_cast_pick_cutscene(filepath=self.pak, cutscene="crowd")
        panel = mock.MagicMock()
        panel.draw_cutscene = lambda pending: self.addon.CRYENGINE_PT_cast.draw_cutscene(panel, pending)
        self.addon.CRYENGINE_PT_cast.draw(panel, bpy.context)
        operators = [c.args[0] for c in panel.layout.mock_calls if c[0].endswith("operator")]
        self.assertIn("object.cryengine_cast_auto_cast", operators)


class RigTestCase(CastTestCase):
    def setUp(self):
        super().setUp()
        for name in ("man", "body", "head"):
            self.write(f"objects/man/{name}.usda", skeleton_usda(name, human_joints(), weighted="Human_Male/Hips"))
        self.name = self.add()


class TestRig(RigTestCase):
    def test_adding_a_rig_is_recorded(self):
        self.assertTrue(cast.add_rig(self.name, self.report))
        self.assertTrue(human_rig.has_rig(cast._armature(self.name)))
        self.assertTrue(cast.rigged(self.name))
        self.assertTrue(self.recipe()["characters"][0]["rig"])

    def test_rebuilding_adds_the_rig_again(self):
        cast.add_rig(self.name, self.report)
        cast.rebuild(report=self.report)
        self.assertTrue(human_rig.has_rig(cast._armature(self.name)))

    def test_removing_a_character_removes_its_widgets(self):
        cast.add_rig(self.name, self.report)
        cast.remove(self.name)
        self.assertEqual([], [o.name for o in bpy.data.objects if o.name.startswith(constants.WIDGET_PREFIX)])
        self.assertEqual([], list(bpy.data.actions))  # The finger curls

    def test_a_character_with_no_limbs_gets_no_rig(self):
        cast.remove(self.name)
        for name in ("man", "body", "head"):
            self.write(f"objects/man/{name}.usda", skeleton_usda(name, BODY_JOINTS, weighted="Root/Hips"))
        name = self.add()
        self.assertFalse(cast.add_rig(name, self.report))
        self.assertNotIn("rig", self.recipe()["characters"][0])


class TestRigOperators(RigTestCase):
    @classmethod
    def setUpClass(cls):
        import io_cryengine_importer as addon
        addon.register()
        cls.addon = addon

    @classmethod
    def tearDownClass(cls):
        cls.addon.unregister()

    def test_adding_a_rig_from_the_panel(self):
        self.assertEqual({'FINISHED'}, bpy.ops.object.cryengine_cast_add_rig(name=self.name))
        self.assertTrue(cast.rigged(self.name))


class TestCutscenes(CastTestCase):
    """A KCD2 cutscene played by the cast: actors mapped to characters, their clip keys on the NLA, its cameras."""

    def setUp(self):
        super().setUp()
        self.write("objects/man/man.chrparams", CHRPARAMS)
        self.write("Animations/man/cinematics/cin_intro/cin_intro_man.caf", "caf")
        self.pak = write_level_pak(self.game, {"cin_intro_0001.xml": INTRO_LAYER})
        self.name = self.add()

    def play(self, actors=None):
        """Add the cutscene with the clip conversion faked: each clip becomes a 4 s action (30 fps)."""
        def converted(converter, chr_path, clips, basedir):
            return [self.write(f"objects/man/man.chr_anim_{os.path.basename(c)[:-4]}.usda", "#usda 1.0\n") for c in clips]

        def action(clip, armature, in_place, name):
            made = bpy.data.actions.new(name)
            made.use_frame_range, made.frame_start, made.frame_end = True, 0, 120
            return made
        with mock.patch("io_cryengine_importer.converter.convert_animations", side_effect=converted) as self.convert, \
                mock.patch("io_cryengine_importer.animations.import_animation", side_effect=action):
            cast.add_cutscene(self.pak, INTRO, {"cin_intro_man": self.name} if actors is None else actors,
                              converter=["conv"], report=self.report)

    def strips(self):
        armature = bpy.data.objects[self.name]
        return [(track.name, s.frame_start, s.action_frame_start, s.action_frame_end, round(s.scale, 5))
                for track in armature.animation_data.nla_tracks for s in track.strips]

    def test_an_actor_stands_where_the_cutscene_puts_him(self):
        self.play()
        armature = bpy.data.objects[self.name]
        bpy.context.view_layer.update()
        self.assertEqual((100.0, 200.0, 5.0), tuple(round(v, 4) for v in armature.matrix_world.translation))
        self.assertAlmostEqual(math.radians(90), armature.matrix_world.to_euler().z, places=4)

    def test_only_his_clips_are_converted(self):
        self.play()
        self.assertEqual((["conv"], bpy.data.objects[self.name]["cryengine_chr"],
                          ["Animations/man/cinematics/cin_intro/cin_intro_man.caf"], self.game), self.convert.call_args.args)

    def test_his_clip_keys_are_strips_at_their_times(self):
        self.play()
        fps = bpy.context.scene.render.fps  # 24: the 30 fps clips are scaled to play in real time
        self.assertEqual([(INTRO, 1.0, 0.0, 60.0, round(fps / 30, 5)),
                          (INTRO, 1.0 + 2 * fps, 60.0, 120.0, round(fps / 30 / 0.5, 5))], self.strips())

    def test_his_face_plays_with_his_body(self):
        head = bpy.data.objects["head"]
        head.shape_key_add(name="Basis")
        head.shape_key_add(name="C_jawDrop")
        body = bpy.data.actions.new("man.chr_anim_cin_intro_man")  # Converted before
        body.use_fake_user = True
        character_import._facial_action("man.chr_anim_cin_intro_man_face", bpy.data.objects[self.name],
                                        {"C_jawDrop": [(0, 0.0), (120, 1.0)]})
        self.play()
        self.convert.assert_not_called()
        animation = head.data.shape_keys.animation_data
        strips = [s for track in animation.nla_tracks for s in track.strips]
        self.assertEqual([1.0, 1.0 + 2 * bpy.context.scene.render.fps], [s.frame_start for s in strips])
        self.assertTrue(all(s.action_slot for s in strips))
        bpy.context.scene.frame_set(1 + 2 * bpy.context.scene.render.fps)
        self.assertAlmostEqual(0.5, head.data.shape_keys.key_blocks["C_jawDrop"].value, places=2)

    def test_clips_left_unconverted_for_want_of_a_converter_are_reported(self):
        cast.add_cutscene(self.pak, INTRO, {"cin_intro_man": self.name}, report=self.report)
        self.assertTrue(any("cin_intro_man" in w and "Converter" in w for w in self.report.warnings), self.report.warnings)

    def test_an_actor_left_unmapped_is_left_out(self):
        self.play(actors={})
        self.assertIsNone(bpy.data.objects[self.name].animation_data)

    def test_its_cameras_cut_as_the_director_does(self):
        self.play()
        camera = bpy.data.objects["cin_intro_cam"]
        bpy.context.scene.frame_set(1)
        self.assertEqual((100.0, 190.0, 6.0), tuple(round(v, 4) for v in camera.matrix_world.translation))
        looking = camera.matrix_world.to_3x3() @ Vector((0, 0, -1))
        self.assertEqual((0.0, 1.0, 0.0), tuple(round(v, 4) for v in looking))  # Cryengine cameras look along y
        fps = bpy.context.scene.render.fps
        self.assertEqual([(1, camera), (1 + 2 * fps, camera)],
                         sorted((m.frame, m.camera) for m in bpy.context.scene.timeline_markers))

    def test_a_camera_moves_and_turns_by_its_keys(self):
        self.play()
        camera = bpy.data.objects["cin_intro_cam"]
        scene = bpy.context.scene
        scene.frame_set(1 + 4 * scene.render.fps)
        self.assertAlmostEqual(8, camera.matrix_world.translation.z, places=4)
        looking = camera.matrix_world.to_3x3() @ Vector((0, 0, -1))
        self.assertEqual((1.0, 0.0, 0.0), tuple(round(v, 4) for v in looking))

    def test_an_actor_moves_by_his_keys(self):
        self.play()
        scene = bpy.context.scene
        scene.frame_set(1 + 4 * scene.render.fps)
        self.assertAlmostEqual(102, bpy.data.objects[self.name].matrix_world.translation.x, places=4)

    def test_a_cameras_field_of_view_is_keyed(self):
        self.play()
        camera = bpy.data.objects["cin_intro_cam"].data
        scene = bpy.context.scene
        scene.frame_set(1)
        self.assertAlmostEqual(40, math.degrees(camera.angle_y), places=3)
        scene.frame_set(1 + 2 * scene.render.fps)
        self.assertAlmostEqual(20, math.degrees(camera.angle_y), places=3)

    def test_the_recipe_records_it(self):
        self.play()
        self.assertEqual([{"level": self.pak, "name": INTRO, "actors": {"cin_intro_man": self.name}, "start": 1}],
                         self.recipe()["cutscenes"])

    def test_rebuilding_plays_it_again_once(self):
        self.play()
        with mock.patch("io_cryengine_importer.converter.convert_animations") as convert:
            cast.rebuild(report=self.report)
        convert.assert_not_called()  # Its clips are still in the file
        self.assertEqual(2, len(self.strips()))
        self.assertEqual(2, len(bpy.context.scene.timeline_markers))
        self.assertEqual(["cin_intro_cam"], [o.name for o in bpy.data.objects if o.type == 'CAMERA'])


class TestCutsceneOperators(TestCutscenes):
    """The Cast panel's cutscene flow: pick a level.pak and a cutscene, map its actors, play it."""

    @classmethod
    def setUpClass(cls):
        import io_cryengine_importer as addon
        addon.register()
        cls.addon = addon

    @classmethod
    def tearDownClass(cls):
        cls.addon.unregister()

    def pick(self):
        return bpy.ops.object.cryengine_cast_pick_cutscene(filepath=self.pak, cutscene=INTRO)

    def test_the_cutscene_field_suggests_the_levels_cutscenes(self):
        picker = mock.Mock(filepath=self.pak)
        self.assertEqual([INTRO], self.addon._cutscene_search(picker, bpy.context, "intro"))
        self.assertEqual([], self.addon._cutscene_search(picker, bpy.context, "song"))

    def test_picking_a_cutscene_lists_its_actors_to_cast(self):
        self.assertEqual({'FINISHED'}, self.pick())
        pending = bpy.context.scene.cryengine_cutscene
        self.assertEqual((self.pak, INTRO), (pending.level, pending.name))
        self.assertEqual([("cin_intro_man", "")], [(a.actor, a.character) for a in pending.actors])

    def test_a_cutscene_the_level_does_not_have_is_refused(self):
        with self.assertRaises(RuntimeError):  # The operator reports an error
            bpy.ops.object.cryengine_cast_pick_cutscene(filepath=self.pak, cutscene="cin_nothing")
        self.assertEqual("", bpy.context.scene.cryengine_cutscene.name)

    def test_the_list_picker_offers_the_levels_cutscenes(self):
        picker = mock.Mock(filepath=self.pak)
        self.assertEqual([INTRO], [n for n, _, _ in self.addon._cutscene_enum(picker, bpy.context)])

    def test_a_cutscene_picked_from_the_list_lists_its_actors_to_cast(self):
        self.assertEqual({'FINISHED'}, bpy.ops.object.cryengine_cast_pick_cutscene_list(filepath=self.pak, cutscene=INTRO))
        pending = bpy.context.scene.cryengine_cutscene
        self.assertEqual((self.pak, INTRO, ["cin_intro_man"]), (pending.level, pending.name, [a.actor for a in pending.actors]))

    def test_an_empty_cutscene_field_opens_the_list(self):
        with mock.patch.object(self.addon.CastPickCutscene, "open_list", return_value={'FINISHED'}) as open_list:
            self.assertEqual({'FINISHED'}, bpy.ops.object.cryengine_cast_pick_cutscene(filepath=self.pak, cutscene=""))
        open_list.assert_called_once()

    def test_the_actor_field_suggests_the_cast(self):
        self.pick()
        actor = bpy.context.scene.cryengine_cutscene.actors[0]
        self.assertEqual([self.name], self.addon._cast_search(actor, bpy.context, ""))

    def test_playing_casts_the_mapped_actors_and_clears_the_choice(self):
        self.pick()
        bpy.context.scene.cryengine_cutscene.actors[0].character = self.name
        with mock.patch("io_cryengine_importer.cast.add_cutscene") as add:
            self.assertEqual({'FINISHED'}, bpy.ops.object.cryengine_cast_play_cutscene(convert_clips=False))
        self.assertEqual((self.pak, INTRO, {"cin_intro_man": self.name}), add.call_args.args)
        self.assertEqual("", bpy.context.scene.cryengine_cutscene.name)

    def test_the_panel_offers_a_character_for_each_actor(self):
        self.pick()
        panel = mock.MagicMock()
        panel.draw_cutscene = lambda pending: self.addon.CRYENGINE_PT_cast.draw_cutscene(panel, pending)
        self.addon.CRYENGINE_PT_cast.draw(panel, bpy.context)
        fields = [c.kwargs.get("text") for c in panel.layout.mock_calls if c[0].endswith(".prop")]
        self.assertEqual(["man"], fields)  # The actor's name without its cutscene's prefix

    def test_cancelling_clears_the_choice(self):
        self.pick()
        bpy.ops.object.cryengine_cast_cancel_cutscene()
        self.assertEqual(("", 0), (bpy.context.scene.cryengine_cutscene.name, len(bpy.context.scene.cryengine_cutscene.actors)))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
