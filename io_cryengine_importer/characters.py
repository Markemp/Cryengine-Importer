"""Character definitions (.cdf): the skeleton and what is attached to it. No bpy.

Paths stay game-relative with forward slashes; the caller's read() resolves them.
"""

from dataclasses import dataclass, replace
import collections
import fnmatch
import glob
import os
import posixpath
import re
import struct
import xml.etree.ElementTree as ET

MODEL_EXTENSIONS = (".skin", ".cgf", ".cga", ".chr")
_GROUPS = {"CA_SKIN": "skin", "CA_VCLOTH": "skin", "CA_BONE": "bone",
           "CA_PROX": "physics", "CA_PROW": "physics", "CA_CLOTH": "physics", "CA_CLOTH_COLLISION": "physics"}


HIDE_FLAG = 1  # CryEngine's FLAGS_ATTACH_HIDE_ATTACHMENT


@dataclass(frozen=True)
class Attachment:
    name: str
    kind: str                   # CA_SKIN, CA_BONE, CA_PROX, ...
    binding: str                # Game-relative model (or .cdf) path; "" for a socket
    material: str = None        # Game-relative .mtl override
    bone: str = None
    position: tuple = None      # Character space
    rotation: tuple = None      # Quaternion w, x, y, z
    child: "Character" = None   # The nested character when binding is a .cdf
    hidden: bool = False        # Hidden until the game shows it (Flags bit 0: extended magazines, destroyed parts)

    @property
    def group(self):
        """'skin', 'bone' or 'physics'; None when there is nothing to import
        (a socket, a disabled attachment, or a binding that isn't a model)."""
        is_model = self.binding.lower().endswith(MODEL_EXTENSIONS) or self.is_character
        return _GROUPS.get(self.kind) if is_model else None

    @property
    def is_character(self):
        return self.binding.lower().endswith(".cdf")


@dataclass(frozen=True)
class Character:
    model: str          # Game-relative .chr (the skeleton), or None
    material: str
    attachments: tuple


def parse_cdf(root):
    """A Character from a .cdf's root element (nested .cdf files not loaded)."""
    model = root.find("Model")
    return Character(model=_path(model, "File"), material=_mtl_path(model),
                     attachments=tuple(_attachment(a) for a in root.iter("Attachment")))


def load_character(path, read, bindings=None):
    """(Character, problems) for the .cdf at the game-relative path, with nested .cdf
    attachments loaded as their child. bindings ({attachment name: (model, material or None)},
    names in lower case) fill its own attachments of those names (the weapon Crysis 3 hands a soldier). read(path) returns a file's root element or
    None. A missing or unreadable top-level file gives (None, problems); a missing,
    unreadable or recursive nested one leaves that child None and adds a problem."""
    problems = []
    character = _load(path, read, set(), problems, bindings or {})
    return character, problems


def _load(path, read, loading, problems, bindings=None):
    try:
        root = read(path)
    except (OSError, SyntaxError, ValueError) as e:  # ET.ParseError is a SyntaxError
        problems.append(f"{path}: unreadable ({e})")
        return None
    if root is None:
        problems.append(f"{path}: not found")
        return None
    loading = loading | {path.lower()}
    character = parse_cdf(root)
    attachments = []
    for attachment in character.attachments:
        if attachment.name.lower() in (bindings or {}):
            binding, material = bindings[attachment.name.lower()]
            attachment = replace(attachment, binding=binding.replace("\\", "/"), material=material)
        if attachment.is_character:
            if attachment.binding.lower() in loading:
                problems.append(f"{attachment.binding}: includes itself")
            else:
                attachment = replace(attachment, child=_load(attachment.binding, read, loading, problems))
        attachments.append(attachment)
    return replace(character, attachments=tuple(attachments))


def _attachment(element):
    get = element.attrib.get
    return Attachment(name=get("AName", ""), kind=get("Type", ""), binding=_path(element, "Binding") or "",
                      material=_mtl_path(element), bone=get("BoneName") or None,
                      position=_floats(get("Position")), rotation=_floats(get("Rotation")),
                      hidden=bool(int(get("Flags") or 0) & HIDE_FLAG))


def _path(element, name):
    value = element.attrib.get(name) if element is not None else None
    return value.replace("\\", "/") if value else None


def _mtl_path(element):
    """Material= as a .mtl path: .cdf files mostly leave the extension out."""
    path = _path(element, "Material")
    return path if not path or path.lower().endswith(".mtl") else path + ".mtl"


def _floats(text):
    return tuple(float(part) for part in text.split(",")) if text else None


POSE_PREFIX = "FA_POSE_"


def parse_poses(root):
    """A head's facial poses (<name>_poses.xml): {pose name: [(joint, translation,
    rotation)]}, each delta in the joint's own space, rotation as XYZ Euler radians."""
    return {pose.get("Name"): [(delta.get("Name"), _floats(delta.get("DeltaT")) or (0.0, 0.0, 0.0),
                                _floats(delta.get("DeltaR")) or (0.0, 0.0, 0.0))
                               for delta in pose.iter("JointDelta")]
            for pose in root.iter("Pose")}


def pose_label(name):
    """The pose's name without KCD2's FA_POSE_ prefix, for its shape key."""
    return name[len(POSE_PREFIX):] if name.startswith(POSE_PREFIX) else name


def without_material_overrides(character):
    """The character with its attachments' Material overrides dropped, nested
    characters included, so each part keeps its own materials. The model's own
    material stays: it says whether the .chr's mesh is only a placeholder."""
    return replace(character, attachments=tuple(
        replace(a, material=None, child=a.child and without_material_overrides(a.child))
        for a in character.attachments))


INCLUDE_DEPTH = 5  # $Include nesting followed, which also ends a file including itself


def read_chrparams(path, basedir, depth=0):
    """The .chrparams at path as an element, each $Include entry replaced by the included file's
    animation list (its path game-relative: Crysis 3's characters name every clip there), or None if
    it can't be read. An include that's missing or nested too deep is left out."""
    from .CryXmlB.CryXmlReader import CryXmlSerializer
    try:
        tree = CryXmlSerializer().read_file(path)
    except (OSError, ValueError, ET.ParseError):
        return None
    root = tree.getroot() if hasattr(tree, "getroot") else tree
    animation_list = root.find("AnimationList") if root is not None else None
    if animation_list is None:
        return root
    for index, entry in reversed(list(enumerate(animation_list))):
        if entry.get("name") != "$Include":
            continue
        animation_list.remove(entry)
        included = None
        if depth < INCLUDE_DEPTH:
            included = read_chrparams(os.path.join(basedir, *entry.get("path", "").replace("\\", "/").split("/")),
                                      basedir, depth + 1)
        for offset, child in enumerate(included.findall("AnimationList/*") if included is not None else []):
            animation_list.insert(index + offset, child)
    return root


def animation_databases(chrparams, basedir):
    """The .dba files a .chrparams root lists as $TracksDatabase, wildcards expanded
    against the game directory: sorted, game-relative, with forward slashes. Ones
    that aren't on disk are left out."""
    found = set()
    for entry in chrparams.iterfind("AnimationList/Animation"):
        if entry.get("name") != "$TracksDatabase":
            continue
        pattern = os.path.join(basedir, *entry.get("path", "").replace("\\", "/").split("/"))
        for path in glob.glob(pattern):
            if path.lower().endswith(".dba") and os.path.isfile(path):
                found.add(os.path.relpath(path, basedir).replace(os.sep, "/"))
    return sorted(found)


def clip_sources(chrparams, basedir):
    """What the converter's -animdb takes for a .chrparams root: its databases, then its loose clips
    (Star Citizen's animated doors name theirs), game-relative, only those on disk."""
    return animation_databases(chrparams, basedir) + list(loose_clips(chrparams, basedir).values())


def dba_clips(path):
    """How many clips the .dba at path holds, read from its header (the converter's readers name the fields):
    KCD2's (CrCh 0x746) and MWO's (CryTek 0x745) Controller 905 chunk, after its key counts; Star Citizen's
    (#ivo) DBA metadata chunk, first. None if it can't be read."""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
            if head[:4] == b"CrCh":
                version, chunks, table = struct.unpack_from("<III", head, 4)
                f.seek(table)
                entries = [struct.unpack("<HHIII", f.read(16)) for _ in range(chunks)]
                where = [o + 12 for t, v, _, _, o in entries if (t, v, version) == (0x100D, 0x905, 0x746)]
            elif head[:6] == b"CryTek":
                version, table = struct.unpack_from("<II", head, 12)
                f.seek(table)
                entries = [struct.unpack("<IIIII", f.read(20)) for _ in range(struct.unpack("<I", f.read(4))[0])]
                where = [o + 28 for t, v, o, _, _ in entries if (t & 0xFFFF, v, version) == (0x000D, 0x905, 0x745)]
            elif head[:4] == b"#ivo":
                chunks, table = struct.unpack_from("<II", head, 8)
                f.seek(table)
                where = [o for t, _, o in (struct.unpack("<IIQ", f.read(16)) for _ in range(chunks)) if t == 0xF7351608]
            else:
                return None
            if not where:
                return None
            f.seek(where[0])
            return struct.unpack("<I", f.read(4))[0]
    except (OSError, struct.error):
        return None


def clip_folders(chrparams, basedir):
    """The folders of loose .caf clips a .chrparams root takes, with how many each holds:
    sorted (game-relative folder, count). A wildcard in an entry's folder searches every
    folder below its fixed part, that one included, as the converter does (KCD2's
    "*\\*.caf" under #filepath brings each cutscene's folder)."""
    counts = collections.Counter(posixpath.dirname(f) for f in loose_clips(chrparams, basedir).values())
    return sorted(counts.items())


def loose_clips(chrparams, basedir):
    """The loose .caf clips a .chrparams root takes, by name (file name without .caf, lower case):
    {name: game-relative path}. A KCD2 cutscene names its clips this way."""
    files, base = set(), ""
    for entry in chrparams.iterfind("AnimationList/Animation"):
        name, path = entry.get("name", ""), entry.get("path", "").replace("\\", "/")
        if name == "#filepath":
            base = path.strip("/")
        elif not name.startswith(("$", "#")) and path.lower().endswith(".caf"):
            directory, pattern = posixpath.split(posixpath.join(base, path) if base else path)
            wild = min((i for i in (directory.find("*"), directory.find("?")) if i >= 0), default=-1)
            root = directory if wild < 0 else directory[:max(directory.rfind("/", 0, wild), 0)]
            top = os.path.join(basedir, *root.split("/"))
            for folder, _, names in (os.walk(top) if wild >= 0 else [(top, None, _listdir(top))]):
                files.update(os.path.join(folder, n) for n in names
                             if n.lower().endswith(".caf") and fnmatch.fnmatch(n.lower(), pattern.lower()))
    return {os.path.splitext(os.path.basename(f))[0].lower(): os.path.relpath(f, basedir).replace(os.sep, "/")
            for f in sorted(files)}


def _listdir(folder):
    try:
        return os.listdir(folder)
    except OSError:
        return []


_CLIP_JOINTS = re.compile(r'def SkelAnimation[^{]*\{\s*uniform token\[\] joints = \[([^\]]*)\]')
_CLIP_SAMPLE = re.compile(r'^\s*([\d.]+): \[(.*)\],?$')
_TRACK_X = re.compile(r'\(([^,]+),')


BODY_JOINTS = 20  # Facial clips also key a few helper bones (eyes, camera, IK targets: 7 in KCD2); body clips the skeleton


def keys_body(usda):
    """True if a converted clip keys the body: more than a facial clip's few bones besides its
    pose weights (a KCD2 cutscene clip keys face and body)."""
    joints = _CLIP_JOINTS.search(usda)
    leaves = [j.strip().strip('"').rsplit("/", 1)[-1] for j in joints.group(1).split(",")] if joints else []
    return sum(not leaf.startswith((POSE_PREFIX, "blend_control")) for leaf in leaves) > BODY_JOINTS


def facial_weights(usda):
    """{pose label: [(frame, weight)]} from a converted clip's FA_POSE_ tracks, or {}
    if it has none. KCD2's facial clips animate pose weights, not bones: the
    converter writes each as a joint whose translation x is the weight (0-1)."""
    if POSE_PREFIX not in usda:
        return {}
    joints = _CLIP_JOINTS.search(usda)
    if not joints:
        return {}
    leaves = [j.strip().strip('"').rsplit("/", 1)[-1] for j in joints.group(1).split(",")]
    poses = {i: pose_label(leaf) for i, leaf in enumerate(leaves) if leaf.startswith(POSE_PREFIX)}
    start = usda.find("translations.timeSamples = {", joints.end())
    if not poses or start < 0:
        return {}
    weights = {label: [] for label in poses.values()}
    for line in usda[start:].splitlines()[1:]:
        sample = _CLIP_SAMPLE.match(line)
        if not sample:
            break  # The block's closing brace
        frame, xs = float(sample.group(1)), _TRACK_X.findall(sample.group(2))
        for i, label in poses.items():
            weights[label].append((frame, float(xs[i])))
    return weights
