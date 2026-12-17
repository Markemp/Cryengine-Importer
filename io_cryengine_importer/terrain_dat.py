"""Reader for a CryEngine level's terrain.dat.

Headers: version 24 (MWO), 28 (Pandemic Express) and 29 (KCD2). The body is
only verified for version 24.

No bpy: the parser layer only turns bytes into plain data. The format is
written up in docs/level_import_plan.md, section 2.4.
"""

import math
import struct
from dataclasses import dataclass

HEADER_VERSIONS = (24, 28, 29)
BODY_VERSIONS = (24,)  # Versions whose tables and trees are verified
NAME_SIZE = 256
VEGETATION_ENTRY_SIZE = 336  # Name + 80 bytes of group parameters (not decoded)
TERRAIN_NODE_VERSION = 7
_TERRAIN_NODE = struct.Struct("<2h6f2f2i")  # version, holes, AABB, offset, range, nSize, nSurfaceTypes
_HEADER = struct.Struct("<4b5i2f")
_HEADER_FLOAT_UNIT = struct.Struct("<4b2if2i2f")  # Version 29 stores the unit size as a float


@dataclass(frozen=True)
class TerrainHeader:
    version: int
    flags: int
    flags2: int
    chunk_size: int        # Whole file, in bytes
    heightmap_size: int    # Units per side (4096)
    unit_size: float       # Metres per unit (MWO 2, KCD2 1.0)
    sector_size: int       # Metres per sector (64)
    sectors_per_side: int  # 128
    ocean_level: float


def read_header(data):
    """The 32-byte header at the start of terrain.dat."""
    if len(data) < _HEADER.size:
        raise ValueError(f"terrain.dat is {len(data)} bytes, shorter than its {_HEADER.size}-byte header")
    version = data[0]
    if version not in HEADER_VERSIONS:
        raise ValueError(f"terrain.dat version {version} is not supported (only {HEADER_VERSIONS})")
    layout = _HEADER_FLOAT_UNIT if version >= 29 else _HEADER
    (_, _, flags, flags2, chunk_size, heightmap_size, unit_size,
     sector_size, sectors_per_side, _z_ratio, ocean_level) = layout.unpack_from(data)
    return TerrainHeader(version, flags, flags2, chunk_size, heightmap_size, float(unit_size),
                         sector_size, sectors_per_side, ocean_level)


@dataclass(frozen=True)
class TerrainTables:
    vegetation: list  # .cgf paths, indexed by vegetation records
    brushes: list     # .cgf paths, indexed by brush records ("%level%/Brush/N.cgf" = inside level.pak)
    materials: list   # Material paths, indexed by brush records' material override
    end: int          # Offset of the terrain quadtree that follows


def read_tables(data):
    """The vegetation, brush and material name tables after the header."""
    version = read_header(data).version
    if version not in BODY_VERSIONS:
        raise ValueError(f"terrain.dat version {version} tables are not verified (only {BODY_VERSIONS})")
    offset = _HEADER.size
    tables = []
    for entry_size in (VEGETATION_ENTRY_SIZE, NAME_SIZE, NAME_SIZE):
        (count,) = _unpack("<i", data, offset)
        offset += 4
        if count < 0 or offset + count * entry_size > len(data):
            raise ValueError(f"terrain.dat table of {count} entries at {offset} runs past the end of the data")
        tables.append([_name(data, offset + i * entry_size) for i in range(count)])
        offset += count * entry_size
    return TerrainTables(*tables, end=offset)


def skip_terrain(data, offset, header):
    """Offset of the object octree: walks past the terrain quadtree starting at offset.
    The tree is stored pre-order with every node present, so its node count is fixed
    by its depth and it can be walked as a flat run of nodes."""
    depth = int(math.log2(header.sectors_per_side))
    node_count = (4 ** (depth + 1) - 1) // 3
    lod_errors = int(math.log2(header.sector_size / header.unit_size))
    for _ in range(node_count):
        version, _, *_, size, surface_types = _unpack(_TERRAIN_NODE.format, data, offset)
        if version != TERRAIN_NODE_VERSION:
            raise ValueError(f"terrain.dat quadtree node at {offset} has version {version}, expected {TERRAIN_NODE_VERSION}")
        offset += _TERRAIN_NODE.size + _pad4(size * size * 2) + lod_errors * 4 + _pad4(surface_types)
    if offset > len(data):
        raise ValueError(f"terrain.dat quadtree runs to {offset}, past the end of the data ({len(data)})")
    return offset


def _pad4(n):
    return (n + 3) & ~3


def _name(data, offset):
    return data[offset:offset + NAME_SIZE].split(b"\0", 1)[0].decode("latin1")


def _unpack(fmt, data, offset):
    try:
        return struct.unpack_from(fmt, data, offset)
    except struct.error as e:
        raise ValueError(f"terrain.dat ends inside a field at {offset}") from e
