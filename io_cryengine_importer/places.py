"""The named places of a KCD2 map, to pick what to import by (no bpy).

Towns, castles and mills are SmartAreaShape entities: outlines on the map, each naming its entry
in the game's location table, whose names are translated. In Kuttenberg the editor's layers go on:
city/<street>/<number>_<building>. Those have no outline, only the things kept in them, so a
street or building is what lies nearest to it."""

import collections
import json
import math
import os
import re
import xml.etree.ElementTree as ET
from typing import NamedTuple

import numpy as np

from . import hlods, level_pak
from .regions import Region

LOCATIONS = "Libs/Tables/rpg/location.xml"
TEXT_PAK, TEXTS = "Localization/English_xml.pak", "text_ui_quest.xml"
BUILDING = re.compile(r"\d\d_")
BUILDING_REACH = 30  # Metres from its middle to what may be a building's


class Place(NamedTuple):
    name: str            # "Kuttenberg > Tarmark > 02 Apothecary"
    count: int = 0       # Models there
    outline: tuple = ()  # A town's
    buildings: tuple = ()  # Or whose middles, by their number in Places.middles


class Places(NamedTuple):
    places: tuple = ()
    middles: tuple = ()  # Every building's (x, y)

    def region(self, name, margin):
        """The Region of the place so named; margin (metres) widens a town's."""
        place = next(p for p in self.places if p.name == name)
        short = name.rpartition(" > ")[2]
        if place.outline:
            return Region(short, outline=place.outline, reach=margin)
        own = set(place.buildings)
        return Region(short, centres=tuple(self.middles[i] for i in place.buildings), reach=BUILDING_REACH,
                      rivals=tuple(m for i, m in enumerate(self.middles) if i not in own))


def dump(places):
    return json.dumps([[p._asdict() for p in places.places], places.middles])


def load(stored):
    entries, middles = json.loads(stored)
    return Places(tuple(Place(e["name"], e["count"], tuple(map(tuple, e["outline"])), tuple(e["buildings"])) for e in entries),
                  tuple(map(tuple, middles)))


def read(level_pak_path, basedir):
    """The map's Places, towns by name with their streets and buildings after each; none for one
    without. ValueError if the pak can't be read."""
    titles = _titles(basedir)
    if not titles:
        return Places()
    towns, things = [], collections.defaultdict(list)  # (area, name, outline); (area, street, building): points
    for data in level_pak.object_files(level_pak_path):
        try:
            entities = ET.fromstring(data).findall("Entity")
        except ET.ParseError as e:
            raise ValueError(f"A layer file is not XML: {e}") from e
        for entity in entities:
            path = entity.get("EditorLayer", "").split("/")
            if entity.get("EntityClass") == "SmartAreaShape":
                properties = entity.find("Properties")
                name = titles.get(properties.get("guidLocationId", "").lower()) if properties is not None else None
                outline = _outline(entity) if name else ()
                if len(outline) > 2:
                    towns.append((path[1] if len(path) > 1 else "", name, outline))
            if len(path) > 4 and BUILDING.match(path[4]) and entity.get("Pos") and not entity.get("ParentId"):
                things[path[1], path[3], path[4]].append(_numbers(entity.get("Pos"))[:2])
    towns.sort(key=lambda town: (town[1], -_size(town[2])))
    buildings = sorted(things)
    middles = tuple(tuple(np.median(things[key], axis=0).tolist()) for key in buildings)
    models = _models(level_pak_path)
    nearest = _nearest(models, middles)
    found, seen, streeted = [], collections.Counter(), set()
    for area, name, outline in towns:
        seen[name] += 1
        name = f"{name} {seen[name]}" if seen[name] > 1 else name
        found.append(Place(name, int(Region(outline=outline).holds(*models.T).sum()), outline))
        if area in streeted:
            continue
        streeted.add(area)
        for street in sorted({s for a, s, _ in buildings if a == area}):
            own = [i for i, (a, s, _) in enumerate(buildings) if (a, s) == (area, street)]
            title = f"{name} > {_tidy(street)}"
            found.append(Place(title, int(np.isin(nearest, own).sum()), buildings=tuple(own)))
            found += [Place(f"{title} > {_tidy(buildings[i][2])}", int((nearest == i).sum()), buildings=(i,)) for i in own]
    return Places(tuple(found), middles)


def _titles(basedir):
    """{location id: its name, in English if the game's texts are there}."""
    path = os.path.join(basedir, LOCATIONS)
    if not os.path.isfile(path):
        return {}
    texts = {}
    for pak in (os.path.join(folder, TEXT_PAK) for folder in (basedir, os.path.dirname(os.path.abspath(basedir)))):
        if os.path.isfile(pak):
            for data in level_pak.read_matching(pak, lambda name: name == TEXTS).values():
                rows = ([cell.text or "" for cell in row.findall("Cell")] for row in ET.fromstring(data).iter("Row"))
                texts = {cells[0].lower(): cells[-1] for cells in rows if cells}
            break
    name = lambda key: texts.get(key.lower()) or _tidy(key.removeprefix("location_"))
    return {entry.get("location_id", "").lower(): name(entry.get("location_name", "")) for entry in ET.parse(path).iter("location")}


def _tidy(name):
    """The developers' spelling as words: "12_tavernDira" is "12 Tavern Dira"."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).replace("_", " ").split()
    return " ".join(word[0].upper() + word[1:] for word in words)


def _numbers(text):
    return [float(v) for v in text.split(",")]


def _outline(entity):
    x, y = _numbers(entity.get("Pos"))[:2]
    w, _, _, z = _numbers(entity.get("Rotate", "1,0,0,0"))
    turn = 2 * math.atan2(z, w)
    cos, sin = math.cos(turn), math.sin(turn)
    corners = [_numbers(point.get("Pos"))[:2] for point in entity.iter("Point")]
    return tuple((x + px * cos - py * sin, y + px * sin + py * cos) for px, py in corners)


def _size(outline):
    return abs(sum(ax * by - bx * ay for (ax, ay), (bx, by) in zip(outline, outline[1:] + outline[:1]))) / 2


def _models(level_pak_path):
    found = level_pak.read_matching(level_pak_path, lambda name: name in (hlods.TREE, hlods.DATA))
    return hlods.model_places(found[hlods.TREE], found[hlods.DATA]) if len(found) == 2 else np.zeros((0, 2))


def _nearest(models, middles):
    """The number of the building each model is nearest to, -1 out of reach of all."""
    nearest, best = np.full(len(models), -1), np.full(len(models), float(BUILDING_REACH))
    for number, (x, y) in enumerate(middles):
        near = np.flatnonzero(np.abs(models[:, 0] - x) <= BUILDING_REACH)
        distance = np.hypot(models[near, 0] - x, models[near, 1] - y)
        closer = distance < best[near]
        nearest[near[closer]], best[near[closer]] = number, distance[closer]
    return nearest
