"""Star Citizen ship parts: the clips of one animated armature (the ship, a landing gear leg, an
item) as switchable parts, sorted into groups. No bpy.

A part is what an open/close pair of clips moves (the Aurora's comp_left_open and comp_left_close),
or one landing gear leg (deploy or extend, and retract). A clip's last word says which side it is;
clips saying neither (vtol, compress) are no part. Groups go by the part's name.
"""

from dataclasses import dataclass

OPEN_WORDS = ("open", "deploy", "extend")  # The side that ends open (gear: down)
CLOSE_WORDS = ("close", "retract")
LANDING_GEAR = "Landing Gear"
GROUPS = ((LANDING_GEAR, ("landing", "gear")),
          ("Doors", ("door", "canopy", "ramp", "hatch")),
          ("Compartments", ("comp", "panel", "cooler", "fuel", "storage")))
OTHER = "Other"


@dataclass(frozen=True)
class Part:
    owner: str  # The armature whose clips these are
    label: str
    group: str
    open: str  # Action names, or None for a side the part lacks
    close: str


def parts(owner, clip_names, leg=False):
    """The parts owner's clips (action names, <model>_anim_<clip>) make, in name order; a landing
    gear leg (leg) is one part named after owner."""
    sides = {}
    for name in clip_names:
        model, _, clip = name.rpartition("_anim_")
        base, _, word = clip.lower().rpartition("_")
        word = word.split(".")[0]  # A copy's .001
        if word not in OPEN_WORDS + CLOSE_WORDS:
            continue
        stem = model.lower().split(".")[0] + "_"
        base = base[len(stem):] if base.startswith(stem) else base
        side = sides.setdefault("" if leg else base, [None, None])
        side[0 if word in OPEN_WORDS else 1] = side[0 if word in OPEN_WORDS else 1] or name
    return [Part(owner, _label(base) or owner, LANDING_GEAR if leg else _group(base), opened, closed)
            for base, (opened, closed) in sorted(sides.items())]


def _label(base):
    return " ".join(w.capitalize() for w in base.split("_") if w)


def _group(base):
    return next((group for group, words in GROUPS if any(w in base for w in words)), OTHER)
