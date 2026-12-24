import glob
import math
import os
import re
import xml.etree.ElementTree as ET
import zlib
import bpy
import mathutils
from . import constants

def import_usd(filepath, **options):
    """bpy.ops.wm.usd_import that never touches the scene frame range: mech,
    part and prefab USDs are static (0-0), and animation clips each have
    their own range, kept on the action instead."""
    return bpy.ops.wm.usd_import(filepath=filepath, set_frame_range=False, **options)

def cleanup_usd_import(new_objects):
    """Delete all EMPTY objects created by USD import hierarchy.
    USD import creates container empties (root, _materials, Armature/SkelRoot)
    that are not needed. Returns filtered list with only non-EMPTY objects.
    One batch_remove: each objects.remove scans the whole file (River City: 7.8 s of 38).
    """
    kept = [obj for obj in new_objects if obj.type != 'EMPTY']
    empties = [obj for obj in new_objects if obj.type == 'EMPTY']
    if empties:
        bpy.data.batch_remove(empties)
    return kept

def import_usd_objects(path, helpers=None, parents=None):
    """The objects a .usda adds, without the USD import's container empties (their
    transforms kept), or None if there is no such file. A material already in the file is
    reused: the converter names materials after their .mtl, and only the first copy gets rebuilt.
    helpers (a dict), if given, gets each empty's world matrix by name before it goes: a static
    model's hardpoints are nodes, not joints. parents (a dict), if given, gets each new object's
    parent's name by name (None at the top), the node nesting the cleanup loses."""
    if not os.path.isfile(path):
        return None
    before = set(bpy.data.objects)
    import_usd(path, import_skeletons=True, import_meshes=True, import_materials=True,
               import_usd_preview=True, mtl_name_collision_mode='REFERENCE_EXISTING')
    new = [o for o in bpy.data.objects if o not in before]
    worlds = {o: o.matrix_world.copy() for o in new if o.type != 'EMPTY'}
    if helpers is not None:
        helpers.update((o.name, o.matrix_world.copy()) for o in new if o.type == 'EMPTY')
    if parents is not None:
        parents.update((o.name, o.parent.name if o.parent else None) for o in new)
    kept = cleanup_usd_import(new)
    for obj in kept:
        obj.matrix_world = worlds[obj]
    return kept


def move_to(obj, collection):
    for other in list(obj.users_collection):
        other.objects.unlink(obj)
    collection.objects.link(obj)


def find_bone(armature, name):
    """The armature's bone called name, in any case (the engine ignores it), or as the converter
    had to write it in USD (usd_name: Star Citizen's $slot_seat_01 is _slot_seat_01); None if none."""
    if not name:
        return None
    wanted = {name.lower(), usd_name(name).lower()}
    return armature.data.bones.get(name) or next((b for b in armature.data.bones if b.name.lower() in wanted), None)


def usd_name(name):
    """name as the converter writes it as a USD prim name (its CleanPathString): characters other
    than letters, digits and _ become _, and a leading digit gets a _ before it."""
    cleaned = "".join(c if c.isalnum() or c == "_" else "_" for c in name) or "_"
    return "_" + cleaned if cleaned[0].isdigit() else cleaned


def bind(mesh, armature):
    """Deform the mesh with the armature, keeping where it is."""
    world = mesh.matrix_world.copy()
    mesh.parent = armature
    mesh.matrix_world = world
    modifiers = [m for m in mesh.modifiers if m.type == 'ARMATURE']
    if not modifiers:
        modifiers = [mesh.modifiers.new("Armature", 'ARMATURE')]
    for modifier in modifiers:
        modifier.object = armature


def normalize_part_name(name):
    """Comparable form of an object/part name: drops Blender's `.NNN` duplicate
    suffix and maps characters the converter can't put in a USD prim name to '_'."""
    base = re.sub(r"\.\d{3,}$", "", name)
    return re.sub(r"[^A-Za-z0-9_]", "_", base).lower()

def select_root_mesh(meshes, part_names):
    """Pick the mesh that represents an attachment's own geometry.
    meshes: [(object_name, hierarchy_depth)]; part_names: names the root may carry
    (AName, binding file stem). Returns an index, or None if meshes is empty.
    Name match wins; otherwise the shallowest mesh (first on ties)."""
    if not meshes:
        return None
    wanted = {normalize_part_name(n) for n in part_names}
    for i, (name, _depth) in enumerate(meshes):
        if normalize_part_name(name) in wanted:
            return i
    return min(range(len(meshes)), key=lambda i: meshes[i][1])

MIN_BONE_LENGTH = 0.001  # 1 mm: anything shorter points in a meaningless direction

def aim_tail(head, child_heads, min_length=MIN_BONE_LENGTH):
    """Where a bone's tail should go so bones form readable chains: its child's
    head, or the centroid of several. None means keep the bone's original
    (USD) tail and roll: there are no children, or they start on top of the
    head, so aiming at them would give a near-zero bone with a random axis."""
    if not child_heads:
        return None
    target = tuple(sum(c[i] for c in child_heads) / len(child_heads) for i in range(3))
    if math.dist(head, target) < min_length:
        return None
    return target

UPRIGHT_LENGTH = 0.5  # metres, for an upright bone with nothing to size it by

def upright_tail(head, tail, child_heads):
    """For a bone aim_tail can't aim: None to keep its USD tail, or, when that
    tail is too close to give a direction, a tail straight up (+Z) as far as
    its farthest child (else UPRIGHT_LENGTH)."""
    if math.dist(head, tail) >= MIN_BONE_LENGTH:
        return None
    length = max((math.dist(head, c) for c in child_heads), default=0)
    if length < MIN_BONE_LENGTH:
        length = UPRIGHT_LENGTH
    return (head[0], head[1], head[2] + length)

def tail_at_length(head, tail, length):
    """A tail `length` from head along the head->tail direction; forward
    (+Y) when the bone has no length to give a direction."""
    d = math.dist(head, tail)
    if d == 0:
        return (head[0], head[1] + length, head[2])
    return tuple(h + (t - h) * length / d for h, t in zip(head, tail))

def minimize_angle(error, steps=24, levels=4):
    """The angle in (-pi, pi] where error(angle) is smallest: a full-circle
    scan in 15 deg steps, then finer scans around the best (1.25, ~0.1,
    ~0.01 deg). Used where Blender's own IK solver is the error function."""
    best, span = 0.0, math.pi
    for _ in range(levels):
        best = min((best + span * (2 * i / steps - 1) for i in range(steps + 1)), key=error)
        span = 2 * span / steps
    return math.atan2(math.sin(best), math.cos(best))

def pole_position(root, joint, end, distance):
    """Where to put a 2-bone IK pole so it matches the limb's current bend:
    `distance` out from the joint (knee/elbow), perpendicular to root->end, on
    the bend side.
    Returns None for a straight limb, which has no bend direction."""
    axis = [end[i] - root[i] for i in range(3)]
    rel = [joint[i] - root[i] for i in range(3)]
    t = sum(rel[i] * axis[i] for i in range(3)) / sum(a * a for a in axis)
    bend = [rel[i] - t * axis[i] for i in range(3)]
    length = math.sqrt(sum(b * b for b in bend))
    if length < 1e-6:
        return None
    scale = distance / length
    return tuple(joint[i] + bend[i] * scale for i in range(3))

def get_scaling_factor(o):
    local_bbox_center = 0.125 * sum((mathutils.Vector(b) for b in o.bound_box), mathutils.Vector())
    global_bbox_center = o.matrix_world @ local_bbox_center
    return global_bbox_center[2]/7.4

def convert_to_quaternion(rotation):
    tmp = rotation.split(',')
    w = float(tmp[0])
    x = float(tmp[1])
    y = float(tmp[2])
    z = float(tmp[3])
    return mathutils.Quaternion((w,x,y,z))

def convert_to_vector(location):
    tmp = location.split(',')
    x = float(tmp[0])
    y = float(tmp[1])
    z = float(tmp[2])
    return mathutils.Vector((x,y,z))

def convert_to_rgba(color):
    temp = color.split(',')
    r = float(temp[0])
    g = float(temp[1])
    b = float(temp[2])
    a = 1.0
    return (r,g,b,a)

def convert_to_rgb(color):
    temp = color.split(',')
    r = float(temp[0])
    g = float(temp[1])
    b = float(temp[2])
    return (r,g,b)

def get_transform_matrix(rotation, location, scale = mathutils.Vector((1.0,1.0,1.0))):
    mat_location = mathutils.Matrix.Translation(location)
    mat_rotation = mathutils.Matrix.Rotation(rotation.angle, 4, rotation.axis)
    mat_scale = mathutils.Matrix.Scale(1, 4, (1.0, 1.0, 1.0))  # Identity matrix
    mat_out = mat_location @ mat_rotation @ mat_scale
    return mat_out

def set_mode(new_mode):
    bpy.ops.object.mode_set(mode=new_mode)

def get_filename(texture, material_extension):
    # Don't do relative filenames!  It doesn't work until the .blend file is saved, and even then it doesn't work!
    if ui_element_name(texture):
        ui_file = ui_texture_file(texture)
        if ui_file:
            return ui_file
    texturefile = os.path.normpath(os.path.join(constants.basedir, os.path.splitext(texture)[0] + material_extension))
    tex = texturefile.replace("/", "\\\\")
    return tex

def ui_element_name(texture):
    """KillCountMonitor@1002.ui -> KillCountMonitor: a texture CryEngine renders
    from a Scaleform UI element. None for an ordinary texture."""
    match = re.fullmatch(r"([^@/\\]+)@[^/\\]*\.ui", texture, re.IGNORECASE)
    return match.group(1) if match else None


def ui_element_gfx(element_roots, name):
    """The .gfx movie (relative to Libs/UI) of the named UIElement."""
    for root in element_roots:
        for element in root.iter("UIElement"):
            gfx = element.find("GFx")
            if element.get("name") == name and gfx is not None:
                return gfx.get("file")
    return None


def gfx_bitmaps(gfx, files):
    """The movie's exported bitmaps, <movie>_I<hex id>.dds, in id order."""
    stem = re.escape(os.path.splitext(gfx)[0])
    ids = {f: re.fullmatch(stem + r"_I([0-9A-F]+)\.dds", f, re.IGNORECASE) for f in files}
    return [f for _, f in sorted((int(m.group(1), 16), f) for f, m in ids.items() if m)]


def gfx_frame_rate(data):
    """Frames per second from a .gfx/.swf header (CFX/CWS are zlib-compressed
    after the 8-byte header), or None if it isn't one."""
    try:
        if data[:3] not in (b"CFX", b"CWS", b"GFX", b"FWS"):
            return None
        body = zlib.decompressobj().decompress(data[8:], 64) if data[:1] == b"C" else data[8:]
        rect_bytes = (5 + 4 * (body[0] >> 3) + 7) // 8
        return body[rect_bytes + 1] + body[rect_bytes] / 256
    except (zlib.error, IndexError):
        return None


def flipbook_grid(count):
    """(columns, rows) of a near-square atlas holding count frames."""
    columns = math.ceil(math.sqrt(count))
    return columns, math.ceil(count / columns)


def is_flipbook(sizes):
    """Same-size bitmaps are an animation's frames; mixed sizes are pieces the
    movie assembles at runtime (KillCount's digits), so they stay a still."""
    return len(sizes) > 1 and len(set(sizes)) == 1


def ui_texture_frames(texture):
    """(bitmap paths in order, .gfx path) of the UI element a .ui texture names,
    found under the game's Libs/UI, or ([], None)."""
    ui_dir = os.path.join(constants.basedir, "Libs", "UI")
    roots = []
    for xml_file in glob.glob(os.path.join(ui_dir, "UIElements", "*.xml")):
        try:
            roots.append(ET.parse(xml_file).getroot())
        except ET.ParseError:
            pass
    gfx = ui_element_gfx(roots, ui_element_name(texture))
    if gfx is None:
        return [], None
    gfx_path = os.path.normpath(os.path.join(ui_dir, gfx.replace("\\", "/")))
    gfx_dir = os.path.dirname(gfx_path)
    files = os.listdir(gfx_dir) if os.path.isdir(gfx_dir) else []
    return [os.path.join(gfx_dir, f) for f in gfx_bitmaps(os.path.basename(gfx_path), files)], gfx_path


def ui_texture_file(texture):
    """A still for a UI element texture: the first bitmap of its .gfx, or None."""
    frames, _ = ui_texture_frames(texture)
    return frames[0] if frames else None

#=======================================================================
# Error handling
#=======================================================================
class MetarigError(Exception):
    """ Exception raised for errors.
    """
    def __init__(self, message):
        self.message = message
        print("Metarig Error thrown: " + message)
    def __str__(self):
        return repr(self.message)


def resolve_submaterial(slot_name, names):
    """The .mtl submaterial a converter material slot stands for. Slots are named
    <library>_mtl_material<N> (N indexes names) or <library>_mtl_<name>.
    Returns the name, or None when the slot doesn't say or names another library."""
    slot_name = re.sub(r"\.\d+$", "", slot_name)
    match = re.search(r"_mtl_material(\d+)$", slot_name)
    if match:
        index = int(match.group(1))
        return names[index] if index < len(names) else None
    matches = [name for name in names if slot_name.endswith("_mtl_" + name)]
    return max(matches, key=len, default=None)


def assign_submaterials(obj, materials, fallback=None):
    """Swap each converter placeholder slot for the .mtl material it names
    (materials: name -> material, in .mtl order). The fallback, if given,
    goes in slot 0 when that slot names nothing, or is appended when there are no slots."""
    if not obj.data.materials and fallback is not None:
        obj.data.materials.append(fallback)
        return
    names = list(materials)
    for i, slot_material in enumerate(obj.data.materials):
        name = resolve_submaterial(slot_material.name, names) if slot_material else None
        if name is not None:
            obj.data.materials[i] = materials[name]
        elif i == 0 and fallback is not None:
            obj.data.materials[0] = fallback


def find_file(basedir, game_path):
    """game_path under basedir, matching case as the game does not; None if it isn't there."""
    path = basedir
    for part in game_path.split("/"):
        exact = os.path.join(path, part)
        if os.path.exists(exact):
            path = exact
            continue
        found = next((e for e in os.listdir(path) if e.lower() == part.lower()), None) if os.path.isdir(path) else None
        if found is None:
            return None
        path = os.path.join(path, found)
    return path
