"""Smaller textures for a KCD2 level, whose thousands Blender would each hold whole and unpacked.

A DDS keeps smaller versions of itself (its mip levels), so a copy without the biggest ones is made in
no time and looks as the game's own. Images are pointed at the copies, and back at the originals."""

import os
import struct

import bpy

STEPS = {'FULL': 0, 'HALF': 1, 'QUARTER': 2}
SUFFIX = {1: ".half", 2: ".quarter"}
LEAST = 256  # Pixels: below this there is nothing to save
ORIGINAL = "cryengine_full_texture"  # On an image showing a copy: the path it had
_HEAD, _DX10 = 128, 20
_BLOCKS = {b"DXT1": 8, b"ATI1": 8, b"BC4U": 8, b"DXT3": 16, b"DXT5": 16, b"ATI2": 16, b"BC5U": 16}
_DXGI_BLOCKS = {**dict.fromkeys((70, 71, 72, 79, 80, 81), 8), **dict.fromkeys((73, 74, 75, 76, 77, 78, 82, 83, 84, 94, 95, 96, 97, 98, 99), 16)}


def smaller(path, steps):
    """The path of a copy of the DDS at path, half its size (steps 1) or a quarter (2), but no smaller than
    LEAST; made beside it if missing or older than it. None for one that can't be, or is that small."""
    copy = f"{os.path.splitext(path)[0]}{SUFFIX[steps]}.dds"
    try:
        if os.path.isfile(copy) and os.path.getmtime(copy) >= os.path.getmtime(path):
            return copy
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    if len(data) < _HEAD + _DX10 or data[:4] != b"DDS ":
        return None
    height, width = struct.unpack_from("<2I", data, 12)
    levels, four = struct.unpack_from("<I", data, 28)[0], data[84:88]
    head = _HEAD + (_DX10 if four == b"DX10" else 0)
    block = _DXGI_BLOCKS.get(struct.unpack_from("<I", data, _HEAD)[0]) if four == b"DX10" else _BLOCKS.get(four)
    while steps and max(width, height) >> steps < LEAST:
        steps -= 1
    if not steps or not block or levels <= steps:
        return None
    size = lambda level: max(1, (width >> level) + 3 >> 2) * max(1, (height >> level) + 3 >> 2) * block
    dropped = sum(size(level) for level in range(steps))
    if len(data) < head + dropped + size(steps):
        return None
    header = bytearray(data[:head])
    struct.pack_into("<3I", header, 12, max(1, height >> steps), max(1, width >> steps), 0)
    struct.pack_into("<I", header, 28, levels - steps)
    try:
        with open(copy, "wb") as f:
            f.write(header + data[head + dropped:])
    except OSError:
        return None
    return copy


def images_under(collection):
    """The images of the materials of all in collection."""
    materials = {slot.material for obj in collection.all_objects for slot in obj.material_slots if slot.material}
    return {node.image for material in materials if material.node_tree for node in material.node_tree.nodes
            if node.type == 'TEX_IMAGE' and node.image}


def apply(collection, size):
    """Show the textures of all in collection at size (a key of STEPS)."""
    for image in images_under(collection):
        original = image.get(ORIGINAL) or image.filepath
        if image.source != 'FILE' or image.packed_file or not original.lower().endswith(".dds"):
            continue
        copy = smaller(bpy.path.abspath(original), STEPS[size]) if STEPS[size] else None
        if image.filepath != (copy or original):
            image.filepath = copy or original
        if copy:
            image[ORIGINAL] = original
        elif ORIGINAL in image:
            del image[ORIGINAL]
