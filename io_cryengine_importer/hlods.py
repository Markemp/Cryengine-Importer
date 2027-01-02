"""Kingdom Come: Deliverance 2's placed models and plants: level.pak's terrain/hlods.xml and
hlods.dat (no bpy). Its terrain.dat keeps only their tables of names.

hlods.xml is a tree of groups (Main > city > a building > its interior; the plants in cells of
their own), each naming its block of hlods.dat: a u32 size, then fixed-size records of one kind,
much like terrain.dat's. A level has up to 5 million plants, so they come out as flat arrays of
matrices, as Crysis 3's ground cover does (merged_meshes.py)."""

import math
import struct
import xml.etree.ElementTree as ET

import numpy as np

from .placements import Placement, material_name, stem
from .terrain_dat import BRUSH, VEGETATION

TREE, DATA = "terrain/hlods.xml", "terrain/hlods.dat"
VERSION = 2
STAND_IN = "/hlods/"      # Models the game draws in place of a whole group from afar
LITTER = ("objects/natural/vegetation/branches/", "objects/natural/vegetation/leaves/")  # Fallen: 3/4 of the plants
BACKDROP = "objects/panorama/"  # Distant hills and towns, up to 6 km wide, most of them off the map
BUILDINGS = {"Prefab", "Interior"}  # Groups that are one building (or gate, shed...), or the inside of one
GAME_ROOT = "data/"       # Some paths start at the game's root, not its data folder
_MODEL = np.dtype({"names": ["kind", "bounds", "index", "matrix", "material"],
                   "formats": ["<i4", "<6f4", "<u2", "<12f4", "<i4"], "offsets": [0, 4, 40, 44, 96], "itemsize": 104})
_PLANT = np.dtype({"names": ["kind", "index", "position", "scale", "angle"],
                   "formats": ["<i4", "<u2", "<3f4", "<f4", "u1"], "offsets": [0, 40, 44, 56, 61], "itemsize": 64})


def is_litter(mesh):
    """Whether a plant is fallen leaves or branches."""
    return mesh.replace("\\", "/").lower().startswith(LITTER)


def is_backdrop(mesh):
    """Whether a model is scenery far off the map, which every part of it sees."""
    return mesh.replace("\\", "/").lower().startswith(BACKDROP)


def read(tree, data, tables, area=None):
    """(placements, plants) from the two files' bytes. Models are placements whose layer is their
    group's path ("Main/city/gate"); plants {vegetation index: (positions xyz, column-major world
    matrices)}, flat. Only what is in area (regions.Area) when given, buildings whole and the backdrop left
    out. Raises ValueError."""
    placements, plants = [], []
    buildings = {}  # Its own group: its parts' [(path, records)]
    for path, building, records in _blocks(tree, data):
        if records.dtype == _PLANT:
            plants.append(records if area is None else records[area.holds(*records["position"].T[:2])])
        elif area is not None and building is not None:
            buildings.setdefault(building, []).append((path, records))
        else:
            placements += _models(records if area is None else records[area.holds(*_places(records))], path, tables)
    for parts in buildings.values():
        if area.takes_whole(*_places(np.concatenate([records for _, records in parts]))):
            for path, records in parts:
                placements += _models(records, path, tables)
    if area is not None:
        placements = [p for p in placements if not is_backdrop(p.mesh)]
    return placements, _matrices(np.concatenate(plants), tables) if plants else {}


def backdrop(tree, data, tables):
    """The placements of the distant scenery alone. Raises ValueError."""
    far = [i for i, mesh in enumerate(tables.brushes) if is_backdrop(mesh)]
    return [p for path, _, records in _blocks(tree, data) if records.dtype == _MODEL
            for p in _models(records[np.isin(records["index"], far)], path, tables)]


def model_places(tree, data):
    """Where every model stands, (x, y) each. Raises ValueError."""
    found = [np.column_stack(_places(records)) for _, _, records in _blocks(tree, data) if records.dtype == _MODEL]
    return np.concatenate(found) if found else np.zeros((0, 2), np.float32)


def _blocks(tree, data):
    """(group path, the building it is part of, records) of each group with any."""
    try:
        root = ET.fromstring(tree)
        version, = struct.unpack_from("<I", data)
    except (ET.ParseError, struct.error) as e:
        raise ValueError(f"hlods can't be read: {e}") from e
    if version != VERSION:
        raise ValueError(f"hlods.dat version {version} is not supported (only {VERSION})")
    for path, node, building in _groups(root, ()):
        offset, size = int(node.get("DataOffset")) + 4, int(node.get("DataSize")) - 4
        if size <= 0:
            continue
        if offset + size > len(data):
            raise ValueError(f"hlods.dat group {'/'.join(path)} runs past the end of the data")
        kind, = struct.unpack_from("<i", data, offset)
        if kind not in (BRUSH, VEGETATION):
            raise ValueError(f"hlods.dat record at {offset} has unknown type {kind}")
        yield "/".join(path), building, _records(data, offset, size, _MODEL if kind == BRUSH else _PLANT)


def _groups(node, path, building=None):
    """(path, node, the building it is part of: the outermost such node, or None) of each group under
    the root, whose own name says nothing."""
    if building is None and node.get("Type") in BUILDINGS:
        building = node
    yield path, node, building
    for child in node:
        yield from _groups(child, path + (child.get("Name", ""),), building)


def _records(data, offset, size, dtype):
    if size % dtype.itemsize:
        raise ValueError(f"hlods.dat block at {offset} isn't whole records")
    records = np.frombuffer(data, dtype, size // dtype.itemsize, offset)
    if (records["kind"] != records["kind"][0]).any():
        raise ValueError(f"hlods.dat block at {offset} mixes record types")
    return records


def _places(models):
    return models["matrix"][:, 3], models["matrix"][:, 7]


def _check(indices, table, what):
    if len(indices) and indices.max() >= len(table):
        raise ValueError(f"hlods.dat {what} {indices.max()} is past its table ({len(table)} entries)")


def _models(records, path, tables):
    _check(records["index"], tables.brushes, "model")
    placements = []
    for record in records:
        mesh = tables.brushes[record["index"]].replace("\\", "/")
        if STAND_IN in "/" + mesh.lower():
            continue
        if mesh.lower().startswith(GAME_ROOT):
            mesh = mesh[len(GAME_ROOT):]
        placements.append(Placement(mesh=mesh, matrix=tuple(record["matrix"].tolist()), kind="brush", name=stem(mesh),
                                    layer=path or None, material=material_name(tables, int(record["material"])),
                                    bounds=tuple(record["bounds"].tolist())))
    return placements


def _matrices(plants, tables):
    _check(plants["index"], tables.vegetation, "plant")
    plants = plants[np.argsort(plants["index"], kind="stable")]
    result = {}
    for group in np.split(plants, np.flatnonzero(np.diff(plants["index"])) + 1):
        if not len(group):
            continue
        turn = group["angle"] * np.float32(2 * math.pi / 255)  # As terrain.dat's vegetation
        cos, sin = np.cos(turn) * group["scale"], np.sin(turn) * group["scale"]
        matrices = np.zeros((len(group), 16), np.float32)
        matrices[:, 0] = matrices[:, 5] = cos
        matrices[:, 1], matrices[:, 4] = sin, -sin
        matrices[:, 10] = group["scale"]
        matrices[:, 12:15] = group["position"]
        matrices[:, 15] = 1
        result[int(group["index"][0])] = (group["position"].astype(np.float32).ravel(), matrices.ravel())
    return result
