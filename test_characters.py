import os
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import MagicMock

# Mock Blender modules so the package imports without Blender
bpy_mock = MagicMock()
bpy_mock.types.Operator = type("Operator", (), {})
bpy_mock.types.Panel = type("Panel", (), {})
sys.modules["bpy"] = bpy_mock
sys.modules["bpy.types"] = bpy_mock.types
sys.modules["bpy.utils"] = bpy_mock.utils
sys.modules["bpy.props"] = MagicMock()
bpy_extras_mock = MagicMock()
bpy_extras_mock.io_utils.ImportHelper = type("ImportHelper", (), {})
bpy_extras_mock.io_utils.orientation_helper = lambda **kw: lambda cls: cls
sys.modules["bpy_extras"] = bpy_extras_mock
sys.modules["bpy_extras.io_utils"] = bpy_extras_mock.io_utils
sys.modules["mathutils"] = MagicMock()
sys.modules["rna_prop_ui"] = MagicMock()

from io_cryengine_importer.characters import (Attachment, Character, load_character, parse_cdf, parse_poses,
                                              pose_label, without_material_overrides, animation_databases,
                                              facial_weights, clip_folders, loose_clips, keys_body, dba_clips,
                                              clip_sources, read_chrparams)

HEAD = """<CharacterDefinition>
 <Model File="objects/characters/head/head.chr" Material="objects/characters/head/skeleton_nodraw.mtl"/>
 <AttachmentList>
  <Attachment Type="CA_SKIN" AName="mainFace" Binding="objects/characters/head/face.skin"
              Material="objects/characters/head/face_mat.mtl" Flags="0"/>
  <Attachment AName="helmet" Type="CA_BONE" Rotation="0.5,0.5,0.5,0.5" Position="1,2,3" BoneName="Bip01 Head"
              Binding="objects/characters/helmet.cgf" Flags="0"/>
  <Attachment AName="vulnerable1" Type="CA_FACE" Rotation="1,0,0,0" Position="6,2,13" BoneName="" Binding="" Flags="0"/>
 </AttachmentList>
</CharacterDefinition>"""


def element(text):
    return ET.fromstring(text)


class TestParseCdf(unittest.TestCase):
    def test_model_and_attachments(self):
        character = parse_cdf(element(HEAD))
        self.assertEqual(character.model, "objects/characters/head/head.chr")
        self.assertEqual(character.material, "objects/characters/head/skeleton_nodraw.mtl")
        skin, helmet, face = character.attachments
        self.assertEqual(skin, Attachment(name="mainFace", kind="CA_SKIN", binding="objects/characters/head/face.skin",
                                          material="objects/characters/head/face_mat.mtl"))
        self.assertEqual(helmet.bone, "Bip01 Head")
        self.assertEqual(helmet.position, (1.0, 2.0, 3.0))
        self.assertEqual(helmet.rotation, (0.5, 0.5, 0.5, 0.5))  # w, x, y, z
        self.assertEqual((face.kind, face.binding), ("CA_FACE", ""))

    def test_flags_lowest_bit_hides_an_attachment_at_start(self):
        # Crysis 3's extended magazines, destroyed parts; MWO's 6 (physicalized) and KCD2's 32 don't hide
        for flags, hidden in (("1", True), ("458753", True), ("6", False), ("0", False), (None, False)):
            extra = f' Flags="{flags}"' if flags else ""
            character = parse_cdf(element(f'<CharacterDefinition><AttachmentList><Attachment Type="CA_SKIN" AName="a"{extra}/>'
                                          '</AttachmentList></CharacterDefinition>'))
            self.assertEqual(hidden, character.attachments[0].hidden, flags)

    def test_materials_without_extension_get_mtl(self):
        # 18,239 of 18,511 .cdf Material= values (Crysis 3, MWO, KCD2) leave it out
        character = parse_cdf(element('<CharacterDefinition><Model File="a.chr" Material="objects/a/Pinger"/>'
                                      '<AttachmentList><Attachment Type="CA_SKIN" AName="s" Material="objects/a/plate"/>'
                                      '<Attachment Type="CA_SKIN" AName="t" Material="objects/a/b.MTL"/>'
                                      '</AttachmentList></CharacterDefinition>'))
        self.assertEqual(character.material, "objects/a/Pinger.mtl")
        self.assertEqual([a.material for a in character.attachments], ["objects/a/plate.mtl", "objects/a/b.MTL"])

    def test_backslashes_become_slashes(self):
        character = parse_cdf(element(r"""<CharacterDefinition><Model File="objects\a\b.chr"/>
            <AttachmentList><Attachment Type="CA_SKIN" AName="s" Binding="objects\a\s.skin"/></AttachmentList>
            </CharacterDefinition>"""))
        self.assertEqual(character.model, "objects/a/b.chr")
        self.assertEqual(character.attachments[0].binding, "objects/a/s.skin")

    def test_no_model_or_attachments(self):
        self.assertEqual(parse_cdf(element("<CharacterDefinition/>")), Character(model=None, material=None, attachments=()))


class TestGroup(unittest.TestCase):
    def group(self, kind, binding="objects/x.skin"):
        return Attachment(name="a", kind=kind, binding=binding).group

    def test_groups(self):
        self.assertEqual(self.group("CA_SKIN"), "skin")
        self.assertEqual(self.group("CA_VCLOTH"), "skin")  # Rendered cloth: a skinned mesh
        self.assertEqual(self.group("CA_BONE", "objects/x.cgf"), "bone")
        for kind in ("CA_PROX", "CA_PROW", "CA_CLOTH", "CA_CLOTH_COLLISION"):
            self.assertEqual(self.group(kind), "physics", kind)

    def test_nothing_to_import(self):
        self.assertIsNone(self.group("CA_FACE", ""))     # A socket with no model
        self.assertIsNone(self.group("CA_BONE", ""))
        self.assertIsNone(self.group("_CA_SKIN"))        # Disabled in the game's files
        self.assertIsNone(self.group("CA_SKIN", "objects/x.mtl"))  # Not a model


class TestLoadCharacter(unittest.TestCase):
    def reader(self, files):
        self.read = []

        def read(path):
            self.read.append(path)
            return element(files[path]) if path in files else None
        return read

    def test_nested_cdf_becomes_a_child_character(self):
        files = {"objects/mech.cdf": """<CharacterDefinition><Model File="objects/mech.chr"/><AttachmentList>
                    <Attachment Type="CA_BONE" AName="cockpit" BoneName="COCKPIT" Binding="objects/cockpit.cdf"/>
                    <Attachment Type="CA_BONE" AName="arm" BoneName="arm" Binding="objects/arm.cga"/>
                 </AttachmentList></CharacterDefinition>""",
                 "objects/cockpit.cdf": """<CharacterDefinition><Model File="objects/cockpit.chr"/></CharacterDefinition>"""}
        character, problems = load_character("objects/mech.cdf", self.reader(files))
        cockpit, arm = character.attachments
        self.assertEqual(cockpit.child.model, "objects/cockpit.chr")
        self.assertIsNone(arm.child)
        self.assertEqual(problems, [])

    def test_bindings_fill_named_attachments(self):
        # Crysis 3's soldier: the game puts its weapon in the empty "weapon" attachment
        files = {"man.cdf": """<CharacterDefinition><Model File="man.chr"/><AttachmentList>
                    <Attachment Type="CA_BONE" AName="Weapon" BoneName="weapon_bone"/>
                    <Attachment Type="CA_BONE" AName="left_weapon" BoneName="Lweapon_bone"/></AttachmentList></CharacterDefinition>""",
                 "rifle.cdf": "<CharacterDefinition><Model File=\"rifle.chr\"/></CharacterDefinition>"}
        for binding, material, child in (("rifle.cdf", None, "rifle.chr"), ("gun.cgf", "gun_cell.mtl", None)):
            character, _ = load_character("man.cdf", self.reader(files), bindings={"weapon": (binding, material)})
            weapon, left = character.attachments
            self.assertEqual((binding, material), (weapon.binding, weapon.material))
            self.assertEqual(child, weapon.child.model if weapon.child else None)
            self.assertEqual("", left.binding)

    def test_case_insensitive_cdf_extension(self):
        files = {"a.cdf": """<CharacterDefinition><AttachmentList>
                    <Attachment Type="CA_BONE" AName="b" BoneName="x" Binding="B.CDF"/></AttachmentList></CharacterDefinition>""",
                 "B.CDF": "<CharacterDefinition/>"}
        character, _ = load_character("a.cdf", self.reader(files))
        self.assertIsNotNone(character.attachments[0].child)

    def test_missing_top_level_file(self):
        self.assertEqual(load_character("objects/none.cdf", self.reader({})), (None, ["objects/none.cdf: not found"]))

    def test_missing_nested_cdf_is_a_problem_not_a_failure(self):
        files = {"a.cdf": """<CharacterDefinition><AttachmentList>
                    <Attachment Type="CA_BONE" AName="b" BoneName="x" Binding="gone.cdf"/></AttachmentList></CharacterDefinition>"""}
        character, problems = load_character("a.cdf", self.reader(files))
        self.assertIsNone(character.attachments[0].child)
        self.assertEqual(problems, ["gone.cdf: not found"])

    def test_unreadable_nested_cdf_is_a_problem(self):
        files = {"a.cdf": """<CharacterDefinition><AttachmentList>
                    <Attachment Type="CA_BONE" AName="b" BoneName="x" Binding="bad.cdf"/></AttachmentList></CharacterDefinition>"""}
        read = self.reader(files)

        def broken(path):
            if path == "bad.cdf":
                raise ET.ParseError("mismatched tag: line 17, column 3")
            return read(path)
        character, problems = load_character("a.cdf", broken)
        self.assertIsNone(character.attachments[0].child)
        self.assertEqual(problems, ["bad.cdf: unreadable (mismatched tag: line 17, column 3)"])

    def test_cycles_stop(self):
        files = {"a.cdf": """<CharacterDefinition><AttachmentList>
                    <Attachment Type="CA_BONE" AName="b" BoneName="x" Binding="b.cdf"/></AttachmentList></CharacterDefinition>""",
                 "b.cdf": """<CharacterDefinition><AttachmentList>
                    <Attachment Type="CA_BONE" AName="a" BoneName="x" Binding="A.cdf"/></AttachmentList></CharacterDefinition>"""}
        character, problems = load_character("a.cdf", self.reader(files))
        self.assertIsNone(character.attachments[0].child.attachments[0].child)
        self.assertEqual(problems, ["A.cdf: includes itself"])


class TestWithoutMaterialOverrides(unittest.TestCase):
    def test_attachments_lose_their_overrides_nested_too(self):
        child = Character(model="b.chr", material="b.mtl",
                          attachments=(Attachment(name="s", kind="CA_SKIN", binding="s.skin", material="preview.mtl"),))
        character = Character(model="a.chr", material="nodraw.mtl", attachments=(
            Attachment(name="body", kind="CA_SKIN", binding="body.skin", material="preview.mtl"),
            Attachment(name="bow", kind="CA_BONE", binding="b.cdf", bone="x", child=child)))
        stripped = without_material_overrides(character)
        self.assertEqual(stripped.material, "nodraw.mtl")  # The model's own: decides whether its mesh is a placeholder
        self.assertIsNone(stripped.attachments[0].material)
        self.assertIsNone(stripped.attachments[1].child.attachments[0].material)
        self.assertEqual(stripped.attachments[1].child.material, "b.mtl")


class TestAnimationDatabases(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        for name in ("Animations/humans/male/male_a.dba", "Animations/humans/male/male_b.dba",
                     "Animations/humans/male/walk.caf", "Animations/humans/facials/facials.dba"):
            path = os.path.join(self.folder.name, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").close()

    def tearDown(self):
        self.folder.cleanup()

    def test_lists_named_and_wildcard_databases_once(self):
        chrparams = ET.fromstring("""<Params><AnimationList>
            <Animation name="$AnimEventDatabase" path="animations\\humans\\male\\male.animevents"/>
            <Animation name="$TracksDatabase" path="Animations\\humans\\male\\male_a.dba" flags="persistent"/>
            <Animation name="$TracksDatabase" path="Animations\\humans\\male\\*.dba"/>
            <Animation name="$TracksDatabase" path="Animations/humans/facials/*.dba"/>
            <Animation name="$TracksDatabase" path="Animations/humans/male/missing.dba"/>
            <Animation name="*" path="*\\*.caf"/>
        </AnimationList></Params>""")
        self.assertEqual(animation_databases(chrparams, self.folder.name),
                         ["Animations/humans/facials/facials.dba", "Animations/humans/male/male_a.dba",
                          "Animations/humans/male/male_b.dba"])

    def test_none_without_an_animation_list(self):
        self.assertEqual(animation_databases(ET.fromstring("<Params/>"), self.folder.name), [])


class TestDatabaseClips(unittest.TestCase):
    """How many clips a .dba holds, read from its header: KCD2's (CrCh 0x746), MWO's (CryTek 0x745) and
    Star Citizen's (#ivo) layouts."""
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.folder.cleanup()

    def dba(self, data):
        path = os.path.join(self.folder.name, "clips.dba")
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_kcd2(self):
        # Chunk table entries: type, version (16 bits each), id, size, offset; Controller 905 starts
        # with its key position, rotation and time counts, then its clip count
        data = (b"CrCh" + struct.pack("<III", 0x746, 1, 16) + struct.pack("<HHIII", 0x100D, 0x905, 1, 16, 32)
                + struct.pack("<IIII", 23, 295, 250, 5))
        self.assertEqual(dba_clips(self.dba(data)), 5)

    def test_mwo(self):
        # Entries: type, version, offset, id, size; each chunk repeats a 16-byte header
        header = struct.pack("<IIII", 0xCCCC000D, 0x905, 44, 1)
        data = (b"CryTek\0\0" + struct.pack("<III", 0xFFFF0000, 0x745, 20) + struct.pack("<I", 1)
                + struct.pack("<IIIII", 0xCCCC000D, 0x905, 44, 1, 32) + header + struct.pack("<IIII", 916, 19189, 3036, 327))
        self.assertEqual(dba_clips(self.dba(data)), 327)

    def test_star_citizen(self):
        # Entries: type, version, offset (64 bits); the metadata chunk starts with its clip count
        data = (b"#ivo" + struct.pack("<III", 0x900, 2, 16) + struct.pack("<IIQ", 0x194FBC50, 0x900, 48)
                + struct.pack("<IIQ", 0xF7351608, 0x902, 52) + b"#dba" + struct.pack("<II", 3, 0))
        self.assertEqual(dba_clips(self.dba(data)), 3)

    def test_none_for_what_it_cant_read(self):
        self.assertIsNone(dba_clips(self.dba(b"not a database")))
        self.assertIsNone(dba_clips(self.dba(b"CrCh" + struct.pack("<III", 0x746, 1, 16))))  # Cut short
        self.assertIsNone(dba_clips(os.path.join(self.folder.name, "missing.dba")))


class TestClipFolders(unittest.TestCase):
    """Loose .caf clips a .chrparams takes by folder (KCD2: "*/*.caf" under its #filepath)."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        for name in ("Animations/humans/male/male_a.dba", "Animations/humans/male/top.caf",
                     "Animations/humans/male/aimposes/aim_bow.caf", "Animations/humans/male/aimposes/aim_sword.caf",
                     "Animations/humans/male/cinematics/cin_intro/cin_intro_henry.caf",
                     "Animations/humans/male/blendspace/walk.bspace", "Animations/other/walk.caf"):
            path = os.path.join(self.folder.name, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").close()

    def tearDown(self):
        self.folder.cleanup()

    def folders(self, entries):
        return clip_folders(ET.fromstring(f"<Params><AnimationList>{entries}</AnimationList></Params>"), self.folder.name)

    def test_a_wildcard_under_the_filepath_gives_each_folder_and_its_clip_count(self):
        self.assertEqual(self.folders(r"""
            <Animation name="$TracksDatabase" path="Animations\humans\male\*.dba"/>
            <Animation name="#filepath" path="Animations\humans\male"/>
            <Animation name="*" path="*\*.caf"/>
            <Animation name="#filepath" path="Animations\humans\male\blendspace"/>
            <Animation name="*" path="*\*.bspace"/>"""),
            [("Animations/humans/male", 1), ("Animations/humans/male/aimposes", 2),
             ("Animations/humans/male/cinematics/cin_intro", 1)])  # Recursive, the folder itself included, as the converter

    def test_a_named_clip_brings_its_folder(self):
        self.assertEqual(self.folders('<Animation name="walk" path="Animations/other/walk.caf"/>'),
                         [("Animations/other", 1)])

    def test_each_loose_clip_is_found_by_name(self):
        # A cutscene names its clips without a folder (cin_intro_henry, aim_bow)
        clips = loose_clips(ET.fromstring(r"""<Params><AnimationList>
            <Animation name="#filepath" path="Animations\humans\male"/>
            <Animation name="*" path="*\*.caf"/></AnimationList></Params>"""), self.folder.name)
        self.assertEqual("Animations/humans/male/cinematics/cin_intro/cin_intro_henry.caf", clips["cin_intro_henry"])
        self.assertEqual("Animations/humans/male/aimposes/aim_bow.caf", clips["aim_bow"])

    def test_clip_sources_are_the_databases_and_the_loose_clips_on_disk(self):
        # SC's animated doors list their clips by name under a #filepath; a missing one is left out
        sources = clip_sources(ET.fromstring(r"""<Params><AnimationList>
            <Animation name="$TracksDatabase" path="Animations\humans\male\*.dba"/>
            <Animation name="#filepath" path="Animations\humans\male\aimposes"/>
            <Animation name="bow" path="aim_bow.caf"/>
            <Animation name="gone" path="aim_gone.caf"/></AnimationList></Params>"""), self.folder.name)
        self.assertEqual(["Animations/humans/male/male_a.dba", "Animations/humans/male/aimposes/aim_bow.caf"], sources)

    def test_folders_without_clips_and_missing_files_are_left_out(self):
        self.assertEqual(self.folders("""
            <Animation name="#filepath" path="Animations/humans/facials"/>
            <Animation name="*" path="*/*.caf"/>
            <Animation name="gone" path="Animations/gone.caf"/>"""), [])


def clip_usda(joints, frames):
    """A converted clip's text as the converter writes it: one SkelAnimation, translations per frame."""
    samples = "\n".join(f"                {f}: [{', '.join(f'({x}, 0, 0)' for x in xs)}]," for f, xs in enumerate(frames))
    names = ", ".join(f'"Human_Male/{j}"' for j in joints)
    return f"""#usda 1.0
(
    timeCodesPerSecond = 30
)

def Xform "male"
{{
    def SkelRoot "Armature"
    {{
        def Skeleton "Skeleton"
        {{
            uniform token[] joints = ["Human_Male", "Human_Male/Hips"]
        }}

        def SkelAnimation "clip"
        {{
            uniform token[] joints = [{names}]
            float3[] translations.timeSamples = {{
{samples}
            }}
            quatf[] rotations.timeSamples = {{
                0: [{', '.join('(1, 0, 0, 0)' for _ in joints)}],
            }}
        }}
    }}
}}
"""


class TestReadChrparams(unittest.TestCase):
    """Crysis 3's .chrparams list their clips in another file, pulled in by $Include."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.files = {
            "Animations/human/male/male_a.dba": "",
            "Animations/human/male/idle/idle_01.caf": "",
            "Animations/human/male/player.chrparams": r"""<Params><AnimationList>
                <Animation name="$TracksDatabase" path="animations\human\male\*.dba"/>
                <Animation name="#filepath" path="animations\human\male"/>
                <Animation name="*" path="*\*.caf"/></AnimationList></Params>""",
            "Objects/human/skeleton.chrparams": r"""<Params><IK_Definition/><AnimationList>
                <Animation name="$Include" path="animations\human\male\player.chrparams"/>
                <Animation name="$Include" path="animations\human\gone.chrparams"/>
                </AnimationList></Params>""",
            "Objects/human/loop.chrparams": r"""<Params><AnimationList>
                <Animation name="$Include" path="Objects\human\loop.chrparams"/></AnimationList></Params>""",
        }
        for name, text in self.files.items():
            path = os.path.join(self.folder.name, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

    def tearDown(self):
        self.folder.cleanup()

    def read(self, name):
        return read_chrparams(os.path.join(self.folder.name, *name.split("/")), self.folder.name)

    def test_an_included_files_databases_and_clips_are_found(self):
        root = self.read("Objects/human/skeleton.chrparams")
        lower = lambda paths: [p.lower() for p in paths]  # Spelt as the .chrparams spells them, on Windows
        self.assertEqual(["animations/human/male/male_a.dba"], lower(animation_databases(root, self.folder.name)))
        clips = loose_clips(root, self.folder.name)
        self.assertEqual((["idle_01"], ["animations/human/male/idle/idle_01.caf"]), (list(clips), lower(clips.values())))

    def test_an_include_loop_ends(self):
        self.assertEqual([], animation_databases(self.read("Objects/human/loop.chrparams"), self.folder.name))


class TestFacialWeights(unittest.TestCase):
    def test_each_pose_weight_by_frame_from_its_track_x(self):
        text = clip_usda(["FA_POSE_C_jawDrop", "blend_control_01", "FA_POSE_L_smile"],
                         [(0, 0.3, 0.25), (0.5, 0.1, 1)])
        self.assertEqual(facial_weights(text), {"C_jawDrop": [(0, 0.0), (1, 0.5)], "L_smile": [(0, 0.25), (1, 1.0)]})

    def test_a_clip_of_bones_has_none(self):
        self.assertEqual(facial_weights(clip_usda(["Hips", "Hips/Spine"], [(0.1, 0.2)])), {})

    def test_a_facial_clip_keys_only_a_few_helper_bones(self):
        helpers = ["Hips/Head/eye_left_bone", "Hips/Head/eye_right_bone", "camera", "Spine_IKTarget"]
        self.assertFalse(keys_body(clip_usda(["FA_POSE_C_jawDrop", *helpers], [(0.5, 0, 0, 0, 0)])))

    def test_a_cutscene_clip_keys_face_and_body(self):
        bones = [f"Hips/bone_{i}" for i in range(30)]
        self.assertTrue(keys_body(clip_usda(["FA_POSE_C_jawDrop", *bones], [(0.5, *[0] * 30)])))


class TestPoses(unittest.TestCase):
    def test_deltas_per_pose(self):
        poses = parse_poses(element("""<Head Name="h"><Poses>
            <Pose Name="FA_POSE_C_jawDrop"><JointDelta Name="jaw" DeltaR="0.1,0,0" DeltaT="0,0,-0.01"/>
                                         <JointDelta Name="lip" DeltaR="0,0.2,0"/></Pose>
            <Pose Name="FA_POSE_C_placeholder01"/></Poses></Head>"""))
        self.assertEqual(poses, {"FA_POSE_C_jawDrop": [("jaw", (0.0, 0.0, -0.01), (0.1, 0.0, 0.0)),
                                                        ("lip", (0.0, 0.0, 0.0), (0.0, 0.2, 0.0))],
                                 "FA_POSE_C_placeholder01": []})

    def test_label_drops_the_prefix(self):
        self.assertEqual(pose_label("FA_POSE_L_smileOpen"), "L_smileOpen")
        self.assertEqual(pose_label("L_blink"), "L_blink")  # Henry's file has no prefix


if __name__ == "__main__":
    unittest.main()
