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
# Words are matched inside names, so none may hide in a common one ("rack" is in Carrack, "lift" in Starlifter)
GROUPS = ((LANDING_GEAR, ("landing", "gear")),
          ("Doors", ("door", "canopy", "ramp", "hatch", "gate", "shutter", "iris")),
          ("Elevators", ("elevator", "platform")),
          ("Compartments", ("comp", "panel", "cooler", "fuel")),
          ("Storage", ("storage", "locker", "gunrack", "weaponrack", "weapon_rack", "crate", "box", "container",
                       "cabinet", "cupboard", "drawer", "safe", "case", "itembank", "canister", "wardrobe", "wall_kit")),
          ("Seats and Beds", ("seat", "chair", "stool", "bench", "bed")),
          ("Screens", ("screen", "dashboard", "console", "monitor", "kiosk", "terminal", "display")))
OTHER = "Other"
GROUP_ORDER = (*(name for name, _ in GROUPS), OTHER)  # As the panel lists them


@dataclass(frozen=True)
class Part:
    owner: str  # The armature whose clips these are
    label: str
    group: str
    open: str  # Action names, or None for a side the part lacks
    close: str


def parts(owner, clip_names, leg=False, name=None):
    """The parts owner's clips (action names, <model>_anim_<clip>) make, in name order. name (place_name
    of an item's port or a leg's bone) names an item's parts, and is a landing gear leg's (leg: one part)."""
    sides = {}
    for clip_name in clip_names:
        model, _, clip = clip_name.rpartition("_anim_")
        base, _, word = clip.lower().rpartition("_")
        word = word.split(".")[0]  # A copy's .001
        if word == "back" and base.endswith("_sweep"):  # The Hornet's wings; chairs also turn back
            word = OPEN_WORDS[0]
        if word not in OPEN_WORDS + CLOSE_WORDS:
            continue
        model = model.lower().split(".")[0]
        key = ("", model) if leg else (_without_shared_words(base, model), model)
        side = sides.setdefault(key, [None, None])
        side[0 if word in OPEN_WORDS else 1] = side[0 if word in OPEN_WORDS else 1] or clip_name
    return [Part(owner, _part_label(owner, base, name, leg), LANDING_GEAR if leg else _group(base, f"{model} {name}"),
                 opened, closed)
            for (base, model), (opened, closed) in sorted(sides.items())]


def matches(label, query):
    """Whether the label holds every word of the search query, case ignored (an empty query matches all)."""
    return all(word in label.lower() for word in query.lower().split())


def place_name(port):
    """A port's or bone's name as a label: hardpoint_door_left is Door Left."""
    words = [w for w in port.split("_") if w]
    if words and words[0].lower() in ("hardpoint", "helper"):
        words = words[1:]
    return " ".join(w.capitalize() for w in words)


def _without_shared_words(base, model):
    """base without the words it starts with in common with the model's name (clips repeat it)."""
    words, stem = base.split("_"), model.split("_")
    shared = next((i for i, (a, b) in enumerate(zip(words, stem)) if a != b), min(len(words), len(stem)))
    return "_".join(words[shared:])


def _part_label(owner, base, name, leg):
    label = _label(base)
    if leg or not label:
        return name or owner
    if name is None:
        return label
    return name if set(label.lower().split()) <= set(name.lower().split()) else f"{name} {label}"


def _label(base):
    return " ".join(w.capitalize() for w in base.split("_") if w)


def _group(*texts):
    """The group the first text naming one says (the clip's own words, then its model's), else Other."""
    for text in texts:
        found = next((group for group, words in GROUPS if any(w in text.lower() for w in words)), None)
        if found:
            return found
    return OTHER
