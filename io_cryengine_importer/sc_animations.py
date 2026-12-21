"""Star Citizen animated parts: a model's clips as actions, and the ship's parts opened or closed.

An animated armature (the ship, a landing gear leg) is one whose model has a .chrparams beside it;
its databases' clips come in as actions (named after their files, kept with a fake user for the NLA),
listed on the armature in CLIPS_PROPERTY. Its parts (sc_parts: the landing gear, doors...) open or
close by evaluating a clip at its first or last frame into the pose bones, leaving no action assigned
so the pose holds whatever the scene's frame; or play from a frame as NLA strips (animate_parts).
"""

import glob
import json
import os
import xml.etree.ElementTree as ET

import bpy

from . import animations, characters, converter as cry_converter, sc_parts
from .CryXmlB import CryXmlReader
from .sc_items import PORT_PROPERTY

CLIPS_PROPERTY = "sc_clips"
LANDING_GEAR_PROPERTY = "sc_landing_gear"  # On a gear leg's objects: the bone it hangs on
MEET = 0.02  # Channel values (metres, quaternion parts) close enough for two clips' ends to meet
PARTS_PROPERTY = "sc_parts"  # On a ship: JSON {"<armature>|<part>": open?} for the parts switched so far
EXPANDED_PROPERTY = "sc_expanded"  # On a ship: the part groups its panel shows expanded


def import_clips(armature, source, basedir, converter, report):
    """The clips of the model at source (its .chrparams' databases) as actions, listed on the armature.
    Clips already converted with a current converter are reused; missing ones are converted if converter.
    A clip already in the file (the same model's other leg) is shared."""
    databases = _databases(source, basedir)
    if not databases:
        return
    clips = existing_clips(source)
    if not clips and converter:
        try:
            clips = cry_converter.convert_animations(converter, source, databases, basedir)
        except OSError as e:
            report.add_warning(f"Couldn't run Cryengine Converter: {e}")
    names = []
    for clip in clips:
        stem = os.path.splitext(os.path.basename(clip))[0]
        action = _actions().get(stem) or animations.import_animation(clip, armature)
        if action is not None:
            names.append(action.name)
    if armature.animation_data:
        armature.animation_data.action = None
    armature[CLIPS_PROPERTY] = names


def animated(source, basedir):
    """Whether the model at source has clips: a .chrparams beside it naming databases or loose clips on disk."""
    return bool(_databases(source, basedir))


def existing_clips(source):
    """The model's converted clips (<model>_anim_*.usda) if they're all from a converter that writes
    clips (2.2.0), else []."""
    stem = os.path.splitext(cry_converter.usda_path(source))[0]
    clips = sorted(glob.glob(glob.escape(stem) + "_anim_*.usda"))
    minimum = cry_converter.ANIMATION_MINIMUM_VERSION
    return clips if all((cry_converter.usda_version(c) or (0,)) >= minimum for c in clips) else []


def _databases(source, basedir):
    chrparams = os.path.splitext(source)[0] + ".chrparams"
    if not os.path.isfile(chrparams):
        return []
    try:
        root = CryXmlReader.CryXmlSerializer().read_file(chrparams)
    except (OSError, ET.ParseError, ValueError):
        return []
    return characters.clip_sources(root, basedir)


def ship_parts(ship):
    """The parts (sc_parts.Part) of the ship and of the animated armatures it carries."""
    return [part for _, part in _armature_parts(ship)]


def find_parts(ship):
    """[(armature, part)] of the ship, for group_state to share: finding them takes 18 ms on a Carrack."""
    return _armature_parts(ship)


def _armature_parts(ship):
    """[(armature, part)] for the ship and the armatures it carries (never looked up file-wide)."""
    found = []
    for armature in [ship, *(o for o in ship.children_recursive if o.type == 'ARMATURE')]:
        clips = [n for n in armature.get(CLIPS_PROPERTY, ()) if n in _actions()]
        leg = armature.get(LANDING_GEAR_PROPERTY)
        # A container's model (a door: no port, no leg) is named after its object, so copies stay apart
        place = leg or (armature.get(PORT_PROPERTY) or armature.name if armature is not ship else None)
        name = sc_parts.place_name(place) if place else None
        found += [(armature, part) for part in sc_parts.parts(armature.name, clips, leg=bool(leg), name=name)]
    return found


def _chosen(ship, group, label, found=None):
    return [(a, p) for a, p in (_armature_parts(ship) if found is None else found)
            if (group is None or p.group == group) and (label is None or p.label == label)]


def set_parts(ship, opened, group=None, label=None):
    """Pose the ship's parts in group (all for None), or its part called label, open or closed: open is
    the open clip's last frame, closed its first (an opening starts closed; some close clips run the
    wrong way: the Carrack's blast shield ends deployed). A part with one clip uses its ends."""
    state = _state(ship)
    for armature, part in _chosen(ship, group, label):
        if part.open is not None:
            clip, last = part.open, opened
        else:
            clip, last = part.close, not opened
        action = _actions()[clip]
        pose_at(armature, action, action.frame_range[1] if last else action.frame_range[0])
        state[_key(part)] = opened
    ship[PARTS_PROPERTY] = json.dumps(state)


def group_state(ship, group, label=None, found=None):
    """True if the group's parts (or its part called label) are all open, False if all closed, None
    if mixed or not known (a part as modelled). found: the ship's find_parts, if already found."""
    state = _state(ship)
    values = {state.get(_key(p)) for _, p in _chosen(ship, group, label, found)}
    return values.pop() if len(values) == 1 else None


def animate_parts(ship, opened, frame, group=None, label=None):
    """Play the parts' opening (or closing) clips from frame: an NLA strip on each part's armature, on
    a new track where the armature's tracks are taken there. A part without that clip plays its other
    one backwards (the Hornet's legs only have a deploy clip), as does a part whose close clip doesn't
    end where its open clip starts (the Carrack's blast shield: both run from stowed to deployed)."""
    for armature, part in _chosen(ship, group, label):
        clip = part.open if opened else part.close
        reverse = clip is None or (not opened and part.open is not None
                                   and not _meet(_actions()[part.close], _actions()[part.open]))
        if reverse:
            clip = part.close if opened else part.open
        data = armature.animation_data or armature.animation_data_create()
        action = _actions()[clip]
        for track in [*data.nla_tracks, None]:
            track = track or data.nla_tracks.new()
            try:
                track.strips.new(clip, int(frame), action).use_reverse = reverse
                break
            except RuntimeError:  # Overlaps a strip already there
                continue


def _meet(close, open_):
    """Whether the close clip ends as the open clip starts (each keyed channel within MEET)."""
    starts = {(c.data_path, c.array_index): c.evaluate(open_.frame_range[0])
              for bag in animations._channelbags(open_) for c in bag.fcurves}
    return all(abs(c.evaluate(close.frame_range[1]) - starts.get((c.data_path, c.array_index), c.evaluate(close.frame_range[1]))) <= MEET
               for bag in animations._channelbags(close) for c in bag.fcurves)


def _key(part):
    return f"{part.owner}|{part.label}"


def _state(ship):
    try:
        return json.loads(ship.get(PARTS_PROPERTY, "{}"))
    except ValueError:
        return {}


def _actions():
    return bpy.data.actions


def pose_at(armature, action, frame):
    """Set the armature's pose bones to the action's values at frame."""
    for bag in animations._channelbags(action):
        for curve in bag.fcurves:
            try:
                prop = armature.path_resolve(curve.data_path, False)
            except ValueError:
                continue
            owner, attr = prop.data, curve.data_path.rpartition(".")[2]
            values = getattr(owner, attr)
            values[curve.array_index] = curve.evaluate(frame)
            setattr(owner, attr, values)
