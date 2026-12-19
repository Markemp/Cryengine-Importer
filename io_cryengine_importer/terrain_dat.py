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
OBJECT_NODE_VERSION = 4
_OBJECT_NODE = struct.Struct("<2h6fi")  # version, child mask, AABB, object block size
_RECORD_HEAD = struct.Struct("<i6fH2xI H2xi")  # type, world AABB, layer, render flags, object index
BRUSH, VEGETATION, DECAL, WATER, ROAD, CLOUD = 1, 2, 7, 9, 11, 12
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


@dataclass(frozen=True)
class TerrainLeaf:
    """A quadtree node that stores heights: one 64 m sector."""
    bounds: tuple         # World AABB: min xyz, max xyz; the samples span its xy exactly
    offset: float         # Height of sample value 0
    range: float          # Sector height range / 65535, which fixes the sample step
    size: int             # Samples per side (2, 3, 5, 9, 17 or 33)
    samples: bytes        # size * size little-endian uint16, [x][y] (x slow): height << 4 | surface index
    surface_types: tuple  # Surface type ids the samples' low 4 bits index; 15 = hole


def skip_terrain(data, offset, header):
    """Offset of the object octree: walks past the terrain quadtree starting at offset."""
    return _walk_terrain(data, offset, header, None)


def read_leaves(data, offset, header):
    """The terrain quadtree's leaves (nodes with height samples), in file order."""
    leaves = []
    _walk_terrain(data, offset, header, leaves)
    return leaves


def _walk_terrain(data, offset, header, leaves):
    """Walk the quadtree from offset; append its leaves to leaves (unless None) and
    return the offset after it. The tree is stored pre-order with every node present,
    so its node count is fixed by its depth and it can be walked as a flat run."""
    depth = int(math.log2(header.sectors_per_side))
    node_count = (4 ** (depth + 1) - 1) // 3
    lod_errors = int(math.log2(header.sector_size / header.unit_size))
    for _ in range(node_count):
        version, _, *bounds, height_offset, height_range, size, surface_types = _unpack(_TERRAIN_NODE.format, data, offset)
        if version != TERRAIN_NODE_VERSION:
            raise ValueError(f"terrain.dat quadtree node at {offset} has version {version}, expected {TERRAIN_NODE_VERSION}")
        samples = offset + _TERRAIN_NODE.size
        surfaces = samples + _pad4(size * size * 2) + lod_errors * 4
        if leaves is not None and size:
            if surfaces + surface_types > len(data):
                raise ValueError(f"terrain.dat quadtree node at {offset} runs past the end of the data")
            leaves.append(TerrainLeaf(tuple(bounds), height_offset, height_range, size,
                                      bytes(data[samples:samples + size * size * 2]),
                                      tuple(data[surfaces:surfaces + surface_types])))
        offset = surfaces + _pad4(surface_types)
    if offset > len(data):
        raise ValueError(f"terrain.dat quadtree runs to {offset}, past the end of the data ({len(data)})")
    return offset


@dataclass(frozen=True)
class BrushRecord:
    index: int       # Into TerrainTables.brushes
    layer: int       # Layer Id in leveldata.xml
    bounds: tuple    # World AABB: min xyz, max xyz
    matrix: tuple    # 3x4 world matrix, row-major, translation in the 4th column
    material: int    # Into TerrainTables.materials; -1 = the mesh's own


@dataclass(frozen=True)
class VegetationRecord:
    index: int       # Into TerrainTables.vegetation
    layer: int
    bounds: tuple
    position: tuple
    scale: float     # Uniform
    angle: int       # Raw byte; rotation about Z, assumed angle / 255 * 360 degrees (not verified)


def read_objects(data, offset):
    """Brush and vegetation records from the object octree at offset, in file order.
    Decals, water volumes, roads and distance clouds are skipped."""
    records = []
    _read_object_node(data, offset, records)
    return records


def _read_object_node(data, offset, records):
    """Reads one octree node and its children; returns the offset after them."""
    version, child_mask, *_, block_size = _unpack(_OBJECT_NODE.format, data, offset)
    if version != OBJECT_NODE_VERSION:
        raise ValueError(f"terrain.dat object node at {offset} has version {version}, expected {OBJECT_NODE_VERSION}")
    position = offset + _OBJECT_NODE.size
    end = position + block_size
    if end > len(data):
        raise ValueError(f"terrain.dat object node at {offset} runs past the end of the data")
    while position < end:
        size = _record_size(data, position)
        if position + size > end:
            raise ValueError(f"terrain.dat object record at {position} runs past its node's end ({end})")
        record = _read_record(data, position)
        if record is not None:
            records.append(record)
        position += size
    for bit in range(8):
        if child_mask & (1 << bit):
            end = _read_object_node(data, end, records)
    return end


def _record_size(data, offset):
    (kind,) = _unpack("<i", data, offset)
    if kind == BRUSH:
        return 104
    if kind == VEGETATION:
        return 64
    if kind == DECAL:
        return 120
    if kind == CLOUD:
        return 72
    if kind == WATER:
        return 124 + 12 * (_unpack("<i", data, offset + 108)[0] + _unpack("<i", data, offset + 120)[0])
    if kind == ROAD:
        return 72 + 12 * _unpack("<i", data, offset + 44)[0]
    raise ValueError(f"terrain.dat object record at {offset} has unknown type {kind}")


def _read_record(data, offset):
    kind, *bounds, layer, _flags, index, _ = _RECORD_HEAD.unpack_from(data, offset)
    if kind == BRUSH:
        matrix = struct.unpack_from("<12f", data, offset + 44)
        (material,) = struct.unpack_from("<i", data, offset + 96)
        return BrushRecord(index, layer, tuple(bounds), matrix, material)
    if kind == VEGETATION:
        x, y, z, scale, _brightness, angle = struct.unpack_from("<4f2B", data, offset + 44)
        return VegetationRecord(index, layer, tuple(bounds), (x, y, z), scale, angle)
    return None


def _pad4(n):
    return (n + 3) & ~3


def _name(data, offset):
    return data[offset:offset + NAME_SIZE].split(b"\0", 1)[0].decode("latin1")


def _unpack(fmt, data, offset):
    try:
        return struct.unpack_from(fmt, data, offset)
    except struct.error as e:
        raise ValueError(f"terrain.dat ends inside a field at {offset}") from e
