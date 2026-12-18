"""Character definitions (.cdf): the skeleton and what is attached to it. No bpy.

Paths stay game-relative with forward slashes; the caller's read() resolves them.
"""

from dataclasses import dataclass, replace
import glob
import os
import re

MODEL_EXTENSIONS = (".skin", ".cgf", ".cga", ".chr")
_GROUPS = {"CA_SKIN": "skin", "CA_VCLOTH": "skin", "CA_BONE": "bone",
           "CA_PROX": "physics", "CA_PROW": "physics", "CA_CLOTH": "physics", "CA_CLOTH_COLLISION": "physics"}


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
    return Character(model=_path(model, "File"), material=_path(model, "Material"),
                     attachments=tuple(_attachment(a) for a in root.iter("Attachment")))


def load_character(path, read):
    """(Character, problems) for the .cdf at the game-relative path, with nested .cdf
    attachments loaded as their child. read(path) returns a file's root element or
    None. A missing or unreadable top-level file gives (None, problems); a missing,
    unreadable or recursive nested one leaves that child None and adds a problem."""
    problems = []
    character = _load(path, read, set(), problems)
    return character, problems


def _load(path, read, loading, problems):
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
                      material=_path(element, "Material"), bone=get("BoneName") or None,
                      position=_floats(get("Position")), rotation=_floats(get("Rotation")))


def _path(element, name):
    value = element.attrib.get(name) if element is not None else None
    return value.replace("\\", "/") if value else None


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


_CLIP_JOINTS = re.compile(r'def SkelAnimation[^{]*\{\s*uniform token\[\] joints = \[([^\]]*)\]')
_CLIP_SAMPLE = re.compile(r'^\s*([\d.]+): \[(.*)\],?$')
_TRACK_X = re.compile(r'\(([^,]+),')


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
