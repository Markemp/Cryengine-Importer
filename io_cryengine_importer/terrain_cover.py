"""The colour map of a level's ground: terrain/cover.ctc in level.pak. numpy, no bpy.

A quadtree of square DXT5 tiles over the whole terrain, every node's tile a colour and a
normal map. Read off Crysis 3's and MWO's levels; the tile order and orientation were settled
by matching neighbouring tiles' edges and the normal maps against the heightmap's slopes.
"""

import struct
from dataclasses import dataclass

import numpy as np

_HEADER = struct.Struct("<4s2B3Hf")  # "CRY", type, version, flags, layers, unused, brightness multiplier
_LAYER = struct.Struct("<2H2I")      # Tile side in pixels, unused, format (low byte), bytes per tile
DXT5 = 24


@dataclass(frozen=True)
class Cover:
    pixels: np.ndarray   # [y][x] RGB bytes (sRGB), the whole terrain, (0, 0) at the world origin
    multiplier: float    # The game multiplies the (linear) colours by this


def read_cover(data):
    """The level's colour map at the size of its finest tiles; where those are missing, the
    coarser tile above shows. Raises ValueError for data it can't read."""
    try:
        return _read(data)
    except struct.error as e:
        raise ValueError("cover.ctc ends inside its header") from e


def _read(data):
    signature, _, _, _, layer_count, _, multiplier = _HEADER.unpack_from(data)
    if signature != b"CRY\0" or not layer_count:
        raise ValueError("cover.ctc is not a terrain texture file")
    layers = [_LAYER.unpack_from(data, _HEADER.size + i * _LAYER.size) for i in range(layer_count)]
    size, _, texture_format, colour_bytes = layers[0]
    if texture_format & 0xFF != DXT5 or not size or colour_bytes != size * size:
        raise ValueError(f"cover.ctc has {size} px tiles of format {texture_format & 0xFF}, which aren't supported")
    offset = _HEADER.size + layer_count * _LAYER.size
    (count,) = struct.unpack_from("<H", data, offset)
    index = struct.unpack_from(f"<{count}h", data, offset + 2)
    start, stride = offset + 2 + 2 * count, sum(layer[3] for layer in layers)

    tiles = sorted(_tiles(index))  # Coarse to fine
    if not tiles or start + (max(tile for *_, tile in tiles) + 1) * stride > len(data):
        raise ValueError("cover.ctc has no tiles, or ends before the last one")
    finest = tiles[-1][0]
    pixels = np.zeros((size << finest, size << finest, 3), np.uint8)
    complete = {depth for depth in range(finest + 1) if sum(t[0] == depth for t in tiles) == 4 ** depth}
    for depth, x, y, tile in tiles:
        if depth < max(complete, default=0):
            continue  # Wholly covered by finer tiles
        at = start + tile * stride
        colours = _decode(data[at:at + colour_bytes], size).transpose(1, 0, 2)  # Stored [x][y]
        repeat = 1 << (finest - depth)
        side = size * repeat
        pixels[y * side:(y + 1) * side, x * side:(x + 1) * side] = colours.repeat(repeat, 0).repeat(repeat, 1)
    return Cover(pixels, multiplier)


def _tiles(index):
    """(depth, x, y, tile) of every node with a tile. The index holds the quadtree in pre-order:
    a node with a tile is followed by its four children, along x first, one without (-1) has none."""
    if len(index) != 1 + 4 * sum(tile >= 0 for tile in index):
        raise ValueError(f"cover.ctc's index of {len(index)} nodes is not a quadtree")
    remaining = iter(index)

    def walk(depth, x, y):
        tile = next(remaining)
        if tile >= 0:
            yield depth, x, y, tile
            for child in range(4):
                yield from walk(depth + 1, 2 * x + (child & 1), 2 * y + (child >> 1))

    return walk(0, 0, 0)


def _decode(data, size):
    """A DXT5 tile's colours as [row][column] RGB bytes (its alpha is always opaque)."""
    blocks = np.frombuffer(data, np.uint8).reshape(-1, 16)
    ends = blocks[:, 8:12].copy().view("<u2").astype(np.float32)
    first, last = (np.stack([(c // 2048) * (255 / 31), (c // 32 % 64) * (255 / 63), (c % 32) * (255 / 31)], 1)
                   for c in (ends[:, 0], ends[:, 1]))
    palette = np.stack([first, last, (2 * first + last) / 3, (first + 2 * last) / 3], 1)
    bits = blocks[:, 12:16].copy().view("<u4")
    chosen = (bits >> (2 * np.arange(16, dtype=np.uint32))) & 3
    colours = np.rint(palette[np.arange(len(blocks))[:, None], chosen]).astype(np.uint8)
    side = size // 4
    return colours.reshape(side, side, 4, 4, 3).transpose(0, 2, 1, 3, 4).reshape(size, size, 3)
