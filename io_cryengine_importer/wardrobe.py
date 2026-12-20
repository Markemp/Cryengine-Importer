"""KCD2's wardrobe data: the clothing a character can wear (Libs/Tables/Character/
CharacterComponent.xml) and the equipment slot each piece goes in (Libs/Tables/item/
equipment_slot.xml). Pure Python."""

import posixpath
import xml.etree.ElementTree as ElementTree
from collections import namedtuple

COMPONENTS = "Libs/Tables/Character/CharacterComponent.xml"
EQUIPMENT_SLOTS = "Libs/Tables/item/equipment_slot.xml"
MODEL_FOLDER = "Objects/characters/"  # Components' FilePaths are relative to it

# elements: ((model, material), ...) game-relative; variant_of: the clothing whose models a
# derived _mNN variant wears (only its tints differ); folder: its component's FilePath;
# features: {feature name: Feature}, a variant's overriding its base's; kind: Clothing, or Head, Hair,
# Beard or Body (a character's own looks); tint: its Diffuse colour ("#RRGGBB": a hair colour), or None
Clothing = namedtuple("Clothing", "name elements variant_of folder features kind tint")
LOOKS = ("Head", "Hair", "Beard", "Body")
DUMMY = "dummy"  # A body element standing for no model
# A piece's use of a ClothingMaterial for one feature: tile (u, v) multiplies the material's,
# offset (u, v) and rotate (degrees) add to it. A feature naming no material keeps its base's.
Feature = namedtuple("Feature", "material tile offset rotate")
PLACEHOLDER = "Placeholder"  # Templates' materials: their real pieces are the derived ones
Rules = namedtuple("Rules", "slots requires")  # armour type -> slot; slot -> (filled, empty)

# Armour types equipment_slot.xml gives no slot (the game maps them in code)
EXTRA_SLOTS = {
    "Coat": "body_coat", "Waffenrock": "body_coat", "Habit": "body_coat",
    "Gloves": "gloves", "Gauntlets": "gloves",
    "Shoes": "boot", "F_Shoes": "boot", "BootsAnkle": "boot", "BootsKnee": "boot",
    "CollarPadded": "collar", "CollarMail": "collar", "Hood": "head_hood",
    "Belt": "belt", "Pouch": "pouch", "Ring": "ring", "Necklace": "necklace", "Spurs": "spur",
    "Bridle": "horse_head", "Saddle": "horse_saddle", "HorseShoe": "horse_shoe",
    "Caparison": "horse_torso", "HorsePlate": "horse_torso", "HorsePadded": "horse_torso",
}


def catalogue(text):
    """Every clothing piece in CharacterComponent.xml's text, variants included."""
    found = []

    def visit(element, folder):
        for child in element:
            if child.tag == "Component":
                visit(child, child.get("FilePath", folder))
            elif child.tag in ("Clothing",) + LOOKS:
                add(child, folder, None, (), {})
            else:
                visit(child, folder)

    def add(element, folder, base, inherited, features):
        """base: the nearest enclosing clothing with models of its own (groupings like Decor have none)."""
        folder = element.get("FilePath", folder).replace("\\", "/").rstrip("/") + "/"
        own = tuple((_path(folder, e.get("Model")), _path(folder, e.get("Material", "")) if e.get("Material") else "")
                    for e in element.iterfind("Elements/*") if e.get("Model") and e.get("Model") != DUMMY)
        has_own = any(e.get("Model") for e in element.iterfind("Elements/*"))  # A dummy is its own: none
        features = dict(features)
        for f in element.iterfind("Features/Feature"):
            inherited_material = features[f.get("Name")].material if f.get("Name") in features else None
            number = lambda key, default: float(f.get(key, default))
            features[f.get("Name")] = Feature(f.get("Material", inherited_material), (number("TileU", 1), number("TileV", 1)),
                                              (number("OffsetU", 0), number("OffsetV", 0)), number("RotateUV", 0))
        found.append(Clothing(element.get("Name"), own if has_own else inherited, None if has_own else base, folder,
                              features, element.tag, element.get("Diffuse")))
        for derived in element.iterfind(f"DerivedComponents/{element.tag}"):
            add(derived, folder, element.get("Name") if has_own else base, own if has_own else inherited, features)

    visit(ElementTree.fromstring(text.lstrip("\ufeff").encode("utf-8")), "")
    return found


def _path(folder, relative):
    """A component's file, game-relative (some go up a folder: ../uberlod/...)."""
    return MODEL_FOLDER + posixpath.normpath(folder + relative)


def _owner(folder):
    """The model folder a component's wearers live in: humans/male/clothing/ and humans/male/head/x/ → humans/male/."""
    parts = folder.lower().split("/")
    return "/".join(parts[:2]) + "/" if len(parts) > 2 else ""


def _fits(component, chr_path):
    """Whether the character (by its .chr) can wear the component: its race's and gender's, not a template."""
    owner = _owner(component.folder)
    return (bool(component.elements) and not _template(component) and bool(owner)
            and f"characters/{owner}" in chr_path.replace("\\", "/").lower())


def names(clothes, chr_path):
    """The clothing a character (by its .chr) can wear: its race's and gender's."""
    return [c.name for c in clothes if c.kind == "Clothing" and _fits(c, chr_path)]


def _template(clothing):
    """A template piece: every feature uses a placeholder material."""
    return bool(clothing.features) and all((f.material or "").startswith(PLACEHOLDER) for f in clothing.features.values())


def find(clothes, name, chr_path):
    """The clothing (or head, hair...) called name that the character (by its .chr) can wear, or None."""
    return next((c for c in clothes if c.name == name and _fits(c, chr_path)), None)


def fitted(beard, head):
    """A beard's elements on a head: its models are fitted to each head (head/<head>/beards/<beard>.skin),
    its materials are its own."""
    own, target = MODEL_FOLDER + beard.folder, posixpath.dirname(head.elements[0][0]) + "/"
    return tuple((target + model[len(own):] if model.startswith(own) else model, material) for model, material in beard.elements)


def slot_rules(text):
    """equipment_slot.xml's text as Rules, with EXTRA_SLOTS for the types it leaves out."""
    slots, requires = dict(EXTRA_SLOTS), {}
    for slot in ElementTree.fromstring(text.encode("utf-8")).iter("EquipmentSlot"):
        name = slot.get("Name")
        slots.update((t, name) for t in slot.get("ArmorTypes", "").split())
        requires[name] = (tuple(slot.get("RequiresFilledSlot", "").split()), tuple(slot.get("RequiresEmptySlot", "").split()))
    return Rules(slots, requires)


def armor_type(name, rules):
    """A clothing name's armour type: the longest the name starts with (TunicShort05_m09 →
    TunicShort, HoodGodwin_m01 → Hood), or None."""
    return max((t for t in rules.slots if name.startswith(t)), key=len, default=None)


def slot_for(name, rules):
    """The slot a clothing piece goes in; one the game doesn't place keeps its own name."""
    return rules.slots.get(armor_type(name, rules), name)


def broken_rules(worn, rules):
    """Descriptions of the game's slot rules the worn slots break (they're still worn)."""
    problems = []
    for slot in sorted(worn):
        filled, empty = rules.requires.get(slot, ((), ()))
        problems += [f"{slot} needs {s} filled" for s in filled if s not in worn]
        problems += [f"{slot} needs {s} empty" for s in empty if s in worn]
    return problems
