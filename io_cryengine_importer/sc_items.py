"""Star Citizen items: models imported as objects, and loadout items hung on their hosts' hardpoints.

A host is an armature (a ship, an item, a container entity), whose hardpoints are bones, or a static
model's mesh, whose hardpoints are the nodes its .usda had (helpers). No scene-wide state.
"""

import math
import os

from mathutils import Euler, Matrix

from . import character_import, constants, conversion, converter as cry_converter, materials, sc_entities, utilities

PORT_PROPERTY = "sc_item_port"  # The port an item fills, on each object placed there
MODEL_PROPERTY = "sc_model"  # On an item's armature: its model (game path), whose clips it may have


def attach(dcb, entries, host, entity, basedir, collection, components, report, helpers=None):
    """Hang each loadout entry's item on the host's helper for its port (the port's own name when
    DataForge doesn't say: ships define theirs in their vehicle XML), then the item's own items on
    it. entity is the host's entity name; helpers, for a static host, as import_model gives them."""
    ports = {p.name.lower(): p for p in sc_entities.item_ports(dcb, entity)}
    for entry in entries:
        if not entry.geometry:
            continue
        port = ports.get(entry.port.lower())
        hardpoint = _hardpoint(host, helpers or {}, port.helper if port else entry.port)
        if hardpoint is None:
            report.add_warning(f"{entry.item}: {host.name} has no hardpoint {entry.port}")
            continue
        bone, matrix = hardpoint
        target = components() if sc_entities.is_hull_internal(entry) else collection
        item_helpers = {}
        placed = import_model(basedir, entry.geometry, entry.item, target, report, entry.material, item_helpers)
        if placed is None:
            report.add_skipped(entry.item, f"no .usda for {entry.geometry}")
            continue
        hang(placed, host, bone, host.matrix_world @ matrix @ offset_matrix(port), PORT_PROPERTY, entry.port)
        for armature in (o for o in placed if o.type == 'ARMATURE'):
            armature[MODEL_PROPERTY] = entry.geometry
        report.add_imported(entry.item)
        if any(e.geometry for e in entry.entries):
            attach(dcb, entry.entries, host_of(placed), entry.item, basedir, target, components, report, item_helpers)


def hang(placed, host, bone, where, prop, value):
    """Parent an imported model's top-level objects to the host's bone (or the host, for no bone),
    at where (world space), each tagged with prop = value."""
    for obj in (o for o in placed if o.parent is None):
        file_space = obj.matrix_world.copy()
        obj.parent, obj.parent_type = host, 'BONE' if bone else 'OBJECT'
        if bone:
            obj.parent_bone = bone
        obj.matrix_world = where @ file_space
        obj[prop] = value


def host_of(objects):
    """The object an imported model's items hang on: its armature, else its first top-level mesh."""
    return (next((o for o in objects if o.type == 'ARMATURE'), None)
            or next((o for o in objects if o.type == 'MESH' and o.parent not in objects), None))


def _hardpoint(host, helpers, name):
    """(bone name or None, matrix in the host's space) of the host's hardpoint called name, or None."""
    if host.type == 'ARMATURE':
        bone = utilities.find_bone(host, name)
        return (bone.name, bone.matrix_local) if bone else None
    wanted = {name.lower(), utilities.usd_name(name).lower()} if name else set()
    matrix = next((m for n, m in helpers.items() if n.lower() in wanted), None)
    return (None, matrix) if matrix is not None else None


def offset_matrix(port):
    """Where a port puts its item in its helper's frame (identity for no port)."""
    if port is None:
        return Matrix.Identity(4)
    rotation = Euler([math.radians(a) for a in port.rotation], 'XYZ').to_matrix().to_4x4()
    return Matrix.Translation(port.position) @ rotation


def import_model(basedir, game_path, name, collection, report, material="", helpers=None):
    """The model's objects, named after name, in collection: its meshes bound to its skeleton
    if it has one. material (DataForge's .mtl) stands in for a .mtl the converter couldn't find.
    helpers (a dict), if given, gets the model's helper nodes' matrices by name, in the space of
    its host_of object. None if it has no .usda (or, for a .cdf, no skeleton: reported)."""
    if game_path.lower().endswith(".cdf"):  # A character: a .chr skeleton and its attachments
        return character_import.import_cdf(game_path, name, collection, basedir, report)
    usda = usda_path(os.path.join(basedir, game_path))
    nodes = {}
    imported = utilities.import_usd_objects(usda, nodes)
    if imported is None:
        return None
    host = host_of(imported)
    if helpers is not None and host is not None:
        helpers.update((n, host.matrix_world.inverted() @ m) for n, m in nodes.items())
    armature = next((o for o in imported if o.type == 'ARMATURE'), None)
    meshes = [o for o in imported if o.type == 'MESH']
    for mesh in meshes:
        mesh.name = name if armature is None and len(meshes) == 1 else f"{name}_{mesh.name}"
        if armature is not None:
            utilities.bind(mesh, armature)
    if armature is not None:
        armature.name = armature.data.name = name
        armature.data.display_type = 'STICK'
    for obj in imported:
        utilities.move_to(obj, collection)
    materials.rebuild_usd_materials(usda, meshes, constants.texture_extension)
    if material:
        materials.apply_mtl_to_placeholders(usda, meshes, material, constants.texture_extension)
    return imported


def convert_models(basedir, game_paths, mtls, converter, report):
    """Convert the models at game_paths whose .usda is missing or outdated. Then convert again, with
    the .mtl DataForge names for it (mtls: {game path: .mtl}), each model whose .usda came out with
    made-up materials (its own .mtl isn't there), so the converter writes that .mtl's materials and
    combines its textures; one run per .mtl, since the converter's -mtl applies to a whole run."""
    sources = model_sources(basedir, game_paths)
    minimum = cry_converter.SC_MINIMUM_VERSION
    conversion.convert_models([s for s in sources if cry_converter.conversion_reason(s, usda_path(s), minimum)],
                              basedir, converter, report, minimum)
    if not converter:
        return
    runs = {}
    for game_path, mtl in mtls.items():
        source = os.path.normpath(os.path.join(basedir, game_path))
        if not game_path.lower().endswith(".cdf") and _has_placeholders(usda_path(source)):
            runs.setdefault(mtl, []).append(source)
    for mtl, todo in sorted(runs.items()):
        conversion.convert_models(todo, basedir, converter, report, minimum, ["-mtl", mtl])


def _has_placeholders(usda):
    """Whether the .usda holds materials the converter made up for a .mtl it couldn't find."""
    try:
        with open(usda, encoding="utf-8", errors="replace") as f:
            return bool(materials.placeholder_sources(f.read(), ""))
    except OSError:
        return False


def model_sources(basedir, game_paths):
    """The source files to convert for models at game_paths, each once: a .cdf's are the
    models it's built from."""
    sources = []
    for path in game_paths:
        parts = character_import.cdf_sources(path, basedir) if path.lower().endswith(".cdf") else [path]
        sources += [os.path.normpath(os.path.join(basedir, p)) for p in parts]
    return list(dict.fromkeys(sources))


def usda_path(source):
    """The .usda to read for a source model."""
    return cry_converter.existing_usda(source)
