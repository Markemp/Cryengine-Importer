"""Import Cryengine PrefabsLibrary XML files (.xml) into Blender.

The parser layer (parse_prefabs_library + ParsedPrefab; ParsedObject lives in placements.py)
has no Blender dependencies and can be tested standalone. The Blender layer
(import_prefab_library) consumes the parsed model and instantiates
Blender objects.

To support a different container format later (e.g. Star Citizen .soc files),
write a new parser that emits the same ParsedPrefab/ParsedObject structure and
reuse the Blender layer here. Objects are flattened into world placements
(placements.py) and placed through the shared instancing backend
(instancing.py), the same path levels use.
"""

import math
import os
from dataclasses import dataclass, replace
from typing import Optional

import bpy

from . import (collections, constants, conversion, converter as cry_converter, instancing, mission, sc_entities, utilities, weapons,
               vehicle_import)
from .placements import ParsedObject, _parse_properties, _parse_vec, flatten, use_instances, with_archetype_characters
from .CryXmlB.CryXmlReader import CryXmlSerializer


# ---------------------------------------------------------------------------
# Pure parsing layer (no Blender deps)
# ---------------------------------------------------------------------------

@dataclass
class ParsedPrefab:
    id: str
    name: str
    library: str
    objects: list                           # top-level ParsedObjects (Groups carry their own children)


def _parse_object(elem):
    obj_type = elem.attrib.get("Type", "")
    geometry = None
    properties = {}

    if obj_type == "Brush":
        geometry = elem.attrib.get("Prefab")
    elif obj_type == "GeomEntity":
        geometry = elem.attrib.get("Geometry")
    elif obj_type == "Entity":
        props_elem = elem.find("Properties")
        if props_elem is not None:
            properties = _parse_properties(props_elem)
        # Entity may carry a model in Properties, as a mission entity does
        geometry = next((properties[k] for k in mission.MODEL_PROPERTIES if properties.get(k)), None)
    elif obj_type == "EntityArchetype":  # Star Citizen: a DataForge entity (see resolve_archetypes)
        properties = {"Prototype": elem.attrib.get("Prototype", ""), "PrototypeName": elem.attrib.get("PrototypeName", "")}
    elif obj_type == "Prefab":  # A prefab placing another (see expand_references); KCD2 names it a template
        properties = {"PrefabGUID": elem.attrib.get("PrefabGUID") or elem.attrib.get("PrefabTemplate", ""),
                      "PrefabName": elem.attrib.get("PrefabName") or elem.attrib.get("PrefabTemplateName", "")}

    children = []
    if obj_type == "Group":
        objs_elem = elem.find("Objects")
        if objs_elem is not None:
            for child_elem in objs_elem.findall("Object"):
                children.append(_parse_object(child_elem))

    return ParsedObject(
        id=elem.attrib.get("Id", ""),
        name=elem.attrib.get("Name", ""),
        type=obj_type,
        entity_class=elem.attrib.get("EntityClass"),
        geometry_path=geometry,
        material=elem.attrib.get("Material"),
        parent_id=elem.attrib.get("Parent"),
        hidden_in_game=elem.attrib.get("HiddenInGame") == "1",
        pos=_parse_vec(elem.attrib.get("Pos")),
        rotate=_parse_vec(elem.attrib.get("Rotate")),
        scale=_parse_vec(elem.attrib.get("Scale")),
        properties=properties,
        children=children,
        archetype=elem.attrib.get("Archetype"),
    )


def override_mtl_path(material):
    """A brush's Material= (game-relative, no extension) as a .mtl path."""
    if not material:
        return None
    return material if material.lower().endswith(".mtl") else material + ".mtl"


def expand_references(prefabs, load_library):
    """The prefabs with each Type="Prefab" object (a reference) holding copies of the objects of
    the prefab it names, as a Group holds its members: found by PrefabGUID, else by PrefabName
    (<library>.<prefab>; KCD2's, a one-prefab file's path under Prefabs), among prefabs and then in the library load_library(name) returns.
    Copies' ids are prefixed with the reference's, so a prefab placed twice stays apart.
    Returns (prefabs, [names of references not found or looping back on themselves])."""
    by_id, by_name, loaded, missing = {}, {}, set(), []

    def index(found):
        for p in found:
            by_id.setdefault(p.id.lower(), p)
            by_name.setdefault(f"{p.library}.{p.name}".lower(), p)

    def find(guid, name):
        target = by_id.get(guid.lower()) or by_name.get(name.lower())
        library = name.split(".")[0]
        if target is None and library and library.lower() not in loaded:
            loaded.add(library.lower())
            index(load_library(library))
            target = by_id.get(guid.lower()) or by_name.get(name.lower())
        return target

    def expand(objects, chain):
        result = []
        for obj in objects:
            if obj.type == "Prefab":
                guid, name = obj.properties.get("PrefabGUID", ""), obj.properties.get("PrefabName", "")
                target = find(guid, name)
                if target is None or target.id.lower() in chain:
                    missing.append(name)
                    obj = replace(obj, children=[])
                else:
                    inner = expand(target.objects, chain + (target.id.lower(),))
                    obj = replace(obj, children=[_prefixed(o, obj.id) for o in inner])
            elif obj.children:
                obj = replace(obj, children=expand(obj.children, chain))
            result.append(obj)
        return result

    index(prefabs)
    loaded.update(p.library.lower() for p in prefabs)
    return [replace(p, objects=expand(p.objects, (p.id.lower(),))) for p in prefabs], missing


def archetype_classes(folder):
    """{prototype id or <library>.<name>, lowercase: entity class} from the EntityPrototypeLibrary
    files in folder (Star Citizen's Libs/EntityArchetypes), or {} if there is no such folder."""
    classes = {}
    if not os.path.isdir(folder):
        return classes
    for file in sorted(os.listdir(folder)):
        if not file.lower().endswith(".xml"):
            continue
        tree_or_root = CryXmlSerializer().read_file(os.path.join(folder, file))
        root = tree_or_root.getroot() if hasattr(tree_or_root, "getroot") else tree_or_root
        if root is None:
            continue
        for prototype in root.iter("EntityPrototype"):
            cls = prototype.get("Class")
            if cls:
                classes[prototype.get("Id", "").lower()] = cls
                classes[f"{root.get('Name', '')}.{prototype.get('Name', '')}".lower()] = cls
    return classes


def resolve_archetypes(prefabs, classes, model_for):
    """The prefabs with each EntityArchetype placing its entity class's model: the class from
    classes (archetype_classes) by Prototype id, else by PrototypeName; model_for(class) gives
    the model path or None. Returns (prefabs, [names of archetypes left without a model])."""
    missing = []

    def resolve(objects):
        result = []
        for obj in objects:
            if obj.type == "EntityArchetype":
                name = obj.properties.get("PrototypeName", "")
                cls = classes.get(obj.properties.get("Prototype", "").lower()) or classes.get(name.lower())
                geometry = model_for(cls) if cls else None
                if geometry:
                    obj = replace(obj, geometry_path=geometry)
                else:
                    missing.append(name or obj.name)
            elif obj.children:
                obj = replace(obj, children=resolve(obj.children))
            result.append(obj)
        return result

    return [replace(p, objects=resolve(p.objects)) for p in prefabs], missing


def _prefixed(obj, prefix):
    return replace(obj, id=f"{prefix}/{obj.id}", parent_id=f"{prefix}/{obj.parent_id}" if obj.parent_id else None,
                   children=[_prefixed(c, prefix) for c in obj.children])


def parse_prefabs_library(xml_path):
    """Returns (library_name, list[ParsedPrefab])."""
    tree_or_root = CryXmlSerializer().read_file(xml_path)
    root = tree_or_root.getroot() if hasattr(tree_or_root, "getroot") else tree_or_root
    library_name = root.attrib.get("Name", "Prefabs")

    prefabs = []
    # KCD2 writes one prefab per file, the root itself, named after the file
    for prefab_elem in [root] if root.tag == "Prefab" else root.findall("Prefab"):
        objects = []
        objs_elem = prefab_elem.find("Objects")
        if objs_elem is not None:
            for obj_elem in objs_elem.findall("Object"):
                objects.append(_parse_object(obj_elem))
        prefabs.append(ParsedPrefab(
            id=prefab_elem.attrib.get("Id", ""),
            name=prefab_elem.attrib.get("Name") or os.path.splitext(os.path.basename(xml_path))[0],
            library=prefab_elem.attrib.get("Library", library_name),
            objects=objects,
        ))
    return library_name, prefabs


# ---------------------------------------------------------------------------
# Blender execution layer
# ---------------------------------------------------------------------------

# Tunable: Cryengine's fDiffuseMultiplier (typically 1-8) doesn't map 1:1 to
# Blender Watts. 100 is a starting baseline; iterate after visual review.
LIGHT_ENERGY_SCALE = 100.0

# EntityClass values handled as Blender lights.
_LIGHT_ENTITY_CLASSES = {"Light", "DestroyableLight", "EnvironmentLight"}


def _resolve_usda_path(basedir, geometry):
    if not geometry:
        return None
    return cry_converter.existing_usda(_model_path(basedir, geometry))


def _model_path(basedir, geometry):
    return cry_converter.model_file(os.path.normpath(os.path.join(basedir, geometry.replace("\\", "/"))))


def _place(obj, world, groups, group_objects):
    """Put obj at its world matrix, parented to its innermost group's Empty."""
    if groups:
        parent, parent_world = group_objects[groups[-1]]
        obj.parent = parent
        obj.matrix_basis = instancing.to_matrix(parent_world).inverted() @ instancing.to_matrix(world)
    else:
        obj.matrix_basis = instancing.to_matrix(world)


def _make_light(parsed, lights_collection, report):
    props = parsed.properties or {}
    color_block = props.get("Color", {}) if isinstance(props.get("Color"), dict) else {}
    projector = props.get("Projector", {}) if isinstance(props.get("Projector"), dict) else {}

    diffuse_str = color_block.get("clrDiffuse", "1,1,1")
    multiplier = float(color_block.get("fDiffuseMultiplier", "1") or "1")
    radius = float(props.get("Radius", "10") or "10")

    project_in_all_dirs = projector.get("bProjectInAllDirs", "1") == "1"
    fov = float(projector.get("fProjectorFov", "0") or "0")
    light_type = 'POINT' if (project_in_all_dirs or fov <= 0) else 'SPOT'

    light_data = bpy.data.lights.new(parsed.name, type=light_type)
    light_obj = bpy.data.objects.new(parsed.name, light_data)

    rgb = tuple(float(c) for c in diffuse_str.split(","))[:3]
    if len(rgb) == 3:
        light_data.color = rgb

    light_data.energy = multiplier * LIGHT_ENERGY_SCALE
    light_data.shadow_soft_size = max(radius * 0.05, 0.1)

    if light_type == 'SPOT':
        light_data.spot_size = math.radians(min(fov, 180.0))

    lights_collection.objects.link(light_obj)
    report.add_imported(f"Light/{parsed.name}")
    return light_obj


def _ensure_collection(name, parent_name=None):
    """create_collection returns None when the collection already exists; this
    wrapper guarantees we always return the Collection."""
    coll = collections.create_collection(name, parent_name or "")
    if coll is None:
        coll = bpy.data.collections[name]
    return coll


def import_prefab_library(xml_path, basedir, report, converter=None, minimum=cry_converter.MINIMUM_VERSION, dcb=None):
    """Top-level entry: parse a PrefabsLibrary XML and import every <Prefab>
    into its own collection under a library-named root collection. Each prefab
    gets a 'Lights' sub-collection. Each model is imported once into a hidden
    '<library> Prototypes' collection; placed objects share its mesh data, or,
    past INSTANCES_THRESHOLD placements in the library, are Geometry Nodes instances.
    Prefabs placing other prefabs (Star Citizen) get them from basedir/Prefabs.
    converter (a command list) first converts the models whose .usda is missing or
    older than minimum. dcb (Star Citizen's DataForge) gives entity archetypes their model.

    Returns the library name on success, None if parsing failed.
    """
    if not os.path.isfile(xml_path):
        report.add_warning(f"Prefab file not found: {xml_path}")
        return None

    try:
        library_name, parsed_prefabs = parse_prefabs_library(xml_path)
    except Exception as e:
        report.add_warning(f"Prefab XML parse failed: {e}")
        return None

    parsed_prefabs, lost = expand_references(parsed_prefabs, lambda name: _load_library(basedir, name, report))
    for name in lost:
        report.add_skipped(name, "prefab not found")
    if dcb is not None:
        def model_for(cls):
            model = sc_entities.entity_model(dcb, cls)
            return model.geometry if model else None

        classes = archetype_classes(os.path.join(basedir, "Libs", "EntityArchetypes"))
        parsed_prefabs, lost = resolve_archetypes(parsed_prefabs, classes, model_for)
        for name in lost:
            report.add_skipped(name, "entity archetype not found")
    scripts, archetypes = vehicle_import.catalogue(basedir)  # Crysis 3's AI take their character from archetypes
    flattened = [(prefab, *flatten(with_archetype_characters(prefab.objects, archetypes))) for prefab in parsed_prefabs]
    items = weapons.item_models(basedir) if any(p.equipment for _, placements, _ in flattened for p in placements) else {}
    sources = sorted({s for _, placements, _ in flattened for p in placements for s in (
        instancing.character_sources(p.mesh.replace("\\", "/"), basedir, instancing.character_bindings(p, basedir, items))
        if instancing.is_character(p) else [_model_path(basedir, p.mesh)])})
    vehicle_sources = vehicle_import.entity_sources([parsed for _, _, others in flattened for parsed, _, _ in others
                                                     if vehicle_import.is_vehicle(parsed, scripts)], scripts, archetypes, basedir)
    sources += vehicle_sources
    conversion.convert_models([s for s in sources if cry_converter.conversion_reason(
        s, cry_converter.usda_path(s), minimum)], basedir, converter, report, minimum)
    vehicle_import.convert_clips(vehicle_sources, basedir, converter, report)
    instances = use_instances('AUTO', sum(len(placements) for _, placements, _ in flattened))

    root_coll = _ensure_collection(library_name)
    scene_root = bpy.context.scene.collection
    if library_name not in [c.name for c in scene_root.children]:
        scene_root.children.link(root_coll)
    prototypes_coll = _ensure_collection(f"{library_name} Prototypes", library_name)
    layer = collections._find_layer_collection(bpy.context.view_layer.layer_collection, prototypes_coll.name)
    if layer is not None:
        layer.exclude = True
    cache = {}

    def prototype_for(placement):
        usd_path = _resolve_usda_path(basedir, placement.mesh)
        return instancing.load_prototype(usd_path, prototypes_coll, cache,
                                         override=override_mtl_path(placement.material), report=report)

    for prefab, placements, others in flattened:
        if not prefab.objects:
            # Empty prefab stub (e.g. mechlab_entirety in mechlab.xml); create
            # an empty collection so the user sees it exists.
            _ensure_collection(prefab.name, library_name)
            report.add_warning(f"Prefab '{prefab.name}' has no objects")
            continue

        prefab_coll = _ensure_collection(prefab.name, library_name)
        lights_coll = _ensure_collection(f"{prefab.name} Lights", prefab.name)

        group_objects = {}  # Group id -> (Empty, world matrix)
        for parsed, world, groups in others:
            if parsed.type in ("Group", "Prefab"):  # A Prefab: another prefab placed here
                obj = bpy.data.objects.new(parsed.name, None)
                obj.empty_display_type = 'PLAIN_AXES'
                prefab_coll.objects.link(obj)
                group_objects[parsed.id] = (obj, world)
            elif parsed.type == "Entity" and parsed.entity_class in _LIGHT_ENTITY_CLASSES:
                obj = _make_light(parsed, lights_coll, report)
            elif vehicle_import.is_vehicle(parsed, scripts):
                obj = vehicle_import.place_vehicle(parsed, world, scripts, archetypes, prefab_coll, basedir, report)
                if obj is None:
                    continue
                report.add_imported(parsed.name)
            elif parsed.type == "Entity":
                report.add_skipped(parsed.name, f"Entity class not supported: {parsed.entity_class}")
                continue
            elif parsed.type in ("Brush", "GeomEntity"):
                report.add_skipped(parsed.name, f"{parsed.type} has no geometry path")
                continue
            else:
                report.add_skipped(parsed.name, f"Object type not supported: {parsed.type}")
                continue
            obj.rotation_mode = 'QUATERNION'
            _place(obj, world, groups, group_objects)

        hidden = [p for p in placements if p.hidden]  # Editor helpers: kept, but excluded like levels'
        missing = []
        for collection, kind in ((prefab_coll, [p for p in placements if not p.hidden]),
                                 (_hidden_collection(prefab.name) if hidden else None, hidden)):
            characters, kind = ([p for p in kind if instancing.is_character(p)],
                                [p for p in kind if not instancing.is_character(p)])
            placed, lost = instancing.place_characters(characters, collection, basedir, report, items)
            for placement, obj in placed:
                _place(obj, placement.matrix, placement.groups, group_objects)
                report.add_imported(placement.name)
            missing += lost
            if not kind:
                continue
            if instances:
                _, lost = instancing.place_instances(kind, collection, prototype_for)
                report.add_imported(f"{collection.name} ({len(kind) - len(lost)} instances)")
            else:
                placed, lost = instancing.place_objects(kind, collection, prototype_for)
                for placement, obj in placed:
                    obj.rotation_mode = 'QUATERNION'
                    _place(obj, placement.matrix, placement.groups, group_objects)
                    report.add_imported(placement.name)
            missing += lost
        for placement in missing:
            usd_path = _resolve_usda_path(basedir, placement.mesh)
            reason = f"USD not found: {usd_path}" if not os.path.isfile(usd_path) else "USD import had no mesh"
            report.add_skipped(placement.name, reason)

    return library_name


def _hidden_collection(prefab_name):
    """The prefab's excluded '<prefab> Hidden In Game' collection, for editor helpers."""
    collection = _ensure_collection(f"{prefab_name} Hidden In Game", prefab_name)
    layer = collections._find_layer_collection(bpy.context.view_layer.layer_collection, collection.name)
    if layer is not None:
        layer.exclude = True
    return collection


def _load_library(basedir, name, report):
    """The prefabs of the library called name (its path under basedir/Prefabs, no .xml), or []."""
    path = utilities.find_file(os.path.join(basedir, "Prefabs"), name + ".xml")
    if path is None:
        return []
    try:
        return parse_prefabs_library(path)[1]
    except Exception as e:  # A broken library loses its prefabs, not the import
        report.add_warning(f"{name}: prefab library could not be read: {e}")
        return []
