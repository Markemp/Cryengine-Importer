"""Star Citizen's people: who the game's database dresses, and the models that takes. No bpy.

An actor's record names loadout files (Scripts/Loadouts/**.xml): one for the body, head and hair, and its
outfits. They list items by port, nested; items are DataForge entities whose model and material depend on the
wearer's gender and on variants worn with them (a hair colour, a skin tone), by tags. An item here is its
entity's name followed by its variants': "hair_02 Hair_Var_Brown"."""

import re
from collections import namedtuple

from . import sc_entities

Preset = namedtuple('Preset', 'record gender items notes')  # items: {port: item}, in the order to put them on

ACTORS = "/actor/actors/"
GIVERS = "-Human-MissionGivers-"
SKELETONS = {"male": "Objects/Characters/Human/male_v7/export/bhm_skeleton_v7.chr",
             "female": "Objects/Characters/Human/female_v2/export/bhf_skeleton_v2.chr"}
WORN = re.compile(r"(Body|Head|Hair|Beard|Eyebrow|Eyelashes|Hat|Eye_Accessories)_ItemPort$|(Clothing|Armor)_|mobiglas_attach$", re.I)
VARIANT = re.compile(r"\$\$(\w+)\+\+")  # In a variant's tags: the one its wearer's models go by
ANYONES_BROWS = "PU_Head_Eyebrow"  # Eckhart's, in the record; the head brings the person's own
PARTS = (("eyes", "eyes"), ("teeth", "teeth"), ("eyebrow", "brows"), ("eyelashes", "eyelashes"))  # A head's: model, material


def people(dcb):
    """{name to show: record name} of the people whose looks the game fixes: mission givers by name, then
    everyone else. Those dressed at random are left out."""
    named, others = {}, {}
    for record in dcb.records:
        if record.type_name != "EntityClassDefinition" or ACTORS not in record.file_name.lower():
            continue
        name = record.name[len(sc_entities.ENTITY_PREFIX):]
        if _gender(name) is None or name.startswith("FeatureTest") or not _loadouts(dcb, record):
            continue
        giver = name.partition(GIVERS)[2]
        (named if giver else others)[spaced(giver) if giver else name] = name
    return {**dict(sorted(named.items())), **dict(sorted(others.items()))}


def spaced(name):
    """MilesEckhart: Miles Eckhart."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.sub(r"[-_]", " ", name))


def _gender(name):
    words = re.split(r"[-_]", name.lower())
    return next((gender for gender in SKELETONS if gender in words), None)


def _loadouts(dcb, record):
    """The .xml files that dress an actor, its body's first; empty if the game dresses it at random."""
    component = next(iter(dcb.pointed(record, "Components", "SEntityComponentDefaultLoadoutParams")), None)
    loadout = component and component["loadout"]
    base = loadout and loadout.get("BaseLoadout")
    if not base or not base.get("loadoutPath"):
        return []
    outfit = next((x for o in loadout.get("Outfits") or () for x in o["Loadouts"] if x), None)
    return [base["loadoutPath"]] + ([outfit["loadoutPath"]] if outfit and outfit.get("loadoutPath") else [])


def preset(dcb, name, read_xml):
    """What the person (a record name) wears; read_xml gives a game file's root element, or None. None if
    there's no such person. Hands and holsters are left empty."""
    record = sc_entities.find_entity(dcb, name)
    if record is None or _gender(name) is None:
        return None
    items, notes = {}, []
    for path in _loadouts(dcb, record):
        root = read_xml(path)
        if root is None:
            notes.append(f"{path}: not found")
            continue
        for entry in root.iter("Item"):
            item, port = entry.get("itemName"), entry.get("portName") or ""
            if not item or not WORN.match(port):
                continue
            if item == ANYONES_BROWS:
                continue
            if sc_entities.find_entity(dcb, item) is None and not item.lower().endswith("_head"):
                notes.append(f"{item}: not in the game's database")
                continue
            extras = [e.get("itemName") for e in entry.findall("Items/Item")
                      if "variant" in (e.get("portName") or "").lower() or e.get("portName") == "Eyes_ItemPort"]
            items[port.removesuffix("_ItemPort")] = " ".join([item, *filter(None, extras)])
    return Preset(name, _gender(name), items, notes)


def elements(dcb, item, gender, files):
    """[(model, .mtl or None)] of an item worn by someone of that gender. A head comes with its eyes, teeth,
    brows and lashes: the person's own when the folder of its .mtl has them (files lists a folder), as records
    name one head for everyone; else those beside the model."""
    name, *extras = item.split(" ")
    tags, eyes = {gender}, None
    for extra in extras:
        record = sc_entities.find_entity(dcb, extra)
        if record is None:
            continue
        components = sc_entities._components(dcb, record)
        attachable = sc_entities._component(components, "SAttachableComponentParams")
        tags.update(tag.lower() for tag in VARIANT.findall(attachable["AttachDef"]["Tags"] if attachable else ""))
        eyes = eyes or _pick(components, tags)[1]
    record = sc_entities.find_entity(dcb, name)
    if record is None:  # Some people's heads are only files: brunt_t3_head's is brunt_t1_head.skin
        folder = f"Objects/Characters/Human/heads/{gender}/pu/{name.split('_')[0]}"
        found = next((f for f in files(folder) if f.lower().endswith("_head.skin")), None) if name.lower().endswith("_head") else None
        return _head(f"{folder}/{found}", f"{folder}/{found[:-len('.skin')]}_material.mtl", eyes, files) if found else []
    components = sc_entities._components(dcb, record)
    model, material = _pick(components, tags)
    if not model:
        return []
    attachable = sc_entities._component(components, "SAttachableComponentParams")
    if attachable and attachable["AttachDef"]["Type"] == "Char_Head" and model.lower().endswith("_head.skin"):
        return _head(model, material, eyes, files)
    return [(model, material)]


def _pick(components, tags):
    """The (model, material or None) of an entity for a wearer with those tags (lowercased)."""
    resource = sc_entities._component(components, "SGeometryResourceParams")
    if resource is None:
        return "", None

    def best(node, path, subs):
        found = ""
        for sub in node.get(subs) or ():
            wanted = sub["Tags"].lower().split()
            if wanted and tags.issuperset(wanted):
                found = best(sub, path, subs) or found
        value = node
        for key in path:
            value = value and value.get(key)
        return found or sc_entities.game_path(value["path"] if value else "")

    geometry, variants = resource["Geometry"], resource.get("Material")
    return (best(geometry, ("Geometry", "Geometry"), "SubGeometry"),
            (variants and best(variants, ("Material",), "materialVariants")) or best(geometry, ("Geometry", "Material"), "SubGeometry") or None)


def _head(model, material, eyes, files):
    shared = model[:-len("head.skin")]  # .../protos_human_male_face_t1_pu_
    own = re.sub(r"head(_material)?\.mtl$", "", material, flags=re.I) if material else shared
    listed = {}

    def file(path):
        folder, _, name = path.rpartition("/")
        if folder not in listed:
            listed[folder] = {f.lower(): f for f in files(folder)}
        found = listed[folder].get(name.lower())
        return f"{folder}/{found}" if found else None

    result = [(file(own + "head.skin") or model, material)]
    for part, look in PARTS:
        skin = file(f"{own}{part}.skin") or file(f"{shared}{part}.skin")
        if skin is None:
            continue
        folder = own.rpartition("/")[0]
        file(own)  # Lists the folder
        loose = next((f"{folder}/{f}" for low, f in sorted(listed[folder].items())
                      if low.endswith(".mtl") and look in low and "dead" not in low), None)
        mtl = (eyes if part == "eyes" else None) or file(f"{own}{look}_material.mtl") or loose
        if mtl is None and part == "teeth":  # Everyone's teeth look alike; brows and lashes name their own .mtl
            mtl = file(f"{shared}{look}_material.mtl")
        result.append((skin, mtl))
    return result
