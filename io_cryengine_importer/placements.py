"""Flat placements: every mesh a prefab, level or (later) .soc file puts in the world.

No bpy: parsers produce placements, and the instancing backend turns them into
Blender objects or Geometry Nodes instances. Matrices are row-major 3x4 tuples
(12 floats, translation in the 4th column), the layout terrain.dat brushes use.
"""

import collections
import math
import posixpath
from dataclasses import dataclass, field, replace
from typing import Optional

from .terrain_dat import BrushRecord, VegetationRecord


@dataclass
class ParsedObject:
    id: str
    name: str
    type: str                              # "Brush" / "Group" / "GeomEntity" / "Entity" / etc.
    entity_class: Optional[str] = None     # for Entity objects
    geometry_path: Optional[str] = None    # .cgf/.cga path from the XML
    material: Optional[str] = None         # Material= override of the model's .mtl (no extension)
    parent_id: Optional[str] = None        # GUID of parent (sibling reference)
    pos: Optional[tuple] = None            # (x, y, z)
    rotate: Optional[tuple] = None         # (w, x, y, z)
    scale: Optional[tuple] = None          # (x, y, z)
    properties: dict = field(default_factory=dict)   # nested <Properties> as dict tree
    children: list = field(default_factory=list)     # populated for Groups
    layer: Optional[str] = None            # Mission entity layer (game mode)
    destroyed_path: Optional[str] = None   # Mission destructible's destroyed model (objModelDestroyed)
    hidden_in_game: bool = False           # Mission HiddenInGame="1": an editor helper
    archetype: Optional[str] = None        # Entity archetype, <library>.<prototype> (Crysis 3's vehicles)


def _parse_vec(s):
    if not s:
        return None
    return tuple(float(x) for x in s.split(","))


def _parse_properties(elem):
    """Flatten a <Properties> subtree into nested dicts. Children with their
    own attributes/elements become sub-dicts; leaf attributes become strings."""
    result = dict(elem.attrib)
    for child in elem:
        result[child.tag] = _parse_properties(child)
    return result


@dataclass(frozen=True)
class Placement:
    mesh: str                       # .cgf/.cga path, as the source gives it
    matrix: tuple                   # World, row-major 3x4
    kind: str                       # "brush" / "vegetation" / "entity" / "destroyed" (a destructible's other model) / "ground cover"
    name: str
    layer: Optional[str] = None     # Level layer (game mode); None for prefabs
    material: Optional[str] = None  # Material override (.mtl path, no extension), or None
    groups: tuple = ()              # Ids of the enclosing prefab Groups, outermost first
    bounds: Optional[tuple] = None  # World AABB (min xyz, max xyz) when the source gives one (terrain.dat)
    hidden: bool = False            # An editor helper the game never shows (mission HiddenInGame)
    equipment: Optional[str] = None # Equipment pack the entity carries (Crysis 3's soldiers: their weapon)


MODEL_PROPERTIES = ("objModel", "object_Model", "fileModel", "object_BoxModel")  # Where entity classes keep their model, after Geometry= (fileModel: Crysis 3's InteractiveEntity; object_BoxModel: its AmmoCrate archetypes)
DESTROYED_PROPERTIES = ("objModelDestroyed", "object_ModelDestroyed")  # A destructible's destroyed model: MWO's, Crysis 3's
EQUIPMENT_PROPERTY = "equip_EquipmentPack"


def destroyed_model(properties):
    """A destructible's destroyed model, or None."""
    return next((properties[k] for k in DESTROYED_PROPERTIES if properties.get(k)), None)


def with_archetype_models(objects, archetypes):
    """The objects with each entity that has no model of its own taking its archetype's: Crysis 3's
    AI and props are archetype entities whose model (a .cdf, .cgf or .chr), equipment pack and
    destroyed model are in the archetype's Properties (archetypes: vehicles.archetype_properties),
    its own properties winning."""
    result = []
    for obj in objects:
        found = archetypes.get((obj.archetype or "").lower()) if not obj.geometry_path else None
        model = next((found[k] for k in MODEL_PROPERTIES if found.get(k)), None) if found else None
        if model:
            properties = {**found, **obj.properties}
            obj = replace(obj, geometry_path=model, properties=properties, destroyed_path=destroyed_model(properties))
        if obj.children:
            obj = replace(obj, children=with_archetype_models(obj.children, archetypes))
        result.append(obj)
    return result


def layer_rows(parents, counts):
    """The level dialog's layer list: (name, depth, count) with each layer after its parent,
    alphabetically, count being what it and its children place (counts: layer name -> number of
    placements). Names match in any case (spelt as counts spells them); layers leveldata.xml lacks
    (parents: level_pak.layer_parents) are roots; layers placing nothing are left out."""
    names, own = {}, collections.Counter()
    for name, count in counts.items():
        names.setdefault(name.lower(), name)
        own[name.lower()] += count
    for name in parents:
        names.setdefault(name.lower(), name)
    parent_of = {name.lower(): parent.lower() for name, parent in parents.items() if parent}
    children = collections.defaultdict(list)
    for low in sorted(names):
        children[parent_of.get(low) if parent_of.get(low) in names else None].append(low)

    def total(low):
        return own[low] + sum(total(child) for child in children[low])

    rows = []

    def visit(low, depth):
        count = total(low)
        if count:
            rows.append((names[low], depth, count))
            for child in children[low]:
                visit(child, depth + 1)

    for root in children[None]:
        visit(root, 0)
    return rows


def descendants(depths, index):
    """The rows under row index in layer_rows order (depths: each row's depth): its children's,
    and theirs, up to the next row as shallow as it."""
    result = []
    for i in range(index + 1, len(depths)):
        if depths[i] <= depths[index]:
            break
        result.append(i)
    return result


def chosen_by_default(rows, main):
    """The names of layer_rows' rows the dialog starts with: the main layer (any case) and those under it."""
    chosen = set()
    for index, (name, _, _) in enumerate(rows):
        if name.lower() == main:
            chosen |= {index, *descendants([depth for _, depth, _ in rows], index)}
    return [rows[index][0] for index in sorted(chosen)]


INSTANCES_THRESHOLD = 5000  # Placements above which 'AUTO' uses Geometry Nodes instances
EDITOR_CLASSES = {"GhostDummy", "InteractionTrigger", "ActionTrigger"}  # Entities only the editor draws (KCD2's NPC pose mannequins, boxes to act in)
EDITOR_MODELS = "objects/special/"  # Its stand-ins for what has no model: boxes, spheres


def region_square(centre, radius, header):
    """The import region: the square centre +- radius (x, y in metres), snapped out
    to whole terrain sectors and clamped to the level, as (min x, min y, max x,
    max y). None when radius is 0 (the whole level)."""
    if radius <= 0:
        return None
    sector = header.sector_size
    size = header.heightmap_size * header.unit_size
    low = [max(0, math.floor((c - radius) / sector) * sector) for c in centre]
    high = [min(size, math.ceil((c + radius) / sector) * sector) for c in centre]
    if any(h <= l for l, h in zip(low, high)):
        raise ValueError(f"Import region around {tuple(centre)} is outside the {size:g} m level")
    return (low[0], low[1], high[0], high[1])


def in_region(matrix, square):
    """True if the world matrix's position lies in the square (edges included), or
    there is no region."""
    if square is None:
        return True
    x, y = matrix[3], matrix[7]
    return square[0] <= x <= square[2] and square[1] <= y <= square[3]


def use_instances(mode, count):
    """Whether count placements go in as Geometry Nodes instances ('INSTANCES') or
    real objects ('OBJECTS'); 'AUTO' picks objects up to INSTANCES_THRESHOLD."""
    if mode == 'OBJECTS':
        return False
    if mode == 'INSTANCES':
        return True
    if mode == 'AUTO':
        return count > INSTANCES_THRESHOLD
    raise ValueError(f"Unknown placement mode {mode!r}")


def trs_matrix(pos, rotate, scale):
    """Position, rotation quaternion (w, x, y, z) and scale as a 3x4 matrix: T @ R @ S.
    Missing parts are identity; a near-zero scale axis counts as 1."""
    tx, ty, tz = pos if pos is not None else (0.0, 0.0, 0.0)
    w, x, y, z = rotate if rotate is not None else (1.0, 0.0, 0.0, 0.0)
    sx, sy, sz = (s if abs(s) > 1e-6 else 1.0 for s in (scale if scale is not None else (1.0, 1.0, 1.0)))
    return (
        (1 - 2 * (y * y + z * z)) * sx, 2 * (x * y - w * z) * sy, 2 * (x * z + w * y) * sz, tx,
        2 * (x * y + w * z) * sx, (1 - 2 * (x * x + z * z)) * sy, 2 * (y * z - w * x) * sz, ty,
        2 * (x * z - w * y) * sx, 2 * (y * z + w * x) * sy, (1 - 2 * (x * x + y * y)) * sz, tz,
    )


IDENTITY = trs_matrix(None, None, None)


def multiply(a, b):
    """a @ b for row-major 3x4 matrices (an implied 0 0 0 1 bottom row)."""
    return tuple(
        sum(a[r * 4 + k] * b[k * 4 + c] for k in range(3)) + (a[r * 4 + 3] if c == 3 else 0.0)
        for r in range(3) for c in range(4))


def flatten(objects):
    """Parsed prefab/mission objects as world placements, walking Groups in order.
    Returns (placements for everything with a model,
             [(object, world matrix, groups)] for the rest, Groups included).

    A Group's members are relative to it. A Parent= link makes an object relative
    to that object, unless it names the Group the object is already in."""
    entries = []  # (object, enclosing group id, groups)
    _collect(objects, None, (), entries)
    by_id = {obj.id: (obj, enclosing) for obj, enclosing, _ in entries}
    worlds = {}

    def world(obj, enclosing, visiting=()):
        if obj.id in worlds:
            return worlds[obj.id]
        if obj.id in visiting:
            raise ValueError(f"Parent loop through {obj.name} ({obj.id})")
        parent = by_id.get(obj.parent_id) if obj.parent_id != enclosing else None
        if parent is None:
            parent = by_id.get(enclosing)
        base = world(*parent, visiting + (obj.id,)) if parent else IDENTITY
        worlds[obj.id] = multiply(base, trs_matrix(obj.pos, obj.rotate, obj.scale))
        return worlds[obj.id]

    placements, others = [], []
    for obj, enclosing, groups in entries:
        matrix = world(obj, enclosing)
        hidden = (obj.hidden_in_game or obj.entity_class in EDITOR_CLASSES
                  or (obj.geometry_path or "").replace("\\", "/").lower().startswith(EDITOR_MODELS))
        if obj.geometry_path:
            placements.append(Placement(mesh=obj.geometry_path, matrix=matrix,
                                        kind="brush" if obj.type == "Brush" else "entity",
                                        name=obj.name, layer=obj.layer, material=obj.material, groups=groups,
                                        hidden=hidden, equipment=obj.properties.get(EQUIPMENT_PROPERTY) or None))
            if obj.destroyed_path:
                placements.append(Placement(mesh=obj.destroyed_path, matrix=matrix, kind="destroyed",
                                            name=f"{obj.name} destroyed", layer=obj.layer, material=obj.material,
                                            groups=groups, hidden=hidden))
        else:
            others.append((obj, matrix, groups))
    return placements, others


def _collect(objects, enclosing, groups, entries):
    for obj in objects:
        entries.append((obj, enclosing, groups))
        if obj.children:
            _collect(obj.children, obj.id, groups + (obj.id,), entries)


def placements_from_terrain(tables, records, layer_names):
    """terrain.dat brush and vegetation records as placements.
    layer_names maps a record's layer id to its name; id 0 (vegetation and
    unlayered brushes) and unknown ids give no layer."""
    placements = []
    for record in records:
        if not isinstance(record, (BrushRecord, VegetationRecord)):  # water_volumes.py's and decals.py's
            continue
        brush = isinstance(record, BrushRecord)
        table = tables.brushes if brush else tables.vegetation
        if record.index >= len(table):
            raise ValueError(f"terrain.dat {'brush' if brush else 'vegetation'} {record.index} "
                             f"is past its table ({len(table)} entries)")
        mesh = table[record.index]
        if brush:
            matrix, material = record.matrix, material_name(tables, record.material)
        else:
            angle = record.angle / 255 * 2 * math.pi  # Inferred, not checked against the game
            half = angle / 2
            matrix = trs_matrix(record.position, (math.cos(half), 0.0, 0.0, math.sin(half)), (record.scale,) * 3)
            material = None
        placements.append(Placement(mesh=mesh, matrix=matrix, kind="brush" if brush else "vegetation",
                                    name=stem(mesh), layer=layer_names.get(record.layer) if record.layer else None,
                                    material=material, bounds=record.bounds))
    return placements


def material_name(tables, index):
    if index < 0:
        return None
    if index >= len(tables.materials):
        raise ValueError(f"terrain.dat material {index} is past its table ({len(tables.materials)} entries)")
    return tables.materials[index]


def stem(path):
    return posixpath.splitext(posixpath.basename(path.replace("\\", "/")))[0]
