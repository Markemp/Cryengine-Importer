"""Laying a level's roads onto its ground (their strips cut out of the terrain mesh) and wrapping its decals
round what they cover (copies of the faces in their boxes).

The engine ignores the heights roads are stored with (up to 4 m off) and lays them on the terrain
(RoadRenderNode.cpp, public in Lumberyard); so does this, on the terrain as the import meshes it.

No bpy: numpy only.
"""

from typing import NamedTuple

import numpy as np


class Laid(NamedTuple):
    points: np.ndarray  # (n, 3), the faces' corners one face after another, counter-clockwise from above
    normals: np.ndarray  # The ground's, smooth over its folds
    along: np.ndarray   # How far each point is from its strip's start to its end, 0 to 1
    across: np.ndarray  # and from its first side to its second
    strip: np.ndarray   # The strip each point is of
    sizes: np.ndarray   # Corners per face


BEHIND, IN_FRONT = 0.527, 0.3  # How far a decal's image reaches from its middle, in its half sizes
REACH = np.array([(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (IN_FRONT, -BEHIND)])  # Its box's corners
FACING = 0.55                  # The least a face may face it (a cosine), if its material doesn't say: D3DDeferredShading.cpp, DeferredShading.cfx


class Faces(NamedTuple):
    corners: np.ndarray  # (n, 3, 3): triangles' corners
    normals: np.ndarray  # and their normals
    ids: np.ndarray      # (n, 3): the vertex each corner is


class Model(NamedTuple):
    faces: Faces
    low: np.ndarray      # (3, n): each triangle's box
    high: np.ndarray


class Copy(NamedTuple):
    points: np.ndarray   # Each vertex once
    place: np.ndarray    # Where in the decal's box: right, up and front, -1 to 1
    corners: np.ndarray  # Three by three, a triangle each: their points
    normals: np.ndarray  # and normals


def model(corners, normals, ids):
    return Model(Faces(corners, normals, ids), corners.min(1).T, corners.max(1).T)


def placed(model, matrix, centre, axes):
    """The triangles of a model placed by matrix that may reach into a decal's box; None without any. Only those are
    turned: placed whole, KCD2's thousands of dense models took over 12 GB."""
    turn = np.linalg.inv(matrix[:3, :3])
    box = (REACH @ axes.T + centre - matrix[:3, 3]) @ turn.T
    low, high = box.min(0), box.max(0)
    near = np.ones(model.low.shape[1], bool)
    for axis in range(3):
        near &= (model.low[axis] <= high[axis]) & (model.high[axis] >= low[axis])
    near = np.flatnonzero(near)
    if not len(near):
        return None
    corners, normals, ids = (part[near] for part in model.faces)
    normals = normals @ turn
    return Faces(corners @ matrix[:3, :3].T + matrix[:3, 3],
                 normals / np.maximum(np.linalg.norm(normals, axis=-1, keepdims=True), 1e-9), ids)


def grid_surface(heights, holes, spacing, corner, low, high):
    """The terrain grid's faces (as lay_strips takes them) under or over a world box; None without any."""
    first = np.maximum(np.floor((low[:2] - corner) / spacing).astype(int), 0)
    last = np.minimum(np.floor((high[:2] - corner) / spacing).astype(int), np.array(heights.shape) - 2)
    if (last < first).any():
        return None
    i, j = (v.ravel() for v in np.meshgrid(*(np.arange(a, b + 1) for a, b in zip(first, last)), indexing="ij"))
    faces, _ = _faces(heights, holes, spacing, i, j)
    if not len(faces):
        return None
    x, y = np.rint(np.moveaxis(faces[..., :2], -1, 0) / spacing).astype(int)
    faces[..., :2] += corner
    return Faces(faces[..., :3], _normals(faces[..., 3:]), x * heights.shape[1] + y)


def decal_box(centre, axes):
    """The world box around what a decal reaches; axes: its right, up and front half sizes as columns."""
    reach = REACH @ axes.T
    return centre + reach.min(0), centre + reach.max(0)


def wrap(centre, axes, faces, facing=FACING):
    """The triangles that reach into a decal's box and face it (by more than facing), whole; None without any."""
    place = (faces.corners - centre) @ np.linalg.inv(axes).T
    front = axes[:, 2] / np.linalg.norm(axes[:, 2])
    kept = np.flatnonzero(((place.min(1) < [1, 1, IN_FRONT]) & (place.max(1) > [-1, -1, -BEHIND])).all(1)
                          & ((faces.normals @ front) > facing).any(1))
    if not len(kept):
        return None
    _, first, corners = np.unique(faces.ids[kept], return_index=True, return_inverse=True)
    return Copy(faces.corners[kept].reshape(-1, 3)[first], place[kept].reshape(-1, 3)[first], corners.ravel(),
                faces.normals[kept].reshape(-1, 3))


def lay_strips(strips, heights, holes, spacing, corner):
    """Strips ((n, 4, 3): the two corners of their start, then of their end) cut out of a terrain grid
    (terrain.height_grid's heights and holes from corner x, y), as _grid_mesh makes it: no quad touching
    a hole, each split from its first corner to its third."""
    flat = strips[:, :, :2] - np.asarray(corner, float)
    edges = np.stack([_edge(flat[:, a], flat[:, b], flat.mean(1)) for a, b in ((0, 1), (2, 3), (0, 2), (1, 3))], axis=1)
    usable = np.flatnonzero(~np.isnan(edges).any((1, 2)))
    strip, i, j = _quads_under(flat, usable, spacing, heights.shape)
    faces, quad = _faces(heights, holes, spacing, i, j)
    strip = strip[quad]
    sizes = np.full(len(faces), 3)
    for side in range(4):
        faces, sizes = _cut(faces, sizes, edges[strip, side])
        kept = sizes > 2
        faces, sizes, strip = faces[kept], sizes[kept], strip[kept]
    corners = np.arange(faces.shape[1]) < sizes[:, None]
    points, owner = faces[corners], np.repeat(strip, sizes)
    start, end, first, second = (np.maximum(_distance(points, edges[owner, side]), 0) for side in range(4))
    normals, points = _normals(points[:, 3:]), points[:, :3]
    share = lambda near, far: near / np.maximum(near + far, 1e-9)
    points[:, :2] += corner
    return Laid(points, normals, share(start, end), share(first, second), owner, sizes)


def _faces(heights, holes, spacing, i, j):
    """(faces, quad): the grid quads i, j as triangles, their corners x, y, height and the slopes along x and y; the
    number of the quad each is of. None over holes."""
    solid = np.flatnonzero(~(holes[i, j] | holes[i + 1, j] | holes[i + 1, j + 1] | holes[i, j + 1]))
    i, j = i[solid], j[solid]

    def point(di, dj):
        x, y = i + di, j + dj
        return np.stack([x * spacing, y * spacing, heights[x, y], _slope(heights, holes, spacing, x, y, 1, 0),
                         _slope(heights, holes, spacing, x, y, 0, 1)], axis=1).astype(float)

    a, b, c, d = point(0, 0), point(1, 0), point(1, 1), point(0, 1)
    return np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)]), np.tile(solid, 2)


def _slope(heights, holes, spacing, x, y, dx, dy):
    """How steeply the grid falls towards dx, dy at points x, y: the mean of its two sides', without holes."""
    fall, sides = 0, 0
    for sign in (-1, 1):
        nx, ny = x + sign * dx, y + sign * dy
        inside = (nx >= 0) & (ny >= 0) & (nx < heights.shape[0]) & (ny < heights.shape[1])
        nx, ny = np.where(inside, nx, x), np.where(inside, ny, y)
        solid = inside & ~holes[nx, ny] & ~holes[x, y]
        fall = fall + np.where(solid, (heights[x, y] - heights[nx, ny]) * sign, 0) / spacing
        sides = sides + solid
    return fall / np.maximum(sides, 1)


def _normals(slopes):
    normals = np.concatenate([slopes, np.ones((*slopes.shape[:-1], 1))], axis=-1)
    return normals / np.linalg.norm(normals, axis=-1, keepdims=True)


def _edge(a, b, inside):
    """The lines through a and b as x, y factors and an offset, positive on inside's side; NaN for no line."""
    step = b - a
    length = np.hypot(step[:, 0], step[:, 1])
    normal = np.stack([-step[:, 1], step[:, 0]], axis=1) / np.where(length > 1e-6, length, np.nan)[:, None]
    offset = -(normal * a).sum(1)
    side = (normal * inside).sum(1) + offset
    return np.column_stack([normal, offset]) * np.where(abs(side) > 1e-6, np.sign(side), np.nan)[:, None]


def _distance(points, edges):
    return points[..., 0] * edges[..., 0] + points[..., 1] * edges[..., 1] + edges[..., 2]


def _quads_under(flat, usable, spacing, shape):
    """(strip, i, j) for every grid quad in the rectangle around each usable strip."""
    last = np.array(shape) - 2
    low = np.maximum(np.floor(flat[usable].min(1) / spacing).astype(int), 0)
    high = np.minimum(np.floor(flat[usable].max(1) / spacing).astype(int), last)
    size = np.maximum(high - low + 1, 0)
    count = size[:, 0] * size[:, 1]
    owner = np.repeat(np.arange(len(usable)), count)
    step = np.arange(len(owner)) - np.repeat(np.cumsum(count) - count, count)
    i, j = np.divmod(step, np.maximum(size[owner, 1], 1))
    return usable[owner], low[owner, 0] + i, low[owner, 1] + j


def _cut(faces, sizes, edges):
    """The part of each convex face (its first sizes corners) on its edge's inner side, what else its corners hold kept."""
    n, most, held = faces.shape
    if not n:
        return faces, sizes
    index = np.arange(most)[None]
    valid = index < sizes[:, None]
    after = np.where(index + 1 < sizes[:, None], index + 1, 0)
    distance = _distance(faces, edges[:, None])
    far = np.take_along_axis(distance, after, 1)
    share = distance / np.where(distance == far, 1, distance - far)
    crossing = faces + share[..., None] * (np.take_along_axis(faces, after[..., None], 1) - faces)
    both = np.stack([faces, crossing], 2).reshape(n, most * 2, held)
    keep = np.stack([valid & (distance >= 0), valid & (distance * far < 0)], 2).reshape(n, most * 2)
    order = np.argsort(~keep, axis=1, kind="stable")
    sizes = keep.sum(1)
    return np.take_along_axis(both, order[..., None], 1)[:, :max(sizes.max(), 1)], sizes
