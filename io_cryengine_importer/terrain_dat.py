"""Reader for a CryEngine level's terrain.dat.

Headers: version 24 (MWO), 25 (Crysis 3), 28 (Pandemic Express) and 29 (KCD2).
The body is only verified for versions 24 and 25 (every Crysis 3 level reads to its
last byte), and 29 (all three KCD2 maps do too; its models and plants are in hlods.py).

No bpy: the parser layer only turns bytes into plain data. The format is
written up in docs/level_import_plan.md, section 2.4.
"""

import math
import struct
from dataclasses import dataclass

HEADER_VERSIONS = (24, 25, 28, 29)
NAME_SIZE = 256
_TERRAIN_NODE = struct.Struct("<2h6f2f2i")  # version, holes, AABB, offset, range, nSize, nSurfaceTypes
_OBJECT_NODE = struct.Struct("<2h6fi")  # version, child mask, AABB, object block size
_RECORD_HEAD = struct.Struct("<i6fH2xIH2x")  # type, world AABB, layer, render flags, object index
# Record types are CryEngine's EERType
BRUSH, VEGETATION, VOXEL, DECAL, WATER, ROAD, CLOUD, LIGHT_SHAPE, MERGED_MESH = 1, 2, 5, 7, 9, 11, 12, 22, 23


@dataclass(frozen=True)
class _Layout:
    vegetation_entry: int  # Name + group parameters (not decoded)
    terrain_node: int      # Quadtree node version
    object_node: int       # Octree node version
    fields: int            # Where a record's own fields start, after the common head
    sizes: dict            # Fixed record sizes by type
    counted: dict          # Types holding a count, 24 bytes, then that many items: item size by type
    water: tuple           # Head size and the offsets of its two vertex counts (12 bytes each)
    packed: bool = True    # Height samples are height << 4 | surface index; else whole 16-bit heights
    wide: bool = False     # Samples are 32-bit (height << 20 | surface index), the node's range the height step
    baked_roads: bool = False  # A road also holds its finished mesh


_LAYOUTS = {
    24: _Layout(336, 7, 4, 44, {BRUSH: 104, VEGETATION: 64, DECAL: 120, CLOUD: 72}, {ROAD: 12}, (124, 108, 120)),
    25: _Layout(352, 6, 5, 40, {BRUSH: 100, VEGETATION: 60, VOXEL: 32, DECAL: 116, LIGHT_SHAPE: 92},
                {ROAD: 12, MERGED_MESH: 8}, (144, 124, 136), packed=False),
    29: _Layout(360, 8, 8, 44, {DECAL: 120}, {MERGED_MESH: 12}, (220, 128, 140), wide=True, baked_roads=True),
}
BODY_VERSIONS = tuple(_LAYOUTS)  # Versions whose tables and terrain are verified


def _layout(version, what):
    if version not in _LAYOUTS:
        raise ValueError(f"terrain.dat version {version} {what} are not verified (only {BODY_VERSIONS})")
    return _LAYOUTS[version]
_HEADER = struct.Struct("<4b5i2f")
_BAKED_ROAD = struct.Struct("<4f24x3i4xihhi")  # A baked road's fields: along, whole, a box, vertices, indices, tangents, points, priority, material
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
    layout = _layout(read_header(data).version, "tables")
    offset = _HEADER.size
    tables = []
    for entry_size in (layout.vegetation_entry, NAME_SIZE, NAME_SIZE):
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
    packed: bool = True   # False (Crysis 3, v25): samples are whole heights, offset + sample * range; 15 still a hole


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
    layout = _layout(header.version, "quadtrees")
    node_version = layout.terrain_node
    depth = int(math.log2(header.sectors_per_side))
    node_count = (4 ** (depth + 1) - 1) // 3
    lod_errors = int(math.log2(header.sector_size / header.unit_size))
    sample_bytes = 4 if layout.wide else 2
    for _ in range(node_count):
        version, _, *bounds, height_offset, height_range, size, surface_types = _unpack(_TERRAIN_NODE.format, data, offset)
        if version != node_version:
            raise ValueError(f"terrain.dat quadtree node at {offset} has version {version}, expected {node_version}")
        samples = offset + _TERRAIN_NODE.size
        surfaces = samples + _pad4(size * size * sample_bytes) + lod_errors * 4
        if leaves is not None and size:
            if surfaces + surface_types > len(data):
                raise ValueError(f"terrain.dat quadtree node at {offset} runs past the end of the data")
            heights = bytes(data[samples:samples + size * size * sample_bytes])
            if layout.wide:
                heights, height_range = _narrow(heights), height_range * 4095 / 65535
            leaves.append(TerrainLeaf(tuple(bounds), height_offset, height_range, size, heights,
                                      tuple(data[surfaces:surfaces + surface_types]), layout.packed))
        offset = surfaces + _pad4(surface_types)
    if offset > len(data):
        raise ValueError(f"terrain.dat quadtree runs to {offset}, past the end of the data ({len(data)})")
    return offset


_LOW4, _HIGH4 = bytes(b & 0x0F for b in range(256)), bytes(b & 0xF0 for b in range(256))


def _narrow(samples):
    """32-bit samples (height << 20 | surface index) as MWO's 16-bit ones (height << 4 | surface index)."""
    low = int.from_bytes(samples[0::4].translate(_LOW4), "little") | int.from_bytes(samples[2::4].translate(_HIGH4), "little")
    result = bytearray(len(samples) // 2)
    result[0::2] = low.to_bytes(len(samples) // 4, "little")
    result[1::2] = samples[3::4]
    return bytes(result)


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


RIVER = 3                             # A water volume's type (2 a lake), its low 16 bits
NOT_SUNLIT = 1 << 17                  # Bit 16 only says there is no fog for a camera underneath


@dataclass(frozen=True)
class WaterRecord:
    river: bool      # points are a river piece's four corners (0-1 one end, 2-3 the other), else a lake's outline
    layer: int
    bounds: tuple
    material: int    # Into TerrainTables.materials
    colour: tuple    # Linear; what the water fades to with depth
    density: float   # How murky: 2 ** -(density * metres) of what lies behind is seen
    sunlit: bool     # Its colour takes the sun's
    points: tuple    # (x, y, z), on the surface


ONTO_OBJECTS = 2  # A decal's projection type onto terrain and models (0 a flat card); most are projected by a flag


@dataclass(frozen=True)
class RoadRecord:
    """A piece of a road (a painted line, a patch, a track...), laid on the terrain whatever its points' heights."""
    layer: int
    bounds: tuple
    material: int    # Into TerrainTables.materials
    priority: int    # The higher is drawn over the lower
    along: tuple     # The texture's coordinate along the road at the piece's start and end
    whole: tuple     # and at the whole road's
    points: tuple    # (x, y, z), two by two across it


@dataclass(frozen=True)
class DecalRecord:
    layer: int
    bounds: tuple
    material: int    # Into TerrainTables.materials
    priority: int    # The higher is drawn over the lower
    projected: bool  # Onto whatever lies in its box, else a flat card
    position: tuple  # Its middle
    axes: tuple      # Its right, up and front half sizes as a 3x3 matrix's columns, by rows


def read_objects(data, offset, version=24):
    """Brush, vegetation, water volume, road and decal records from the object octree at offset, in file order.
    Clouds, light shapes, voxels and merged meshes are skipped."""
    records = []
    _read_object_node(data, offset, records, _layout(version, "octrees"))
    return records


def _read_object_node(data, offset, records, layout):
    """Reads one octree node and its children; returns the offset after them."""
    version, child_mask, *_, block_size = _unpack(_OBJECT_NODE.format, data, offset)
    if version != layout.object_node:
        raise ValueError(f"terrain.dat object node at {offset} has version {version}, expected {layout.object_node}")
    position = offset + _OBJECT_NODE.size
    end = position + block_size
    if end > len(data):
        raise ValueError(f"terrain.dat object node at {offset} runs past the end of the data")
    while position < end:
        size = _record_size(data, position, layout)
        if position + size > end:
            raise ValueError(f"terrain.dat object record at {position} runs past its node's end ({end})")
        record = _read_record(data, position, layout)
        if record is not None:
            records.append(record)
        position += size
    for bit in range(8):
        if child_mask & (1 << bit):
            end = _read_object_node(data, end, records, layout)
    return end


def _record_size(data, offset, layout):
    (kind,) = _unpack("<i", data, offset)
    if kind in layout.sizes:
        return layout.sizes[kind]
    count = lambda at: _unpack("<i", data, offset + at)[0]
    if kind == WATER:
        head, first, second = layout.water
        return head + 12 * (count(first) + count(second))
    if kind == ROAD and layout.baked_roads:
        return _baked_road_points(data, offset, layout) - offset + 12 * _unpack(_BAKED_ROAD.format, data, offset + layout.fields)[7]
    if kind in layout.counted:  # A road's vertices; a merged mesh's int pairs (after a box)
        return layout.fields + 28 + layout.counted[kind] * count(layout.fields)
    raise ValueError(f"terrain.dat object record at {offset} has unknown type {kind}")


def _baked_road_points(data, offset, layout):
    """Where its points start: after 28 bytes a vertex of its mesh and 2 an index."""
    vertices, indices = _unpack(_BAKED_ROAD.format, data, offset + layout.fields)[4:6]
    return offset + layout.fields + _BAKED_ROAD.size + _pad4(28 * vertices + 2 * indices)


def _read_record(data, offset, layout):
    kind, *bounds, layer, _flags, index = _RECORD_HEAD.unpack_from(data, offset)
    fields = offset + layout.fields
    if kind == BRUSH:
        matrix = struct.unpack_from("<12f", data, fields)
        (material,) = struct.unpack_from("<i", data, fields + 52)
        return BrushRecord(index, layer, tuple(bounds), matrix, material)
    if kind == VEGETATION:
        x, y, z, scale, _brightness, angle = struct.unpack_from("<4f2B", data, fields)
        return VegetationRecord(index, layer, tuple(bounds), (x, y, z), scale, angle)
    if kind == WATER:
        return _read_water(data, offset, layer, tuple(bounds), layout)
    if kind == DECAL:
        projection, deferred, *position = struct.unpack_from("<HBx3f", data, fields)
        *axes, radius, material, priority = struct.unpack_from("<9ffiB", data, fields + 28)
        return DecalRecord(layer, tuple(bounds), material, priority, bool(deferred) or projection == ONTO_OBJECTS,
                           tuple(position), tuple(a * radius for a in axes))
    if kind == ROAD:
        if layout.baked_roads:
            *along, whole_start, whole_end, _, _, _, count, priority, _, material = _BAKED_ROAD.unpack_from(data, fields)
            first = _baked_road_points(data, offset, layout)
        else:
            count, priority, _, material, *along, whole_start, whole_end = struct.unpack_from("<ihhi4f", data, fields)
            first = fields + 28
        points = tuple(struct.iter_unpack("<3f", data[first:first + 12 * count]))
        return (RoadRecord(layer, tuple(bounds), material, priority, tuple(along), (whole_start, whole_end), points)
                if count >= 4 else None)
    return None


def _read_water(data, offset, layer, bounds, layout):
    """Its points are brought straight up or down onto its plane, as the engine does. None for what
    the engine doesn't draw either: no area, or a surface standing upright."""
    head, first, _ = layout.water
    kind, _, material, density, *colour, nx, ny, nz, d = struct.unpack_from("<IQi8f", data, offset + layout.fields)
    (count,) = struct.unpack_from("<i", data, offset + first)
    river = kind & 0xFFFF == RIVER
    if nz <= 1e-4 or (count != 4 if river else count < 3):
        return None
    points = tuple((x, y, -(d + nx * x + ny * y) / nz)
                   for x, y, _ in struct.iter_unpack("<3f", data[offset + head:offset + head + 12 * count]))
    return WaterRecord(river, layer, bounds, material, tuple(colour), density, not kind & NOT_SUNLIT, points)


def _pad4(n):
    return (n + 3) & ~3


def _name(data, offset):
    return data[offset:offset + NAME_SIZE].split(b"\0", 1)[0].decode("latin1")


def _unpack(fmt, data, offset):
    try:
        return struct.unpack_from(fmt, data, offset)
    except struct.error as e:
        raise ValueError(f"terrain.dat ends inside a field at {offset}") from e
