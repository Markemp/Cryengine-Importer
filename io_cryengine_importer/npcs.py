"""KCD2 NPC presets: what a soul looks like and wears, from the game's tables and Storm rules. Pure Python.

A soul (Libs/Tables/rpg/soul*.xml: soul_id, soul_name, social class, faction) is a man or a woman by its
archetype (soul_archetype.xml: race 0 is human, gender 1 male, 2 female). Storm (Libs/Storm/storm.xml) loads
its rule files in a set order, the appearance task's and the equipment task's; every rule whose selectors
match the soul applies, a later one's operation replacing an earlier one's: setHead, setHair, setBeard,
setBody (CharacterComponent names, maybe wildcards) and setInventory (InventoryPreset*.xml, whose
ClothingPresetRefs, also in the InventoryPresetRefs it includes, name clothing_preset*.xml entries listing
item ids; an item's Clothing attribute is the piece). Selectors are and/or/not of tests on the soul (name,
archetype, social class, faction or a parent of it, a random value) and the custom selectors Storm's common
files define; tests on what the tables don't hold (voices, zones, combat levels) never match.

What the game draws at random is drawn from a seed, so the same seed gives the same person: the soul's
random value, a wildcard look (among the pieces tagged for its social class's paleness and roughness, else
the untagged ones, by DistributionWeight) and one child of a Mode="OneChild" inventory (by Weight)."""

import fnmatch
import glob
import os
import random
import xml.etree.ElementTree as ElementTree
from collections import namedtuple

# looks: {"Head" / "Hair" / "Beard" / "Body": CharacterComponent name}; clothes: clothing names; notes: what's left out
Preset = namedtuple("Preset", "soul gender looks clothes notes")
Soul = namedtuple("Soul", "id archetype social_class faction")
Piece = namedtuple("Piece", "name paleness roughness ages weight")  # Tag sets (None: untagged), a variant's own or its ancestors'
# souls: {name: Soul}; ids: {id: name}; archetypes: {id: (name, gender or None)}; classes: {id: (name, paleness,
# roughness)}; factions: {faction: parent}; customs: {selector: element}; appearance, equipment: rules in Storm's
# order; named: souls rules name by name alone; presets: {name: element}; outfits: {clothing preset: [item ids]};
# items: {id: clothing}; pieces: {(gender, kind): [Piece]}; unreadable: tables that aren't well-formed XML
Data = namedtuple("Data", "souls ids archetypes classes factions customs appearance equipment named presets outfits items "
                          "pieces unreadable")
_Subject = namedtuple("_Subject", "name soul value")

GENDERS = {"1": "male", "2": "female"}
HUMAN = "0"
BODIES = {"male": "male_body_npc", "female": "female_body"}  # When no rule sets one
HEADS = {"male": "m_head_000", "female": "f_head_000"}  # The skeletons' own .cdf heads
LOOKS = {"setHead": "Head", "setHair": "Hair", "setBeard": "Beard", "setBody": "Body"}
PLAYERS = {"player_henry": {"Head": "henry", "Body": "henry_body"}}  # The player's looks aren't Storm's
RANDOM = "OneChild"
STORM = "Libs/Storm/"


def skeleton(gender):
    """The game-relative skeleton a man or a woman is built on."""
    return f"Objects/characters/humans/{gender}/skeleton/{gender}.chr"


def read(basedir):
    """The tables and rules presets come from, read from the extracted game at basedir."""
    unreadable = []

    def roots(*patterns):
        for pattern in patterns:
            for path in sorted(glob.glob(os.path.join(basedir, pattern), recursive=True)):
                try:
                    yield ElementTree.parse(path).getroot()
                except ElementTree.ParseError:
                    unreadable.append(path)

    def sources(element):
        paths = [s.get("path").replace("\\", "/") for s in element.iter("source")] if element is not None else []
        return [root for path in paths for root in roots(STORM + path)]

    storm = next(roots(STORM + "storm.xml"), None)
    tasks = {t.get("name"): t for t in storm.iter("task")} if storm is not None else {}
    customs = {c.get("name"): c for root in sources(storm.find("common") if storm is not None else None)
               for c in root.iter("customSelector")}
    appearance = [rule for root in sources(tasks.get("appearance")) for rule in root.iter("rule")]
    equipment = [rule for root in sources(tasks.get("equipment")) for rule in root.iter("rule")]
    souls = {s.get("soul_name"): Soul(s.get("soul_id"), s.get("soul_archetype_id"), s.get("social_class_id"), s.get("factionName"))
             for root in roots("Libs/Tables/rpg/soul.xml", "Libs/Tables/rpg/soul__*.xml") for s in root.iter("soul")}
    archetypes = {a.get("soul_archetype_id"): (a.get("soul_archetype_name"),
                                               GENDERS.get(a.get("gender_id")) if a.get("race_id") == HUMAN else None)
                  for root in roots("Libs/Tables/rpg/soul_archetype.xml") for a in root.iter("soul_archetype")}
    classes = {c.get("social_class_id"): (c.get("social_class_name"), c.get("paleness"), c.get("roughness"))
               for root in roots("Libs/Tables/rpg/social_class.xml") for c in root.iter("social_class")}
    factions = {child.get("Name"): parent.get("Name") for root in roots("Libs/Tables/rpg/FactionTree*.xml")
                for parent in root.iter("Faction") for children in parent.findall("Children") for child in children.findall("Faction")}
    presets = {p.get("Name"): p for root in roots("Libs/Tables/item/InventoryPreset*.xml") for p in root.iter("InventoryPreset")}
    outfits = {p.get("clothing_preset_name"): [g.text for g in p.iter("Guid")]
               for root in roots("Libs/Tables/item/clothing_preset*.xml") for p in root.iter("clothing_preset")}
    items = {e.get("Id"): e.get("Clothing") for root in roots("Libs/Tables/item/item*.xml") for e in root.iter() if e.get("Clothing")}
    pieces = {}
    for root in roots("Libs/Tables/Character/CharacterComponent.xml"):
        for component in root.iter("Component"):
            gender = (component.get("Gender") or "").lower()
            for kind in LOOKS.values() if component.get("Race") == "Human" and gender in BODIES else ():
                pieces[(gender, kind)] = list(_pieces(component, kind, {}))
    named = {n for rule in appearance + equipment for n in _names(rule)}
    return Data(souls, {s.id: n for n, s in souls.items()}, archetypes, classes, factions, customs, appearance, equipment,
                named, presets, outfits, items, pieces, unreadable)


def _pieces(element, kind, inherited):
    """The element's pieces of that kind and their variants (in DerivedComponents), tags inherited."""
    for e in element.findall(kind) + [d for derived in element.findall("DerivedComponents") for d in derived.findall(kind)]:
        tags = {**inherited, **{k: e.get(k) for k in ("Paleness", "Roughness", "Age", "DistributionWeight") if e.get(k)}}
        yield Piece(e.get("Name"), _tags(tags.get("Paleness")), _tags(tags.get("Roughness")), _tags(tags.get("Age")),
                    float(tags.get("DistributionWeight", 1)))
        yield from _pieces(e, kind, tags)


def _tags(value):
    return set(value.split()) if value else None


def _names(rule):
    """The souls a rule matching on names alone names."""
    selectors = rule.find("selectors")
    tests = [e for e in selectors.iter() if e is not selectors] if selectors is not None else []
    if not tests or not all(e.tag in ("hasName", "or") for e in tests):
        return set()
    return {n for e in tests if e.tag == "hasName" for n in [e.get("name") or e.get("Name") or ""] if "*" not in n}


def names(data):
    """The souls a preset can be made for by name: humans that rules (or the player's looks) name."""
    return sorted(n for n in data.named | set(PLAYERS) if _gender(data, n))


def named(data, soul):
    """Whether rules name the soul (its name or id), rather than giving it a generic NPC's random looks."""
    name = data.ids.get(soul, soul)
    return name in data.named or name in PLAYERS


def preset(data, soul, seed=None):
    """The Preset of the soul (its name or id), or None for an unknown soul or one that isn't a human. What the
    game draws at random is drawn from seed (by default the soul's name)."""
    name = data.ids.get(soul, soul)
    gender = _gender(data, name)
    if gender is None:
        return None
    seed = seed or name
    subject = _Subject(name, data.souls[name], random.Random(f"{seed}/value").random())
    looks, inventory = {}, None
    for rule in data.appearance:
        for operation in _operations(data, rule, subject):
            if operation.tag in LOOKS:
                looks[LOOKS[operation.tag]] = operation.get("name") or operation.get("Name")
    for rule in data.equipment:
        for operation in _operations(data, rule, subject):
            if operation.tag == "setInventory":
                inventory = operation.get("preset")
    social_class = data.classes.get(subject.soul.social_class)
    drawn = {}
    for kind in sorted((k for k, v in looks.items() if v), key=lambda k: k != "Head"):  # The head's age limits the rest
        head = next((p for p in data.pieces.get((gender, "Head"), []) if p.name == drawn.get("Head")), None)
        pattern = looks[kind]
        drawn[kind] = pick(data, gender, kind, pattern, social_class, seed, head and head.ages) if "*" in pattern else pattern
    looks = {k: v for k, v in drawn.items() if v}
    notes = []
    if name in PLAYERS:
        looks, inventory = dict(PLAYERS[name]), None
        notes.append(f"{name}'s clothes are the player's: dress him yourself")
    elif not named(data, name):
        notes.append(f"no rule names {name}: its looks and outfit are drawn at random, as the game does")
    if "Head" not in looks:
        notes.append(f"no head fits {name}; {HEADS[gender]} stands in")
    looks.setdefault("Head", HEADS[gender])
    looks.setdefault("Body", BODIES[gender])
    if inventory is None and name not in PLAYERS:
        notes.append(f"no rule gives {name} an outfit")
    clothes = []
    for outfit in _clothing_presets(data, inventory, seed) if inventory else ():
        for item in data.outfits.get(outfit, []):
            if item in data.items:
                clothes.append(data.items[item])
            else:
                notes.append(f"{outfit}: no item {item}")
    return Preset(name, gender, looks, clothes, notes)


def pick(data, gender, kind, pattern, social_class, seed, ages=None):
    """The piece of that kind whose name fits pattern (a Storm wildcard), drawn as the game draws it: among
    those tagged for the social class's (name, paleness, roughness) (the untagged ones if none is) and of one
    of ages (the head's), by DistributionWeight. None if none fits."""
    found = [p for p in data.pieces.get((gender, kind), []) if p.weight > 0 and fnmatch.fnmatchcase(p.name.lower(), pattern.lower())
             and (not ages or not p.ages or ages & p.ages)]
    _, paleness, roughness = social_class or (None, None, None)
    fitting = [p for p in found if (p.paleness or p.roughness) and _fits(p.paleness, paleness) and _fits(p.roughness, roughness)]
    choices = fitting or [p for p in found if not (p.paleness or p.roughness)]
    if not choices:
        return None
    return random.Random(f"{seed}/{kind}").choices(choices, [p.weight for p in choices])[0].name


def _fits(tags, value):
    return tags is None or value is None or value in tags


def _gender(data, name):
    soul = data.souls.get(name)
    return data.archetypes.get(soul.archetype, (None, None))[1] if soul else None


def _operations(data, rule, subject):
    """The rule's operations if its selectors match the subject, else none."""
    selectors, operations = rule.find("selectors"), rule.find("operations")
    if selectors is None or operations is None:
        return []
    return list(operations) if _group(data, subject, selectors, rule.get("Mode"), ()) else []


def _group(data, subject, element, mode, seen):
    tests = (_test(data, subject, child, seen) for child in element)
    return any(tests) if (mode or "and").strip().lower() == "or" else all(tests)


def _test(data, subject, element, seen):
    """Whether a selector matches the subject."""
    tag, soul = element.tag, subject.soul
    if tag in ("and", "or"):
        return _group(data, subject, element, tag, seen)
    if tag == "not":
        return not _group(data, subject, element, "and", seen)
    if tag in data.customs and tag not in seen:
        custom = data.customs[tag]
        return _group(data, subject, custom, custom.get("mode"), seen + (tag,))
    name = element.get("name") or element.get("Name") or ""
    if tag == "hasName":
        return fnmatch.fnmatchcase(subject.name.lower(), name.lower())
    if tag == "hasSoulArchetype":
        return data.archetypes.get(soul.archetype, (None,))[0] == name
    if tag == "hasSocialClass":
        return data.classes.get(soul.social_class, (None,))[0] == name
    if tag == "hasFaction":
        faction, seen_factions = soul.faction, set()
        while faction and faction not in seen_factions:
            if faction == name:
                return True
            seen_factions.add(faction)
            faction = data.factions.get(faction)
        return False
    if tag == "hasRandomValue":
        return float(element.get("min", 0)) <= subject.value < float(element.get("max", 1))
    return False  # Voices, zones, combat levels...: not in the tables


def _clothing_presets(data, name, seed, seen=()):
    """The clothing presets an inventory preset names, its included presets' too; one child of a OneChild
    preset, drawn by weight."""
    inventory = data.presets.get(name)
    if inventory is None or name in seen:
        return []
    children = [c for c in inventory if c.tag.endswith("PresetRef")]
    if inventory.get("Mode") == RANDOM:
        weights = [float(c.get("Weight", 1)) for c in children]
        if not any(w > 0 for w in weights):
            return []
        children = random.Random(f"{seed}/{name}").choices(children, weights)
    found = []
    for child in children:
        if child.tag == "ClothingPresetRef":
            found.append(child.get("Name"))
        elif child.tag == "InventoryPresetRef":
            found += _clothing_presets(data, child.get("Name"), seed, seen + (name,))
    return found
