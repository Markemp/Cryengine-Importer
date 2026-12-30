"""The colour map of a level's ground: terrain/cover.ctc in level.pak. numpy, no bpy.

A quadtree of square DXT5 (KCD2: DXT1) tiles over the whole terrain, every node's tile a colour and a
normal map. Read off Crysis 3's, MWO's and KCD2's levels; the tile order and orientation were settled
by matching neighbouring tiles' edges and the normal maps against the heightmap's slopes.
"""

import struct
from dataclasses import dataclass

import numpy as np

_HEADER = struct.Struct("<4s2B3Hf")  # "CRY", type, version, flags, layers, unused, brightness multiplier
_LAYER = struct.Struct("<2H2I")      # Tile side in pixels, unused, format (low byte), bytes per tile
BLOCK_BYTES = {22: 8, 24: 16}        # Bytes per 4 x 4 block by format: DXT1, DXT5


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
    block = BLOCK_BYTES.get(texture_format & 0xFF)
    if block is None or not size or colour_bytes != size * size // 16 * block:
        raise ValueError(f"cover.ctc has {size} px tiles of format {texture_format & 0xFF}, which aren't supported")
    offset = _HEADER.size + layer_count * _LAYER.size
    (count,) = struct.unpack_from("<H", data, offset)
    index = struct.unpack_from(f"<{count}h", data, offset + 2)
    start, stride = offset + 2 + 2 * count, sum(layer[3] for layer in layers)

    tiles = sorted(_tiles(index))  # Coarse to fine
    if not tiles or start + (max(tile for *_, tile in tiles) + 1) * stride > len(data):
        raise ValueError("cover.ctc has no tiles, or ends before the last one")
    finest = tiles[-1][0]
    depths = [[t[1:] for t in tiles if t[0] == depth] for depth in range(finest + 1)]
    coarsest = max(depth for depth, found in enumerate(depths) if len(found) == 4 ** depth)  # Finer ones may have gaps
    pixels = np.zeros((size << coarsest, size << coarsest, 3), np.uint8)
    for depth in range(coarsest, finest + 1):
        if depth > coarsest:
            pixels = _enlarge(_enlarge(pixels).transpose(1, 0, 2)).transpose(1, 0, 2)
        for x, y, tile in depths[depth]:
            at = start + tile * stride
            colours = _decode(data[at:at + colour_bytes], size, block)
            pixels[y * size:(y + 1) * size, x * size:(x + 1) * size] = colours.transpose(1, 0, 2)  # Stored [x][y]
    return Cover(pixels, multiplier)


def _enlarge(pixels):
    """Twice as many rows, blended between the old ones."""
    near = pixels.astype(np.uint16) * 3 + 2
    result = np.empty((2 * len(pixels), *pixels.shape[1:]), np.uint8)
    result[0::2] = (near + pixels[np.maximum(np.arange(len(pixels)) - 1, 0)]) // 4
    result[1::2] = (near + pixels[np.minimum(np.arange(len(pixels)) + 1, len(pixels) - 1)]) // 4
    return result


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


def _decode(data, size, block):
    """A tile's colours as [row][column] RGB bytes (its alpha is always opaque), from blocks of so many
    bytes, the last 8 the colours."""
    blocks = np.frombuffer(data, np.uint8).reshape(-1, block)[:, -8:]
    ends = blocks[:, 0:4].copy().view("<u2").astype(np.float32)
    first, last = (np.stack([(c // 2048) * (255 / 31), (c // 32 % 64) * (255 / 63), (c % 32) * (255 / 31)], 1)
                   for c in (ends[:, 0], ends[:, 1]))
    palette = np.stack([first, last, (2 * first + last) / 3, (first + 2 * last) / 3], 1)
    bits = blocks[:, 4:8].copy().view("<u4")
    chosen = (bits >> (2 * np.arange(16, dtype=np.uint32))) & 3
    colours = np.rint(palette[np.arange(len(blocks))[:, None], chosen]).astype(np.uint8)
    side = size // 4
    return colours.reshape(side, side, 4, 4, 3).transpose(0, 2, 1, 3, 4).reshape(size, size, 3)
