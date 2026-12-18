"""Import a character (.cdf) into Blender: one armature, the .chr skeleton plus the
extra bones its skins bring (KCD2 faces), with every skin bound to it."""

import os

import bpy

from . import characters, constants, materials, utilities
from .CryXmlB.CryXmlReader import CryXmlSerializer

NODRAW = "nodraw"  # A .chr whose model material is nodraw only carries the skeleton


def import_character(cdf_path, basedir, report):
    """Import the .cdf at cdf_path (under the game folder basedir) into a collection
    named after it. Returns that name, or None after report.fail()."""
    name = os.path.splitext(os.path.basename(cdf_path))[0]
    relative = os.path.relpath(cdf_path, basedir).replace("\\", "/")
    character, problems = characters.load_character(relative, lambda path: _read_xml(basedir, path))
    for problem in problems:
        report.add_warning(problem)
    if character is None or not character.model:
        report.fail(f"{relative}: no character model (.chr) to import")
        return None
    chr_usda = _usd_path(basedir, character.model)
    imported = _import_usd(chr_usda)
    armature = next((o for o in imported or () if o.type == 'ARMATURE'), None)
    if armature is None:
        report.fail(f"{character.model}: no skeleton in {chr_usda}; convert it first")
        for obj in imported or ():
            bpy.data.objects.remove(obj, do_unlink=True)
        return None

    root = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(root)
    _move_to(armature, root)
    for mesh in (o for o in imported if o.type == 'MESH'):
        if NODRAW in os.path.basename(character.material or "").lower():
            bpy.data.objects.remove(mesh, do_unlink=True)
        else:
            mesh.name = f"{name}_mesh"
            _bind(mesh, armature)
            _move_to(mesh, root)
    armature.name = armature.data.name = name  # After the .chr's own mesh, which has the same name, is gone

    for attachment in character.attachments:
        if attachment.group == "skin":
            _add_skin(attachment, armature, root, basedir, report)
    return name


def _add_skin(attachment, armature, root, basedir, report):
    usda = _usd_path(basedir, attachment.binding)
    imported = _import_usd(usda)
    if imported is None:
        report.add_skipped(attachment.name, f"no .usda for {attachment.binding}")
        return
    meshes = [o for o in imported if o.type == 'MESH']
    for skeleton in (o for o in imported if o.type == 'ARMATURE'):
        _merge_bones(armature, skeleton)
        bpy.data.objects.remove(skeleton, do_unlink=True)
    for mesh in meshes:
        mesh.name = attachment.name if len(meshes) == 1 else f"{attachment.name}_{mesh.name}"
        _bind(mesh, armature)
        _move_to(mesh, root)
    materials.rebuild_usd_materials(usda, meshes, constants.texture_extension)
    if attachment.material:
        materials.apply_mtl_override(usda, meshes, os.path.join(basedir, attachment.material),
                                     constants.texture_extension)
    report.add_imported(attachment.name)


def _merge_bones(armature, skeleton):
    """Add the skeleton's bones the armature lacks, at their rest pose, under the
    bone of the same name as their parent."""
    missing = [b for b in skeleton.data.bones if b.name not in armature.data.bones]
    if not missing:
        return
    to_armature = armature.matrix_world.inverted() @ skeleton.matrix_world
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode='EDIT')
    edit_bones = armature.data.edit_bones
    for bone in sorted(missing, key=lambda b: len(b.parent_recursive)):
        edit_bone = edit_bones.new(bone.name)
        edit_bone.head, edit_bone.tail = (0, 0, 0), (0, bone.length, 0)
        edit_bone.matrix = to_armature @ bone.matrix_local
        if bone.parent:
            edit_bone.parent = edit_bones.get(bone.parent.name)
    bpy.ops.object.mode_set(mode='OBJECT')


def _bind(mesh, armature):
    """Deform the mesh with the armature, keeping where it is."""
    world = mesh.matrix_world.copy()
    mesh.parent = armature
    mesh.matrix_world = world
    modifiers = [m for m in mesh.modifiers if m.type == 'ARMATURE']
    if not modifiers:
        modifiers = [mesh.modifiers.new("Armature", 'ARMATURE')]
    for modifier in modifiers:
        modifier.object = armature


def _import_usd(path):
    """The objects a .usda adds, without the USD import's container empties (their
    transforms kept), or None if there is no such file."""
    if not os.path.isfile(path):
        return None
    before = set(bpy.data.objects)
    utilities.import_usd(path, import_skeletons=True, import_meshes=True, import_materials=True,
                         import_usd_preview=True)
    new = [o for o in bpy.data.objects if o not in before]
    worlds = {o: o.matrix_world.copy() for o in new if o.type != 'EMPTY'}
    kept = utilities.cleanup_usd_import(new)
    for obj in kept:
        obj.matrix_world = worlds[obj]
    return kept


def _move_to(obj, collection):
    for other in list(obj.users_collection):
        other.objects.unlink(obj)
    collection.objects.link(obj)


def _usd_path(basedir, game_path):
    return os.path.normpath(os.path.join(basedir, os.path.splitext(game_path)[0] + ".usda"))


def _read_xml(basedir, game_path):
    path = os.path.join(basedir, game_path)
    if not os.path.isfile(path):
        return None
    root = CryXmlSerializer().read_file(path)
    return root.getroot() if hasattr(root, "getroot") else root
