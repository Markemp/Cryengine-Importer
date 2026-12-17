"""Reader for a CryEngine level's terrain.dat.

Headers: version 24 (MWO), 28 (Pandemic Express) and 29 (KCD2). The body is
only verified for version 24.

No bpy: the parser layer only turns bytes into plain data. The format is
written up in docs/level_import_plan.md, section 2.4.
"""

import struct
from dataclasses import dataclass

HEADER_VERSIONS = (24, 28, 29)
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
