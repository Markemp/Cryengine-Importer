"""The parts of a KCD2 map a user loads, a region at a time (no bpy). A region is everything within
reach of some centres (a circle around one, a street's buildings) or of an outline (a town's)."""

import math
from typing import NamedTuple

import numpy as np


class Region(NamedTuple):
    name: str = "Region"
    centres: tuple = ()
    outline: tuple = ()  # Corners (x, y), in place of centres
    reach: float = 0.0   # Metres from a centre, or past the outline
    rivals: tuple = ()   # Centres of other places: what is nearer to one of them isn't in it

    @classmethod
    def load(cls, stored):
        """From its _asdict() as JSON gives it back."""
        return cls(**{key: tuple(map(tuple, value)) if isinstance(value, list) else value for key, value in stored.items()})

    @property
    def square(self):
        """(min x, min y, max x, max y) around it."""
        points = np.array(self.outline or self.centres, float)
        return (*(points.min(0) - self.reach).tolist(), *(points.max(0) + self.reach).tolist())

    def holds(self, x, y):
        """Which of the points are in it."""
        points = np.column_stack([np.asarray(x, float), np.asarray(y, float)])
        low_x, low_y, high_x, high_y = self.square
        inside = (points[:, 0] >= low_x) & (points[:, 0] <= high_x) & (points[:, 1] >= low_y) & (points[:, 1] <= high_y)
        points = points[inside]
        inside[inside] = self._within_outline(points) if self.outline else self._near_centres(points)
        return inside

    def reaches(self, x, y):
        """Whether a building with parts at these points is in it: any part, or its middle where places are told by nearness."""
        return bool(self.holds([np.mean(x)], [np.mean(y)])[0] if self.rivals else self.holds(x, y).any())

    def _near_centres(self, points):
        distance = _nearest(points, self.centres)
        near = distance <= self.reach
        return near & (distance <= _nearest(points, self.rivals)) if self.rivals else near

    def _within_outline(self, points):
        (x, y), found, near = points.T, np.zeros(len(points), bool), np.zeros(len(points), bool)
        for (ax, ay), (bx, by) in zip(self.outline, self.outline[1:] + self.outline[:1]):
            crossed = (ay > y) != (by > y)
            found[crossed] ^= x[crossed] < (bx - ax) * (y[crossed] - ay) / (by - ay) + ax
            along = np.clip(((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / max((bx - ax) ** 2 + (by - ay) ** 2, 1e-9), 0, 1)
            near |= np.hypot(x - ax - along * (bx - ax), y - ay - along * (by - ay)) <= self.reach
        return found | (near if self.reach else False)


def around(centre, radius):
    """The region within radius metres of centre (x, y), named by where it is."""
    return Region(f"Region {centre[0]:.0f}, {centre[1]:.0f}", centres=(tuple(centre[:2]),), reach=radius)


class Area(NamedTuple):
    """What a region adds to those there before it: they keep what they have, and so the Areas they are."""
    region: Region
    before: tuple = ()

    @property
    def square(self):
        return self.region.square

    def holds(self, x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        held = self.region.holds(x, y)
        for other in self.before:
            left = np.flatnonzero(held)
            if not len(left):
                break
            held[left] = ~other.holds(x[left], y[left])
        return held

    def takes_whole(self, x, y):
        """Whether a building with parts at these points is its: the first region reaching into it has all of it."""
        return self.region.reaches(x, y) and not any(other.takes_whole(x, y) for other in self.before)


def sectors(region, header):
    """The terrain sectors (i, j) under a region's square. ValueError if that is off the level."""
    size, count = header.sector_size, round(header.heightmap_size * header.unit_size / header.sector_size)
    low_x, low_y, high_x, high_y = region.square
    found = {(i, j) for i in range(max(0, math.floor(low_x / size)), min(count, math.ceil(high_x / size)))
             for j in range(max(0, math.floor(low_y / size)), min(count, math.ceil(high_y / size)))}
    if not found:
        raise ValueError(f"{region.name} is outside the {count * size:g} m level")
    return found


def _nearest(points, centres):
    distance = np.full(len(points), np.inf)
    for x, y in centres:
        np.minimum(distance, np.hypot(points[:, 0] - x, points[:, 1] - y), out=distance)
    return distance
