"""Byte builders for synthetic terrain.dat files, shared by test_terrain_dat.py and the
Blender-side level tests. No bpy and no mocks, so Blender tests can import it."""
import struct

MATRIX = (1.0, 0.0, 0.0, 100.0, 0.0, 1.0, 0.0, 200.0, 0.0, 0.0, 1.0, 30.0)


BOX = (1.0, 2.0, 3.0, 4.0, 5.0, 6.0)


def header_bytes(version=24, chunk_size=12_200_000, ocean=16.0, sectors_per_side=128):
    """A 32-byte terrain.dat header as an MWO level writes it (unit size an int)."""
    return struct.pack("<4b5i2f", version, 0, 2, 0, chunk_size, 32 * sectors_per_side, 2, 64, sectors_per_side, 0.5, ocean)


def kcd2_header_bytes():
    """Version 29 (KCD2) stores the unit size as a float."""
    return struct.pack("<4b2if2i2f", 29, 0, 6, 1, 67_151_924, 2048, 1.0, 64, 32, 0.0038, 0.0)


def name_field(name, size=256, junk=b""):
    """A fixed-size NUL-terminated name, optionally with leftover bytes after the NUL."""
    raw = name.encode("latin1") + b"\0" + junk
    return raw + b"\0" * (size - len(raw))


def kcd2_terrain_bytes(leaf_samples, surface_types, step=0.05, bounds=(0, 0, 0, 64, 64, 10),
                       vegetation=("objects/tree.cgf",), brushes=("objects/rock.cgf",), materials=(), records=(), side=1):
    """A whole version 29 terrain.dat of one 64 m sector, or side (1 or 2) x side of the same (1 m units): 4-byte samples (height steps
    << 20 | surface index), 6 LOD errors, the height step where others keep the range."""
    size = round(len(leaf_samples) ** 0.5)
    node = struct.pack("<2h6f2f2i", 8, 0, *bounds, 2.0, step, size, len(surface_types))
    node += struct.pack(f"<{len(leaf_samples)}I", *(h << 20 | s for h, s in leaf_samples)) + b"\0" * 24
    node += surface_types + b"\0" * (-len(surface_types) % 4)
    if side == 2:
        at = lambda x, y: node[:4] + struct.pack("<6f", x, y, 0, x + 64, y + 64, 10) + node[28:]
        node = (struct.pack("<2h6f2f2i", 8, 0, 0, 0, 0, 128, 128, 10, 0, 0, 0, 0) + b"\0" * 24
                + b"".join(at(x, y) for x in (0, 64) for y in (0, 64)))
    data = struct.pack("<4b2if2i2f", 29, 0, 6, 1, 0, 64 * side, 1.0, 64, side, 0.0038, -1.0)
    data += tables_bytes(vegetation, brushes, materials, version=29) + node + octree_node(records, version=8)
    return data[:4] + struct.pack("<i", len(data)) + data[8:]


def tables_bytes(vegetation=(), brushes=(), materials=(), version=24):
    data = struct.pack("<i", len(vegetation))
    parameters = {25: 96, 29: 104}.get(version, 80)  # Group parameters after each vegetation name
    data += b"".join(name_field(n) + b"\x01" * parameters for n in vegetation)
    data += struct.pack("<i", len(brushes)) + b"".join(name_field(n) for n in brushes)
    data += struct.pack("<i", len(materials)) + b"".join(name_field(n) for n in materials)
    return data


def node_bytes(size=0, surface_types=b"", version=7, bounds=(0, 0, 0, 64, 64, 10), offset=1.0, height_range=5.0,
               samples=None):
    """One quadtree node: 44-byte header, size x size uint16 samples ([x][y], x slow)
    padded to 4 bytes, 5 LOD error floats, surface type ids padded to 4 bytes."""
    head = struct.pack("<2h6f2f2i", version, 0, *bounds, offset, height_range, size, len(surface_types))
    samples = struct.pack(f"<{size * size}H", *(range(size * size) if samples is None else samples))
    samples += b"\0" * (-len(samples) % 4)
    errors = struct.pack("<5f", 0.1, 0.2, 0.3, 0.4, 0.5)
    surfaces = surface_types + b"\0" * (-len(surface_types) % 4)
    return head + samples + errors + surfaces


def record_head(kind, index, layer=3, bounds=BOX, version=24):
    """The 44 bytes every object record starts with (40 in version 25, which drops the last int)."""
    head = struct.pack("<i6fHBBIHBBi", kind, *bounds, layer, 0, 0, 0x40, index, 100, 50, 0)
    return head[:40] if version == 25 else head


def brush_bytes(index, material=-1, matrix=MATRIX, bounds=BOX, layer=3, version=24):
    return record_head(1, index, layer, bounds, version) + struct.pack("<12f4i", *matrix, 0, material, 0, 0)[:60]


def vegetation_bytes(index, position=(10.0, 20.0, 5.0), scale=1.5, angle=64, bounds=BOX, layer=3, version=24):
    return record_head(2, index, layer, bounds, version) + struct.pack("<3ffBB2x", *position, scale, 200, angle)


def road_bytes(vertices=2, version=24):
    return road_piece_bytes([(3 * i, 3 * i + 1, 3 * i + 2) for i in range(vertices)], along=(0, 0), whole=(0, 0),
                            layer=3, bounds=BOX, version=version)


def road_piece_bytes(points, along=(0.0, 1.0), whole=(0.0, 1.0), priority=0, material=0, layer=1, bounds=None, version=24):
    """A piece of road: points two by two across it, along the texture's coordinate at its two ends
    and whole at the ends of the road it is a piece of."""
    if bounds is None:
        bounds = (*map(min, zip(*points)), *map(max, zip(*points)))
    if version == 29:  # With its baked mesh: 3 vertices and indices, padded, before its points
        body = struct.pack("<10f5i2hi", *along, *whole, *bounds, 3, 3, 3, 0, len(points), priority, 0, material)
        return record_head(11, 0, layer, bounds, version) + body + b"\x77" * 92 + b"".join(struct.pack("<3f", *p) for p in points)
    body = struct.pack("<ihhi4f", len(points), priority, 0, material, *along, *whole)
    return record_head(11, 0, layer, bounds, version) + body + b"".join(struct.pack("<3f", *p) for p in points)


def decal_bytes(position, radius, axes=(1, 0, 0, 0, 1, 0, 0, 0, 1), projected=True, kind=0, priority=16, material=0, layer=1, version=24):
    """A decal: axes are its right, up and front as a matrix's columns, by rows."""
    reach = max(sum(abs(v) for v in axes[i * 3:i * 3 + 3]) for i in range(3)) * radius
    bounds = (*(v - reach for v in position), *(v + reach for v in position))
    body = struct.pack("<HBB3f3f9ffiB", kind, projected, 0xCD, *position, *axes[2::3], *axes, radius, material, priority)
    return record_head(7, 0, layer, bounds, version) + body + b"\0" * (76 - len(body))


def water_bytes(n1=1, n2=2, version=24):
    if version == 25:  # Counts at +124 and +136 of a 144-byte head
        body = b"\0" * 84 + struct.pack("<i", n1) + b"\0" * 8 + struct.pack("<i", n2) + b"\0" * 4
    else:
        body = b"\0" * 64 + struct.pack("<i", n1) + b"\0" * 8 + struct.pack("<i", n2)
    return record_head(9, 0, version=version) + body + b"\0" * 12 * (n1 + n2)


def water_volume_bytes(points, height, river=False, layer=1, material=0, colour=(0.1, 0.2, 0.3), density=0.5, depth=10.0,
                       flags=0, version=24):
    """A lake's outline, or one four-cornered piece of a river, whose surface lies at height."""
    head = struct.pack("<IQi4f4f", (3 if river else 2) | flags, 77, material, density, *colour, 0.0, 0.0, 1.0, -height)
    if version == 25:
        head += struct.pack("<fi3f", 0.4, 0, 0.1, 0.1, 5.0)  # Shadowing and caustics
    contour = [] if river else points
    if version == 29:
        head += struct.pack("<9fi2fi", *(1.0,) * 9, len(points), depth, 2.0, len(contour)) + b"\0" * 76
    else:
        head += struct.pack("<4fi2fi", 0.0, 1.0, 1.0, 1.0, len(points), depth, 2.0, len(contour)) + b"\0" * (4 if version == 25 else 0)
    xs, ys = zip(*(p[:2] for p in points))
    bounds = (min(xs), min(ys), height - depth, max(xs), max(ys), height)
    return (record_head(9, 0, layer, bounds, version) + head
            + b"".join(struct.pack("<3f", *p) for p in (*points, *contour)))


def merged_mesh_bytes(pairs=2, version=25):
    """A count, a box and that many int pairs (KCD2: threes)."""
    return record_head(23, 0, version=version) + struct.pack("<i6f", pairs, *BOX) + b"\0" * (12 if version == 29 else 8) * pairs


def octree_node(records, children=0, version=4):
    block = b"".join(records)
    return struct.pack("<2h6fi", version, children, *BOX, len(block)) + block


def terrain_dat_bytes(vegetation=(), brushes=(), materials=(), records=(), terrain=None, ocean=16.0, sectors_per_side=1):
    """A whole version 24 terrain.dat: 64 m sectors (default one: a single quadtree node
    without samples; terrain gives the quadtree's bytes) and one octree node holding
    the records."""
    data = header_bytes(chunk_size=0, sectors_per_side=sectors_per_side, ocean=ocean)
    data += tables_bytes(vegetation, brushes, materials)
    data += (terrain or node_bytes()) + octree_node(records)
    return data[:4] + struct.pack("<i", len(data)) + data[8:]


def merged_sector_block(i, j, k, index, instances):
    """A Crysis 3 merged mesh sector block: header, then each instance (x, y, z within the
    16 m sector, 0-65535; scale and angle bytes)."""
    data = struct.pack("<I3i2I", 0xCAFEBAB4, i, j, k, index, len(instances))
    return data + b"".join(struct.pack("<4I", x, y, z, angle << 8 | scale) for x, y, z, scale, angle in instances)


def grass_block(i, j, k, group, plants):
    """A KCD2 merged mesh block: header with the plant group's hash, then each plant (x, y, z within the
    sector, scale byte, rotation as a quaternion x, y, z, w of signed bytes)."""
    return struct.pack("<I3i2I", 0xCAFEBAB6, i, j, k, group, len(plants)) + b"".join(
        struct.pack("<3HB4bx", x, y, z, scale, *turn) for x, y, z, scale, turn in plants)


def bc3_tile(quadrants, size=256):
    """A DXT5 tile whose quadrants [row half][column half] are plain RGB565 colours."""
    block = lambda colour: b"\xff\xff" + b"\0" * 6 + struct.pack("<2HI", colour, colour, 0)
    half = size // 8
    return b"".join(block(quadrants[row // half][column // half]) for row in range(size // 4) for column in range(size // 4))


def cover_bytes(index, tiles, multiplier=1.0, texture_format=24, size=256):
    """A cover.ctc: its header, a colour and a normal layer, the tile index (the quadtree in
    pre-order: a node with a tile is followed by its four children, -1 is one without), then each tile's colours and normals."""
    size_bytes = size * size // (2 if texture_format == 22 else 1)
    layer = struct.pack("<2H2I", size, 155, texture_format, size_bytes)
    data = b"CRY\0" + struct.pack("<2B3Hf", 100, 0, 9, 2, 0, multiplier) + layer * 2
    data += struct.pack(f"<H{len(index)}h", len(index), *index)
    return data + b"".join(tile + b"\0" * size_bytes for tile in tiles)


HLOD_BOX = (0.0, 0.0, 0.0, 1.0, 1.0, 1.0)


def model_bytes(index, matrix, material=-1):
    return struct.pack("<i6fH10xH2x12f4xi4x", 1, *HLOD_BOX, 0, index, *matrix, material)


def plant_bytes(index, x, y, z=0.0, scale=1.0, angle=0):
    return struct.pack("<i6fH10xH2x4f2B2x", 2, *HLOD_BOX, 0, index, x, y, z, scale, 0, angle)


def hlods_bytes(tree):
    """(hlods.xml, hlods.dat) of a nested (name, records, children) tree. A name may end in its type ("gate:Prefab")."""
    data = bytearray(struct.pack("<I", 2))

    def node(name, records, children):
        block = b"".join(records)
        offset = len(data)
        data.extend(struct.pack("<I", len(block)) + block)
        inner = "".join(node(*child) for child in children)
        name, _, kind = name.partition(":")
        return f'<HLod DataOffset="{offset}" DataSize="{len(block) + 4}" Type="{kind or "Layer"}" Name="{name}">{inner}</HLod>'

    return node(*tree).encode(), bytes(data)


def dds_bytes(width, height, mips, four=b"DXT1", dxgi=None):
    """A DDS whose every level is filled with its number."""
    block = 8 if four in (b"DXT1", b"ATI1") or dxgi in (71, 80) else 16
    head = struct.pack("<4s7I44x2I4s20x4I4x", b"DDS ", 124, 0x21007, height, width, 0, 0, mips, 32, 4, four, 0x401008, 0, 0, 0)
    if dxgi is not None:
        head += struct.pack("<5I", dxgi, 3, 0, 1, 0)
    return head + b"".join(bytes([level]) * (max(1, (width >> level) + 3 >> 2) * max(1, (height >> level) + 3 >> 2) * block) for level in range(mips))
