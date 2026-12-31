"""Regions of a KCD2 map: its terrain comes in alone, then the parts one wants, each a collection
under <level> > Regions that can be removed again.

What was imported, and each region ever added, is kept as JSON on the level's collection. A region
has what lies in it and not in one before it, and the terrain sectors under it that none had."""

import json

import bpy
import numpy as np

from . import constants, levels, places, regions, terrain, texture_size

LEVEL, PLACES, REGION = "cryengine_level", "cryengine_places", "cryengine_region"  # On the level's collection, both JSON; on a region's: its number


def remember(root, level_pak_path, basedir, spacing, options, report):
    """Note on a level's collection what adding a region needs (levels.import_level's options) and its named places."""
    _store(root, {"pak": level_pak_path, "spacing": spacing, "options": options,
                  "textures": constants.texture_extension, "regions": []})
    try:
        root[PLACES] = places.dump(places.read(level_pak_path, basedir))
    except ValueError as e:
        report.add_warning(f"{root.name}: its places can't be listed: {e}")


def levels_in(scene):
    """The collections of the scene's levels that take regions."""
    return [c for c in scene.collection.children_recursive if LEVEL in c]


def settings(root):
    """What remember stored: the level's pak, its import options..."""
    return json.loads(root[LEVEL])


def places_of(root):
    """The level's places.Places."""
    return places.load(root[PLACES]) if PLACES in root else places.Places()


def regions_of(root):
    """[(collection, regions.Region)] of the regions there now, oldest first."""
    stored = settings(root)["regions"]
    return [(collection, regions.Region.load(stored[number]["region"])) for number, collection in sorted(_present(root).items())]


def add(root, region, basedir, report, converter=None):
    """Bring in what lies in region (a regions.Region) and isn't there yet, as the level was imported.
    Returns its collection, or None after report.fail()."""
    level = settings(root)
    stored, spacing, present = level["regions"], level["spacing"], _present(root)
    mode = level["options"].pop("mode")
    constants.texture_extension = level["textures"]
    try:
        source = levels.Source(level["pak"], basedir)
        free = regions.sectors(region, source.header) - _taken(stored, present)
        area = regions.Area(region, tuple(_area(stored, number) for number in sorted(present)))
        contents = levels.gather(source, report, area=area, **level["options"])
        grids = detail = None
        if spacing:
            leaves = list(source.leaves())
            detail = _detail(source.header, leaves, region, free, spacing)
            grids = [_coarse(source.header, leaves, _taken(stored, present) | free, spacing), detail]
    except (OSError, ValueError) as e:
        report.fail(f"{root.name}: {e}")
        return None
    levels.convert(source, contents, converter, report)
    holder = next((c for c in root.children if c.name.split(".")[0] == "Regions"), None) or levels._new_collection("Regions", root)
    collection = levels._new_collection(region.name, holder)
    collection[REGION] = len(stored)
    if grids:
        ground = _lay_coarse(root, grids[0])
        mesh = levels._grid_mesh(*detail)
        if mesh is not None:
            obj = bpy.data.objects.new("Terrain detail", mesh)
            obj[levels.TERRAIN] = True
            for material in ground.data.materials if ground is not None else ():
                mesh.materials.append(material)
            collection.objects.link(obj)
    prototypes = next(c for c in root.children if c.name.startswith(f"{source.level} Prototypes"))
    levels.place(source, contents, collection, root, prototypes, grids, mode, report, road_grids=[detail] if detail else None)
    texture_size.apply(collection, getattr(root, "cryengine_texture_size", 'FULL'))
    stored.append({"region": region._asdict(), "before": sorted(present), "sectors": sorted(free)})
    level["options"]["mode"] = mode
    _store(root, level)
    return collection


def remove(root, collection):
    """Take a region away, with the models, materials and images only it used."""
    level = settings(root)
    kept = _present(root)
    del kept[collection[REGION]]
    inside = {collection, *collection.children_recursive}
    objects = [o for o in collection.all_objects if set(o.users_collection) <= inside]
    prototypes = next((c for c in root.children if any(levels.instancing.MODEL in o for o in c.all_objects)), None)
    used = _used(objects)
    bpy.data.batch_remove(objects)
    bpy.data.batch_remove(inside)
    if prototypes is not None:
        used += _drop_unused_prototypes(prototypes)
    _drop_unused(used)
    if level["spacing"]:
        source = levels.Source(level["pak"], None)
        _lay_coarse(root, _coarse(source.header, source.leaves(), _taken(level["regions"], kept), level["spacing"]))


def _store(root, level):
    root[LEVEL] = json.dumps(level)


def _present(root):
    """{number: collection} of the regions there now (a user can delete one, or rename it)."""
    return {c[REGION]: c for c in root.children_recursive if REGION in c}


def _area(stored, number):
    return regions.Area(regions.Region.load(stored[number]["region"]), tuple(_area(stored, n) for n in stored[number]["before"]))


def _taken(stored, numbers):
    """The terrain sectors these regions have."""
    return {tuple(sector) for number in numbers for sector in stored[number]["sectors"]}


def _coarse(header, leaves, taken, spacing):
    """The level's terrain at spacing without the sectors taken, as levels._terrain_grids' meshes are."""
    heights, holes = terrain.height_grid(leaves, header, spacing)
    return "Terrain", heights, _without(holes, taken, header.sector_size, spacing), spacing, (0, 0)


def _detail(header, leaves, region, sectors, spacing):
    """The terrain of the sectors under region at the heightmap's own resolution."""
    unit, size = int(header.unit_size), header.sector_size
    under = regions.sectors(region, header)
    (x0, y0), (x1, y1) = np.min(list(under), 0), np.max(list(under), 0) + 1
    heights, holes = terrain.height_grid(leaves, header, unit, area=(x0 * size, y0 * size, x1 * size, y1 * size))
    points = size // unit
    for i, j in under:  # Every sector's edge, as another region's may lie beyond any
        levels._follow_coarse_border(heights[(i - x0) * points:(i - x0 + 1) * points + 1, (j - y0) * points:(j - y0 + 1) * points + 1], spacing // unit)
    others = {(i - x0, j - y0) for i, j in under - sectors}
    return "Terrain detail", heights, _without(holes, others, size, unit), unit, (float(x0 * size), float(y0 * size))


def _without(holes, sectors, size, spacing):
    """holes with the sectors cut out too: every quad in one touches one of the points inside it."""
    holes, points = holes.copy(), int(size // spacing)
    for i, j in sectors:
        holes[i * points + 1:(i + 1) * points, j * points + 1:(j + 1) * points] = True
    return holes


def _lay_coarse(root, grid):
    """Make the level's terrain mesh this grid. Returns its object, None if the user deleted it."""
    ground = next((o for c in root.children if REGION not in c for o in c.objects if levels.TERRAIN in o), None)
    if ground is None:
        return None
    old = ground.data
    mesh = levels._grid_mesh(*grid) or bpy.data.meshes.new("Terrain")
    for material in old.materials:
        mesh.materials.append(material)
    ground.data = mesh
    bpy.data.meshes.remove(old)
    mesh.name = "Terrain"
    return ground


def _used(objects):
    """The objects' data, materials and images."""
    data = {o.data for o in objects if o.data is not None}
    materials = {m for d in data for m in getattr(d, "materials", ()) if m} | {s.material for o in objects for s in o.material_slots if s.material}
    images = {n.image for m in materials if m.node_tree for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image}
    return [data, materials, images]


def _drop_unused(used):
    """Remove these data-blocks, each kind once nothing uses it (used: _used's lists, in that order each)."""
    for kind in range(3):
        bpy.data.batch_remove([d for d in set().union(*used[kind::3]) if d.users == 0])


def _drop_unused_prototypes(prototypes):
    """Remove the models nothing shows any more. Returns what they used."""
    outside = {o for o in bpy.data.objects} - set(prototypes.all_objects)
    meshes = {o.data for o in outside if o.data is not None}
    shown = {value for o in outside for m in o.modifiers if m.type == 'NODES'
             for value in (m.get(key) for key in m.keys()) if isinstance(value, bpy.types.Collection)}
    unused = []
    for prototype in [o for o in prototypes.all_objects if levels.instancing.MODEL in o]:
        parts = [prototype, *prototype.children]
        if prototype.get("cryengine_instance_collection") not in shown and not any(p.data in meshes for p in parts if p.data is not None):
            unused.append((parts, prototype.get("cryengine_instance_collection")))
    objects = [part for parts, _ in unused for part in parts]
    used = _used(objects)
    bpy.data.batch_remove(objects)
    bpy.data.batch_remove([c for _, c in unused if c is not None])
    return used
