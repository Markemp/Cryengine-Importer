"""MWO camos: the paint schemes Libs/Items/PaintStats.xml offers each mech, as .mtl files that
replace the mech's <mech>_body.mtl (same submaterials, own _dif/_spc/_rgb textures)."""

from . import utilities
from .CryXmlB.CryXmlReader import CryXmlSerializer

PAINT_STATS = "Libs/Items/PaintStats.xml"
COLOR_STATS = "Libs/Items/ColorStats.xml"
COLOR_LABEL = "@ui_Col_"


def camos(paint_stats, mech, basedir):
    """[(name, game-relative .mtl)] of the camos for mech (its PaintStats.xml root given), in
    file order, leaving out the mech's own .mtl and camos whose .mtl isn't under basedir. A
    PaintStats entry names its mech by MechGroup or by one of the group's MechIDs; without an
    MTL its .mtl is <DefaultSkinPath><FileName>/<mech>_<FileName>.mtl. Entries of the Default
    scheme are variants' own skins (heroes), named after their .mtl."""
    group = next((g for g in paint_stats.iter("MechPaintGroup") if g.get("Name", "").lower() == mech.lower()), None)
    if group is None:
        return []
    ids = set(group.get("IDs", "").split(","))
    skins = paint_stats.get("DefaultSkinPath", "objects/mechs/skins/")
    found = []
    for scheme in paint_stats.iter("PaintCustomization"):
        for stats in scheme.iter("PaintStats"):
            if stats.get("MechGroup", "").lower() != mech.lower() and not ids & set(stats.get("MechIDs", "").split(",")):
                continue
            file_name = scheme.get("FileName", "")
            mtl = (stats.get("MTL") or f"{skins}{file_name}/{mech.lower()}_{file_name}") + ".mtl"
            stem = mtl.rsplit("/", 1)[-1][:-len(".mtl")]
            if stem.lower() == f"{mech.lower()}_body" or not utilities.find_file(basedir, mtl):
                continue
            found.append((stem if scheme.get("name") == "Default" else scheme.get("name"), mtl))
    return found


def camo_sets(basedir, mech, body_mtl):
    """The mech's camos as material sets, [(name, {body_mtl: camo .mtl})], from the game's
    Libs/Items/PaintStats.xml; none if it isn't there."""
    root = _read(basedir, PAINT_STATS)
    return [] if root is None else [(name, {body_mtl: mtl}) for name, mtl in camos(root, mech, basedir)]


def colors(basedir):
    """[(name, sRGB (r, g, b) 0-1)] of the paint colours in the game's Libs/Items/ColorStats.xml,
    in file order, named after their labels (@ui_Col_Basic_Free_Red: Basic Free Red; the English
    names are in Localized/English.pak), else their id. Empty if the file isn't there."""
    root = _read(basedir, COLOR_STATS)
    if root is None:
        return []
    found = []
    for color in root.iter("Color"):
        label = color.get("label", "")
        name = label[len(COLOR_LABEL):].replace("_", " ") if label.startswith(COLOR_LABEL) else color.get("id", "")
        value = int(color.get("value", "0"), 16)
        found.append((name, tuple(((value >> shift) & 0xFF) / 255 for shift in (16, 8, 0))))
    return found


def _read(basedir, game_path):
    """The root element of a game XML file (text or CryXmlB), or None if it isn't there."""
    path = utilities.find_file(basedir, game_path)
    tree = CryXmlSerializer().read_file(path) if path else None
    return tree.getroot() if hasattr(tree, "getroot") else tree
