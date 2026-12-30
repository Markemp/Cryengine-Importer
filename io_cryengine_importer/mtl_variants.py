"""Sibling .mtl variants: <base>_<suffix>.mtl files beside a host's .mtl with the same
submaterials (names, in order, case ignored): day/night, snow, wet, damaged, hair colours.
They become material sets, one per suffix, each swapping every .mtl that has that variant."""

import os

from . import utilities
from .CryXmlB.CryXmlReader import CryXmlSerializer


def variant_sets(basedir, mtls):
    """[(name, {mtl: variant mtl})], sorted by name, for the .mtls (game-relative, or absolute
    as old converter output records them) under the game folder basedir. Variant paths keep
    the base's folder as written."""
    sets = {}
    for mtl in dict.fromkeys(mtls):
        path = mtl if os.path.isabs(mtl) else utilities.find_file(basedir, mtl.replace("\\", "/"))
        names = _submaterials(path) if path else None
        if not names:
            continue
        folder, file_name = os.path.split(path)
        stem = os.path.splitext(file_name)[0].lower() + "_"
        written = mtl.replace("\\", "/").rpartition("/")[0]
        for sibling in sorted(os.listdir(folder)):
            base, ext = os.path.splitext(sibling)
            if ext.lower() != ".mtl" or not base.lower().startswith(stem):
                continue
            if _submaterials(os.path.join(folder, sibling)) == names:
                name = base[len(stem):].replace("_", " ").title()
                sets.setdefault(name, {})[mtl] = f"{written}/{sibling}" if written else sibling
    return sorted(sets.items())


def _submaterials(path):
    """The lowercased submaterial names of the .mtl at path; None if it can't be read."""
    try:
        tree = CryXmlSerializer().read_file(path)
    except Exception:  # A broken .mtl is no variant
        return None
    root = tree.getroot() if hasattr(tree, "getroot") else tree
    subs = root.find("SubMaterials") if root is not None else None
    return tuple(m.get("Name", "").lower() for m in subs) if subs is not None else None
