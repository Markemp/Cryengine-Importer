"""MWO camos: the paint schemes Libs/Items/PaintStats.xml offers each mech, as .mtl files that
replace the mech's <mech>_body.mtl (same submaterials, own _dif/_spc/_rgb textures)."""

from . import utilities
from .CryXmlB.CryXmlReader import CryXmlSerializer

PAINT_STATS = "Libs/Items/PaintStats.xml"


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
    path = utilities.find_file(basedir, PAINT_STATS)
    tree = CryXmlSerializer().read_file(path) if path else None
    if tree is None:
        return []
    root = tree.getroot() if hasattr(tree, "getroot") else tree
    return [(name, {body_mtl: mtl}) for name, mtl in camos(root, mech, basedir)]
