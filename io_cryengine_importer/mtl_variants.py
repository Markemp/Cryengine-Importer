"""Sibling .mtl variants: <base>_<suffix>.mtl files beside a host's .mtl with the same
submaterials (names, in order, case ignored): day/night, snow, wet, damaged, hair colours.
They become material sets, one per suffix, each swapping every .mtl that has that variant.
Star Citizen keeps its outfits' and hair's in a folder instead: mtl_var/<base>/<variant>.mtl."""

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
        folder_name = os.path.splitext(file_name)[0]
        stem = folder_name.lower()
        written = "".join(mtl.replace("\\", "/").rpartition("/")[:2])  # With its slash, if it has a folder
        in_var_folder = folder.replace("\\", "/").lower().endswith("/mtl_var/" + stem)
        found = [(folder, written, f) for f in os.listdir(folder)
                 if f.lower().startswith(stem + "_") or in_var_folder]
        var_folder = os.path.join(folder, "mtl_var", folder_name)
        if os.path.isdir(var_folder):
            found += [(var_folder, f"{written}mtl_var/{folder_name}/", f) for f in os.listdir(var_folder)]
        for where, game_folder, variant in sorted(found):
            base, ext = os.path.splitext(variant)
            if ext.lower() != ".mtl" or base.lower() == stem:
                continue
            if _submaterials(os.path.join(where, variant)) == names:
                sets.setdefault(_name(stem, base), {})[mtl] = game_folder + variant
    return sorted(sets.items())


def _name(stem, variant):
    """What to call a variant: its name without the words it shares with stem from the start; a
    number (Star Citizen's m_suit_01_01_02) says it's a variant's."""
    words, shared = variant.split("_"), stem.split("_")
    same = next((i for i, pair in enumerate(zip(words, shared)) if pair[0].lower() != pair[1]), len(shared))
    name = " ".join(words[same:]).title()
    return f"Variant {name}" if name[:1].isdigit() else name


def _submaterials(path):
    """The lowercased submaterial names of the .mtl at path; None if it can't be read."""
    try:
        tree = CryXmlSerializer().read_file(path)
    except Exception:  # A broken .mtl is no variant
        return None
    root = tree.getroot() if hasattr(tree, "getroot") else tree
    subs = root.find("SubMaterials") if root is not None else None
    return tuple(m.get("Name", "").lower() for m in subs) if subs is not None else None
