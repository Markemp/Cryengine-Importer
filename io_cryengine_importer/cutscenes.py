"""KCD2 cutscenes: the TrackView sequences a level keeps in its cutscene layers (level.pak's
layers/cin_*.xml). No bpy.

A cutscene places its actors (AnimChar entities) and cameras (CameraSource), and its sequence plays
them: each actor's Animation track keys pieces of clips, cameras key their field of view, and the
Director cuts between cameras. Cameras and many actors also key their position and rotation (world
space; Euler degrees, XYZ as Blender's), one sub-track per axis.
"""

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Optional

from . import level_pak

LAYER_PREFIX = "layers/cin_"


@dataclass(frozen=True)
class ClipKey:
    """From time (seconds in the cutscene), play clip from start to end (seconds in the clip) at
    speed, repeating until the next key if loop. A key without a clip stops the one before."""
    time: float
    clip: Optional[str]
    start: float
    end: float
    speed: float
    loop: bool


@dataclass(frozen=True)
class Actor:
    """A character the cutscene places: its soul (the body preset KCD2 builds it from), position,
    rotation (w, x, y, z), clip keys, and its position and rotation keys (see CutsceneCamera)."""
    name: str
    soul: str
    position: tuple
    rotation: tuple
    keys: tuple
    position_keys: tuple = ((), (), ())
    rotation_keys: tuple = ((), (), ())


@dataclass(frozen=True)
class CutsceneCamera:
    """A camera: position, rotation (w, x, y, z), field of view (degrees) and its keys ((time, degrees)),
    and per axis its position keys ((time, metres)) and rotation keys ((time, Euler degrees))."""
    name: str
    position: tuple
    rotation: tuple
    fov: float
    fov_keys: tuple
    position_keys: tuple = ((), (), ())
    rotation_keys: tuple = ((), (), ())


@dataclass(frozen=True)
class Cutscene:
    """A cutscene: its length (seconds), actors, cameras and the Director's cuts ((time, camera name))."""
    name: str
    length: float
    actors: tuple
    cameras: tuple
    cuts: tuple


def cutscene_names(pak):
    """The cutscenes (sequence names) the level.pak's cutscene layers hold, sorted."""
    return sorted(s.get("Name") for _, s in _sequences(pak))


def read_cutscene(pak, name):
    """The level.pak's cutscene of that name, or None."""
    found = next(((root, s) for root, s in _sequences(pak) if s.get("Name") == name), None)
    if found is None:
        return None
    root, sequence = found
    entities = {e.get("EntityGuid"): e for e in root.iter("Entity")}
    actors, cameras, cuts = [], [], ()
    for node in sequence.find("Nodes"):
        kind, entity = node.get("Type"), entities.get(node.get("EntityGUID"))
        if kind == "Director":
            cuts = tuple((float(k.get("time")), k.get("node")) for k in _keys(node, "Camera"))
        elif kind == "Camera" and entity is not None:
            fov_keys = tuple((float(k.get("time")), float(k.get("value").split(",")[1])) for k in _keys(node, "FOV"))
            cameras.append(CutsceneCamera(node.get("Name"), *_placement(entity), float(node.get("FOV", 60)), fov_keys,
                                          _axis_keys(node, "Position"), _axis_keys(node, "Rotation")))
        elif kind == "Entity" and entity is not None and _keys(node, "Animation"):
            body = entity.find("Properties/Body")
            soul = body.get("guidBodyPresetId", "") if body is not None else ""
            actors.append(Actor(node.get("Name"), soul, *_placement(entity),
                                tuple(_clip_key(k) for k in _keys(node, "Animation")),
                                _axis_keys(node, "Position"), _axis_keys(node, "Rotation")))
    return Cutscene(name, float(sequence.get("EndTime", 0)), tuple(actors), tuple(cameras), cuts)


def _sequences(pak):
    """(layer root, Sequence element) for each sequence in the level's cutscene layers."""
    layers = level_pak.read_matching(pak, lambda n: n.startswith(LAYER_PREFIX) and n.endswith(".xml"))
    return [(root, s) for data in layers.values() for root in [ET.fromstring(data)] for s in root.iter("Sequence")]


def _keys(node, param):
    return [k for track in node.findall("Track") if track.get("paramType") == param for k in track.findall("Key")]


def _axis_keys(node, param):
    """((time, value), ...) for each axis (x, y, z) of a node's track (one sub-track per axis)."""
    track = next((t for t in node.findall("Track") if t.get("paramType") == param), None)
    subs = track.findall("NewSubTrack") if track is not None else []
    axes = [tuple((float(k.get("time")), float(k.get("value").split(",")[1])) for k in s.findall("Key")) for s in subs]
    return tuple((axes + [(), (), ()])[:3])


def _clip_key(key):
    clip = key.get("anim")
    length = float(key.get("length", 0))
    return ClipKey(float(key.get("time")), clip, float(key.get("start", 0)), float(key.get("end", length)),
                   float(key.get("speed", 1)), key.get("loop") == "1")


def _placement(entity):
    position = tuple(float(v) for v in entity.get("Pos", "0,0,0").split(","))
    rotation = tuple(float(v) for v in entity.get("Rotate", "1,0,0,0").split(","))
    return position, rotation
