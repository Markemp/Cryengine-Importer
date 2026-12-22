import math
from collections import namedtuple
import os
import re
import glob
import fnmatch
import xml.etree.ElementTree as ET
import bpy
from .CryXmlB.CryXmlReader import CryXmlSerializer
from . import constants, utilities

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


def measure_root_motion(points, seconds):
    """Travel of a clip from its root positions in armature space: distance
    along the ground path, speed, and net (x, y, z) travel."""
    distance = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points, points[1:]))
    travel = tuple(e - s for s, e in zip(points[0], points[-1])) if points else (0, 0, 0)
    return {"distance": distance,
            "speed": distance / seconds if seconds else 0,
            "travel": travel}


def measure_root_turn(quats):
    """Net turn about the vertical axis (radians, counter-clockwise positive)
    from root rotations in armature space, unwrapped so turns past half a
    circle add up."""
    yaws = [math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)) for w, x, y, z in quats]
    return sum((b - a + math.pi) % (2 * math.pi) - math.pi for a, b in zip(yaws, yaws[1:]))


def is_additive_clip(name):
    """Additive clips hold deltas to layer onto another clip, not poses."""
    return "additive" in name.lower()


_WALK_FWD = re.compile(r'(^|_anim_)walk_fwd(\.\d+)?$', re.IGNORECASE)


def orient_travels(travels):
    """Turn each clip's (x, y) travel so the mech's walk_fwd clip goes +Y.
    The root track's direction depends on how each source scene was set up
    (the Raven's walks along -X), so only one mech's own walk_fwd says which
    way is forward. Without a moving walk_fwd the travels are left alone."""
    fwd = next((t for name, t in travels.items() if _WALK_FWD.search(name)), None)
    if not fwd or not any(fwd[:2]):
        return dict(travels)
    turn = math.atan2(fwd[0], fwd[1])  # angle that takes fwd onto +Y
    cos, sin = math.cos(turn), math.sin(turn)
    return {name: (x * cos - y * sin, x * sin + y * cos, z) for name, (x, y, z) in travels.items()}


def planted_foot_travel(left, right):
    """(x, y) travel from per-frame foot positions with the root held: the
    lower foot is planted, and it slides backward as the body walks forward.
    A step counts only when the same foot is lowest at both its ends."""
    x = y = 0.0
    for (l0, r0), (l1, r1) in zip(zip(left, right), zip(left[1:], right[1:])):
        if l1[2] <= r1[2] and l0[2] <= r0[2]:
            a, b = l0, l1
        elif r1[2] < l1[2] and r0[2] < l0[2]:
            a, b = r0, r1
        else:
            continue
        x -= b[0] - a[0]
        y -= b[1] - a[1]
    return (x, y)


MIN_FEET_TRAVEL = 0.5  # metres; below this the feet don't say which way


def pick_travel(travel, start_rotation, feet):
    """The clip's root-key travel, or that travel turned by the clip's start
    rotation (the converter's start/end positions), whichever heads the way
    the feet walk. Either can be the sideways one, depending on how the
    source scene was set up. Unchanged without a start rotation or when the
    feet barely move."""
    if start_rotation is None or math.hypot(*feet) < MIN_FEET_TRAVEL:
        return travel
    w, qx, qy, qz = start_rotation
    yaw = math.atan2(2 * (w * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
    x, y, z = travel
    turned = (x * math.cos(yaw) - y * math.sin(yaw), x * math.sin(yaw) + y * math.cos(yaw), z)

    def agreement(t):
        return (t[0] * feet[0] + t[1] * feet[1]) / (math.hypot(t[0], t[1]) or 1)
    return turned if agreement(turned) > agreement(travel) else travel


# An NLA strip as distance_by_frame sees it: scene frames [start, end), the
# clip's root_distance (None without root motion) per `length` action frames,
# stretched over scene time by scale.
Strip = namedtuple('Strip', 'start end distance length scale blend_in blend_out blend_type')


def _strip_weight(strip, t):
    """How much the strip counts at scene time t: 0 outside it, ramping over
    its blend in and out."""
    if not strip.start <= t < strip.end:
        return 0.0
    w = 1.0
    if strip.blend_in > 0:
        w = min(w, (t - strip.start) / strip.blend_in)
    if strip.blend_out > 0:
        w = min(w, (strip.end - t) / strip.blend_out)
    return max(0.0, w)


def speed_at(tracks, t):
    """Metres per frame at scene time t. Tracks go bottom to top; each Replace
    strip with root motion blends from the speed below to its clip's own.
    Overlays (Add, Combine) and clips without root motion leave it alone."""
    speed = 0.0
    for track in tracks:
        for s in track:
            if s.blend_type != 'REPLACE' or s.distance is None or not s.length:
                continue
            w = _strip_weight(s, t)
            if w:
                speed += (s.distance / s.length / (s.scale or 1.0) - speed) * w
    return speed


def distance_by_frame(tracks, first, last):
    """Metres travelled by each frame from first to last (0 at first)."""
    out = [0.0]
    for frame in range(first, last):
        out.append(out[-1] + speed_at(tracks, frame + 0.5))
    return out


def strips_from_nla(nla_tracks):
    """NLA tracks (bottom to top) as Strip lists, without muted tracks,
    muted strips or strips with no action."""
    tracks = []
    for track in nla_tracks:
        if track.mute:
            continue
        tracks.append([Strip(start=s.frame_start, end=s.frame_end, distance=s.action.get("root_distance"),
                             length=s.action.frame_range[1] - s.action.frame_range[0], scale=s.scale,
                             blend_in=s.blend_in, blend_out=s.blend_out, blend_type=s.blend_type)
                       for s in track.strips if not s.mute and s.action is not None])
    return tracks


def _channelbags(action):
    return [bag for layer in action.layers for strip in layer.strips for bag in strip.channelbags]


def bake_path_speed(armature, first, last):
    """Key the armature's Follow Path constraint so the mech moves along its
    curve as fast as its NLA clips walk: Fixed Position on, offset_factor =
    distance travelled / curve length on every frame from first to last
    (held at the curve's end). Replaces an earlier bake. Returns (metres
    travelled, curve length); ValueError without a Follow Path on a curve."""
    con = next((c for c in armature.constraints
                if c.type == 'FOLLOW_PATH' and c.target is not None and c.target.type == 'CURVE'), None)
    if con is None:
        raise ValueError("Add a Follow Path constraint targeting a curve to the armature first")
    curve = con.target
    # Follow Path runs along the first spline; assumes the curve is scaled uniformly.
    length = curve.data.splines[0].calc_length() * curve.matrix_world.to_scale()[0] if curve.data.splines else 0
    if length <= 0:
        raise ValueError(f"Curve {curve.name} has no length")
    ad = armature.animation_data
    distances = distance_by_frame(strips_from_nla(ad.nla_tracks if ad else []), first, last)

    path = con.path_from_id("offset_factor")
    if ad and ad.action:
        for bag in _channelbags(ad.action):
            for fc in [fc for fc in bag.fcurves if fc.data_path == path]:
                bag.fcurves.remove(fc)
    con.use_fixed_location = True
    for frame, d in zip(range(first, last + 1), distances):
        con.offset_factor = min(d / length, 1.0)
        armature.keyframe_insert(path, frame=frame)
    for bag in _channelbags(armature.animation_data.action):
        for fc in bag.fcurves:
            if fc.data_path == path:
                for k in fc.keyframe_points:
                    k.interpolation = 'LINEAR'
    return distances[-1], length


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


_USD_START_ROTATION = re.compile(r'cryengine:startRotation\s*=\s*\(([^)]*)\)')


def get_usd_start_rotation(usda_path):
    """The clip's cryengine:startRotation (w, x, y, z), written by converter
    2.1.0 and later; None if absent or the file can't be read."""
    try:
        with open(usda_path, encoding="utf-8", errors="replace") as f:
            m = _USD_START_ROTATION.search(f.read())
    except OSError:
        return None
    return tuple(float(v) for v in m.group(1).split(',')) if m else None


_USD_ADDITIVE = re.compile(r'cryengine:additive\s*=\s*([01])')


def get_usd_additive(usda_path):
    """The clip's cryengine:additive flag (converter 2.1.0+); None if absent
    or the file can't be read."""
    try:
        with open(usda_path, encoding="utf-8", errors="replace") as f:
            m = _USD_ADDITIVE.search(f.read())
    except OSError:
        return None
    return m.group(1) == "1" if m else None


def clip_is_additive(anim_file):
    """The file's additive flag, or its name for files without one."""
    flag = get_usd_additive(anim_file)
    return is_additive_clip(os.path.basename(anim_file)) if flag is None else flag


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
    """The skeleton's clip files in a directory: {skeleton_name}.chr_anim_*.usda (converter
    2.2 with -keepext) if there are any, else {skeleton_name}_anim_*.usda. Sorted paths."""
    keepext = sorted(glob.glob(os.path.join(directory, f"{skeleton_name}.chr_anim_*.usda")))
    return keepext or sorted(glob.glob(os.path.join(directory, f"{skeleton_name}_anim_*.usda")))


def clip_name(anim_file, model):
    """A clip file's clip: <model>_anim_<clip>.usda (or <model>.chr_anim_) without the model;
    another skeleton's file keeps its whole name."""
    stem = os.path.splitext(os.path.basename(anim_file))[0]
    for prefix in (f"{model}.chr_anim_", f"{model}_anim_"):
        if stem.lower().startswith(prefix.lower()):
            return stem[len(prefix):]
    return stem


def import_animation(anim_file, main_armature, in_place=False, name=None):
    """Import a single animation USDA, extract the Action, assign it to the
    main armature, and clean up the imported skeleton. The Action is named `name`,
    else after the file (other steps find clips by file name).
    Returns the Action, or None on failure.
    """
    print(f"Importing animation: {anim_file}")
    objects_before = set(bpy.data.objects)
    actions_before = set(bpy.data.actions)

    utilities.import_usd(anim_file, import_skeletons=True, import_meshes=False)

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
    if main_armature:
        render = bpy.context.scene.render
        apply_root_motion(action, main_armature, in_place, render.fps / render.fps_base,
                          get_usd_start_rotation(anim_file), clip_is_additive(anim_file))

    # Rename action from USD prim name to filename-derived name
    action.name = name or os.path.splitext(os.path.basename(anim_file))[0]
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


SAME_REST = 1e-9  # |w| this close to 1: the rest orientations match and the keys need no rewriting
_BONE_PATH = re.compile(r'^pose\.bones\["(.+)"\]\.(location|rotation_quaternion)$')


def action_fcurves(action):
    """Every F-curve of a (layered, Blender 5) action."""
    return [fc for layer in action.layers for strip in layer.strips
            for bag in strip.channelbags for fc in bag.fcurves]


def _bone_curves(action):
    """{(bone, 'location' | 'rotation_quaternion'): {array_index: fcurve}}"""
    curves = {}
    for layer in action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for fc in bag.fcurves:
                    m = _BONE_PATH.match(fc.data_path)
                    if m:
                        curves.setdefault(m.groups(), {})[fc.array_index] = fc
    return curves


def _keys_together(by_index, size):
    """The keys of all components frame by frame, or None unless every
    component is keyed on the same frames."""
    comps = [by_index.get(i) for i in range(size)]
    if None in comps:
        return None
    frames = {tuple(k.co[0] for k in fc.keyframe_points) for fc in comps}
    if len(frames) != 1:
        return None
    return comps, list(zip(*(fc.keyframe_points for fc in comps)))


def _map_keys(comps, keys, convert):
    """Apply a linear map to keyframe values and both handles; linear maps
    keep the curves exact."""
    for ks in keys:
        for attr in ('co', 'handle_left', 'handle_right'):
            for k, v in zip(ks, convert([getattr(k, attr)[1] for k in ks])):
                getattr(k, attr)[1] = v
    for fc in comps:
        fc.update()


def hold_keys(comps, keys):
    """Flatten the curves at their first key's values."""
    first = [k.co[1] for k in keys[0]]
    _map_keys(comps, keys, lambda values: first)


def retarget_action(action, anim_armature, main_armature):
    """Rewrite the action's location and quaternion keys from anim_armature's
    rest space into main_armature's, in place. Both armatures must share joint
    positions. Bones that only one armature has, or whose rest orientation is the
    same in both (every bone of a character), are left alone."""
    for (bone, prop), by_index in _bone_curves(action).items():
        if bone not in anim_armature.data.bones or bone not in main_armature.data.bones:
            continue
        rest_a = anim_armature.data.bones[bone].matrix_local.to_3x3()
        rest_m = main_armature.data.bones[bone].matrix_local.to_3x3()
        c = tuple((rest_a.inverted() @ rest_m).to_quaternion())
        if abs(abs(c[0]) - 1.0) < SAME_REST:
            continue
        together = _keys_together(by_index, 4 if prop == 'rotation_quaternion' else 3)
        if together is None:
            print(f"  Skipping {bone}.{prop}: components not keyed on the same frames")
            continue
        comps, keys = together
        convert = retarget_rotation if prop == 'rotation_quaternion' else retarget_location
        _map_keys(comps, keys, lambda values: convert(c, values))

    for slot in action.slots:
        slot.name_display = main_armature.name


def _foot_tracks(action, armature):
    """Armature-space positions of Bip01_L_Foot and Bip01_R_Foot on every
    frame of the action, with the root held at its first frame. Forward
    kinematics straight from the curves, so the scene isn't touched."""
    from mathutils import Matrix, Quaternion, Vector
    curves = _bone_curves(action)
    root = constants.ROOT_NAME
    start, end = (int(round(f)) for f in action.frame_range)

    def basis(bone, frame):
        if bone == root:
            frame = start
        loc = curves.get((bone, 'location'), {})
        rot = curves.get((bone, 'rotation_quaternion'), {})
        t = Vector([loc[i].evaluate(frame) if i in loc else 0.0 for i in range(3)])
        q = Quaternion([rot[i].evaluate(frame) if i in rot else float(i == 0) for i in range(4)])
        return Matrix.Translation(t) @ q.normalized().to_matrix().to_4x4()

    def position(name, frame):
        chain = []
        bone = armature.data.bones[name]
        while bone:
            chain.append(bone)
            bone = bone.parent
        m = Matrix()
        for b in reversed(chain):
            rest = b.parent.matrix_local.inverted() @ b.matrix_local if b.parent else b.matrix_local
            m = m @ rest @ basis(b.name, frame)
        return tuple(m.translation)

    sides = [f"{root}_{s}_Foot" for s in "LR"]
    if not all(name in armature.data.bones for name in sides):
        return [], []
    return tuple([position(name, f) for f in range(start, end + 1)] for name in sides)


def apply_root_motion(action, armature, in_place, fps, start_rotation=None, additive=False):
    """Store the clip's root motion on the action as custom properties
    (root_distance in m, root_speed in m/s, root_travel as armature
    (x, y, z), root_turn in radians) and, if in_place, hold the root bone at
    its first key. Not at rest: locomotion clips turn Bip01 -90 deg about Z
    and the pelvis +90, so dropping the root's offset would turn the whole
    mech sideways. With the clip's start_rotation (converter 2.1.0+), the
    travel's direction is checked against the planted feet. Additive clips
    hold deltas, not poses, and are left alone."""
    root = constants.ROOT_NAME
    if additive or root not in armature.data.bones:
        return
    curves = _bone_curves(action)
    c = tuple(armature.data.bones[root].matrix_local.to_quaternion())
    # Pose keys are in the bone's rest frame; c takes them to armature space.
    location = _keys_together(curves.get((root, 'location'), {}), 3)
    if location:
        comps, keys = location
        points = [retarget_location(_quat_inv(c), [k.co[1] for k in ks]) for ks in keys]
        seconds = (keys[-1][0].co[0] - keys[0][0].co[0]) / fps if fps else 0
        motion = measure_root_motion(points, seconds)
        action["root_distance"] = motion["distance"]
        action["root_speed"] = motion["speed"]
        travel = motion["travel"]
        if start_rotation is not None:
            travel = pick_travel(travel, start_rotation, planted_foot_travel(*_foot_tracks(action, armature)))
        action["root_travel"] = travel
        if in_place:
            hold_keys(comps, keys)
    rotation = _keys_together(curves.get((root, 'rotation_quaternion'), {}), 4)
    if rotation:
        comps, keys = rotation
        quats = [retarget_rotation(_quat_inv(c), [k.co[1] for k in ks]) for ks in keys]
        action["root_turn"] = measure_root_turn(quats)
        if in_place:
            hold_keys(comps, keys)


def orient_root_travel(actions, anim_files):
    """Turn the stored travel of a mech's clips so its walk_fwd goes +Y;
    run once all of the mech's clips are in. Only for files from before
    converter 2.1.0: newer ones carry a start rotation, and each clip's
    travel was already matched to its feet on import."""
    if any(get_usd_start_rotation(f) is not None for f in anim_files):
        return
    by_name = {a.name: a for a in actions if "root_travel" in a}
    measured = {name: tuple(a["root_travel"]) for name, a in by_name.items()}
    for name, travel in orient_travels(measured).items():
        by_name[name]["root_travel"] = travel


def import_all_animations_from_files(anim_files, main_armature, in_place=False, model=None):
    """Import a list of animation USDA files; with `model`, each Action is named after its clip
    (clip_name). Returns a list of imported Actions.
    """
    if not anim_files:
        print("No animation files to import")
        return []

    print(f"Importing {len(anim_files)} animation files")
    actions = []
    for anim_file in anim_files:
        action = import_animation(anim_file, main_armature, in_place,
                                  clip_name(anim_file, model) if model else None)
        if action:
            actions.append(action)
    orient_root_travel(actions, anim_files)

    print(f"Imported {len(actions)} animations")
    return actions


def import_all_animations(directory, skeleton_name, main_armature):
    """Discover and import all animations for a skeleton.
    Returns a list of imported Actions.
    """
    anim_files = discover_animation_files(directory, skeleton_name)
    return import_all_animations_from_files(anim_files, main_armature)
