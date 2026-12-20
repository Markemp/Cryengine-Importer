"""KCD2 NPC presets: what a soul looks like and wears, from the game's tables and Storm rules. Pure Python.

A soul (Libs/Tables/rpg/soul*.xml: soul_id, soul_name) is a man or a woman by its archetype
(soul_archetype.xml: race 0 is human, gender 1 male, 2 female). Storm rules naming it (hasName) set its
looks (Libs/Storm/appearance: setHead, setHair, setBeard, setBody: CharacterComponent names) and its
inventory (Libs/Storm/equipment: setInventory → InventoryPreset*.xml, whose ClothingPresetRefs, also in
the InventoryPresetRefs it includes, name clothing_preset*.xml entries listing item ids; an item's
Clothing attribute is the piece). The first rule naming the soul wins. Rules matching on anything else
(social class, faction, chance) give generic NPCs random looks and outfits: left out, with a note, as
are pools the game picks one outfit from (Mode="OneChild")."""

import glob
import os
import xml.etree.ElementTree as ElementTree
from collections import namedtuple

# looks: {"Head" / "Hair" / "Beard" / "Body": CharacterComponent name}; clothes: clothing names; notes: what's left out
Preset = namedtuple("Preset", "soul gender looks clothes notes")
# souls: {soul name: (id, archetype)}; ids: {id: name}; archetypes: {id: gender or None}; looks: {soul: {kind: name}};
# inventories: {soul: preset}; presets: {name: element}; outfits: {clothing preset: [item ids]}; items: {id: clothing};
# unreadable: tables that aren't well-formed XML (some of the game's are)
Data = namedtuple("Data", "souls ids archetypes looks inventories presets outfits items unreadable")

GENDERS = {"1": "male", "2": "female"}
HUMAN = "0"
BODIES = {"male": "male_body_npc", "female": "female_body"}  # When no rule sets one
HEADS = {"male": "m_head_000", "female": "f_head_000"}  # The skeletons' own .cdf heads
LOOKS = {"setHead": "Head", "setHair": "Hair", "setBeard": "Beard", "setBody": "Body"}
PLAYERS = {"player_henry": {"Head": "henry", "Body": "henry_body"}}  # The player's looks aren't Storm's
RANDOM = "OneChild"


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

    souls = {s.get("soul_name"): (s.get("soul_id"), s.get("soul_archetype_id"))
             for root in roots("Libs/Tables/rpg/soul.xml", "Libs/Tables/rpg/soul__*.xml") for s in root.iter("soul")}
    archetypes = {a.get("soul_archetype_id"): GENDERS.get(a.get("gender_id")) if a.get("race_id") == HUMAN else None
                  for root in roots("Libs/Tables/rpg/soul_archetype.xml") for a in root.iter("soul_archetype")}
    looks, inventories = {}, {}
    for root in roots("Libs/Storm/appearance/**/*.xml"):
        for names, operations in _named_rules(root):
            for name in names:
                for operation in operations:
                    if operation.tag in LOOKS:
                        looks.setdefault(name, {}).setdefault(LOOKS[operation.tag], operation.get("name"))
    for root in roots("Libs/Storm/equipment/**/*.xml"):
        for names, operations in _named_rules(root):
            preset = next((o.get("preset") for o in operations if o.tag == "setInventory"), None)
            for name in names if preset else ():
                inventories.setdefault(name, preset)
    presets = {p.get("Name"): p for root in roots("Libs/Tables/item/InventoryPreset*.xml") for p in root.iter("InventoryPreset")}
    outfits = {p.get("clothing_preset_name"): [g.text for g in p.iter("Guid")]
               for root in roots("Libs/Tables/item/clothing_preset*.xml") for p in root.iter("clothing_preset")}
    items = {e.get("Id"): e.get("Clothing") for root in roots("Libs/Tables/item/item*.xml") for e in root.iter() if e.get("Clothing")}
    return Data(souls, {i: n for n, (i, _) in souls.items()}, archetypes, looks, inventories, presets, outfits, items, unreadable)


def _named_rules(root):
    """(soul names, operations) of each rule that matches on names only."""
    for rule in root.iter("rule"):
        selectors, operations = rule.find("selectors"), rule.find("operations")
        if selectors is None or operations is None:
            continue
        tests = [e for e in selectors.iter() if e is not selectors]
        if tests and all(e.tag in ("hasName", "or") for e in tests):
            yield {(e.get("name") or e.get("Name") or "") for e in tests if e.tag == "hasName"}, list(operations)


def names(data):
    """The souls a preset can be made for: humans that rules (or the player's looks) name."""
    return sorted(n for n in set(data.looks) | set(data.inventories) | set(PLAYERS) if _gender(data, n))


def preset(data, soul):
    """The Preset of the soul (its name or id), or None for an unknown soul or one that isn't a human."""
    name = data.ids.get(soul, soul)
    gender = _gender(data, name)
    if gender is None:
        return None
    notes = []
    looks = dict(PLAYERS.get(name) or data.looks.get(name, {}))
    if name in PLAYERS:
        notes.append(f"{name}'s clothes are the player's: dress him yourself")
    elif name not in data.looks:
        notes.append(f"no rule names {name}'s looks: in the game they're random")
    elif "Head" not in looks:
        notes.append(f"no rule names {name}'s head: in the game it's random; {HEADS[gender]} stands in")
    looks.setdefault("Head", HEADS[gender])
    looks.setdefault("Body", BODIES[gender])
    clothes = []
    inventory = data.inventories.get(name)
    if inventory is None and name not in PLAYERS:
        notes.append(f"no rule names {name}'s outfit: in the game it's random")
    for outfit in _clothing_presets(data, inventory, notes) if inventory else ():
        for item in data.outfits.get(outfit, []):
            if item in data.items:
                clothes.append(data.items[item])
            else:
                notes.append(f"{outfit}: no item {item}")
    return Preset(name, gender, looks, clothes, notes)


def _gender(data, name):
    soul = data.souls.get(name)
    return data.archetypes.get(soul[1]) if soul else None


def _clothing_presets(data, name, notes, seen=()):
    """The clothing presets an inventory preset names, its included presets' too."""
    inventory = data.presets.get(name)
    if inventory is None or name in seen:
        return []
    if inventory.get("Mode") == RANDOM:
        if inventory.find("ClothingPresetRef") is not None:
            notes.append(f"{name}: the game picks one of its outfits at random")
        return []
    found = [c.get("Name") for c in inventory.findall("ClothingPresetRef")]
    for included in inventory.findall("InventoryPresetRef"):
        found += _clothing_presets(data, included.get("Name"), notes, seen + (name,))
    return found
