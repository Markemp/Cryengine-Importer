import os
import re
import glob
import fnmatch
import xml.etree.ElementTree as ET
import bpy
from .CryXmlB.CryXmlReader import CryXmlSerializer

# Names in chrparams AnimationList that are metadata, not animation files
_CHRPARAMS_SPECIAL_NAMES = frozenset({
    "$AnimEventDatabase", "$TracksDatabase", "$facelib", "$Include"
})


def _quat_mul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz,
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw)


def _quat_inv(q):
    # Unit quaternions only: the inverse is the conjugate.
    return (q[0], -q[1], -q[2], -q[3])


def retarget_rotation(c, q):
    """Move a pose rotation key from the animation bone's rest space into the
    mech bone's: c^-1 * q * c, where c = anim_rest^-1 @ mech_rest as (w, x, y, z).
    Linear in q, so it can be applied to keyframe values and handles alike."""
    return _quat_mul(_quat_mul(_quat_inv(c), q), c)


def retarget_location(c, loc):
    """Move a pose location key into the mech bone's rest space: c^-1 * loc."""
    return _quat_mul(_quat_mul(_quat_inv(c), (0.0, *loc)), c)[1:]


def filter_animation_files(files, pattern):
    """Keep files whose name matches pattern (case-insensitive). Text without
    wildcards matches anywhere in the name; empty or '*' keeps everything."""
    if not pattern or pattern == "*":
        return list(files)
    if "*" not in pattern and "?" not in pattern:
        pattern = f"*{pattern}*"
    return [f for f in files
            if fnmatch.fnmatch(os.path.basename(f).lower(), pattern.lower())]


_USD_FPS = re.compile(r'^\s*(timeCodesPerSecond|framesPerSecond)\s*=\s*([\d.]+)')


def get_usd_fps(usda_path):
    """The frame rate from a .usda file's layer metadata: timeCodesPerSecond
    (what time samples are keyed in), else framesPerSecond. None if neither
    is set or the file can't be read. Only the header block is scanned."""
    found = {}
    try:
        with open(usda_path, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                if (i > 0 and line.startswith(")")) or line.startswith("def "):
                    break
                m = _USD_FPS.match(line)
                if m:
                    found[m.group(1)] = float(m.group(2))
    except OSError:
        return None
    return found.get("timeCodesPerSecond", found.get("framesPerSecond"))


def apply_usd_fps(scene, usda_path):
    """Set the scene frame rate to the .usda's, so clips play at the speed
    they were authored at. Leaves the scene alone if the file doesn't say."""
    fps = get_usd_fps(usda_path)
    if fps:
        scene.render.fps = round(fps)
        scene.render.fps_base = round(fps) / fps


def get_skeleton_name_from_chrparams(chrparams_path):
    """Return the skeleton name from a chrparams file path.
    The filename stem IS the skeleton name.
    """
    return os.path.splitext(os.path.basename(chrparams_path))[0]


def parse_chrparams(chrparams_path, game_root, _depth=0, _max_depth=5):
    """Parse a chrparams file and follow $Include directives to collect
    the animation base filepath and wildcard patterns.

    Returns dict with:
        filepath: str or None — the #filepath base path (relative to game root)
        patterns: list[str] — wildcard glob patterns for animation files
    """
    result = {"filepath": None, "patterns": []}

    if _depth >= _max_depth:
        print(f"  chrparams include depth limit reached at {chrparams_path}")
        return result

    cry_xml = CryXmlSerializer()
    tree = cry_xml.read_file(chrparams_path)
    if tree is None:
        return result

    # CryXmlSerializer returns ElementTree for text XML, or an Element for binary
    root = tree.getroot() if isinstance(tree, ET.ElementTree) else tree
    anim_list = root.find("AnimationList")
    if anim_list is None:
        return result

    for anim in anim_list.findall("Animation"):
        name = anim.get("name", "")
        path = anim.get("path", "")

        if name == "$Include":
            include_path = os.path.join(game_root, path.replace("\\", os.sep))
            if os.path.isfile(include_path):
                included = parse_chrparams(include_path, game_root,
                                           _depth + 1, _max_depth)
                if included["filepath"] and not result["filepath"]:
                    result["filepath"] = included["filepath"]
                result["patterns"].extend(included["patterns"])
            else:
                print(f"  chrparams $Include not found: {include_path}")

        elif name == "#filepath":
            result["filepath"] = path.replace("\\", "/")

        elif name.startswith("$") or name.startswith("#"):
            # Skip other special directives
            continue

        elif name == "Comment":
            continue

        else:
            # Wildcard pattern entry like name="*" path="*/*.caf"
            result["patterns"].append(path.replace("\\", "/"))

    return result


def discover_animations_from_chrparams(chrparams_path, game_root, skeleton_name):
    """Discover animation USDA files using chrparams information.

    Searches both the chrparams directory (where the converter places files)
    and any resolved #filepath directory from the chrparams.
    Returns a sorted list of unique file paths.
    """
    parsed = parse_chrparams(chrparams_path, game_root)
    search_dirs = set()

    # Always search the directory containing the chrparams
    search_dirs.add(os.path.dirname(chrparams_path))

    # Also search the resolved #filepath directory
    if parsed["filepath"]:
        resolved = os.path.join(game_root, parsed["filepath"].replace("/", os.sep))
        if os.path.isdir(resolved):
            search_dirs.add(os.path.normpath(resolved))

    # Collect matching USDA files from all search directories
    found = set()
    pattern_name = f"{skeleton_name}_anim_*.usda"
    for search_dir in search_dirs:
        for f in glob.glob(os.path.join(search_dir, pattern_name)):
            found.add(os.path.normpath(f))

    return sorted(found)


def get_skeleton_name_from_cdf(cdf_path):
    """Parse a CDF file to extract the skeleton name.
    The CDF's Model File attribute references the .chr skeleton file,
    e.g. 'objects/characters/animals/hen/skeleton_hen_01.chr' → 'skeleton_hen_01'
    """
    cry_xml = CryXmlSerializer()
    cdf = cry_xml.read_file(cdf_path)
    model = cdf.find(".//Model")
    if model is not None and "File" in model.attrib:
        chr_path = model.attrib["File"]
        return os.path.splitext(os.path.basename(chr_path))[0]
    return None


def discover_animation_files(directory, skeleton_name):
    """Find all animation USDA files for a given skeleton in a directory.
    Animation files follow the pattern: {skeleton_name}_anim_*.usda
    Returns a list of file paths.
    """
    pattern = os.path.join(directory, f"{skeleton_name}_anim_*.usda")
    return sorted(glob.glob(pattern))


def import_animation(anim_file, main_armature):
    """Import a single animation USDA, extract the Action, assign it to the
    main armature, and clean up the imported skeleton.
    Returns the Action, or None on failure.
    """
    print(f"Importing animation: {anim_file}")
    objects_before = set(bpy.data.objects)
    actions_before = set(bpy.data.actions)

    bpy.ops.wm.usd_import(
        filepath=anim_file,
        import_skeletons=True,
        import_meshes=False,
        set_frame_range=False  # each clip would otherwise overwrite the scene range
    )

    objects_after = set(bpy.data.objects)
    actions_after = set(bpy.data.actions)

    new_objects = objects_after - objects_before
    new_actions = actions_after - actions_before

    if not new_actions:
        print(f"  No action created from {anim_file}")
        # Clean up any imported objects
        for obj in new_objects:
            bpy.data.objects.remove(obj, do_unlink=True)
        return None

    action = new_actions.pop()

    # The imported skeleton keeps USD's raw bone orientations, but
    # bones.import_armature() re-aims and un-rolls the mech's bones, so the
    # keys must be moved into the mech's rest space before they fit it.
    anim_armature = next((o for o in new_objects if o.type == 'ARMATURE'), None)
    if anim_armature and main_armature:
        retarget_action(action, anim_armature, main_armature)

    # Rename action from USD prim name to filename-derived name
    action_name = os.path.splitext(os.path.basename(anim_file))[0]
    action.name = action_name
    action.use_fake_user = True
    # Give the action its own range so the Action Editor and NLA strips know
    # the clip's length independently of the scene range.
    start, end = action.frame_range
    action.use_frame_range = True
    action.frame_start, action.frame_end = start, end
    print(f"  Action: {action.name}")

    # Delete all imported objects (skeleton, empties)
    for obj in new_objects:
        bpy.data.objects.remove(obj, do_unlink=True)

    return action


_BONE_PATH = re.compile(r'^pose\.bones\["(.+)"\]\.(location|rotation_quaternion)$')


def retarget_action(action, anim_armature, main_armature):
    """Rewrite the action's location and quaternion keys from anim_armature's
    rest space into main_armature's, in place. Both armatures must share joint
    positions. Bones that only one armature has are left alone."""
    curves = {}  # (bone, prop) -> fcurves ordered by array_index
    for layer in action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for fc in bag.fcurves:
                    m = _BONE_PATH.match(fc.data_path)
                    if m:
                        curves.setdefault(m.groups(), {})[fc.array_index] = fc

    for (bone, prop), by_index in curves.items():
        if bone not in anim_armature.data.bones or bone not in main_armature.data.bones:
            continue
        size = 4 if prop == 'rotation_quaternion' else 3
        comps = [by_index.get(i) for i in range(size)]
        frames = [tuple(k.co[0] for k in fc.keyframe_points) if fc else None for fc in comps]
        if None in comps or len(set(frames)) != 1:
            print(f"  Skipping {bone}.{prop}: components not keyed on the same frames")
            continue

        rest_a = anim_armature.data.bones[bone].matrix_local.to_3x3()
        rest_m = main_armature.data.bones[bone].matrix_local.to_3x3()
        c = tuple((rest_a.inverted() @ rest_m).to_quaternion())
        convert = retarget_rotation if prop == 'rotation_quaternion' else retarget_location

        # The map is linear, so applying it to values and handles keeps the curves exact.
        for i in range(len(frames[0])):
            keys = [fc.keyframe_points[i] for fc in comps]
            for attr in ('co', 'handle_left', 'handle_right'):
                values = convert(c, [getattr(k, attr)[1] for k in keys])
                for k, v in zip(keys, values):
                    getattr(k, attr)[1] = v
        for fc in comps:
            fc.update()

    for slot in action.slots:
        slot.name_display = main_armature.name


def import_all_animations_from_files(anim_files, main_armature):
    """Import a list of animation USDA files.
    Returns a list of imported Actions.
    """
    if not anim_files:
        print("No animation files to import")
        return []

    print(f"Importing {len(anim_files)} animation files")
    actions = []
    for anim_file in anim_files:
        action = import_animation(anim_file, main_armature)
        if action:
            actions.append(action)

    print(f"Imported {len(actions)} animations")
    return actions


def import_all_animations(directory, skeleton_name, main_armature):
    """Discover and import all animations for a skeleton.
    Returns a list of imported Actions.
    """
    anim_files = discover_animation_files(directory, skeleton_name)
    return import_all_animations_from_files(anim_files, main_armature)
