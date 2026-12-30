"""Star Citizen object containers (.socpak): zips of .soc files (the placed content) and an
.xml (layers, tags, item ports). No bpy."""

import math
import os
import re
import struct
import zipfile
import zlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from .CryXmlB.CryXmlReader import CryXmlSerializer
from .placements import multiply, trs_matrix
from .sc_entities import game_path

LOCAL_HEADER_SIZE = 30
INCLUDED_OBJECTS = 0x10
ENTITIES = 0x4
NAME_SLOT = 256
BRUSH, DECAL = 1, 16
# A record's fixed part; a brush's is followed by a tail of varying, undecoded length.
RECORD_CORE = {BRUSH: 176, DECAL: 136}
LIMIT = 1e7  # metres; anything larger is not a placement


MESH_SUFFIXES = (".cgf", ".cgfm", ".cga", ".cgam")


def read_socpak(path, suffixes=(".soc", ".xml")):
    """{name: bytes} for the files in the .socpak whose names end with one of suffixes.
    Entries are read straight from their local headers: the game writes those names with
    backslashes, which zipfile refuses as not matching the central directory."""
    files = {}
    with zipfile.ZipFile(path) as z, open(path, "rb") as f:
        for info in z.infolist():
            if not info.filename.lower().endswith(suffixes):
                continue
            f.seek(info.header_offset)
            name_length, extra_length = struct.unpack("<HH", f.read(LOCAL_HEADER_SIZE)[26:30])
            f.seek(info.header_offset + LOCAL_HEADER_SIZE + name_length + extra_length)
            data = f.read(info.compress_size)
            files[info.filename] = zlib.decompress(data, -15) if info.compress_type == zipfile.ZIP_DEFLATED else data
    return files


def extract_meshes(path):
    """Write the meshes stored in the .socpak (its Designer brushes, <stem>/brush/designer_N.cgf)
    beside it, where the converter can reach them, as levels do with theirs. Files already
    there are left alone; entries reaching outside its folder are not written. Returns the
    paths written."""
    folder = os.path.realpath(os.path.dirname(path))
    written = []
    for name, data in read_socpak(path, MESH_SUFFIXES).items():
        target = os.path.realpath(os.path.join(folder, name.replace("\\", "/")))
        if not target.startswith(folder + os.sep) or os.path.exists(target):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(data)
        written.append(target)
    return written


@dataclass(frozen=True)
class Brush:
    """A model placed in a container: game path and 3x4 matrix (rows of rotation/scale, translation last)."""
    model: str
    matrix: tuple


@dataclass(frozen=True)
class SocDecal:
    """An image projected onto whatever lies in its box: its .mtl's game path (no extension), its middle, its right,
    up and front half sizes as a 3x3 matrix's columns (by rows), and its priority (the higher is drawn over the lower)."""
    material: str
    position: tuple
    axes: tuple
    priority: int


@dataclass(frozen=True)
class SocEntity:
    """An entity placed in a container: its class (DataForge EntityClassDefinition id), its own
    model if it names one (a GeomEntity), its Material override, and its 3x4 matrix."""
    name: str
    entity_class: str
    class_id: str
    geometry: str
    material: str
    matrix: tuple


@dataclass(frozen=True)
class LightState:
    """One of a light's states: intensity, colour, and its colour temperature (K) if it uses that instead."""
    intensity: float
    color: tuple
    temperature: float


@dataclass(frozen=True)
class SocLight:
    """A light placed in a container: kind (Omni, SoftOmni, Projector, Planar), 3x4 matrix, whether
    it's on, range, bulb radius, plane size (Planar), cone (Projector) and the share of it that fades out
    (softness), whether it casts shadows, and its default and emergency states."""
    name: str
    kind: str
    matrix: tuple
    active: bool
    radius: float
    bulb_radius: float
    width: float
    height: float
    fov: float
    softness: float
    shadows: bool
    default: LightState
    emergency: LightState


@dataclass(frozen=True)
class SocChild:
    """A container placed inside another: its .socpak (game path) and 3x4 matrix in its parent."""
    file: str
    matrix: tuple


def container_children(xml):
    """The child containers a container's own .xml (bytes, CryXmlB or text) places. Children
    naming no .socpak (a planet's procedural locations) are left out."""
    root = CryXmlSerializer().read_bytes(xml)
    root = root.getroot() if hasattr(root, "getroot") else root
    return [SocChild(game_path(c.get("name", "")), trs_matrix(_floats(c.get("pos")), _floats(c.get("rot")), None))
            for c in root.findall("ChildObjectContainers/Child") if c.get("name")]


def soc_objects(data):
    """(brushes, decals) in a .soc's IncludedObjects chunk. Brushes carry a tail whose
    length varies and isn't decoded, so after each record the walk moves on to the next valid one."""
    chunk = _chunk(data, INCLUDED_OBJECTS)
    return _included_objects(data, chunk[0]) if chunk else ([], [])


def soc_entities(data):
    """The entities a .soc places (its CryXmlB entity chunk), in file order. Only the top level
    counts: entities nested deeper are an area's references to them by id."""
    return [_entity(e) for e in _entity_elements(data)]


def soc_lights(data):
    """The lights a .soc places: standalone Light entities, and the lights baked into LightGroups
    (placed relative to their group). Lights dark in both their default and emergency states are left out."""
    lights = []
    for e in _entity_elements(data):
        if e.get("EntityClass") == "Light":
            found = [(e.get("Name", ""), _entity_matrix(e), e.find("PropertiesDataCore/EntityComponentLight"))]
        elif e.get("EntityClass") == "LightGroup":
            group = _entity_matrix(e)
            found = [(f'{e.get("Name", "")}_{i}', multiply(group, _relative(light)), light.find("EntityComponentLight"))
                     for i, light in enumerate(e.findall("EntityComponentLightGroup/BakedInLights/Light"), 1)]
        else:
            continue
        lights += [light for light in (_light(*f) for f in found if f[2] is not None)
                   if light.default.intensity > 0 or light.emergency.intensity > 0]
    return lights


def _entity_elements(data):
    """The top-level <Entity> elements of a .soc's entity chunk."""
    chunk = _chunk(data, ENTITIES)
    if chunk is None:
        return []
    offset, size = chunk
    root = CryXmlSerializer().read_bytes(data[offset:offset + size])
    root = root.getroot() if hasattr(root, "getroot") else root
    return [e for e in root if e.tag == "Entity"]


def _entity_matrix(e):
    return trs_matrix(_floats(e.get("Pos")), _floats(e.get("Rotate")), _floats(e.get("Scale")))


def _relative(light):
    xform = light.find("RelativeXForm")
    return trs_matrix(_floats(xform.get("translation")), _floats(xform.get("rotation")), None) if xform is not None \
        else trs_matrix(None, None, None)


def _light(name, matrix, params):
    size = params.find("sizeParams")
    projector = params.find("projectorParams")
    shadows = params.find("shadowParams")
    use_temperature = params.get("useTemperature") == "1"

    def state(tag):
        # SC 5.0 writes a dark state bare (<emergencyState intensity="0"/>) and may leave one out
        s = params.find(tag)
        s = s if s is not None else ET.Element(tag)
        color = s.find("color")
        color = color if color is not None else ET.Element("color")
        return LightState(float(s.get("intensity", 0)), tuple(float(color.get(c, 1)) for c in "rgb"),
                          float(s.get("temperature", 6600)) if use_temperature else None)

    def number(element, key, default):
        return float(element.get(key, default)) if element is not None else default

    return SocLight(name, params.get("lightType", "Omni"), matrix, params.get("active") == "1",
                    number(size, "lightRadius", 1.0), number(size, "bulbRadius", 0.01), number(size, "planeWidth", 1.0),
                    number(size, "planeHeight", 1.0), number(projector, "FOV", 90.0),
                    _softness(projector.get("texture", "") if projector is not None else ""),
                    shadows is not None and shadows.get("shadowCasting") == "1",
                    state("defaultState"), state("emergencyState"))


def _softness(texture):
    """The share of a projector's cone its texture fades out: spot_075, rect_full_050 say it (0.75, 0.5);
    the others (IES profiles, soft-edged shapes, grates) fade out well before the edge."""
    match = re.search(r"_(\d{3})\.(?:dds|tif)$", texture.lower())
    return min(int(match.group(1)) / 100, 1.0) if match else 1.0


def _chunk(data, wanted):
    """(offset, size) of the first chunk of that type, or None."""
    count, table = struct.unpack_from("<II", data, 8)
    for i in range(count):
        kind, _, _, size, offset = struct.unpack_from("<HHIII", data, table + i * 16)
        if kind == wanted:
            return offset, size
    return None


def _entity(e):
    geometry = material = ""
    resource = e.find("PropertiesDataCore/EntityGeometryResource")
    if resource is not None:
        for node in resource.iter():
            if node.get("__type") == "GlobalResourceGeometry":
                geometry = node.get("path", "")
            elif node.get("__type") == "GlobalResourceMaterial":
                material = node.get("path", "")
    return SocEntity(e.get("Name", ""), e.get("EntityClass", ""), e.get("EntityClassGUID", ""), game_path(geometry),
                     e.get("Material") or material, _entity_matrix(e))


def _floats(text):
    return tuple(float(v) for v in text.split(",")) if text else None


def _names(data, at, count):
    return [data[at + i * NAME_SLOT:at + (i + 1) * NAME_SLOT].split(b"\0")[0].decode("utf-8", "replace")
            for i in range(count)]


def _included_objects(data, at):
    model_count, = struct.unpack_from("<I", data, at + 4)
    models = _names(data, at + 8, model_count)
    at += 8 + model_count * NAME_SLOT
    materials, palettes = struct.unpack_from("<HH", data, at)
    decal_materials = _names(data, at + 4, materials)
    at += 4 + (materials + palettes) * NAME_SLOT + 28  # material and tint palette names, then 7 unknown words
    length, = struct.unpack_from("<I", data, at)
    at += 4
    end = at + length
    brushes, decals = [], []
    while at < end:
        found = _record(data, at, end, model_count)
        if found is None:
            at += 4
            continue
        kind, index, placed = found
        if kind == BRUSH:
            brushes.append(Brush(game_path(models[index]), placed))
        elif index < materials:
            decals.append(SocDecal(game_path(decal_materials[index]), *placed))
        at += RECORD_CORE[kind]
    return brushes, decals


def _sane(values):
    return all(math.isfinite(v) and abs(v) < LIMIT for v in values)


def _record(data, at, end, model_count):
    """(kind, model index, matrix), or (kind, material index, (position, axes, priority)) for a decal, if a
    plausible record starts here, else None."""
    if at + 4 > end:
        return None
    kind, = struct.unpack_from("<I", data, at)
    if kind not in RECORD_CORE or at + RECORD_CORE[kind] > end:
        return None
    box = struct.unpack_from("<6d", data, at + 4)
    if not _sane(box) or not any(box) or any(box[i] > box[i + 3] for i in range(3)):
        return None
    if kind == BRUSH:
        index, = struct.unpack_from("<H", data, at + 60)
        if index >= model_count:
            return None
        matrix = struct.unpack_from("<12d", data, at + 64)
        if not _sane(matrix):
            return None
        axes = [math.sqrt(matrix[i] ** 2 + matrix[4 + i] ** 2 + matrix[8 + i] ** 2) for i in range(3)]
        if not all(1e-4 < a < 1e4 for a in axes):
            return None
        return kind, index, matrix
    values = struct.unpack_from("<8d", data, at + 64)
    if not _sane(values):
        return None
    x, y, z, w, *position, radius = values
    if abs(math.sqrt(x * x + y * y + z * z + w * w) - 1) > 1e-3 or not 1e-4 < radius < 1e4:
        return None
    index, _, depth, priority = struct.unpack_from("<HBBI", data, at + 128)
    turned = trs_matrix(None, (w, x, y, z), None)
    # The depth byte spans 0.01 to 1 (23, 48, 74, 100 and 126, the usual ones, are 0.1 to 0.5) of the radius
    halves = radius, radius, radius * (0.01 + 0.99 * depth / 255)
    return kind, index, (tuple(position), tuple(turned[4 * row + column] * halves[column] for row in range(3) for column in range(3)), priority)
