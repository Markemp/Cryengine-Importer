import bpy
import math
import mathutils
from mathutils import Vector, Matrix, Color
import rna_prop_ui
from . import collections, constants, utilities

def find_armature_in_objects(objects):
    """Find the actual Armature object among a list of objects.
    USD import creates 'Skeleton' as the Armature and 'Armature' as an empty (SkelRoot).
    """
    for obj in objects:
        if obj.type == 'ARMATURE':
            return obj
    return None

def import_armature(rig, mech_name):
    """Import the mech's skeleton and fix its bones. Returns the armature, or None."""
    try:
        objects_before = set(bpy.data.objects)
        utilities.import_usd(rig, import_skeletons=True, import_meshes=True)
        objects_after = set(bpy.data.objects)
        new_objects = set(utilities.cleanup_usd_import(objects_after - objects_before))

        armature = find_armature_in_objects(new_objects)
        if armature is None:
            return None

        # Move non-armature new objects (triangle geometry, empties) to Mech collection
        for obj in new_objects:
            if obj.type == 'MESH':
                collections.move_object_to_collection(obj, constants.MECH_COLLECTION)

        bpy.context.view_layer.objects.active = armature
        armature.show_in_front = True
        armature.data.show_axes = False
        armature.data.display_type = 'BBONE'
        armature.display_type = 'WIRE'

        # USD imports bones with arbitrary tail positions and ~90° roll offsets.
        # Fix tails to form proper chains (parent.tail → child.head) and zero rolls
        # before geometry import so mesh binds to corrected bone transforms.
        # Filter out auxiliary bones (target*, bolton*) so chain bones point
        # at the correct skeleton child instead of an averaged centroid.
        bpy.ops.object.mode_set(mode='EDIT')
        auxiliary_prefixes = ('target', 'bolton')
        for eb in armature.data.edit_bones:
            children = list(eb.children)
            filtered = [c for c in children if not c.name.lower().startswith(auxiliary_prefixes)]
            heads = [c.head for c in (filtered or children)]
            # A USD tail ~0 long has no direction to keep either: stand it up.
            tail = utilities.aim_tail(eb.head, heads) or utilities.upright_tail(eb.head, eb.tail, heads)
            if tail is not None:
                eb.tail = tail
                eb.roll = 0
            elif children:
                # Child sits on top of this bone: keep the USD orientation rather
                # than aiming at a point ~0 away (a random bend axis for IK).
                continue
            else:
                eb.roll = 0
        bpy.ops.object.mode_set(mode='OBJECT')

        # Move armature to Mech collection
        for collection in armature.users_collection:
            collection.objects.unlink(armature)
        mech_collection = bpy.data.collections.get(constants.MECH_COLLECTION)
        if mech_collection:
            mech_collection.objects.link(armature)
    except Exception as e:
        print(f"Error importing armature: {e}")
        return None
    return armature

def set_bone_collections(armature):
    print("set_bone_collections: Setting bone collections for armature.")
    
    # Store current mode
    original_mode = armature.mode
    
    # Set to pose mode
    if original_mode != 'POSE':
        bpy.context.view_layer.objects.active = armature
        bpy.ops.object.mode_set(mode='POSE')
    
    # Create or get the bone collections
    control_collection = armature.data.collections.get(constants.CONTROL_BONES_COLLECTION)
    if control_collection is None:
        control_collection = armature.data.collections.new(name=constants.CONTROL_BONES_COLLECTION)
    
    deform_collection = armature.data.collections.get(constants.DEFORM_BONES_COLLECTION)
    if deform_collection is None:
        deform_collection = armature.data.collections.new(name=constants.DEFORM_BONES_COLLECTION)
    
    root_collection = armature.data.collections.get(constants.ROOT_BONE_COLLECTION)
    if root_collection is None:
        root_collection = armature.data.collections.new(name=constants.ROOT_BONE_COLLECTION)

    # Set visibility
    deform_collection.is_visible = False
    control_collection.is_visible = True
    root_collection.is_visible = True

    # Assign bones to the appropriate collection and set colors
    for bone in armature.pose.bones:
        if bone.name == constants.ROOT_NAME:
            # Only here, so the root stays visible in Animation mode, when
            # the IK switch hides Control Bones.
            root_collection.assign(bone.bone)
            bone.bone.color.palette = 'THEME02'
        elif bone.name in constants.control_bones:
            # Assign to control collection
            control_collection.assign(bone.bone)
            # Set bone color - control bones use THEME02
            bone.bone.color.palette = 'THEME02'
        else:
            # Assign to deform collection
            deform_collection.assign(bone.bone)
            # Set bone color - deform bones use THEME09
            bone.bone.color.palette = 'THEME09'

    # Restore original mode
    if original_mode != 'POSE':
        bpy.ops.object.mode_set(mode=original_mode)

def obj_to_bone(obj, rig, bone_name):
    if bpy.context.mode == 'EDIT_ARMATURE':
        raise utilities.MetarigError('obj_to_bone(): does not work while in edit mode')
    bone = rig.data.bones[bone_name]
    mat = rig.matrix_world @ bone.matrix_local
    obj.location = mat.to_translation()
    obj.rotation_mode = 'XYZ'
    obj.rotation_euler = mat.to_euler()
    scl = mat.to_scale()
    scl_avg = (scl[0] + scl[1] + scl[2]) / 3
    obj.scale = (bone.length * scl_avg), (bone.length * scl_avg), (bone.length * scl_avg)

def new_bone(armature, bone_name):
    """ Adds a new bone to the given armature object.
        Returns the resulting bone's name.
    """
    print("new_bone:  Creating new bone " + bone_name)
    if armature == bpy.context.active_object and bpy.context.mode == 'EDIT_ARMATURE':
        edit_bone = armature.data.edit_bones.new(bone_name)
        name = edit_bone.name
        edit_bone.head = (0, 0, 0)
        edit_bone.tail = (0, 1, 0)
        edit_bone.roll = 0
        return name
    else:
        raise utilities.MetarigError("Can't add new bone '%s' outside of edit mode" % bone_name)

def copy_bone(armature, bone_name, assign_name=''):
    """ Makes a copy of the given bone in the given armature object.
        Returns the resulting bone's name.
    """
    print("copy_bone:  Copying " + bone_name + " to " + assign_name)
    bpy.ops.object.mode_set(mode='EDIT')
    if bone_name not in armature.data.edit_bones:
        raise utilities.MetarigError("copy_bone(): bone '%s' not found, cannot copy it" % bone_name)
    
    if armature == bpy.context.active_object and bpy.context.mode == 'EDIT_ARMATURE':
        if assign_name == '':
            assign_name = bone_name
        # Copy the edit bone
        edit_bone_1 = armature.data.edit_bones[bone_name]
        edit_bone_2 = armature.data.edit_bones.new(assign_name)
        bone_name_1 = bone_name
        bone_name_2 = edit_bone_2.name
        
        edit_bone_2.parent = edit_bone_1.parent
        edit_bone_2.use_connect = edit_bone_1.use_connect

        edit_bone_2.head = Vector(edit_bone_1.head)
        edit_bone_2.tail = Vector(edit_bone_1.tail)
        edit_bone_2.roll = edit_bone_1.roll

        edit_bone_2.use_inherit_rotation = edit_bone_1.use_inherit_rotation
        edit_bone_2.inherit_scale = edit_bone_1.inherit_scale
        edit_bone_2.use_local_location = edit_bone_1.use_local_location

        edit_bone_2.use_deform = edit_bone_1.use_deform
        edit_bone_2.bbone_segments = edit_bone_1.bbone_segments
        edit_bone_2.bbone_easein = edit_bone_1.bbone_easein
        edit_bone_2.bbone_easeout = edit_bone_1.bbone_easeout

        bpy.ops.object.mode_set(mode='OBJECT')

        # Get the pose bones
        pose_bone_1 = armature.pose.bones[bone_name_1]
        pose_bone_2 = armature.pose.bones[bone_name_2]

        # Copy pose bone attributes
        pose_bone_2.rotation_mode = pose_bone_1.rotation_mode
        pose_bone_2.rotation_axis_angle = tuple(pose_bone_1.rotation_axis_angle)
        pose_bone_2.rotation_euler = tuple(pose_bone_1.rotation_euler)
        pose_bone_2.rotation_quaternion = tuple(pose_bone_1.rotation_quaternion)

        pose_bone_2.lock_location = tuple(pose_bone_1.lock_location)
        pose_bone_2.lock_scale = tuple(pose_bone_1.lock_scale)
        pose_bone_2.lock_rotation = tuple(pose_bone_1.lock_rotation)
        pose_bone_2.lock_rotation_w = pose_bone_1.lock_rotation_w
        pose_bone_2.lock_rotations_4d = pose_bone_1.lock_rotations_4d

        # Copy custom properties
        for key in pose_bone_1.keys():
            if key != "_RNA_UI" \
            and key != "rigify_parameters" \
            and key != "rigify_type":
                prop1 = rna_prop_ui.rna_idprop_ui_prop_get(pose_bone_1, key, create=False)
                prop2 = rna_prop_ui.rna_idprop_ui_prop_get(pose_bone_2, key, create=True)
                pose_bone_2[key] = pose_bone_1[key]
                for key in prop1.keys():
                    prop2[key] = prop1[key]
        
        bpy.ops.object.mode_set(mode='EDIT')
        return bone_name_2
    else:
        raise utilities.MetarigError("Cannot copy bones outside of edit mode")

def copy_bone_simple(armature, bone_name, assign_name=''):
    """ Makes a copy of the given bone in the given armature object.
        but only copies head, tail positions and roll. Does not
        address parenting either.
    """
    print("copy_bone_simple:  Creating simple bone " + assign_name + " from " + bone_name)
    if bone_name not in armature.data.edit_bones:
        raise utilities.MetarigError("copy_bone(): bone '%s' not found, cannot copy it" % bone_name)

    if armature == bpy.context.active_object and bpy.context.mode == 'EDIT_ARMATURE':
        if assign_name == '':
            assign_name = bone_name
        # Copy the edit bone
        edit_bone_1 = armature.data.edit_bones[bone_name]
        edit_bone_2 = armature.data.edit_bones.new(assign_name)
        bone_name_2 = edit_bone_2.name

        # Copy edit bone attributes
        edit_bone_2.head = Vector(edit_bone_1.head)
        edit_bone_2.tail = Vector(edit_bone_1.tail)
        edit_bone_2.roll = edit_bone_1.roll
        return bone_name_2
    else:
        raise utilities.MetarigError("Cannot copy bones outside of edit mode")

def get_last_bone_from(armature, bone_name):
    print("get_last_bone from bone " + bone_name)
    if bone_name not in armature.data.edit_bones:
        raise utilities.MetarigError("get_last_bone_from(): bone '%s' not found." % bone_name)
    bone = armature.data.edit_bones[bone_name]
    while (len(bone.children) != 0):
        bone = bone.children[0]
    return bone.name

def flip_bone(armature, bone_name):
    if bone_name not in armature.data.bones:
        raise utilities.MetarigError('flip_bone(): bone "%s" not found, cannot copy it' % bone_name)
    if armature == bpy.context.active_object and bpy.context.mode == 'EDIT_ARMATURE':
        bone = armature.data.edit_bones[bone_name]
        head = mathutils.Vector(bone.head)
        tail = mathutils.Vector(bone.tail)
        bone.tail = head + tail
        bone.head = tail
        bone.tail = head
    else:
        raise utilities.MetarigError('Cannot flip bones outside of edit mode')

def align_bone_roll(armature, bone1, bone2):
    """ Aligns the roll of two bones.
    """
    bone1_e = armature.data.edit_bones[bone1]
    bone2_e = armature.data.edit_bones[bone2]

    bone1_e.roll = 0.0

    # Get the directions the bones are pointing in, as vectors
    y1 = bone1_e.y_axis
    x1 = bone1_e.x_axis
    y2 = bone2_e.y_axis
    x2 = bone2_e.x_axis

    # Get the shortest axis to rotate bone1 on to point in the same direction as bone2
    axis = y1.cross(y2)
    axis.normalize()

    # Angle to rotate on that shortest axis
    angle = y1.angle(y2)

    # Create rotation matrix to make bone1 point in the same direction as bone2
    rot_mat = Matrix.Rotation(angle, 3, axis)

    # Roll factor
    x3 = rot_mat @ x1
    dot = x2 @ x3
    if dot > 1.0:
        dot = 1.0
    elif dot < -1.0:
        dot = -1.0
    roll = math.acos(dot)

    # Set the roll
    bone1_e.roll = roll

    # Check if we rolled in the right direction
    x3 = rot_mat @ bone1_e.x_axis
    check = x2 @ x3

    # If not, reverse
    if check < 0.9999:
        bone1_e.roll = -roll

def align_bone_x_axis(obj, bone, vec):
    """ Rolls the bone to align its x-axis as closely as possible to
        the given vector.
        Must be in edit mode.
    """
    bone_e = obj.data.edit_bones[bone]

    vec = vec.cross(bone_e.y_axis)
    vec.normalize()

    dot = max(-1.0, min(1.0, bone_e.z_axis.dot(vec)))
    angle = math.acos(dot)

    bone_e.roll += angle

    dot1 = bone_e.z_axis.dot(vec)

    bone_e.roll -= angle * 2

    dot2 = bone_e.z_axis.dot(vec)

    if dot1 > dot2:
        bone_e.roll += angle * 2

def align_bone_z_axis(obj, bone, vec):
    """ Rolls the bone to align its z-axis as closely as possible to
        the given vector.
        Must be in edit mode.
    """
    bone_e = obj.data.edit_bones[bone]

    vec = bone_e.y_axis.cross(vec)
    vec.normalize()

    dot = max(-1.0, min(1.0, bone_e.x_axis.dot(vec)))
    angle = math.acos(dot)

    bone_e.roll += angle

    dot1 = bone_e.x_axis.dot(vec)

    bone_e.roll -= angle * 2

    dot2 = bone_e.x_axis.dot(vec)

    if dot1 > dot2:
        bone_e.roll += angle * 2

def align_bone_y_axis(obj, bone, vec):
    """ Matches the bone y-axis to
        the given vector.
        Must be in edit mode.
    """

    bone_e = obj.data.edit_bones[bone]
    vec.normalize()
    vec = vec * bone_e.length

    bone_e.tail = bone_e.head + vec

IK_FK_PROP = "ik_fk"
FK_PROP = "cryengine_fk"  # On an IK solver chain bone: the game bone whose head it stands in for


def _ik_switch_constraints(armature):
    """The constraints that make up the IK rig: IK solvers and the Copy
    Rotations that hand control-bone rotation to the limbs."""
    for pb in armature.pose.bones:
        for con in pb.constraints:
            if con.type in ('IK', 'COPY_ROTATION') and con.target == armature:
                yield pb, con


def find_mech_armature(obj):
    """The rigged mech armature (one with the ik_fk switch) that obj is, is
    parented under, or is deformed by; None if there isn't one."""
    def rigged(o):
        return o is not None and o.type == 'ARMATURE' and IK_FK_PROP in o
    if obj is None:
        return None
    for mod in obj.modifiers:
        if mod.type == 'ARMATURE' and rigged(mod.object):
            return mod.object
    while obj is not None:
        if rigged(obj):
            return obj
        obj = obj.parent
    return None


def _ik_switch_variable(driver, armature):
    """Add a driver variable that reads the armature's ik_fk switch."""
    var = driver.variables.new()
    var.name = "ik"
    var.type = 'SINGLE_PROP'
    var.targets[0].id_type = 'OBJECT'
    var.targets[0].id = armature
    var.targets[0].data_path = f'["{IK_FK_PROP}"]'
    return var


def add_ik_switch(armature, controls=constants.CONTROL_BONES_COLLECTION):
    """Add an `ik_fk` property (1 = IK controls drive the limbs, 0 = the
    action's FK keys do) and drive every IK rig constraint's influence by it.
    The control bones show only while it is above 0, so which mode the rig is
    in can be seen (this overrides the collection's eye toggle). Starts at 0
    so imported clips play; Snap IK to Animation switches to IK without a
    jump. Run after set_bone_collections."""
    armature[IK_FK_PROP] = 0.0
    armature.id_properties_ui(IK_FK_PROP).update(
        min=0.0, max=1.0, description="1 = pose limbs with IK controls, 0 = play animation (FK)")
    for _, con in _ik_switch_constraints(armature):
        driver = con.driver_add("influence").driver
        driver.type = 'AVERAGE'
        _ik_switch_variable(driver, armature)

    control = armature.data.collections_all.get(controls)
    if control:
        driver = armature.data.driver_add(control.path_from_id("is_visible")).driver
        driver.type = 'SCRIPTED'
        driver.expression = f"{_ik_switch_variable(driver, armature).name} > 0"


def snap_ik_to_fk(armature):
    """Move the IK controls onto the current FK (animated) pose, then switch to
    IK, so the limbs don't jump. Each IK target follows the bone it drives (the
    Copy Rotation owner, else the IK owner). Each pole is then turned about the
    limb's root->end axis until the IK solver puts the knee/elbow back where
    the FK pose had it (the legacy solver's pole_angle reference isn't simple
    enough to invert, so this searches with the solver itself)."""
    pose, bones_ = armature.pose.bones, armature.data.bones
    _set_ik_fk(armature, 0.0)

    rotation_owner = {con.subtarget: pb.name for pb, con in _ik_switch_constraints(armature)
                      if con.type == 'COPY_ROTATION'}
    placements = {}  # control bone -> armature-space matrix
    poles = []       # (pole bone, joint bone, FK joint position, root head, axis)
    for pb, con in _ik_switch_constraints(armature):
        if con.type != 'IK' or not con.subtarget:
            continue
        ref = rotation_owner.get(con.subtarget, pb.name)
        placements[con.subtarget] = (pose[ref].matrix @ bones_[ref].matrix_local.inverted()
                                     @ bones_[con.subtarget].matrix_local)
        if not con.pole_subtarget:
            continue

        chain = [pb.name]
        while len(chain) < max(con.chain_count, 2) and bones_[chain[-1]].parent:
            chain.append(bones_[chain[-1]].parent.name)
        root, end = chain[-1], pb.name
        root_rest, end_rest = bones_[root].head_local, bones_[end].tail_local

        # The knee/elbow: the interior joint furthest off the root->end line at rest.
        joint = max(chain[:-1], key=lambda n: _off_axis(root_rest, bones_[n].head_local, end_rest))
        distance = (bones_[con.pole_subtarget].head_local - bones_[joint].head_local).length

        # Where the animation has the limb: a solver chain of its own (human_rig) stands in for
        # game bones, so read those, its end being where the IK target goes.
        def fk(name):
            return pose[pose[name].get(FK_PROP, name)].head
        fk_end = placements[con.subtarget].translation if FK_PROP in pose[end] else pose[end].tail

        # Start along the current bend (or off the root's X axis for a straight limb).
        start = utilities.pole_position(fk(root), fk(joint), fk_end, distance)
        if start is None:
            start = fk(joint) + pose[root].x_axis * distance
        matrix = bones_[con.pole_subtarget].matrix_local.copy()
        matrix.translation = start
        placements[con.pole_subtarget] = matrix
        poles.append((con.pole_subtarget, joint, fk(joint).copy(), fk(root).copy(),
                      (fk_end - fk(root)).normalized()))

    for name, matrix in placements.items():
        pose[name].matrix = matrix
        bpy.context.view_layer.update()
    _set_ik_fk(armature, 1.0)
    for pole in poles:
        _fit_pole(armature, *pole)


def fit_pole_angles(armature):
    """Set each IK constraint's pole_angle to the one that keeps its chain in
    rest pose, found with Blender's solver rather than a formula: the right
    angle depends on bone rolls and chain length (MWO arms are 5-bone chains)
    and varies per mech. Call with the armature at rest and the IK enabled.
    Returns {IK owner bone: remaining drift in m} for limbs that can't hold
    rest exactly (longer chains spread the bend over several joints)."""
    pose, bones_ = armature.pose.bones, armature.data.bones
    drift = {}
    for pb, con in _ik_switch_constraints(armature):
        if con.type != 'IK' or not con.pole_subtarget:
            continue
        chain = [pb]
        while len(chain) < max(con.chain_count, 2) and chain[-1].parent:
            chain.append(chain[-1].parent)

        def error(angle):
            con.pole_angle = angle
            armature.update_tag()
            bpy.context.view_layer.update()
            return max([(b.head - b.bone.head_local).length for b in chain]
                       + [(pb.tail - pb.bone.tail_local).length])

        con.pole_angle = utilities.minimize_angle(error)
        drift[pb.name] = error(con.pole_angle)
    return drift


def _fit_pole(armature, pole_name, joint_name, fk_joint, root_head, axis):
    """Find the rotation of the pole about the limb axis that best restores
    the FK joint position."""
    pole, joint = armature.pose.bones[pole_name], armature.pose.bones[joint_name]
    base = pole.matrix.copy()

    def place(phi):
        m = base.copy()
        m.translation = Matrix.Rotation(phi, 4, axis) @ (base.translation - root_head) + root_head
        pole.matrix = m
        bpy.context.view_layer.update()

    def error(phi):
        place(phi)
        return (joint.head - fk_joint).length

    place(utilities.minimize_angle(error, levels=3))


def _set_ik_fk(armature, value):
    # Setting a custom property from Python doesn't tag the object, so the
    # drivers wouldn't re-evaluate on view_layer.update() without update_tag().
    armature[IK_FK_PROP] = value
    armature.update_tag()
    bpy.context.view_layer.update()


def _off_axis(root, joint, end):
    axis, rel = end - root, joint - root
    return (rel - axis * (rel.dot(axis) / axis.length_squared)).length
