"""A level's mission_mission0.xml entities as ParsedObjects, and those KCD2 keeps in files of
their own. No bpy.

Mission <Object> elements are skipped: its Groups are empty shells whose
members terrain.dat already holds, and decals aren't imported yet.
"""

import xml.etree.ElementTree as ET

from .placements import MODEL_PROPERTIES, ParsedObject, _parse_properties, _parse_vec, destroyed_model


def parse_mission(xml):
    """The mission's <Entity> elements, in file order. None (no mission) gives []."""
    if not xml:
        return []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise ValueError(f"Mission is not XML: {e}") from e
    objects = root.find("Objects")
    return [] if objects is None else [_parse_entity(e) for e in objects.findall("Entity")]


def parse_objects(files):
    """The entities of KCD2's objects_mission0.xml and layers/*.xml (their bytes), each a bare <Objects>."""
    entities = []
    for xml in files:
        try:
            entities += [_parse_entity(e) for e in ET.fromstring(xml).findall("Entity")]
        except ET.ParseError as e:
            raise ValueError(f"A layer file is not XML: {e}") from e
    return entities


def _parse_entity(elem):
    props_elem = elem.find("Properties")
    properties = _parse_properties(props_elem) if props_elem is not None else {}
    model = elem.get("Geometry") or next((properties[k] for k in MODEL_PROPERTIES if properties.get(k)), None)
    return ParsedObject(
        id=elem.get("EntityId", ""),
        name=elem.get("Name", ""),
        type="Entity",
        entity_class=elem.get("EntityClass"),
        geometry_path=model,
        material=elem.get("Material"),
        parent_id=elem.get("ParentId"),
        pos=_parse_vec(elem.get("Pos")),
        rotate=_parse_vec(elem.get("Rotate")),
        scale=_parse_vec(elem.get("Scale")),
        properties=properties,
        layer=elem.get("EditorLayer") or elem.get("Layer"),  # KCD2's Layer is a file name with a GUID
        destroyed_path=destroyed_model(properties),
        hidden_in_game=elem.get("HiddenInGame") == "1",
        archetype=elem.get("Archetype"),
    )
