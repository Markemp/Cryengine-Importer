"""Star Citizen entities from DataForge: an entity's model, its item ports and its default
loadout. No bpy.

Entities are `EntityClassDefinition` records; what they are is spread over their
`Components`. Names may be given short ("AEGS_Gladius"), as the full record name, or as the
class id .soc files use. Model paths come back game-relative with forward slashes.

Ships' own weapon ports are defined in their vehicle XML (`vehicleDefinition`), not here;
`item_ports` reads the ports DataForge defines, which is where items (mounts, racks) keep theirs.
"""

import os
import uuid
from dataclasses import dataclass

from .sc_clothing import Clothing

ENTITY_PREFIX = "EntityClassDefinition."

# Item types (AttachDef.Type) of components that sit inside the hull.
HULL_INTERNAL_TYPES = frozenset({"PowerPlant", "Cooler", "Shield", "QuantumDrive", "JumpDrive", "Radar",
                                 "LifeSupportGenerator", "FlightController"})


@dataclass(frozen=True)
class EntityModel:
    geometry: str
    material: str
    tint_palette: str  # TintPaletteTree record name, or ""
    wear: float = 0.0  # how far its paint is worn (0 new, 1 worn through)


@dataclass(frozen=True)
class ItemPort:
    name: str
    helper: str  # the node the item attaches to
    min_size: int
    max_size: int
    types: tuple  # "WeaponGun.Gun", or "WeaponGun" when any subtype fits
    rotation: tuple = (0.0, 0.0, 0.0)  # the item's offset from the helper: Euler XYZ, degrees
    position: tuple = (0.0, 0.0, 0.0)


@dataclass(frozen=True)
class LoadoutEntry:
    port: str
    item: str  # short entity name
    item_type: str  # AttachDef.Type ("WeaponGun", "Cooler", ...), "" if unknown
    geometry: str  # "" for items without a model (power plants, coolers...)
    entries: tuple  # the item's own loadout
    material: str = ""  # the .mtl DataForge names for the model, or ""


PALETTE_PREFIX = "TintPaletteTree."


@dataclass(frozen=True)
class TintEntry:
    tint: tuple  # sRGB, 0-1
    spec: tuple  # sRGB, 0-1
    gloss: float  # 0-1


@dataclass(frozen=True)
class TintPalette:
    name: str
    entries: tuple  # TintEntry A, B and C: a layer's PaletteTint 1-3
    glass: tuple  # sRGB, 0-1


@dataclass(frozen=True)
class ShipPaint:
    """A paint a ship can wear (one of its SubGeometry entries): a palette, sometimes its own .mtl."""
    name: str
    material: str  # the .mtl it swaps the ship's for, or ""
    palette: object  # TintPalette, or None
    wear: float


PAINT_TAG = "Paint_"


@dataclass(frozen=True)
class ObjectContainer:
    """A .socpak placed on a vehicle: in the ship's model space, moving with its bone."""
    file: str
    position: tuple
    rotation: tuple  # degrees about x, y and z
    bone: str


@dataclass(frozen=True)
class LandingGear:
    """A landing gear leg: its model, hung on the vehicle's bone."""
    bone: str
    geometry: str


def tint_palette(dcb, name):
    """The tint palette record called name ("aegs_gladius_default" or its full record name), or None."""
    return _tint_palette(dcb, dcb.find(name if name.startswith(PALETTE_PREFIX) else PALETTE_PREFIX + name))


def _tint_palette(dcb, record):
    if record is None:
        return None
    root = dcb.read(record)["root"]
    # Named after the record, as .mtls' DefaultPalette names it: in SC 4.6 223 of 2,028 palettes leave their
    # own name empty (fleetweek_level1_military) and 131 give a stale one (tint_palette_test_blue)
    return TintPalette(record.name[len(PALETTE_PREFIX):], tuple(_tint_entry(root[f"entry{x}"]) for x in "ABC"), _srgb(root["glassColor"]))


def find_entity(dcb, name_or_id):
    """The EntityClassDefinition record for a short name, full record name or class id."""
    try:
        return dcb.find_id(uuid.UUID(name_or_id))
    except ValueError:
        pass
    full = name_or_id if name_or_id.startswith(ENTITY_PREFIX) else ENTITY_PREFIX + name_or_id
    return dcb.find(full)


VEHICLE_FOLDERS = ("/entities/spaceships/", "/entities/groundvehicles/")


def ship_names(dcb):
    """Short names of the ships and ground vehicles in the database, sorted; templates left out."""
    return sorted(r.name[len(ENTITY_PREFIX):] for r in dcb.records
                  if r.type_name == "EntityClassDefinition" and any(f in r.file_name.lower() for f in VEHICLE_FOLDERS)
                  and not r.name.lower().endswith("_template"))


def is_hull_internal(entry):
    """Whether a loadout item is a component inside the hull (power plant, cooler...)."""
    return entry.item_type in HULL_INTERNAL_TYPES


def ship_models(model, loadout):
    """The models a ship import needs, its own first, each once, in loadout order."""
    return list(dict.fromkeys(geometry for geometry, _ in _models(model, loadout)))


def model_materials(model, loadout):
    """{model: the .mtl DataForge names for it} for the ship's and its items' models that have one."""
    return {geometry: material for geometry, material in _models(model, loadout) if material}


def _models(model, loadout):
    """(geometry, DataForge .mtl or "") of the ship and every item with a model, in loadout order."""
    if model and model.geometry:
        yield model.geometry, model.material
    for entry in loadout:
        if entry.geometry:
            yield entry.geometry, entry.material
        yield from _models(None, entry.entries)


def entity_model(dcb, name_or_id):
    """The entity's model, or None if it has none (or isn't in the database)."""
    record = find_entity(dcb, name_or_id)
    return _model(dcb, _components(dcb, record)) if record else None


def ship_paints(dcb, name_or_id):
    """The paints the entity's model offers ([ShipPaint]), named after their tags
    (Paint_Gladius_FW_White_Camo: Gladius FW White Camo); entries giving neither palette nor .mtl are left out."""
    record = find_entity(dcb, name_or_id)
    resource = _component(_components(dcb, record), "SGeometryResourceParams") if record else None
    paints = []
    for sub in resource["Geometry"]["SubGeometry"] if resource else ():
        data = sub["Geometry"]
        palette = _tint_palette(dcb, dcb.find_id(data["Palette"]["RootRecord"].record_id))
        material = game_path(data["Material"]["path"])
        if palette is None and not material:
            continue
        tag = sub["Tags"]
        name = tag[len(PAINT_TAG):].replace("_", " ") if tag.startswith(PAINT_TAG) else tag
        paints.append(ShipPaint(name, material, palette, data["Wear"]))
    return paints


def clothing(dcb, name_or_id):
    """What the item covers when worn (sc_clothing.Clothing), or None if it isn't clothing (or a body)."""
    record = find_entity(dcb, name_or_id)
    return _clothing(_components(dcb, record)) if record else None


def clothing_of(dcb, model):
    """The Clothing of an item whose model is model (game-relative), or None. Reading every item takes 20 s, so only
    those named like it are: m_alb_jacket_01.skin is alb_jacket_01_01_01's."""
    model = game_path(model).lower()
    stem = os.path.splitext(model.rpartition("/")[2])[0]
    stem = stem[2:] if stem.startswith(("m_", "f_")) else stem
    for record in dcb.records:
        if (record.type_name == "EntityClassDefinition" and stem in record.name.lower()
                and "/characters/" in record.file_name.lower()):
            components = _components(dcb, record)
            resource = _component(components, "SGeometryResourceParams")
            if resource is not None and model in _geometries(resource["Geometry"]):
                found = _clothing(components)
                if found is not None:
                    return found
    return None


def _geometries(node):
    """Every model a geometry node names, its variants' (Male, Female) included, lowercased."""
    yield game_path(node["Geometry"]["Geometry"]["path"]).lower()
    for sub in node.get("SubGeometry") or ():
        yield from _geometries(sub)


PORT_ALIASES = {"Torso_2": "Clothing_Torso_2", "Clothing_feet": "Clothing_Feet"}  # Names no port has, in 560 items


def _clothing(components):
    params = _component(components, "SCItemClothingParams")
    attachable = _component(components, "SAttachableComponentParams")
    if params is None or attachable is None:
        return None
    port = attachable["AttachDef"]["Type"].removeprefix("Char_").removeprefix("Head_")  # Char_Head_Hair: the port is Hair_ItemPort
    return Clothing(port, {c["MeshChunk"].removesuffix("_zone"): c["Layer"] for c in params["Chunks"]},
                    tuple(PORT_ALIASES.get(h["PortName"], h["PortName"]).removesuffix("_ItemPort") for h in params["HiddenParts"]))


def item_ports(dcb, name_or_id):
    """The item ports DataForge defines for the entity."""
    record = find_entity(dcb, name_or_id)
    container = _component(_components(dcb, record), "SItemPortContainerComponentParams") if record else None
    return [_port(p) for p in container["Ports"]] if container else []


def default_loadout(dcb, name_or_id):
    """The entity's default loadout: a list of LoadoutEntry trees, empty ports left out."""
    record = find_entity(dcb, name_or_id)
    component = _component(_components(dcb, record), "SEntityComponentDefaultLoadoutParams") if record else None
    return _entries(dcb, component["loadout"], {}) if component else []


def object_containers(dcb, name_or_id):
    """The object containers (interiors and other .socpaks) a vehicle places."""
    record = find_entity(dcb, name_or_id)
    vehicle = _component(_components(dcb, record), "VehicleComponentParams") if record else None
    if vehicle is None:
        return []
    return [ObjectContainer(game_path(c["fileName"]), _xyz(c["Offset"]["Position"]), _xyz(c["Offset"]["Rotation"]),
                            c["boneName"])
            for c in vehicle["objectContainers"] if c["fileName"]]


def landing_gears(dcb, name_or_id):
    """The vehicle's landing gear legs that have a model, from the VehicleLandingGearSystem record its
    VehicleComponentParams.landingSystem references."""
    record = find_entity(dcb, name_or_id)
    vehicle = _component(_components(dcb, record), "VehicleComponentParams") if record else None
    system = dcb.find_id(vehicle["landingSystem"].record_id) if vehicle else None
    if system is None:
        return []
    # Some records leave a gear's entry empty (a null pointer)
    gears = [LandingGear(g["bone"], game_path(g["geometry"]["path"])) for g in dcb.read(system)["gears"] if g]
    return [g for g in gears if g.geometry]


def _xyz(v):
    return (v["x"], v["y"], v["z"])


def _components(dcb, record):
    return [c for c in dcb.read(record).get("Components", []) if c is not None]


def _component(components, type_name):
    return next((c for c in components if c.type_name == type_name), None)


def _model(dcb, components):
    resource = _component(components, "SGeometryResourceParams")
    if resource is None:
        return None
    data = resource["Geometry"]["Geometry"]
    geometry = game_path(data["Geometry"]["path"])
    if not geometry:
        return None
    palette = dcb.find_id(data["Palette"]["RootRecord"].record_id)
    return EntityModel(geometry, game_path(data["Material"]["path"]), palette.name if palette else "", data["Wear"])


def _port(port):
    node = port["AttachmentImplementation"]["Helper"]["Helper"] if port["AttachmentImplementation"] else None
    helper = node["Name"] if node else ""
    offset = node.get("Offset") if node else None
    types = []
    for t in port["Types"]:
        subtypes = t["SubTypes"]
        types += [f"{t['Type']}.{s}" for s in subtypes] if subtypes else [t["Type"]]
    return ItemPort(port["Name"], helper or port["Name"], port["MinSize"], port["MaxSize"], tuple(types),
                    *((_xyz(offset["Rotation"]), _xyz(offset["Position"])) if offset else ()))


def _entries(dcb, loadout, items):
    if loadout is None:
        return []
    result = []
    for entry in loadout.get("entries", []):
        record = dcb.find_id(entry["entityClassReference"].record_id)
        if record is None and entry["entityClassName"]:
            record = find_entity(dcb, entry["entityClassName"])
        if record is None and not entry["entityClassName"]:
            continue  # an empty port
        item = record.name[len(ENTITY_PREFIX):] if record else entry["entityClassName"]
        if record and record.id not in items:
            components = _components(dcb, record)
            model = _model(dcb, components)
            attachable = _component(components, "SAttachableComponentParams")
            items[record.id] = (attachable["AttachDef"]["Type"] if attachable else "",
                                model.geometry if model else "", model.material if model else "")
        item_type, geometry, material = items[record.id] if record else ("", "", "")
        result.append(LoadoutEntry(entry["itemPortName"], item, item_type, geometry,
                                   tuple(_entries(dcb, entry["loadout"], items)), material))
    return result


def game_path(path):
    """Game-relative with forward slashes. A few records write paths from the SC root (Data/...),
    one .soc even data/data/... (the Carrack's captain's monitor)."""
    path = path.replace("\\", "/")
    while "//" in path:  # A container's Designer brushes: <container>//Brush/designer_N.cgf
        path = path.replace("//", "/")
    while path.lower().startswith("data/"):
        path = path[5:]
    return path


def _tint_entry(entry):
    return TintEntry(_srgb(entry["tintColor"]), _srgb(entry["specColor"]), entry["glossiness"] / 255)


def _srgb(color):
    return (color["r"] / 255, color["g"] / 255, color["b"] / 255)
