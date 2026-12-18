"""Star Citizen object containers (.socpak): zips of .soc files (the placed content) and an
.xml (layers, tags, item ports). No bpy."""

import math
import struct
import zipfile
import zlib
from dataclasses import dataclass

from .CryXmlB.CryXmlReader import CryXmlSerializer
from .placements import trs_matrix
from .sc_entities import game_path

LOCAL_HEADER_SIZE = 30
INCLUDED_OBJECTS = 0x10
ENTITIES = 0x4
NAME_SLOT = 256
BRUSH, INSTANCE = 1, 16
# A record's fixed part; a tail of varying, undecoded length follows it.
RECORD_CORE = {BRUSH: 176, INSTANCE: 128}
LIMIT = 1e7  # metres; anything larger is not a placement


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


@dataclass(frozen=True)
class Brush:
    """A model placed in a container: game path and 3x4 matrix (rows of rotation/scale, translation last)."""
    model: str
    matrix: tuple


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


def soc_brushes(data):
    """The brushes and instances in a .soc's IncludedObjects chunk. Records carry a tail whose
    length varies and isn't decoded, so after each one the walk moves on to the next valid record."""
    chunk = _chunk(data, INCLUDED_OBJECTS)
    return _included_objects(data, chunk[0]) if chunk else []


def soc_entities(data):
    """The entities a .soc places (its CryXmlB entity chunk), in file order. Only the top level
    counts: entities nested deeper are an area's references to them by id."""
    chunk = _chunk(data, ENTITIES)
    if chunk is None:
        return []
    offset, size = chunk
    root = CryXmlSerializer().read_bytes(data[offset:offset + size])
    root = root.getroot() if hasattr(root, "getroot") else root
    return [_entity(e) for e in root if e.tag == "Entity"]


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
                     e.get("Material") or material,
                     trs_matrix(_floats(e.get("Pos")), _floats(e.get("Rotate")), _floats(e.get("Scale"))))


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
    at += 4 + (materials + palettes) * NAME_SLOT + 28  # material and tint palette names, then 7 unknown words
    length, = struct.unpack_from("<I", data, at)
    at += 4
    end = at + length
    brushes = []
    while at < end:
        found = _record(data, at, end, model_count)
        if found is None:
            at += 4
            continue
        kind, index, matrix = found
        brushes.append(Brush(game_path(models[index]), matrix))
        at += RECORD_CORE[kind]
    return brushes


def _sane(values):
    return all(math.isfinite(v) and abs(v) < LIMIT for v in values)


def _record(data, at, end, model_count):
    """(kind, model index, matrix) if a plausible record starts here, else None."""
    if at + 4 > end:
        return None
    kind, = struct.unpack_from("<I", data, at)
    if kind not in RECORD_CORE or at + RECORD_CORE[kind] > end:
        return None
    box = struct.unpack_from("<6d", data, at + 4)
    if not _sane(box) or not any(box) or any(box[i] > box[i + 3] for i in range(3)):
        return None
    index, = struct.unpack_from("<H", data, at + 60)
    if index >= model_count:
        return None
    if kind == BRUSH:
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
    x, y, z, w, px, py, pz, scale = values
    if abs(math.sqrt(x * x + y * y + z * z + w * w) - 1) > 1e-3 or not 1e-4 < scale < 1e4:
        return None
    return kind, index, _matrix(x, y, z, w, (px, py, pz), scale)


def _matrix(x, y, z, w, position, scale):
    """3x4 matrix from a unit quaternion (x, y, z, w), a position and a uniform scale."""
    s = scale
    return (s * (1 - 2 * (y * y + z * z)), s * 2 * (x * y - z * w), s * 2 * (x * z + y * w), position[0],
            s * 2 * (x * y + z * w), s * (1 - 2 * (x * x + z * z)), s * 2 * (y * z - x * w), position[1],
            s * 2 * (x * z - y * w), s * 2 * (y * z + x * w), s * (1 - 2 * (x * x + y * y)), position[2])
