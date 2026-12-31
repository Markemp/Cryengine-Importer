# ##### BEGIN GPL LICENSE BLOCK #####
#
#  This program is free software; you can redistribute it and/or
#  modify it under the terms of the GNU General Public License
#  as published by the Free Software Foundation; either version 2
#  of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software Foundation,
#  Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.
#
# ##### END GPL LICENSE BLOCK #####

# <pep8 compliant>
#

# Cryengine Importer 4.0 (Blender Python module)
# https://www.heffaypresents.com/GitHub/Cryengine-Importer

import os, os.path
import re
import struct
import bpy
import bpy.types
import bpy.utils
import mathutils

from . import animations, character_import, characters, cockpit, collections, constants, bones, widgets, level_pak, level_regions, levels, loadouts, materials, prefabs, utilities
from . import conversion, dataforge, instancing, material_sets, mwo_paints, part_clips, sc_containers, sc_entities, sc_ship_import
from . import vehicle_import, vehicles
from . import converter as cry_converter
from .import_report import ImportReport
from .CryXmlB.CryXmlReader import CryXmlSerializer

object_dictionary = {}

def strip_slash(line_split):
    if line_split[-1][-1] == 92:  # '\' char
        if len(line_split[-1]) == 1:
            line_split.pop()  # remove the \ item
        else:
            line_split[-1] = line_split[-1][:-1]  # remove the \ from the end last number
        return True
    return False

def get_base_dir(filepath):
    """The game root: the parent of the nearest 'Objects', 'Prefabs', 'ObjectContainers'
    (Star Citizen) or 'Scripts' (vehicle scripts) directory above filepath, or None if there isn't one."""
    dirpath = os.path.abspath(os.path.dirname(filepath) if os.path.isfile(filepath) else filepath)
    while True:
        if os.path.basename(dirpath).lower() in ('objects', 'prefabs', 'objectcontainers', 'scripts'):
            return os.path.dirname(dirpath)
        parent = os.path.dirname(dirpath)
        if parent == dirpath:  # reached the drive root
            return None
        dirpath = parent

def get_body_dir(filepath):
    return os.path.join(os.path.dirname(filepath), 'body')

def get_mech_name(filepath):
    return os.path.splitext(os.path.basename(filepath))[0]

def create_collections():
    # Generate group for each object to make linking into scenes easier.
    for obj in bpy.context.selectable_objects:
        if (obj.name != 'Camera' and obj.name != 'Light' and obj.name != 'Cube'):
            print ('   Creating collection for ' + obj.name)
            bpy.data.collections.new(obj.name)
            collections.move_object_to_collection(obj, obj.name)

# Limbs whose best pole angle still moves them this far from rest get reported.
IK_REST_DRIFT_WARNING = 0.1

def create_IKs(mech, armature, report=None):
    amt = armature.data
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode='EDIT')

    # --- EDIT MODE: Create control bones ---

    # Torso: Hip_Root from flipped Pelvis copy
    hip_root_bone = bones.copy_bone(armature, "Bip01_Pelvis", "Hip_Root")
    amt.edit_bones[hip_root_bone].use_connect = False
    bones.flip_bone(armature, hip_root_bone)
    amt.edit_bones['Bip01_Pelvis'].parent = amt.edit_bones[hip_root_bone]
    amt.edit_bones['Bip01_Pitch'].use_inherit_rotation = True

    # Root bone: sit on floor, non-deforming
    root_bone = amt.edit_bones['Bip01']
    root_bone.tail.y = root_bone.tail.z
    root_bone.tail.z = 0.0
    root_bone.use_deform = False
    root_bone.use_connect = False

    # Chickenwalker detection: calf points backward if head.y < tail.y
    knee_offset = 4
    if amt.edit_bones['Bip01_R_Calf'].head.y < amt.edit_bones['Bip01_R_Calf'].tail.y:
        knee_offset = -4
    print(f"Knee offset: {knee_offset} ({'chickenwalker' if knee_offset < 0 else 'regular'})")

    # --- Leg IK bones ---
    for side in ['R', 'L']:
        foot_name = f"Bip01_{side}_Foot"
        calf_name = f"Bip01_{side}_Calf"

        # Foot IK target (copy of foot, parented to root)
        foot_ik = bones.copy_bone_simple(armature, foot_name, f"Foot_IK.{side}")
        amt.edit_bones[foot_ik].use_connect = False
        amt.edit_bones[foot_ik].use_deform = False
        amt.edit_bones[foot_ik].parent = amt.edit_bones["Bip01"]

        # Knee pole target (in front of knee for regular, behind for chickenwalker)
        knee_ik = bones.new_bone(armature, f"Knee_IK.{side}")
        calf_head = amt.edit_bones[calf_name].head
        amt.edit_bones[knee_ik].head = calf_head + mathutils.Vector((0, knee_offset, 0))
        amt.edit_bones[knee_ik].tail = amt.edit_bones[knee_ik].head + mathutils.Vector((0, knee_offset / 4, 0))
        amt.edit_bones[knee_ik].use_deform = False
        amt.edit_bones[knee_ik].parent = amt.edit_bones["Bip01"]

    # --- Arm IK bones ---
    if mech in constants.shoulder_only_mechs:
        print(f"Shoulder only mech: {mech}")
        for side in ['R', 'L']:
            # Copied from the upper arm so its local axes match the bone its
            # Copy Rotation drives: a world-aligned control turned the arm
            # about the wrong axis (rotate X, arm turns about Y).
            upper_arm = f"Bip01_{side}_UpperArm"
            shoulder = bones.copy_bone_simple(armature, upper_arm, f"Shoulder.{side}")
            edit = amt.edit_bones[shoulder]
            edit.tail = utilities.tail_at_length(edit.head, edit.tail, 1.0)
            amt.edit_bones[shoulder].use_deform = False
            amt.edit_bones[shoulder].use_connect = False
            amt.edit_bones[shoulder].use_inherit_rotation = False
            amt.edit_bones[shoulder].parent = amt.edit_bones["Bip01_Pitch"]
        copy_bone_right = None
        copy_bone_left = None
    else:
        print(f"Armed mech: {mech}")
        copy_bone_right = bones.get_last_bone_from(armature, "Bip01_R_Forearm")
        copy_bone_left = bones.get_last_bone_from(armature, "Bip01_L_Forearm")

        for side, copy_bone in [('R', copy_bone_right), ('L', copy_bone_left)]:
            forearm_name = f"Bip01_{side}_Forearm"

            # Hand IK target — placed at the hand bone's tail so the IK
            # solver doesn't need to move the chain to reach the target.
            hand_ik = bones.copy_bone_simple(armature, copy_bone, f"Hand_IK.{side}")
            amt.edit_bones[hand_ik].head = amt.edit_bones[copy_bone].tail
            amt.edit_bones[hand_ik].tail = amt.edit_bones[hand_ik].head + mathutils.Vector((0, 1, 0))
            amt.edit_bones[hand_ik].use_deform = False
            amt.edit_bones[hand_ik].use_connect = False
            amt.edit_bones[hand_ik].use_inherit_rotation = False
            amt.edit_bones[hand_ik].parent = amt.edit_bones["Bip01_Pitch"]

            # Elbow pole target (behind the elbow)
            elbow_ik = bones.new_bone(armature, f"Elbow_IK.{side}")
            amt.edit_bones[elbow_ik].head = amt.edit_bones[forearm_name].head + mathutils.Vector((0, -4, 0))
            amt.edit_bones[elbow_ik].tail = amt.edit_bones[elbow_ik].head + mathutils.Vector((0, -1, 0))
            amt.edit_bones[elbow_ik].use_deform = False
            amt.edit_bones[elbow_ik].use_connect = False
            amt.edit_bones[elbow_ik].use_inherit_rotation = False
            amt.edit_bones[elbow_ik].parent = amt.edit_bones["Bip01_Pitch"]

    # Set custom shapes (switches to object mode internally)
    set_custom_shapes(armature, mech)

    # --- POSE MODE: Add constraints ---
    bpy.ops.object.mode_set(mode='POSE')
    bpose = armature.pose

    # Feet: match Foot_IK's world rotation (Foot_IK is an exact copy of the
    # foot, so no offset). Feet keep inheriting rotation so that with the IK
    # switch off they follow the calf and play retargeted animation exactly.
    for side in ['R', 'L']:
        crc_foot = bpose.bones[f"Bip01_{side}_Foot"].constraints.new('COPY_ROTATION')
        crc_foot.target = armature
        crc_foot.subtarget = f"Foot_IK.{side}"
        crc_foot.target_space = 'WORLD'
        crc_foot.owner_space = 'WORLD'

    # Legs: IK on calf with pole target on knee
    for side in ['R', 'L']:
        ik = bpose.bones[f"Bip01_{side}_Calf"].constraints.new('IK')
        ik.target = armature
        ik.subtarget = f'Foot_IK.{side}'
        ik.pole_target = armature
        ik.pole_subtarget = f'Knee_IK.{side}'
        ik.chain_count = 2

    # Arms
    if mech not in constants.shoulder_only_mechs:
        for side, copy_bone, upper_arm in [
            ('R', copy_bone_right, 'Bip01_R_UpperArm'),
            ('L', copy_bone_left, 'Bip01_L_UpperArm'),
        ]:
            # Hand IK: Child Of pitch (influence 0 for optional toggle)
            coc = bpose.bones[f"Hand_IK.{side}"].constraints.new('CHILD_OF')
            coc.target = armature
            coc.subtarget = "Bip01_Pitch"
            coc.influence = 0.0

            # IK on last arm bone with elbow pole target
            ik = bpose.bones[copy_bone].constraints.new('IK')
            ik.target = armature
            ik.subtarget = f'Hand_IK.{side}'
            ik.pole_target = armature
            ik.pole_subtarget = f'Elbow_IK.{side}'
            ik.chain_count = get_chain_count(bpose.bones[upper_arm])
    else:
        for side in ['R', 'L']:
            # Shoulder: Child Of pitch (influence 0)
            coc = bpose.bones[f"Shoulder.{side}"].constraints.new('CHILD_OF')
            coc.target = armature
            coc.subtarget = "Bip01_Pitch"
            coc.influence = 0.0

            # UpperArm copies shoulder rotation
            crc_arm = bpose.bones[f"Bip01_{side}_UpperArm"].constraints.new('COPY_ROTATION')
            crc_arm.target = armature
            crc_arm.subtarget = f"Shoulder.{side}"
            crc_arm.target_space = 'LOCAL_WITH_PARENT'
            crc_arm.owner_space = 'LOCAL_WITH_PARENT'
            crc_arm.use_offset = True

    for bone in ['Foot_IK.R', 'Foot_IK.L', 'Bip01_Pelvis', 'Bip01_Pitch']:
        bpose.bones[bone].use_custom_shape_bone_size = False

    # Pole angles come from the solver: no fixed value or formula holds every
    # mech's rest pose (a fixed -90° flipped forward knees backward).
    for bone, drift in bones.fit_pole_angles(armature).items():
        print(f"IK pole fit: {bone} rest drift {drift:.3f} m")
        if drift > IK_REST_DRIFT_WARNING and report is not None:
            report.add_warning(f"IK on {bone} moves it {drift:.2f} m from rest pose")

    bones.set_bone_collections(armature)
    bones.add_ik_switch(armature)

def get_chain_count(bone):
    count = 1
    while len(bone.children) != 0:
        found_last_bone = True
        for child in bone.children:
            if len(child.children) != 0:
                bone = child
                found_last_bone = False
        if found_last_bone:
            count += 1
            print("*** Chain count: " + str(count))
            return count
        count += 1

def set_custom_shapes(armature, mech):
    # Set custom shapes
    print("Setting up widgets")
    bpy.ops.object.mode_set(mode='OBJECT')
    widgets.create_root_widget(armature, "Root", "Bip01")
    widgets.create_cube_widget(armature, "Foot_IK.R", 1.0)
    widgets.create_cube_widget(armature, "Foot_IK.L", 1.0)
    widgets.create_sphere_widget(armature, "Knee_IK.R")
    widgets.create_sphere_widget(armature, "Knee_IK.L")
    widgets.create_circle_widget(armature, "Bip01_Pitch", 2.0, 1.0, True)
    widgets.create_circle_widget(armature, "Bip01_Pelvis", 2.0, 0.0, True)
    widgets.create_cube_widget(armature, "Hip_Root", 3.0)
    if mech not in constants.shoulder_only_mechs:
        widgets.create_cube_widget(armature, "Hand_IK.R", 1.25)
        widgets.create_cube_widget(armature, "Hand_IK.L", 1.25)
        widgets.create_sphere_widget(armature, "Elbow_IK.R")
        widgets.create_sphere_widget(armature, "Elbow_IK.L")
        armature.pose.bones['Hand_IK.R'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Hand_IK.R"]
        armature.pose.bones['Hand_IK.L'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Hand_IK.L"]
        armature.pose.bones['Elbow_IK.R'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Elbow_IK.R"]
        armature.pose.bones['Elbow_IK.L'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Elbow_IK.L"]
    else:
        widgets.create_cube_widget(armature, "Shoulder.L", 1.0)
        widgets.create_cube_widget(armature, "Shoulder.R", 1.0)
        armature.pose.bones['Shoulder.L'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Shoulder.L"]
        armature.pose.bones['Shoulder.R'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Shoulder.R"]
    bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Root"].rotation_euler = (0,0,0)
    armature.pose.bones['Bip01'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Root"]
    armature.pose.bones["Foot_IK.R"].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Foot_IK.R"]
    armature.pose.bones["Foot_IK.L"].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Foot_IK.L"]
    armature.pose.bones['Knee_IK.R'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Knee_IK.R"]
    armature.pose.bones['Knee_IK.L'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Knee_IK.L"]
    armature.pose.bones['Bip01_Pitch'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Bip01_Pitch"]
    armature.pose.bones['Bip01_Pelvis'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Bip01_Pelvis"]
    armature.pose.bones['Hip_Root'].custom_shape = bpy.data.objects[constants.WIDGET_PREFIX + armature.name + "_" + "Hip_Root"]
    print("End setting up widgets")

def import_geometry(usd_file, basedir):
    try:
        objects_before = set(bpy.data.objects)
        utilities.import_usd(usd_file, import_skeletons=True, import_meshes=True,
                             import_materials=True, import_usd_preview=True,
                             mtl_name_collision_mode='REFERENCE_EXISTING')
        objects_after = set(bpy.data.objects)
        new_objects = list(objects_after - objects_before)
        if basedir:
            materials.rebuild_usd_materials(usd_file, new_objects, constants.texture_extension)
        return utilities.cleanup_usd_import(new_objects)
    except:
        print(f"Error importing USD file: {usd_file}, basedir: {basedir}")
    
def import_mech_geometry(cdf_file, basedir, bodydir, mechname, armature, report=None):
    print("Importing mech geometry...")
    cry_xml = CryXmlSerializer()
    geometry = cry_xml.read_file(cdf_file)
    body_mtl = os.path.relpath(os.path.join(bodydir, mechname + "_body.mtl"), basedir).replace("\\", "/")
    parts_with_clips = []
    for geo in geometry.iter("Attachment"):
        if not geo.attrib["AName"] == "cockpit":
            print("Importing " + geo.attrib["AName"])
            # Get all the attribs
            aname    = geo.attrib["AName"]
            rotation = utilities.convert_to_quaternion(geo.attrib["Rotation"])
            location = utilities.convert_to_vector(geo.attrib["Position"])
            bonename = process_bonename(geo, aname)
            print("*** *** Bonename: " + bonename)
            binding  = os.path.join(basedir, os.path.splitext(geo.attrib["Binding"])[0] + ".usda")
            flags    = geo.attrib["Flags"]
            # Materials depend on the part type.  For most, <mech>_body.  Weapons is <mech>_variant.  Window/cockpit is 
            # <mech>_window.
            materialname = mechname + "_body"
            if any(weapon in aname for weapon in constants.weapons):
                materialname = mechname + "_variant"
            if "_damaged" in aname or "_prop" in aname:
                materialname = mechname + "_body"
            if "head_cockpit" in aname:
                if mechname == "atlas":
                    materialname = mechname + "_eyes"
                else:
                    materialname = mechname + "_window"
            # We now have all the geometry parts that need to be imported, their loc/rot, and material.  Import.
            print('Material: ' + materialname)
            try:
                objects_before = set(bpy.data.objects)
                utilities.import_usd(binding, import_skeletons=True, import_meshes=True,
                                     import_materials=True, import_usd_preview=True)
                new_objects = list(set(bpy.data.objects) - objects_before)
            except Exception as e:
                # Unable to open the file.  Probably not found (like Urbie lights, under purchasable).
                if report is not None:
                    report.add_skipped(aname, f"USD import failed: {e}")
                continue
            # Sorted for determinism (set order is arbitrary). Depth and file-space
            # matrices must be captured before cleanup deletes the container empties,
            # which would drop the offsets of child parts (barrels, mounts).
            mesh_objects = sorted((o for o in new_objects if o.type == 'MESH'), key=lambda o: o.name)
            depths = [len(get_all_parents(o)) for o in mesh_objects]
            file_space = {o: o.matrix_world.copy() for o in mesh_objects}
            obj_objects = utilities.cleanup_usd_import(new_objects)
            if not mesh_objects:
                if report is not None:
                    report.add_skipped(aname, "USD import returned no meshes")
                continue
            if report is not None:
                report.add_imported(aname)
            # Root mesh = the attachment's own geometry; it goes on the bone.
            binding_stem = os.path.splitext(os.path.basename(binding))[0]
            root = mesh_objects[utilities.select_root_mesh(
                [(o.name, d) for o, d in zip(mesh_objects, depths)], [aname, binding_stem])]

            # A part converted with -anim comes with its own armature and clips (weapon recoil): keep
            # what its clips need, then delete it (redundant: the parts go on the main armature).
            component_armatures = [obj for obj in obj_objects if obj.type == 'ARMATURE']
            if component_armatures:
                parts_with_clips.append(part_clips.record(component_armatures[0], mesh_objects, root,
                                                          file_space[root], bonename, binding))
            elif report is not None and cry_converter.anm_clips(os.path.splitext(binding)[0] + ".cga"):
                report.add_warning(f"{aname}: its .anm clips need converting with -anim (converter 2.2)")
            for obj in component_armatures:
                bpy.data.objects.remove(obj, do_unlink=True)
            root.matrix_world = mathutils.Matrix.Identity(4)  # Clear residual USD transform
            root.rotation_mode = 'QUATERNION'
            root.parent = armature
            root.parent_bone = bonename
            root.parent_type = 'BONE'
            root.matrix_world = utilities.get_transform_matrix(rotation, location)
            # Exact AName so loadout resolution can find it (USD import leaves .NNN suffixes).
            root.name = aname
            bpy.context.view_layer.update()
            # Child parts keep their offset from the root.
            root_inv = file_space[root].inverted_safe()
            for child in mesh_objects:
                if child is not root:
                    child.parent = root
                    child.matrix_world = root.matrix_world @ root_inv @ file_space[child]

            for obj in mesh_objects:
                collections.move_object_to_collection(obj, collections.mech_root(armature))
                armature.select_set(True)
                bpy.context.view_layer.objects.active = armature
                bpy.context.view_layer.objects.active = obj
                # Vertex groups
                vg = obj.vertex_groups.new(name=bonename)
                nverts = len(obj.data.vertices)
                for i in range(nverts):
                    vg.add([i], 1.0, 'REPLACE')
                if "_prop" in obj.name:
                    materialname = mechname + "_body"
                # Each slot is the .mtl submaterial it names; the part-name rule only
                # covers a first slot that doesn't say.
                utilities.assign_submaterials(obj, constants.materials, constants.materials.get(materialname))
                material_sets.record_slots(obj, body_mtl, constants.materials)
                obj.select_set(False)
    # Weapon recoil: the parts' keyed nodes as bones of the mech, their clips as its actions
    for action in part_clips.add(armature, parts_with_clips):
        print(f"Part clip: {action.name}")

def process_bonename(geo, aname):
    if aname in constants.bad_bonename_map:
        return constants.bad_bonename_map[aname]
    else:
        return geo.attrib["BoneName"].replace(' ','_')

def link_geometry(object_name, cgf_name, library_file, collection):
    # Link the object from the library file and translate/rotate.
    if os.path.isfile(library_file):
        with bpy.data.libraries.load(library_file, link=True) as (data_from, data_to):
            data_to.objects = [o for o in data_from.objects if o == cgf_name]
        for obj in data_to.objects:
            if obj is not None:
                print("Obj.name: " + obj.name + ", object_name: " + object_name)
                collections.link_object_to_collection(obj, collection.name)
                proxy = bpy.data.objects.new(object_name + "_proxy", None)
                obj.users_collection[0].objects.link(proxy)
                proxy.empty_display_type = 'SPHERE'
                proxy.location = obj.location
                obj.parent = proxy
                print("Imported object: " + obj.name)
                return proxy
            else:
                print("Couldn't find object " + obj.name)
                return None
    else:
        print("Unable to find library file " + library_file)
        return None

def get_root(object):
    if object.parent != None:
        return get_root(object.parent)
    else:
        return object

def get_all_parents(object):
    parents = []
    while object.parent is not None:
        object = object.parent
        parents.append(object)
    return parents

def get_all_child_objects(object, include_root=True):
    result = []
    def recurse(obj):
        result.append(obj)
        if len(obj.children) != 0:
            for o in obj.children:
                recurse(o)
    if include_root:
        result.append(object)
    for child in object.children:
        recurse(child)
    return result

def save_file(file):
    # Save the Blender scene as a .blend named after the imported asset.
    # `file` is the path the user chose in the file selector — the .cdf for
    # the mech importer, a directory for the asset importer. The .cdf is
    # never written; only the .blend file is created.
    if not os.path.isfile(file):  # Directory
        basename = os.path.basename(os.path.dirname(file))
        blend_path = os.path.join(file, basename + ".blend")
    else:
        stem = file[:-4] if file.lower().endswith(".cdf") else file
        basename = os.path.basename(stem)
        blend_path = os.path.join(os.path.dirname(stem), basename + ".blend")
    print("Saving " + blend_path)
    if not bpy.path.abspath("//"):  # not saved yet
        bpy.ops.wm.save_as_mainfile(filepath=blend_path, check_existing=True)
    
def generate_preview(file):
    if os.path.isfile(file):
        path = bpy.path.abspath("//")
        filename = bpy.path.basename(bpy.context.blend_data.filepath)
        bpy.ops.wm.previews_batch_generate(directory = path, files=[{ "name": filename }], use_groups=True,use_scenes=False,use_objects=False)

def set_viewport_shading():
    # Set material mode. # iterate through areas in current screen
    for area in bpy.context.screen.areas:
        if area.type == 'VIEW_3D':
            for space in area.spaces: 
                if space.type == 'VIEW_3D': 
                    space.shading.type = 'MATERIAL'

def add_objects_to_collections(armature, objects):
    """Sort the mech's own objects (and only those: the scene may hold other models) into its
    collections (collections.set_up_collections). Names are read without the .NNN suffix a part
    gets when another mech already has one of that name."""
    root = collections.mech_root(armature)
    tree = {root, *root.children_recursive}
    for obj in objects:
        if obj is not armature and not tree.intersection(obj.users_collection):
            collections.move_object_to_collection(obj, root)
    empties = [obj for obj in objects
               if _stem(obj).startswith('fire')
               or 'physics_proxy' in _stem(obj)
               or _stem(obj).endswith('_fx')
               or _stem(obj).endswith('_case')
               or _stem(obj).startswith('animation')
               or _stem(obj).startswith('.animation')]
    for empty in empties:
        collections.move_object_to_collection(empty, collections.mech_part(armature, constants.EMPTIES_COLLECTION))
    # Set weapons and special geometry to Weapons Collection.  Per-object
    # eyeballs stay open; collection-level hides drive what's visible
    # (Weapons + Variants/<VARIANT> are hidden by default).
    for weapon in objects:
        if weapon is not armature and any(x in _stem(weapon) for x in constants.weapons):
            collections.move_object_to_collection(weapon, collections.mech_part(armature, constants.WEAPONS_COLLECTION))
    move_damaged_parts_to_collection(objects, armature)


def _stem(obj):
    """The object's name without a .NNN suffix."""
    return re.sub(r"\.\d{3,}$", "", obj.name)

def apply_loadouts(mech_dir, basedir, report=None, objects=(), armature=None):
    """For each <variant>.mdf in mech_dir, resolve the variant's stock loadout
    and link the matching weapon objects, among the mech's own objects, into its variant collection.
    A part named like an object already in the scene has a .NNN suffix; it still counts.
    Variant collections are the armature's, made by collections.set_up_collections()
    from uppercased filenames (e.g. ADR-A)."""
    by_name = {o.name: o for o in objects}
    by_stem = {re.sub(r"\.\d{3,}$", "", o.name): o for o in objects}
    for filename in os.listdir(mech_dir):
        if not filename.lower().endswith(".mdf"):
            continue
        variant_name = os.path.splitext(filename)[0]
        variant_collection_name = variant_name.upper()
        variant_collection = collections.mech_variant(armature, variant_collection_name)
        if variant_collection is None:
            if report is not None:
                report.add_warning(f"Variant collection missing: {variant_collection_name}")
            continue

        try:
            resolved = loadouts.resolve_variant(variant_name, basedir, mech_dir)
        except Exception as e:
            if report is not None:
                report.add_skipped(variant_name, f"loadout resolution failed: {e}")
            continue

        if resolved is None:
            if report is not None:
                report.add_skipped(variant_name, "loadout files not found")
            continue

        # Dedupe ANames across components so we link each object once per variant.
        anames = {a for v in resolved.values() for a in v["attachments"]}
        unresolved = [(c, w) for c, v in resolved.items() for w in v["unresolved"]]
        linked = 0
        missing = []
        for aname in anames:
            obj = by_name.get(aname) or by_stem.get(aname)
            if obj is None:
                missing.append(aname)
                continue
            # Include child parts (barrels, mounts) so they show with the weapon.
            for part in get_all_child_objects(obj):
                collections.link_object_to_collection(part, variant_collection)
            linked += 1

        if report is not None:
            for comp, (wid, wname) in unresolved:
                report.add_warning(
                    f"{variant_name}: {comp} weapon {wid} ({wname}) has no matching hardpoint")
            for aname in missing:
                report.add_warning(f"{variant_name}: imported object not found for {aname}")
            report.add_imported(f"{variant_collection_name} loadout ({linked} weapons)")


def move_damaged_parts_to_collection(objects, armature):
    for obj in objects:
        if _stem(obj).endswith('_damaged') or _stem(obj).endswith('_damged'):
            collections.move_object_to_collection(obj, collections.mech_part(armature, constants.DAMAGED_PARTS_COLLECTION))

def show_all_prefab_folders(prefab_xml):
    print("NOTE:  Asset importer needs to create .blend files for the following directories:")
    all_dirs = []
    for prefab in prefab_xml.iter("Object"):
        if prefab.attrib["Type"] == "Brush":
            file = "/".join(prefab.attrib["Prefab"].split("/")[0:-1])
            all_dirs.append(file)
        elif prefab.attrib["Type"] == "Entity":
            properties = prefab[0]
            file = "/".join(properties.attrib["objModel"].split("/")[0:-1])
            all_dirs.append(file)
        elif prefab.attrib["Type"] == "GeomEntity":
            file = "/".join(prefab.attrib["Geometry"].split("/")[0:-1])
            all_dirs.append(file)
    for dir in (set(all_dirs)):
        print(dir)

def import_light(object):
    # For a Prefab light, create a new light object, position/rotate it and return the object.
    # object is the xml object with all the needed attributes.
    scene = bpy.context.scene
    light_data = bpy.data.lights.new(object.attrib["Name"], type='POINT')
    obj = bpy.data.objects.new(name = object.attrib["Name"], object_data = light_data)
    objname = object.attrib["Name"]
    scene.collection.objects.link(obj)
    properties = object.find("Properties")
    # Set shadows
    options = properties.find("Options")
    color = properties.find("Color")
    if not options == None:
        if options.attrib["bCastShadow"] == "0":
            bpy.data.lights[objname].cycles.cast_shadow = False
        else:
            bpy.data.lights[objname].cycles.cast_shadow = True
    if not color == None:
        bpy.data.lights[objname].color = utilities.convert_to_rgb(color.attrib["clrDiffuse"])
    location = utilities.convert_to_vector(object.attrib["Pos"])
    rotation = utilities.convert_to_quaternion(object.attrib["Rotate"])
    matrix = utilities.get_transform_matrix(rotation, location)
    # obj = bpy.data.objects["objectname"]
    obj.rotation_mode = 'QUATERNION'
    obj.matrix_world = matrix
    return obj

def asset_name(filepath):
    """The model a converted file is of: drill.usda, kingcrab.chr.usda → drill, kingcrab."""
    name = os.path.splitext(os.path.basename(filepath))[0]
    return name[:-4] if name.lower().endswith((".chr", ".cga", ".cgf")) else \
        name[:-5] if name.lower().endswith(".skin") else name


def import_asset_geometry(filepath):
    """Import geometry only (no animations)."""
    print("Import Asset.  File: " + filepath)
    set_viewport_shading()
    constants.basedir = get_base_dir(filepath)
    constants.texture_extension = ".dds"
    objects = import_geometry(filepath, constants.basedir) or []
    if objects:  # Its own top-level collection, as characters and ships get: the outliner stays tidy
        collection = bpy.data.collections.new(asset_name(filepath))
        bpy.context.scene.collection.children.link(collection)
        for obj in objects:
            collections.move_object_to_collection(obj, collection)
    for obj in objects:
        if obj.type == 'ARMATURE':  # Not the converter's "Skeleton"; the same every time (a .cga's root mesh has the bare name)
            obj.name = f"{asset_name(filepath)} Armature"
    for obj in objects:
        if obj.type == 'MESH' and obj.name.lower().startswith(instancing.HELPER_PREFIXES):
            obj.hide_set(True)  # Kept, as a single asset may be imported to edit, but never drawn
            obj.hide_render = True
    if constants.basedir:
        _store_variants(objects, constants.basedir)
    return objects


def _store_variants(objects, basedir):
    """Give an imported asset its sibling .mtl variants as material sets: on its armature, or else
    on each of its top-level objects (a .cgf has no root), for that object's meshes."""
    armatures = [o for o in objects if o.type == 'ARMATURE']
    for host in armatures or [o for o in objects if o.parent not in objects]:
        sets = material_sets.variants(host, basedir)
        if sets:
            material_sets.store(host, sets, basedir)


def discover_asset_animations(filepath, objects):
    """Discover animation files for an asset using CDF or chrparams, else its own <model>_anim_*.usda.
    Returns (anim_files, armature) or ([], None) if none found.
    """
    directory = os.path.dirname(filepath)
    # Outside a game tree, resolve chrparams paths relative to the asset itself.
    game_root = get_base_dir(filepath) or directory
    armature = bones.find_armature_in_objects(objects)   # the asset's own, not the file's first
    model_name = os.path.splitext(os.path.basename(filepath))[0]

    if not armature:
        return ([], None)

    anim_files = []

    # Try CDF first (e.g. MWO mechs)
    cdf_path = os.path.join(directory, model_name + ".cdf")
    if os.path.isfile(cdf_path):
        skeleton_name = animations.get_skeleton_name_from_cdf(cdf_path)
        if skeleton_name:
            anim_files = animations.discover_animation_files(directory, skeleton_name)

    # Fall back to chrparams (e.g. Pandemic Express, KCD2)
    if not anim_files:
        chrparams_path = os.path.join(directory, model_name + ".chrparams")
        if os.path.isfile(chrparams_path):
            skeleton_name = animations.get_skeleton_name_from_chrparams(chrparams_path)
            anim_files = animations.discover_animations_from_chrparams(
                chrparams_path, game_root, skeleton_name)

    # Else the model's own clips: a .cga's .anm clips (converter 2.2), with no .cdf or .chrparams
    if not anim_files:
        anim_files = animations.discover_animation_files(directory, model_name)

    return (anim_files, armature)


def import_asset(filepath, import_animations=True):
    """Import an asset with optional animations. Kept for backward compatibility."""
    objects = import_asset_geometry(filepath)

    if import_animations:
        anim_files, armature = discover_asset_animations(filepath, objects)
        if anim_files:
            animations.import_all_animations_from_files(anim_files, armature, model=asset_name(filepath))

    return {'FINISHED'}

def find_mech_animations(cdf_file, bodydir, pattern):
    """The mech's animation clips (<skeleton>.chr_anim_*.usda or <skeleton>_anim_*.usda
    in the body directory), filtered by pattern."""
    skeleton = (animations.get_skeleton_name_from_cdf(cdf_file)
                or os.path.splitext(os.path.basename(cdf_file))[0])
    return animations.filter_animation_files(
        animations.discover_animation_files(bodydir, skeleton), pattern)

def import_mech(context, *, use_dds=True, use_tif=False, auto_save_file=True,
                add_control_bones=True, import_loadouts=True, convert_models=True, path):
    print("Import Mech")
    print(path)
    report = ImportReport()
    cdf_file = path      # The input file
    # Split up path into the variables we want.
    constants.basedir = get_base_dir(path)
    if constants.basedir is None:
        report.fail(f"{path} is not under an Objects directory. Import the mech from "
                    f"the converted game files (…/Objects/mechs/<mech>/<mech>.cdf).")
        return report
    bodydir = get_body_dir(path)
    mechdir = os.path.dirname(path)
    mech = get_mech_name(path)
    matfile = os.path.join(bodydir, mech + "_body.mtl")
    cockpit_matfile = os.path.join(mechdir, "cockpit_standard", mech +
                                   "_a_cockpit_standard.mtl")
    if convert_models:  # The whole body and cockpit folders, with their clips (walks, weapon recoil)
        minimum = cry_converter.ANIMATION_MINIMUM_VERSION
        todo = cry_converter.models_to_convert([bodydir, os.path.join(mechdir, "cockpit_standard")], minimum)
        if todo:
            command = converter_command(context, report, minimum=minimum, purpose="convert mechs")
            conversion.convert_models(todo, constants.basedir, command, report, minimum=minimum, arguments=("-anim",))
    # Without the skeleton nothing can be placed: fail early with a clear message.
    # <mech>.chr.usda from converter 2.2 with -keepext, else <mech>.usda
    skeleton_file = cry_converter.existing_usda(os.path.join(bodydir, mech + ".chr"))
    if not os.path.isfile(skeleton_file):
        report.fail(f"Skeleton {os.path.join(bodydir, mech + '.usda')} not found. Set up Cryengine Converter 2.2+ "
                    f"in the add-on preferences to convert the mech on import, or convert its folder first.")
        return report
    # Set material mode. # iterate through areas in current screen
    set_viewport_shading()
    # The mech's steps touch only what this import makes: the scene may already hold other models.
    objects_before = set(bpy.data.objects)
    armature_obj = bones.import_armature(skeleton_file, mech)
    if not armature_obj:
        report.fail(f"No armature found in {skeleton_file}. Reconvert the mech's "
                    f".chr with Cryengine Converter 2.0+.")
        return report
    collections.set_up_collections(path, armature_obj)
    # Match the game's frame rate (30 for MWO) so animation clips play at speed.
    animations.apply_usd_fps(bpy.context.scene, skeleton_file)

    # Create the materials.
    constants.materials = materials.create_materials(matfile, constants.basedir, use_dds, use_tif,
                                                     paint_name=f"{armature_obj.name} Paint")
    constants.cockpit_materials = materials.create_materials(cockpit_matfile, constants.basedir, use_dds, use_tif)
    # Import the geometry and assign materials.
    import_mech_geometry(cdf_file, constants.basedir, bodydir, mech, armature=armature_obj, report=report)

    # Import the interior cockpit (separate sub-CDF) into its own hidden collection.
    if armature_obj is not None:
        cdf_xml = CryXmlSerializer().read_file(cdf_file)
        cockpit_attachment = cockpit.find_cockpit_attachment(cdf_xml)
        if cockpit_attachment is not None:
            cockpit.import_cockpit(cockpit_attachment, constants.basedir, mech, armature_obj, report=report)

    # Set the layers for the mech's objects
    mech_objects = set(bpy.data.objects) - objects_before
    add_objects_to_collections(armature_obj, mech_objects)

    # Link variant-specific weapons into Variants/<VARIANT> collections.
    if import_loadouts:
        apply_loadouts(mechdir, constants.basedir, report=report, objects=mech_objects, armature=armature_obj)

    # Its camos, to switch between in the Material Sets panel
    if armature_obj is not None:
        body_mtl = os.path.relpath(matfile, constants.basedir).replace("\\", "/")
        sets = mwo_paints.camo_sets(constants.basedir, mech, body_mtl)
        material_sets.store(armature_obj, sets + material_sets.variants(armature_obj, constants.basedir),
                            constants.basedir, title=mech)
        material_sets.store_paint(armature_obj, f"{armature_obj.name} Paint", mwo_paints.colors(constants.basedir))

    # Advanced Rigging stuff.  Make bone shapes, IKs, etc.
    if add_control_bones == True:
        create_IKs(mech, armature_obj, report)

    # Ensure there's an active object before switching modes — post-import
    # steps (cockpit/loadout link/unlink) can leave context.active_object as
    # None, which makes bpy.ops.object.mode_set fail its poll.
    if armature_obj is not None:
        bpy.context.view_layer.objects.active = armature_obj
    if bpy.context.view_layer.objects.active is not None:
        bpy.ops.object.mode_set(mode='OBJECT')

    materials.remove_unlinked_materials()

    if auto_save_file == True:
        save_file(path)
    return report

def converter_command(context, report, minimum=cry_converter.MINIMUM_VERSION, purpose="convert models on import"):
    """[exe] for a Cryengine Converter at least minimum, or None (with a warning if
    one was found but is too old). The add-on preference wins; otherwise it is looked
    for in the usual places."""
    addon = context.preferences.addons.get(__package__)
    path = cry_converter.find_converter(addon.preferences.converter_path if addon else "")
    if path is None:
        return None
    version = cry_converter.converter_version([path])
    if version is None or version < minimum:
        found = ".".join(map(str, version)) if version else "of unknown version"
        report.add_warning(f"Cryengine Converter {found} at {path} is older than {'.'.join(map(str, minimum))}; "
                           f"update it to {purpose}")
        return None
    return [path]


LEVEL_CLIP_END = 20000.0  # Metres: an 8 km level's diagonal with room to orbit


def fit_view_clip_end(context, clip_end):
    """Raise every 3D view's clip end to clip_end (never lower it), so a whole level
    isn't cut off by the default 1 km."""
    screen = getattr(context, "screen", None)
    for area in (screen.areas if screen else ()):
        for space in area.spaces:
            if space.type == 'VIEW_3D':
                space.clip_end = max(space.clip_end, clip_end)


def import_level(context, *, use_dds=True, use_tif=False, auto_save_file=True,
                 mode='AUTO', vegetation=True, ground_cover=True, entities=True, terrain_spacing=8,
                 region_centre=(0, 0), region_radius=0, convert_models=True, characters=True, layers=None,
                 decals=True, contents=True, path):
    """Import a CryEngine level from its level.pak: terrain.dat brushes and
    vegetation and the mission's entities, as objects or Geometry Nodes
    instances (mode). layers: the layer names to import (None: all). contents False
    leaves a KCD2 map to add_level_region, but for the region given here."""
    report = ImportReport()
    basedir = level_pak.level_game_dir(path)
    if basedir is None:
        report.fail(f"{path} is not under a Levels directory. Import the level from the "
                    f"game files (…/Levels/<level>/level.pak).")
        return report
    set_viewport_shading()
    constants.basedir = basedir
    constants.texture_extension = ".tif" if use_tif else ".dds"

    level = levels.import_level(path, basedir, report, mode=mode, vegetation=vegetation, ground_cover=ground_cover,
                                entities=entities, characters=characters, layers=layers, decals=decals,
                                terrain_spacing=terrain_spacing, region_centre=region_centre,
                                region_radius=region_radius, contents=contents,
                                converter=converter_command(context, report) if convert_models else None)
    if level is not None:
        fit_view_clip_end(context, LEVEL_CLIP_END)

    if auto_save_file and level is not None and not bpy.path.abspath("//"):
        blend_path = os.path.join(os.path.dirname(path), level + ".blend")
        print("Saving " + blend_path)
        bpy.ops.wm.save_as_mainfile(filepath=blend_path, check_existing=True)
    return report


def add_level_region(context, root, region):
    """Bring a region (regions.Region) of an imported KCD2 map in under root, the level's collection."""
    report = ImportReport()
    path = level_regions.settings(root)["pak"]
    basedir = level_pak.level_game_dir(path)
    if basedir is None or not os.path.isfile(path):
        report.fail(f"{path} is not there any more")
        return report
    constants.basedir = basedir
    level_regions.add(root, region, basedir, report, converter_command(context, report))
    return report


def import_character(context, *, use_dds=True, use_tif=False, auto_save_file=True,
                     convert_models=True, facial_poses=True, material_overrides=True, path):
    """Import a character (.cdf), or a lone .skin or .chr, onto one armature."""
    report = ImportReport()
    basedir = get_base_dir(path)
    if basedir is None:
        report.fail(f"{path} is not under an Objects directory. Import the character from the game files.")
        return report
    set_viewport_shading()
    constants.basedir = basedir
    constants.texture_extension = ".tif" if use_tif else ".dds"
    name = character_import.import_character(
        path, basedir, report, converter=converter_command(context, report) if convert_models else None,
        facial_poses=facial_poses, material_overrides=material_overrides)
    if auto_save_file and name is not None and not bpy.path.abspath("//"):
        blend_path = os.path.join(os.path.dirname(path), name + ".blend")
        print("Saving " + blend_path)
        bpy.ops.wm.save_as_mainfile(filepath=blend_path, check_existing=True)
    return report


DATAFORGE_ERRORS = (OSError, ValueError, struct.error)  # What opening a file that isn't Game2.dcb raises


def sc_ship_names(path):
    """The ships and ground vehicles in the Star Citizen database at path; [] if it isn't one."""
    try:
        with dataforge.open_dataforge(path) as dcb:
            return sc_entities.ship_names(dcb)
    except DATAFORGE_ERRORS:
        return []


def import_socpak(context, *, use_dds=True, use_tif=False, auto_save_file=True, convert_models=True,
                  child_containers=True, lights=True, decals=True, path):
    """Import a Star Citizen object container (.socpak) on its own, with the containers it places
    if child_containers. Entities get their class's model from the game folder's Game2.dcb."""
    report = ImportReport()
    basedir = get_base_dir(path)
    if basedir is None:
        report.fail(f"{path} is not under an ObjectContainers folder. Import it from the game's "
                    f"Data folder (…/Data/ObjectContainers/…/<name>.socpak).")
        return report
    set_viewport_shading()
    constants.basedir = basedir
    constants.texture_extension = ".tif" if use_tif else ".dds"
    dcb_path = os.path.join(basedir, "Game2.dcb")
    try:
        dcb = dataforge.open_dataforge(dcb_path)
    except DATAFORGE_ERRORS:
        dcb = None
        report.add_warning(f"No Game2.dcb in {basedir}: entities come in only if they name their own model")
    try:
        converter = (converter_command(context, report, minimum=cry_converter.SC_MINIMUM_VERSION,
                                       purpose="convert Star Citizen models") if convert_models else None)
        name = sc_containers.import_socpak(path, basedir, report, dcb=dcb, converter=converter,
                                           children=child_containers, lights=lights, decals=decals)
    finally:
        if dcb is not None:
            dcb.close()
    if auto_save_file and name:
        save_file(path)
    return report


def import_sc_ship(context, *, use_dds=True, use_tif=False, auto_save_file=True, convert_models=True, interiors=True,
                   lights=True, decals=True, path, ship):
    """Import a Star Citizen ship or ground vehicle with its default loadout, and its object
    containers if interiors (with their lights if lights and decals if decals). path is the game's Game2.dcb, in its Data folder (the game folder)."""
    report = ImportReport()
    try:
        dcb = dataforge.open_dataforge(path)
    except DATAFORGE_ERRORS as e:
        report.fail(f"{path} is not Star Citizen's DataForge database (Game2.dcb): {e}")
        return report
    set_viewport_shading()
    basedir = os.path.dirname(path)
    constants.basedir = basedir
    constants.texture_extension = ".tif" if use_tif else ".dds"
    with dcb:
        converter = (converter_command(context, report, minimum=cry_converter.SC_MINIMUM_VERSION,
                                       purpose="convert Star Citizen models") if convert_models else None)
        name = sc_ship_import.import_ship(dcb, ship, basedir, report, converter=converter, interiors=interiors,
                                            lights=lights, decals=decals)
        model = sc_entities.entity_model(dcb, ship) if name else None
    if auto_save_file and model and not bpy.path.abspath("//"):
        blend_path = os.path.join(basedir, os.path.dirname(model.geometry), name + ".blend")
        print("Saving " + blend_path)
        bpy.ops.wm.save_as_mainfile(filepath=blend_path, check_existing=True)
    return report


def character_animation_databases(armature):
    """The game-relative .dba files the .chrparams next to the armature's .chr lists, with how many clips
    each holds (None if unknown): [(path, clips)]."""
    root, basedir = _chrparams(armature)
    if root is None:
        return []
    return [(path, characters.dba_clips(os.path.join(basedir, path))) for path in characters.animation_databases(root, basedir)]


def character_clip_folders(armature):
    """The loose .caf clips the armature's .chrparams takes, by folder: [(game-relative
    "<folder>/*.caf", clip count)], each pattern ready for the converter's -animdb."""
    root, basedir = _chrparams(armature)
    return [(f"{folder}/*.caf", count) for folder, count in characters.clip_folders(root, basedir)] if root is not None else []


def _chrparams(armature):
    """(root, game directory) of the .chrparams next to the armature's .chr, or (None, None)."""
    chr_path = armature[character_import.CHR_PROPERTY]
    chrparams = os.path.splitext(chr_path)[0] + ".chrparams"
    basedir = get_base_dir(chr_path)
    if basedir is None or not os.path.isfile(chrparams):
        return None, None
    root = characters.read_chrparams(chrparams, basedir)  # Its $Include files in place (Crysis 3)
    return (root, basedir) if root is not None else (None, None)


def import_character_animations(context, armature, databases, in_place=False):
    """Convert the chosen databases and add their clips to the character's armature."""
    report = ImportReport()
    basedir = get_base_dir(armature[character_import.CHR_PROPERTY])
    converter = converter_command(context, report, minimum=cry_converter.ANIMATION_MINIMUM_VERSION,
                                  purpose="convert character animations")
    if converter is None:
        report.fail("Character animations need Cryengine Converter "
                    f"{'.'.join(map(str, cry_converter.ANIMATION_MINIMUM_VERSION))} or newer: "
                    "set it up in the add-on preferences")
        return report
    context.window_manager.progress_begin(0, 1)
    try:
        character_import.import_animations(armature, databases, basedir, converter, report, in_place=in_place)
    finally:
        context.window_manager.progress_end()
    return report


def import_prefab(context, *, use_dds=True, use_tif=False, auto_save_file=True,
                  auto_generate_preview=False, convert_models=True, path):
    """Import a Cryengine PrefabsLibrary XML, converting its models first if convert_models.
    Materials the converter tagged with their .mtl are rebuilt from it, using .tif or .dds textures."""
    report = ImportReport()
    basedir = get_base_dir(path)
    if basedir is None:
        report.fail(f"{path} is not under a Prefabs directory. Import the prefab library "
                    f"from the converted game files (…/Prefabs/<library>.xml).")
        return report
    set_viewport_shading()
    print("Basedir: " + basedir)
    constants.basedir = basedir
    constants.texture_extension = ".tif" if use_tif else ".dds"

    # Star Citizen (its Game2.dcb in the game folder) needs a newer converter's output
    minimum = (cry_converter.SC_MINIMUM_VERSION if os.path.isfile(os.path.join(basedir, "Game2.dcb"))
               else cry_converter.MINIMUM_VERSION)
    converter = converter_command(context, report, minimum=minimum) if convert_models else None
    if vehicles.is_vehicle_script(path):  # Crysis 3: Scripts/Entities/Vehicles/Implementations/Xml/<class>.xml
        name = vehicle_import.import_vehicle_script(path, basedir, report, converter=converter, minimum=minimum)
        if auto_save_file and name is not None:
            save_file(path)
        return report
    dcb_path = os.path.join(basedir, "Game2.dcb")
    dcb = dataforge.open_dataforge(dcb_path) if os.path.isfile(dcb_path) else None
    try:
        library_name = prefabs.import_prefab_library(path, basedir, report, converter=converter, minimum=minimum, dcb=dcb)
    finally:
        if dcb is not None:
            dcb.close()

    if auto_save_file and library_name is not None:
        save_file(path)
    return report
