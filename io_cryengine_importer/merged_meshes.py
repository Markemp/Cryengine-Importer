"""Crysis 3's ground cover: grass, flowers and small plants the editor merged into
levels' terrain/merged_meshes_sectors/sector_<i>_<j>_<k>.dat (no bpy).

Each file is a 16 m cube of the level holding blocks: magic, i, j, k, a vegetation
type (a row of terrain.dat's vegetation table), a count, then that many instances of
four 32-bit words, each used for 16 bits: x, y, z within the cube (0-65535) and
angle << 8 | scale. Scale is the byte / 64, CryEngine's vegetation factor (types with
no size variation never go below 64); the angle byte turns about z as terrain.dat's
vegetation does. Read off Fields: its grass sits a median 2 cm from the terrain.
Instances come out as flat float arrays, not placements: Fields has 1.7 million."""

from array import array
import math
import struct

MAGIC = 0xCAFEBAB4
SECTOR_SIZE = 16.0  # Metres per side of a sector cube
FOLDER = "terrain/merged_meshes_sectors/"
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
