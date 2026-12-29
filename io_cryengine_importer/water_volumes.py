"""A level's lakes and rivers: terrain.dat's water volumes as flat meshes, one object per kind of water
on each layer (a river comes in hundreds of pieces), in water.py's material.
"""

import os
from typing import NamedTuple, Optional

import bpy
import numpy as np

from . import sky, water
from .terrain_dat import WaterRecord

GROUND_STEP = 4     # Metres between the ground image's points at most detail: 16 million at an MWO map's 2 m
HOLE_DEPTH = 1.0    # Metres to take where the terrain has a hole: models are the bottom there. A guess


class Water(NamedTuple):
    """What the volumes joined in one object share."""
    layer: Optional[str]
    material: Optional[str]  # .mtl path without its extension
    colour: tuple
    density: float
    sunlit: bool


def gather(records, tables, layer_names, square):
    """{Water: [WaterRecord]} for terrain.dat's water volumes, only those reaching into square (all if None)."""
    waters = {}
    for record in records:
        if not isinstance(record, WaterRecord) or square and not _reaches(record.bounds, square):
            continue
        material = tables.materials[record.material] if 0 <= record.material < len(tables.materials) else None
        kind = Water(layer_names.get(record.layer), material, record.colour, record.density, record.sunlit)
        waters.setdefault(kind, []).append(record)
    return waters


def _reaches(bounds, square):
    return bounds[0] <= square[2] and bounds[3] >= square[0] and bounds[1] <= square[3] and bounds[4] >= square[1]


def add(level, waters, terrain, tod, sun, collection_for, basedir, report):
    """An object per kind of water in collection_for(layer). terrain: the whole level's (heights, holes,
    spacing), or None if it isn't imported: the water's depth is a guess then."""
    ground, extent = _ground_image(f"{level} Ground Height", *terrain) if terrain is not None else (None, 1.0)
    materials = {}
    for kind, volumes in waters.items():
        name = os.path.basename((kind.material or "Water").replace("\\", "/"))
        look = kind._replace(layer=None)
        if look not in materials:
            bottom = water.Bottom(kind.density, ground, extent, HOLE_DEPTH)
            materials[look], colour = water.build(f"{level} {name}", kind.material, basedir, report, bottom)
            if tod is not None:
                sky.shade(colour, _lit(kind, tod), tod, sun)
            else:
                colour.default_value = (*kind.colour, 1.0)
        mesh = _mesh(name, volumes)
        mesh.materials.append(materials[look])
        obj = bpy.data.objects.new(name, mesh)
        obj.visible_shadow = obj.visible_diffuse = False  # Its bottom is lit as if it weren't there
        collection_for(kind.layer).objects.link(obj)
        report.add_imported(name)


def _lit(kind, tod):
    """The water's colour by the hour: the game multiplies it by the sun's, unless told not to."""
    def colour(hour):
        light = tod.light_colour(hour) if kind.sunlit else (1.0, 1.0, 1.0)
        return [c * l * tod.exposure(hour) for c, l in zip(kind.colour, light)]
    return colour


def _mesh(name, volumes):
    """The volumes' surfaces, a face each, all facing up."""
    points, faces = [], []
    for volume in volumes:
        a = np.array(volume.points)
        if volume.river:
            a = a[[0, 1, 3, 2]]
        x, y = a[:, 0] - a[0, 0], a[:, 1] - a[0, 1]
        if np.dot(x, np.roll(y, -1)) < np.dot(y, np.roll(x, -1)):  # Clockwise from above
            a = a[::-1]
        faces.append(range(len(points), len(points) + len(a)))
        points += a.tolist()
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points, [], faces)
    return mesh


def _ground_image(name, heights, holes, spacing):
    """(the ground's heights, red, and holes, green, as a float image packed into the .blend, a pixel a
    grid point; the metres it covers)."""
    step = max(1, round(GROUND_STEP / spacing))
    heights, holes = heights[::step, ::step], holes[::step, ::step]
    side = heights.shape[0]
    pixels = np.zeros((side, side, 4), np.float32)
    pixels[..., 0], pixels[..., 1], pixels[..., 3] = heights.T, holes.T, 1
    image = bpy.data.images.new(name, side, side, alpha=False, float_buffer=True)
    image.colorspace_settings.name = 'Non-Color'
    image.use_half_precision = False  # Half floats are half a metre apart at 500 m
    image.pixels.foreach_set(pixels.ravel())
    image.pack()
    return image, side * step * spacing
