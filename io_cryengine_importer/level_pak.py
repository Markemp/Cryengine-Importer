"""Read a level's files straight from its level.pak (no extraction).

No bpy. MWO keeps terrain.dat, mission_mission0.xml and leveldata.xml in
level.pak; KCD2 moves terrain.dat into a terrain.pak next to it.
"""

import os
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass
from typing import Optional

TERRAIN = "terrain/terrain.dat"
MISSION = "mission_mission0.xml"
LEVELDATA = "leveldata.xml"
COVER = "terrain/cover.ctc"
OBJECTS, LAYERS = "objects_mission0.xml", "layers/"


@dataclass(frozen=True)
class LevelFiles:
    terrain: Optional[bytes]
    mission: Optional[bytes]
    leveldata: Optional[bytes]


def open_level(level_pak):
    """The level's terrain.dat, mission and leveldata bytes (None for any it lacks)."""
    found = _read_entries(level_pak, (TERRAIN, MISSION, LEVELDATA))
    if found[TERRAIN] is None and os.path.isfile(terrain_pak(level_pak)):
        found[TERRAIN] = _read_entries(terrain_pak(level_pak), (TERRAIN,))[TERRAIN]
    return LevelFiles(terrain=found[TERRAIN], mission=found[MISSION], leveldata=found[LEVELDATA])


def terrain_pak(level_pak):
    """Where KCD2 keeps a level's terrain.dat and grass."""
    return os.path.join(os.path.dirname(level_pak), "terrain.pak")


def object_files(level_pak):
    """KCD2's entities: objects_mission0.xml and a file per layer (none in other games)."""
    return read_matching(level_pak, lambda name: name == OBJECTS or name.startswith(LAYERS) and name.endswith(".xml")).values()


def terrain_cover(level_pak):
    """The ground's colour map (cover.ctc), or None. Apart from open_level for its size (10-45 MB)."""
    return _read_entries(level_pak, (COVER,))[COVER]


def extract_entries(pak, names, folder):
    """Write the pak's entries named in names (relative paths, matched in any case and
    with either slash) under folder, spelled as given. Returns the paths written;
    names the pak lacks are skipped. Raises ValueError for a name outside folder."""
    root = os.path.realpath(folder)
    targets = []
    for name in names:
        target = os.path.realpath(os.path.join(root, name))
        if os.path.isabs(name) or not target.startswith(root + os.sep):
            raise ValueError(f"{name} is outside {folder}")
        targets.append((name.replace("\\", "/").lower(), target))
    found = _read_entries(pak, [key for key, _ in targets])
    written = []
    for key, target in targets:
        if found[key] is None:
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(found[key])
        written.append(target)
    return written


def level_game_dir(level_pak):
    """The game's root folder: the parent of the Levels folder the pak sits under
    (Levels/<level>/level.pak, or deeper as in Levels/multiplayer/<level>/).
    None if the pak isn't under a Levels folder."""
    folder = os.path.dirname(os.path.abspath(level_pak))
    while True:
        parent = os.path.dirname(folder)
        if os.path.basename(folder).lower() == "levels":
            return parent
        if parent == folder:
            return None
        folder = parent


def _elements(leveldata, tag):
    """leveldata.xml's elements of a tag (none without one). Raises ValueError if it isn't XML."""
    if not leveldata:
        return []
    try:
        return list(ET.fromstring(leveldata).iter(tag))
    except ET.ParseError as e:
        raise ValueError(f"leveldata.xml is not XML: {e}") from e


def surface_types(leveldata):
    """Surface type id -> its detail material (a .mtl path without the extension) from leveldata.xml."""
    return {int(surface.get("SurfaceTypeID", "0")): surface.get("DetailMaterial")
            for surface in _elements(leveldata, "SurfaceType") if surface.get("DetailMaterial")}


def vegetation_models(leveldata):
    """{GUID: model path} of KCD2's plant groups from leveldata.xml (other games' have no GUID)."""
    return {plant.get("GUID"): plant.get("FileName") for plant in _elements(leveldata, "Object")
            if plant.get("GUID") and plant.get("FileName")}


def detail_distance_ratio(mission):
    """How much farther than the engine's default the ground's detail textures reach, from the mission."""
    return next((float(node.get("DetailLayersViewDistRatio", "1")) for node in _elements(mission, "Terrain")), 1.0)


def layer_names(leveldata):
    """Layer id -> name from leveldata.xml. Id 0 (shared by every game-mode layer)
    and any id more than one layer uses are left out."""
    names = {}
    for layer in _elements(leveldata, "Layer"):
        names.setdefault(int(layer.get("Id", "0")), []).append(layer.get("Name", ""))
    return {i: n[0] for i, n in names.items() if i != 0 and len(n) == 1}


def layer_parents(leveldata):
    """Layer name -> its parent layer's name, or None, from leveldata.xml (Crysis 3 nests its layers)."""
    return {layer.get("Name", ""): layer.get("Parent") or None for layer in _elements(leveldata, "Layer")}


def read_matching(pak, wanted):
    """{name: bytes} of the pak's entries whose name (lower case, forward slashes) wanted accepts."""
    with zipfile.ZipFile(pak) as archive:
        return {name: _read(archive, info) for info in archive.infolist()
                for name in [info.filename.replace("\\", "/").lower()] if wanted(name)}


def _read_entries(pak, wanted):
    """{wanted name: bytes or None}, names matched case-insensitively and with
    either slash."""
    try:
        archive = zipfile.ZipFile(pak)
    except zipfile.BadZipFile as e:
        raise ValueError(f"{pak} is not a pak (zip) file") from e
    with archive:
        by_name = {info.filename.replace("\\", "/").lower(): info for info in archive.infolist()}
        return {name: _read(archive, by_name[name]) if name in by_name else None for name in wanted}


def _read(archive, info):
    try:
        return archive.read(info)
    except zipfile.BadZipFile:
        return _read_raw(archive, info)


def _read_raw(archive, info):
    """Read an entry whose local header zipfile refuses (KCD2 spells its names with
    backslashes there): skip the header and inflate the data ourselves."""
    with open(archive.filename, "rb") as f:
        f.seek(info.header_offset)
        header = f.read(30)
        name_length, extra_length = struct.unpack_from("<HH", header, 26)
        f.seek(info.header_offset + 30 + name_length + extra_length)
        data = f.read(info.compress_size)
    if info.compress_type == zipfile.ZIP_STORED:
        return data
    if info.compress_type == zipfile.ZIP_DEFLATED:
        return zlib.decompress(data, -15)
    raise ValueError(f"{info.filename}: unsupported compression {info.compress_type}")
