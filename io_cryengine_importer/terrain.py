"""terrain.dat height leaves resampled to one regular grid. numpy, no bpy.

Grids are indexed [x][y] (x slow), like the samples, with point (i, j) at world
(i * spacing, j * spacing).
"""

import numpy as np

HOLE = 15            # Surface index (a sample's low 4 bits) that marks a hole
BASE_STEP = 0.05     # Metres per height step, doubled until the sector's range fits


def leaf_heights(leaf):
    """(heights, holes): the leaf's samples as size x size float32 metres and a bool
    hole mask. Height = offset + (sample >> 4) * step, where step is 0.05 m doubled
    until 4095 steps cover the sector's range (fitted from neighbouring sectors' shared
    edges across three levels)."""
    raw = np.frombuffer(leaf.samples, "<u2").reshape(leaf.size, leaf.size)
    if not leaf.packed:  # Crysis 3: whole heights (neighbouring sectors' edges meet within 2 cm), low 4 bits still the surface
        return (leaf.offset + raw.astype(np.float64) * leaf.range).astype(np.float32), (raw & 0xF) == HOLE
    step = BASE_STEP
    while 4095 * step < leaf.range * 65535 - 1e-3:
        step *= 2
    return (leaf.offset + (raw >> 4).astype(np.float32) * step).astype(np.float32), (raw & 0xF) == HOLE


def height_grid(leaves, header, spacing, area=None):
    """(heights, holes) at spacing metres over area (min x, min y, max x, max y, on
    sector lines), default the whole terrain: one point per spacing plus the far
    edge, indexed from the area's corner. Each leaf is resampled bilinearly; a grid point
    is a hole if any sample it interpolates from is one (a hole's height means
    nothing) or no leaf covers it. spacing must be at least the heightmap unit and
    divide the sector."""
    sector = header.sector_size
    if spacing < header.unit_size or spacing > sector or sector % spacing:
        raise ValueError(f"Terrain spacing {spacing} m must be at least {header.unit_size} m and divide "
                         f"the {sector} m sector")
    per_sector = int(sector // spacing)
    if area is None:
        extent = header.heightmap_size * header.unit_size
        area = (0, 0, extent, extent)
    shape = (int(round((area[2] - area[0]) / spacing)) + 1, int(round((area[3] - area[1]) / spacing)) + 1)
    heights = np.zeros(shape, np.float32)
    holes = np.zeros(shape, bool)
    covered = np.zeros(shape, bool)
    for leaf in leaves:
        if not (area[0] <= leaf.bounds[0] < area[2] and area[1] <= leaf.bounds[1] < area[3]):
            continue
        samples, sample_holes = leaf_heights(leaf)
        t = np.linspace(0, leaf.size - 1, per_sector + 1)
        i0 = np.minimum(t.astype(int), leaf.size - 2)
        f = (t - i0).astype(np.float32)
        across_x = samples[i0] * (1 - f)[:, None] + samples[i0 + 1] * f[:, None]
        grid = across_x[:, i0] * (1 - f)[None, :] + across_x[:, i0 + 1] * f[None, :]
        x = int(round((leaf.bounds[0] - area[0]) / spacing))
        y = int(round((leaf.bounds[1] - area[1]) / spacing))
        heights[x:x + per_sector + 1, y:y + per_sector + 1] = grid
        covered[x:x + per_sector + 1, y:y + per_sector + 1] = True
        if sample_holes.any():
            near, far = f < 1, f > 0  # Which of the two samples each grid line weighs in
            hx = (sample_holes[i0] & near[:, None]) | (sample_holes[i0 + 1] & far[:, None])
            hole = (hx[:, i0] & near[None, :]) | (hx[:, i0 + 1] & far[None, :])
            holes[x:x + per_sector + 1, y:y + per_sector + 1] |= hole
    return heights, holes | ~covered
