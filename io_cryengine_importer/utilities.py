import math
import os
import re
import bpy
import mathutils
from . import constants

def cleanup_usd_import(new_objects):
    """Delete all EMPTY objects created by USD import hierarchy.
    USD import creates container empties (root, _materials, Armature/SkelRoot)
    that are not needed. Returns filtered list with only non-EMPTY objects.
    """
    empties = [obj for obj in new_objects if obj.type == 'EMPTY']
    for obj in empties:
        bpy.data.objects.remove(obj, do_unlink=True)
    return [obj for obj in new_objects if obj not in empties]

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

def ik_pole_angle(base_head, base_x_axis, base_y_axis, target, pole):
    """Pole angle (radians) that keeps a 2-bone IK chain in its rest pose.
    base_*: the chain's first bone (e.g. thigh) in armature space; target: the
    IK target location (foot); pole: the pole target location (knee control).
    Plain sequences in, so it can be tested without mathutils."""
    def sub(a, b): return [a[i] - b[i] for i in range(3)]
    def dot(a, b): return sum(a[i] * b[i] for i in range(3))
    def cross(a, b):
        return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]

    pole_normal = cross(sub(pole, base_head), sub(target, base_head))
    projected_pole_axis = cross(pole_normal, base_y_axis)
    # Signed angle from the bone's X axis to the projected pole axis, around bone Y.
    return math.atan2(dot(cross(base_x_axis, projected_pole_axis), base_y_axis)
                      / math.sqrt(dot(base_y_axis, base_y_axis)),
                      dot(base_x_axis, projected_pole_axis))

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
    texturefile = os.path.normpath(os.path.join(constants.basedir, os.path.splitext(texture)[0] + material_extension))
    tex = texturefile.replace("/", "\\\\")
    return tex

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