"""Import a character (.cdf) into Blender: one armature, the .chr skeleton plus the
extra bones its skins bring (KCD2 faces), with every skin bound to it, models and
nested characters carried by bones, and physics proxies set aside."""

import os
import re

import bpy
from mathutils import Euler, Matrix, Quaternion

from . import animations, characters, constants, conversion, converter as cry_converter, material_sets, materials, utilities
from .CryXmlB.CryXmlReader import CryXmlSerializer

NODRAW = "nodraw"  # A .chr whose model material is nodraw only carries the skeleton
PLACEHOLDER_VERTICES = 3  # A .chr's lone triangle: the engine's stand-in for "no mesh"
_BLENDER_SUFFIX = re.compile(r"\.\d{3}$")  # What Blender adds to a second material of the same name
POSES_SUFFIX = "_poses.xml"  # Next to a head skin (KCD2): its facial poses
MOVED = 1e-6  # Metres a vertex must move for a pose to give a mesh a shape key
CHR_PROPERTY = "cryengine_chr"  # On a character's armature: its .chr, whose .chrparams lists its animations


SLOT_PROPERTY = "cryengine_slot"  # On a worn item's meshes: the wardrobe slot it fills


def import_character(path, basedir, report, converter=None, facial_poses=True, material_overrides=True):
    """Import the .cdf, .skin or .chr at path (under the game folder basedir) into a
    collection named after it. converter (a command list) first converts its models
    whose .usda is missing or outdated; facial_poses adds a head's poses as shape
    keys; without material_overrides each part keeps its own materials (a preview
    .cdf points its armour at placeholders). Returns the name, or None after report.fail()."""
    armature = add_character(path, basedir, report, converter, facial_poses, material_overrides)
    return os.path.splitext(os.path.basename(path))[0] if armature is not None else None


def add_character(path, basedir, report, converter=None, facial_poses=True, material_overrides=True, name=None):
    """import_character, returning the character's armature (or None after report.fail()), named name
    (by default its file's)."""
    name = name or os.path.splitext(os.path.basename(path))[0]
    relative = os.path.relpath(path, basedir).replace("\\", "/")
    if relative.lower().endswith(".cdf"):
        character, problems = characters.load_character(relative, lambda game_path: _read_xml(basedir, game_path))
        for problem in problems:
            report.add_warning(problem)
    else:
        character = _lone_character(relative, os.path.splitext(os.path.basename(path))[0])
    if character is None or not character.model:
        report.fail(f"{relative}: no character model (.chr) to import")
        return None
    if not material_overrides:
        character = characters.without_material_overrides(character)
    conversion.convert_models(_needs_converting(character, basedir), basedir, converter, report)
    root = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(root)
    armature = _build(character, name, root, basedir, report, facial_poses)
    if armature is None:
        report.fail(f"{character.model}: no skeleton in {_usd_path(basedir, character.model)}; convert it first")
        bpy.data.collections.remove(root)
        return None
    _share_materials(root)
    sets = material_sets.variants(armature, basedir)  # Its .mtls' siblings: hair colours, dark, wet...
    if sets:
        material_sets.store(armature, sets, basedir, title=name)
    return armature


def cdf_sources(game_path, basedir, bindings=None):
    """The game paths of the models the .cdf at game_path is built from (nested characters'
    included; bindings as characters.load_character's), for converting; [] if it can't be read."""
    character, _ = characters.load_character(game_path, lambda path: _read_xml(basedir, path), bindings)
    return _sources(character) if character else []


def import_cdf(game_path, name, collection, basedir, report, bindings=None):
    """The objects of the .cdf at game_path (an item: no facial poses), its armature named name,
    in collection (bindings as characters.load_character's); None, after reporting why, if it can't be built."""
    character, problems = characters.load_character(game_path, lambda path: _read_xml(basedir, path), bindings)
    for problem in problems:
        report.add_warning(problem)
    armature = _build(character, name, collection, basedir, report, facial_poses=False) if character else None
    if armature is None:
        report.add_skipped(name, f"{game_path}: no skeleton to build it on")
        return None
    return [armature] + list(armature.children_recursive)


FACE_SUFFIX = "_face"  # A clip keying face and body: its face action's name is the body action's plus this
CLIP_FILE_PROPERTY = "cryengine_clip_file"  # On a clip's action: its file's stem, how other steps (cutscenes) find it


def clip_action(file_stem):
    """The action of the clip file called file_stem (<model>.chr_anim_<clip>, + FACE_SUFFIX for its face), or None;
    actions imported before clips were named after themselves are named after their file."""
    return next((a for a in bpy.data.actions if a.get(CLIP_FILE_PROPERTY) == file_stem), None) or bpy.data.actions.get(file_stem)


def import_animations(armature, databases, basedir, converter, report, in_place=False):
    """Convert the chosen animation databases (game-relative .dba paths) and loose clips (.caf paths or wildcards) for the
    armature's .chr and add each clip as an action, kept with a fake user for the NLA."""
    try:
        clips = cry_converter.convert_animations(converter, armature[CHR_PROPERTY], databases, basedir)
    except OSError as e:
        report.add_warning(f"Couldn't run Cryengine Converter: {e}")
        return
    if not clips:
        report.add_warning(f"The converter wrote no clips for {', '.join(databases)}")
        return
    model = os.path.splitext(os.path.basename(armature[CHR_PROPERTY]))[0]
    for clip in clips:
        name = os.path.basename(clip)
        stem, clip_name = os.path.splitext(name)[0], animations.clip_name(clip, model)
        with open(clip, encoding="utf-8") as f:
            text = f.read()
        weights = characters.facial_weights(text)
        body = not weights or characters.keys_body(text)
        if body:
            action = animations.import_animation(clip, armature, in_place=in_place, name=clip_name)
            if action:
                action[CLIP_FILE_PROPERTY] = stem
                report.add_imported(name)
            else:
                report.add_skipped(name, "no animation in the converted file")
        if weights:
            # A cutscene clip keys face and body: its face is a separate action
            suffix = FACE_SUFFIX if body else ""
            face = _facial_action(clip_name + suffix, armature, weights)
            if face:
                face[CLIP_FILE_PROPERTY] = stem + suffix
                if not body:
                    report.add_imported(name)
            elif not body:
                report.add_skipped(name, "a facial clip, but the character has no facial pose shape keys: "
                                         "import it with Facial Poses on")


def _facial_action(name, armature, weights):
    """An action keying the shape keys of the armature's meshes with a facial clip's
    pose weights (one slot per mesh), kept with a fake user; None if no mesh has
    a key for any of its poses."""
    targets = [(key, [label for label in weights if label in key.key_blocks])
               for key in {o.data.shape_keys for o in armature.children if o.type == 'MESH' and o.data.shape_keys}]
    targets = [(key, labels) for key, labels in targets if labels]
    if not targets:
        return None
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
    for key, labels in targets:
        animation = key.animation_data or key.animation_data_create()
        previous = animation.action
        animation.action = action  # Blender only adds curves for a data-block the action is assigned to
        for label in labels:
            curve = action.fcurve_ensure_for_datablock(key, f'key_blocks["{label}"].value')
            curve.keyframe_points.add(len(weights[label]))
            curve.keyframe_points.foreach_set("co", [v for point in weights[label] for v in point])
            curve.update()
        animation.action = previous
    action.use_frame_range = True
    action.frame_start, action.frame_end = action.frame_range
    return action


def _share_materials(root):
    """Parts converted separately each bring their own copy of a material they share
    (whitebox.001, .002, ...): point them all at the first and drop the copies."""
    copies = set()
    for obj in root.all_objects:
        for slot in obj.material_slots:
            material = slot.material
            original = material and bpy.data.materials.get(_BLENDER_SUFFIX.sub("", material.name))
            if original is not None and original is not material:
                slot.material = original
                copies.add(material)
    for material in copies:
        if material.users == 0:
            bpy.data.materials.remove(material)


def _lone_character(relative, name):
    """A .chr on its own is its skeleton; a .skin brings its own skeleton too, so it
    is both the model (its mesh dropped, as if nodraw) and its one skin."""
    if relative.lower().endswith(".skin"):
        return characters.Character(model=relative, material=NODRAW, attachments=(
            characters.Attachment(name=f"{name}_mesh", kind="CA_SKIN", binding=relative),))
    return characters.Character(model=relative, material=None, attachments=())


def _needs_converting(character, basedir):
    """Source paths of the character's models (nested characters included) whose
    .usda is missing or outdated. Sources not on disk are left to the import's report."""
    todo = [os.path.normpath(os.path.join(basedir, s)) for s in _sources(character)]
    return [s for s in todo if cry_converter.conversion_reason(s, cry_converter.existing_usda(s))]


def _sources(character):
    """Game paths of the character's models, nested characters' included, each once."""
    sources = sorted({character.model} | {a.binding for a in character.attachments if a.group and not a.is_character})
    for attachment in character.attachments:
        if attachment.child:
            sources += [s for s in _sources(attachment.child) if s not in sources]
    return sources


def _build(character, name, root, basedir, report, facial_poses=True):
    """The character's armature, named name, with its skins and attachments, in root;
    None (nothing left behind) if its .chr has no skeleton."""
    imported = utilities.import_usd_objects(_usd_path(basedir, character.model)) if character.model else None
    armature = next((o for o in imported or () if o.type == 'ARMATURE'), None)
    if armature is None:
        for obj in imported or ():
            bpy.data.objects.remove(obj, do_unlink=True)
        return None
    utilities.move_to(armature, root)
    for mesh in (o for o in imported if o.type == 'MESH'):
        if NODRAW in os.path.basename(character.material or "").lower() or len(mesh.data.vertices) <= PLACEHOLDER_VERTICES:
            bpy.data.objects.remove(mesh, do_unlink=True)
        else:
            mesh.name = f"{name}_mesh"
            utilities.bind(mesh, armature)
            utilities.move_to(mesh, root)
    armature.name = armature.data.name = name  # After the .chr's own mesh, which has the same name, is gone
    armature.data.display_type = 'STICK'  # Octahedra at the USD import's 1 m default length swamp the model
    armature[CHR_PROPERTY] = os.path.normpath(os.path.join(basedir, character.model))  # For its animations

    for attachment in character.attachments:
        before = set(bpy.data.objects) if attachment.hidden else None
        if attachment.group == "skin":
            for mesh in _add_skin(attachment, armature, root, basedir, report):
                mesh[SLOT_PROPERTY] = attachment.name  # So it can be taken off (an NPC's own shirt, for an outfit)
        elif attachment.group == "bone":
            _add_bone_attachment(attachment, armature, root, root, basedir, report, facial_poses)
        elif attachment.group == "physics":
            _add_bone_attachment(attachment, armature, _physics_collection(root), root, basedir, report, facial_poses)
        elif attachment.kind == "CA_FACE" and attachment.binding:
            report.add_skipped(attachment.name, "CA_FACE (pinned to the skin's surface) isn't supported")
        for obj in set(bpy.data.objects) - before if before is not None else ():
            try:
                obj.hide_set(True)  # Kept, so it can be shown, as the game does later
            except RuntimeError:  # In an excluded collection: physics proxies, or all of a level's Hidden In Game
                pass
            obj.hide_render = True
    for attachment in character.attachments if facial_poses else ():
        if attachment.group == "skin":
            poses = _read_xml(basedir, os.path.splitext(attachment.binding)[0] + POSES_SUFFIX)
            if poses is not None:
                _bake_poses(characters.parse_poses(poses), armature)
    return armature


def _bake_poses(poses, armature, keyless=False):
    """A shape key per facial pose on each mesh it moves (keyless: only those with no shape keys yet):
    the pose's joint deltas applied to the armature, the deformed mesh stored relative to rest."""
    joints = {name for deltas in poses.values() for name, _, _ in deltas}
    meshes = [o for o in armature.children if o.type == 'MESH' and any(g.name in joints for g in o.vertex_groups)
              and not (keyless and o.data.shape_keys)]
    rest = {mesh: _deformed(mesh) for mesh in meshes}
    for name, deltas in poses.items():
        posed = [(armature.pose.bones[bone.name], t, r) for joint, t, r in deltas if (bone := utilities.find_bone(armature, joint))]
        if not posed:
            continue
        for pose_bone, t, r in posed:
            pose_bone.matrix_basis = Matrix.Translation(t) @ Euler(r, 'XYZ').to_matrix().to_4x4()
        bpy.context.view_layer.update()
        for mesh in meshes:
            moved = [p - q for p, q in zip(_deformed(mesh), rest[mesh])]
            if max(m.length for m in moved) > MOVED:
                if mesh.data.shape_keys is None:
                    mesh.shape_key_add(name="Basis", from_mix=False)
                key = mesh.shape_key_add(name=characters.pose_label(name), from_mix=False)
                key.value = 0.0  # New keys start at 1: on, it would leak into the next pose
                for point, offset in zip(key.data, moved):
                    point.co += offset
        for pose_bone, _, _ in posed:
            pose_bone.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()


def _deformed(mesh):
    """The mesh's vertex positions as its modifiers (the armature) leave them."""
    evaluated = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
    data = evaluated.to_mesh()
    positions = [v.co.copy() for v in data.vertices]
    evaluated.to_mesh_clear()
    return positions


def _add_bone_attachment(attachment, armature, collection, root, basedir, report, facial_poses):
    """A model, or a nested character, carried by one of the armature's bones."""
    if attachment.is_character:
        child = attachment.child and _build(attachment.child, attachment.name, root, basedir, report, facial_poses)
        if child is None:
            report.add_skipped(attachment.name, f"{attachment.binding} could not be imported")
            return
        placed = [child]
    else:
        usda = _usd_path(basedir, attachment.binding)
        imported = utilities.import_usd_objects(usda)
        if imported is None:
            report.add_skipped(attachment.name, f"no .usda for {attachment.binding}")
            return
        for skeleton in [o for o in imported if o.type == 'ARMATURE']:
            imported.remove(skeleton)
            bpy.data.objects.remove(skeleton, do_unlink=True)
        for obj in imported:
            obj.name = attachment.name if len(imported) == 1 else f"{attachment.name}_{obj.name}"
            utilities.move_to(obj, collection)
        materials.rebuild_usd_materials(usda, imported, constants.texture_extension)
        if attachment.material:
            materials.apply_mtl_override(usda, imported, os.path.join(basedir, attachment.material),
                                         constants.texture_extension)
        placed = [o for o in imported if o.parent is None]
    bone = utilities.find_bone(armature, attachment.bone)
    if attachment.bone and bone is None:
        report.add_warning(f"{attachment.name}: {armature.name} has no bone {attachment.bone}")
    where = _attachment_matrix(attachment, armature, bone)
    for obj in placed:
        file_space = obj.matrix_world.copy()
        obj.parent = armature
        if bone is not None:
            obj.parent_type, obj.parent_bone = 'BONE', bone.name
        obj.matrix_world = where @ file_space
    report.add_imported(attachment.name)


def _attachment_matrix(attachment, armature, bone):
    """Where the attachment goes: its own character-space transform (MWO, Crysis), or
    else its bone's rest transform (KCD2 slots give none)."""
    if attachment.position or attachment.rotation:
        local = Matrix.Translation(attachment.position or (0, 0, 0)) @ \
            Quaternion(attachment.rotation or (1, 0, 0, 0)).to_matrix().to_4x4()
    else:
        local = bone.matrix_local if bone is not None else Matrix.Identity(4)
    return armature.matrix_world @ local


def _physics_collection(root):
    """root's "<root> Physics" collection, excluded from the view layer."""
    name = f"{root.name} Physics"
    collection = root.children.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
        root.children.link(collection)
        layer = _layer_collection(bpy.context.view_layer.layer_collection, collection)
        if layer is not None:
            layer.exclude = True
    return collection


def _layer_collection(layer, collection):
    if layer.collection == collection:
        return layer
    return next((found for child in layer.children if (found := _layer_collection(child, collection))), None)


def wear(armature, elements, slot, name, basedir, converter, report):
    """Bind elements (game-relative (model, material) pairs) to the armature as one item in slot,
    taking off what was there; its meshes are named <name>_<model> and say their slot. A head brings its
    facial poses, as shape keys on the meshes they move that have none yet. Returns them."""
    take_off(armature, slot)
    for material in dict.fromkeys(m for _, m in elements):  # One run per .mtl: -mtl applies to the whole run
        sources = [os.path.normpath(os.path.join(basedir, model)) for model, m in elements if m == material]
        conversion.convert_models([s for s in sources if os.path.isfile(s) and _needs_converting_with(s, material)],
                                  basedir, converter, report, arguments=("-mtl", material) if material else ())
    bpy.context.view_layer.update()
    placed = armature.matrix_world.copy()
    meshes = []
    for model, material in elements:
        stem = os.path.splitext(os.path.basename(model))[0]
        meshes += _add_skin(characters.Attachment(f"{name}_{stem}", "CA_SKIN", model, material or None),
                            armature, armature.users_collection[0], basedir, report)
    for mesh in meshes:
        mesh[SLOT_PROPERTY] = slot
        mesh.matrix_basis = placed @ mesh.matrix_basis  # Skins are in character space; binding kept them at the origin
    for model, _ in elements:
        bake_poses(armature, model, basedir)
    return meshes


def bake_poses(armature, head, basedir):
    """The facial poses of the head (a game-relative .skin), if it has any, as shape keys on the armature's
    meshes they move that have none yet: a head, or hair and a beard worn after it."""
    poses = _read_xml(basedir, os.path.splitext(head)[0] + POSES_SUFFIX)
    if poses is not None:
        _bake_poses(characters.parse_poses(poses), armature, keyless=True)


def _needs_converting_with(source, material):
    """Whether source's .usda is missing or outdated, or wasn't written with material (an item's .mtl,
    which its model doesn't name: without it the converter writes placeholders and leaves its textures split)."""
    usda = cry_converter.existing_usda(source)
    if cry_converter.conversion_reason(source, usda):
        return True
    if not material:
        return False
    with open(usda, encoding="utf-8", errors="replace") as f:
        return f'cryengine:mtl = "{material.lower()}"' not in f.read().lower()


def take_off(armature, slot):
    """Remove the armature's meshes worn in slot (the bones they brought stay)."""
    for mesh in [o for o in bpy.data.objects if o.parent == armature and o.get(SLOT_PROPERTY) == slot]:
        bpy.data.objects.remove(mesh)


def _add_skin(attachment, armature, root, basedir, report):
    """Import the attachment's skin bound to the armature; returns its meshes."""
    usda = _usd_path(basedir, attachment.binding)
    imported = utilities.import_usd_objects(usda)
    if imported is None:
        report.add_skipped(attachment.name, f"no .usda for {attachment.binding}")
        return []
    meshes = [o for o in imported if o.type == 'MESH']
    for skeleton in (o for o in imported if o.type == 'ARMATURE'):
        _merge_bones(armature, skeleton)
        bpy.data.objects.remove(skeleton, do_unlink=True)
    for mesh in meshes:
        mesh.name = attachment.name if len(meshes) == 1 else f"{attachment.name}_{mesh.name}"
        utilities.bind(mesh, armature)
        utilities.move_to(mesh, root)
    materials.rebuild_usd_materials(usda, meshes, constants.texture_extension)
    if attachment.material:
        materials.apply_mtl_override(usda, meshes, os.path.join(basedir, attachment.material),
                                     constants.texture_extension)
    report.add_imported(attachment.name)
    return meshes


def _merge_bones(armature, skeleton):
    """Add the skeleton's bones the armature lacks, at their rest pose, under the
    bone of the same name as their parent."""
    missing = [b for b in skeleton.data.bones if b.name not in armature.data.bones]
    if not missing:
        return
    to_armature = skeleton.matrix_world  # Skins are in character space, wherever the armature stands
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


def _usd_path(basedir, game_path):
    return cry_converter.existing_usda(os.path.normpath(os.path.join(basedir, game_path)))


def _read_xml(basedir, game_path):
    path = os.path.join(basedir, game_path)
    if not os.path.isfile(path):
        return None
    root = CryXmlSerializer().read_file(path)
    return root.getroot() if hasattr(root, "getroot") else root
