"""Crysis 3's weapons: the one an equipment pack puts in a character's hand. No bpy.

An AI entity's equipment pack (Libs/EquipmentPacks/<pack>.xml) names its primary item; the
item's script (Scripts/Entities/Items/**/<item>.xml) gives its third-person model, and the
game's actor script puts it in the character's "weapon" attachment, on weapon_bone.
"""

import glob
import os
import xml.etree.ElementTree as ET

PACKS = os.path.join("Libs", "EquipmentPacks")
ITEMS = os.path.join("Scripts", "Entities", "Items")
HAND = "weapon"  # The .cdf attachment the weapon goes in


def item_models(basedir):
    """{item name (lower case): (third-person model, material or None)} of the game's item
    scripts: the single-player model, else one borrowed from the item it inherits from."""
    own, parents = {}, {}
    for path in glob.glob(os.path.join(basedir, ITEMS, "**", "*.xml"), recursive=True):
        try:
            root = ET.parse(path).getroot()
        except (OSError, ET.ParseError):
            continue
        if root.tag != "item" or not root.get("name"):
            continue
        name = root.get("name").lower()
        parents[name] = (root.get("inherit") or "").lower()
        geometry = root.find("geometry")  # Not <thirdperson> effects elsewhere
        model = next((e for e in (geometry if geometry is not None else ()) if e.tag == "thirdperson"
                      and e.get("name") and e.get("GAME") != "MP"), None)
        if model is not None:
            own[name] = (model.get("name"), model.get("material") or None)
    found = {}
    for name in parents:
        seen, current = set(), name
        while current and current not in own and current not in seen:
            seen.add(current)
            current = parents.get(current)
        if current in own:
            found[name] = own[current]
    return found


def primary_weapon(pack, basedir, items):
    """(model, material) of the primary item of the equipment pack named pack, or None
    (no pack, no such file, or a primary with no model: NoWeapon)."""
    if not pack:
        return None
    folder = os.path.join(basedir, PACKS)
    wanted = f"{pack}.xml".lower()
    path = next((os.path.join(folder, f) for f in (os.listdir(folder) if os.path.isdir(folder) else ())
                 if f.lower() == wanted), None)
    try:
        primary = ET.parse(path).getroot().get("primary") if path else None
    except (OSError, ET.ParseError):
        return None
    return items.get((primary or "").lower())
