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


def tables_bytes(vegetation=(), brushes=(), materials=()):
    data = struct.pack("<i", len(vegetation))
    data += b"".join(name_field(n) + b"\x01" * 80 for n in vegetation)  # 80 bytes of group parameters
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


def record_head(kind, index, layer=3, bounds=BOX):
    """The 44 bytes every object record starts with."""
    return struct.pack("<i6fHBBIHBBi", kind, *bounds, layer, 0, 0, 0x40, index, 100, 50, 0)


def brush_bytes(index, material=-1, matrix=MATRIX, bounds=BOX, layer=3):
    return record_head(1, index, layer, bounds) + struct.pack("<12f4i", *matrix, 0, material, 0, 0)[:60]


def vegetation_bytes(index, position=(10.0, 20.0, 5.0), scale=1.5, angle=64, bounds=BOX, layer=3):
    return record_head(2, index, layer, bounds) + struct.pack("<3ffBB2x", *position, scale, 200, angle)


def road_bytes(vertices=2):
    body = struct.pack("<i", vertices) + b"\0" * 24 + struct.pack(f"<{vertices * 3}f", *range(vertices * 3))
    return record_head(11, 0) + body


def water_bytes(n1=1, n2=2):
    body = b"\0" * 64 + struct.pack("<i", n1) + b"\0" * 8 + struct.pack("<i", n2)
    return record_head(9, 0) + body + b"\0" * 12 * (n1 + n2)


def octree_node(records, children=0):
    block = b"".join(records)
    return struct.pack("<2h6fi", 4, children, *BOX, len(block)) + block


def terrain_dat_bytes(vegetation=(), brushes=(), materials=(), records=(), terrain=None, ocean=16.0, sectors_per_side=1):
    """A whole version 24 terrain.dat: 64 m sectors (default one: a single quadtree node
    without samples; terrain gives the quadtree's bytes) and one octree node holding
    the records."""
    data = header_bytes(chunk_size=0, sectors_per_side=sectors_per_side, ocean=ocean)
    data += tables_bytes(vegetation, brushes, materials)
    data += (terrain or node_bytes()) + octree_node(records)
    return data[:4] + struct.pack("<i", len(data)) + data[8:]
