"""Crysis 3's and KCD2's ground cover: grass, flowers and small plants the editor merged into
levels' terrain/merged_meshes_sectors/sector_<i>_<j>_<k>.dat (no bpy).

Each file is a 16 m cube of the level holding blocks: magic, i, j, k, a vegetation
type (a row of terrain.dat's vegetation table), a count, then that many instances of
four 32-bit words, each used for 16 bits: x, y, z within the cube (0-65535) and
angle << 8 | scale. Scale is the byte / 64, CryEngine's vegetation factor (types with
no size variation never go below 64); the angle byte turns about z as terrain.dat's
vegetation does. Read off Fields: its grass sits a median 2 cm from the terrain.
Instances come out as flat float arrays, not placements: Fields has 1.7 million.

KCD2's (up to 18 million a level) are in terrain.pak, their blocks headed by a magic of their
own and a hash of the plant group's GUID (leveldata.xml's), instances 12 bytes: x, y, z, scale
and a quaternion x, y, z, w of signed bytes. Read off all three maps: every hash is a group's."""

from array import array
import math
import struct
import uuid

import numpy as np

MAGIC = 0xCAFEBAB4
SECTOR_SIZE = 16.0  # Metres per side of a sector cube
FOLDER = "terrain/merged_meshes_sectors/"
GROUP_MAGIC = 0xCAFEBAB6
_PLANT = np.dtype([("place", "<u2", 3), ("scale", "u1"), ("turn", "i1", 4), ("unused", "u1")])
_HEAD = struct.Struct("<I3i2I")
_STEP = SECTOR_SIZE / 65535
_TURNS = [(math.cos(a / 255 * 2 * math.pi), math.sin(a / 255 * 2 * math.pi)) for a in range(256)]


def read_sectors(sectors, square=None):
    """{vegetation index: (positions, matrices)} from the sector files' bytes: positions
    xyz per instance, matrices 16 floats each (column-major world). Only instances in
    square (min x, min y, max x, max y) when given. ValueError if a file isn't a sector."""
    types = {}
    for data in sectors:
        offset = 0
        while offset < len(data):
            if offset + _HEAD.size > len(data):
                raise ValueError(f"merged mesh sector ends inside a block header at {offset}")
            magic, i, j, k, index, count = _HEAD.unpack_from(data, offset)
            offset += _HEAD.size
            if magic != MAGIC or offset + 16 * count > len(data):
                raise ValueError(f"not a merged mesh sector block at {offset - _HEAD.size}")
            positions, matrices = types.setdefault(index, (array("f"), array("f")))
            x0, y0, z0 = i * SECTOR_SIZE, j * SECTOR_SIZE, k * SECTOR_SIZE
            for px, py, pz, packed in struct.iter_unpack("<4I", data[offset:offset + 16 * count]):
                x, y, z = x0 + px * _STEP, y0 + py * _STEP, z0 + pz * _STEP
                if square and not (square[0] <= x <= square[2] and square[1] <= y <= square[3]):
                    continue
                scale = (packed & 255) / 64
                cos, sin = _TURNS[packed >> 8 & 255]
                positions.extend((x, y, z))
                matrices.extend((cos * scale, sin * scale, 0, 0, -sin * scale, cos * scale, 0, 0,
                                 0, 0, scale, 0, x, y, z, 1))
            offset += 16 * count
    return types


def sector_wanted(name, square):
    """Whether a pak entry (lower case) is a sector file reaching into square (any if None)."""
    if not name.startswith(FOLDER + "sector_"):
        return False
    x, y = (int(v) * SECTOR_SIZE for v in name[len(FOLDER):].split("_")[1:3])
    return square is None or (x <= square[2] and x + SECTOR_SIZE >= square[0] and y <= square[3] and y + SECTOR_SIZE >= square[1])


def group_hash(guid):
    """KCD2's name for a plant group: the low half of its GUID's two halves, each hashed (FNV-1a), xored."""
    data, result = uuid.UUID(guid).bytes_le, 0
    for half in (data[:8], data[8:]):
        value = 0xCBF29CE484222325
        for byte in half:
            value = (value ^ byte) * 0x100000001B3 & 0xFFFFFFFFFFFFFFFF
        result ^= value
    return result & 0xFFFFFFFF


def read_groups(sectors, models, area=None):
    """({model: (positions, matrices)} as read_sectors', how many plants are of no known group) from
    KCD2's sector files' bytes, only those in area (regions.Area) when given. models: {group GUID: model path}. ValueError if a file isn't a sector."""
    model_of = {group_hash(guid): model for guid, model in models.items()}
    found, unlisted = {}, 0
    for data in sectors:
        offset = 0
        while offset < len(data):
            magic, i, j, k, group, count = _HEAD.unpack_from(data, offset) if offset + _HEAD.size <= len(data) else (0,) * 6
            offset += _HEAD.size
            if magic != GROUP_MAGIC or offset + _PLANT.itemsize * count > len(data):
                raise ValueError(f"not a KCD2 merged mesh sector block at {offset - _HEAD.size}")
            plants = np.frombuffer(data, _PLANT, count, offset)
            offset += _PLANT.itemsize * count
            if group not in model_of:
                unlisted += count
                continue
            places = (plants["place"] * _STEP + np.array((i, j, k)) * SECTOR_SIZE).astype(np.float32)
            if area is not None:
                inside = area.holds(places[:, 0], places[:, 1])
                plants, places = plants[inside], places[inside]
            if len(plants):
                found.setdefault(model_of[group], []).append((places, plants))
    return {model: _placed(*(np.concatenate(part) for part in zip(*parts))) for model, parts in found.items()}, unlisted


def _placed(places, plants):
    turn = plants["turn"].astype(np.float32)
    x, y, z, w = (turn / np.maximum(np.linalg.norm(turn, axis=1, keepdims=True), 1e-9)).T
    scale = plants["scale"].astype(np.float32) / 64
    matrices = np.zeros((len(places), 16), np.float32)
    for column, axis in enumerate(((1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y)),
                                   (2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x)),
                                   (2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)))):
        for row, value in enumerate(axis):
            matrices[:, column * 4 + row] = value * scale
    matrices[:, 12:15], matrices[:, 15] = places, 1
    return places.ravel(), matrices.ravel()
