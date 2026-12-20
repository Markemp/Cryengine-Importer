"""Star Citizen animated parts: a model's clips as actions, and the landing gear posed down or up.

A part (the ship, a landing gear leg) is an armature whose model has a .chrparams beside it; its
databases' clips come in as actions (named after their files, kept with a fake user for the NLA),
listed on the armature in CLIPS_PROPERTY. Posing the gear evaluates a clip at its first or last frame
into the pose bones and leaves no action assigned, so the pose holds whatever the scene's frame.
"""

import glob
import os
import xml.etree.ElementTree as ET

from . import animations, characters, converter as cry_converter
from .CryXmlB import CryXmlReader

CLIPS_PROPERTY = "sc_clips"
LANDING_GEAR_PROPERTY = "sc_landing_gear"  # On a gear leg's objects: the bone it hangs on
GEAR_DOWN_PROPERTY = "sc_gear_down"  # On a ship with landing gear: whether it's down
DOWN_WORDS = ("deploy", "extend", "open")  # A clip ending with the gear down (or its doors open)
UP_WORDS = ("retract", "close")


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
    return characters.animation_databases(root, basedir)


def set_landing_gear(ship, down=True):
    """Pose the ship's landing gear (its legs and its own clips naming "landing": the gear doors)
    down or up."""
    legs = [o for o in ship.children_recursive if o.type == 'ARMATURE' and o.get(LANDING_GEAR_PROPERTY)]
    posed = _pose_gear(ship, down, lambda name: "landing" in name.lower())
    for leg in legs:
        posed = _pose_gear(leg, down, lambda name: True) or posed
    if posed or GEAR_DOWN_PROPERTY in ship:
        ship[GEAR_DOWN_PROPERTY] = down


def _pose_gear(armature, down, is_gear_clip):
    """Down: a deploy clip's last frame, else a retract clip's first; up the other way round.
    Whether the armature had a clip to pose with."""
    clips = [n for n in armature.get(CLIPS_PROPERTY, ()) if is_gear_clip(n) and n in _actions()]
    deploy = next((n for n in clips if _has_word(n, DOWN_WORDS)), None)
    retract = next((n for n in clips if _has_word(n, UP_WORDS)), None)
    wanted, last = (deploy, True) if down else (retract, True)
    if wanted is None:
        wanted, last = (retract, False) if down else (deploy, False)
    if wanted is None:
        return False
    action = _actions()[wanted]
    pose_at(armature, action, action.frame_range[1] if last else action.frame_range[0])
    return True


def _has_word(name, words):
    clip = name.lower().rpartition("_anim_")[2]
    return any(w in clip for w in words)


def _actions():
    import bpy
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
