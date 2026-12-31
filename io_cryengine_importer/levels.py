"""Import a CryEngine level (level.pak + terrain.dat + mission) into Blender.

Reads the level straight from its pak (level_pak.py), turns terrain.dat's
brushes and vegetation and the mission's entities into placements
(terrain_dat.py, mission.py, placements.py) and places them through the
shared instancing backend (instancing.py).

<level>               (with the level's Sun; its sky is the scene's world)
  <level> Prototypes  (excluded)
  Terrain             (the heightmap as a grid mesh, a 2 m "Terrain detail" mesh over the import
                       region, and an Ocean plane if any terrain is below it)
  Hidden In Game      (excluded: collision proxies, terrain shadow casters, HiddenInGame / nodraw entities)
  Vegetation          (excluded)
  Fallen Leaves       (excluded: KCD2's fallen leaves and branches, three quarters of its plants)
  Ground Cover        (excluded: Crysis 3's grass and flowers from merged_meshes_sectors, always instances)
  Layers
    <layer>           (the layers picked, nested as Crysis 3 nests them: their brushes, entities, lights,
                       lakes and rivers; its roads and decals in <layer> Roads and <layer> Decals.
                       KCD2: the game's groups of objects instead, a building in its area, its interior in it)
    No Layer          (what is on none)
  Destroyed           (excluded: destructibles' destroyed models)
  <level> Missing     (boxes for models with no .usda)
"""

import collections
import os

import bpy
import numpy as np

from . import (conversion, converter as cry_converter, decals as level_decals, hlods, instancing, kcd2_lights, level_pak, merged_meshes, mission, sky, terrain, terrain_cover,
               terrain_dat, terrain_material, time_of_day, water, water_volumes, weapons, vehicle_import)
from .collections import _find_layer_collection
from .placements import (IDENTITY, Placement, flatten, in_region, layer_rows, placements_from_terrain, region_square, stem, use_instances,
                         with_archetype_models)
from .prefabs import _make_light, override_mtl_path
from .terrain_dat import BrushRecord, DecalRecord, RoadRecord, WaterRecord

LEVEL_PREFIX = "%level%/"
COLLISION_PROXY = "collision_proxy"  # Designer collision volumes' .mtl (Materials/designtools/collision_proxy_*.mtl)
TERRAIN_SHADOW = "terrainshadow"      # MWO's rough terrain copies (ap_terrainshadow_a1.cgf): only cast shadows
NODRAW = "nodraw"                    # The editor's invisible material (Objects/editor/nodraw)
MAX_LAYER_DEPTH = 16                 # Layer nesting followed at most (guards against a parent loop)
NO_LAYER = "No Layer"
PLACEHOLDER_MESH = "CryEngine placeholder"


PATH_LAYERS = 29  # From this terrain.dat version (KCD2) entities name their layer by its path in the editor's tree
OCEAN_REACH = 50000  # Metres the ocean goes on past the level: the game's has no end
CLIP_START, CLIP_END = 1, 100000  # Metres: MWO's mountain backdrops reach 80 km from the far corner
DEFAULT_CLIP_STARTS = (0.01, 0.1)  # Blender's own: a 3D view's, a camera's
DEFAULT_CLIP_ENDS = (100, 1000)    # The startup scene's camera; every other camera and view

DEFAULT_TERRAIN_SPACING = 8  # Metres between terrain grid points: 1 M quads for an 8 km level


def import_level(level_pak_path, basedir, report, mode='AUTO', vegetation=True, ground_cover=True, entities=True,
                 terrain_spacing=DEFAULT_TERRAIN_SPACING, region_centre=(0, 0), region_radius=0, converter=None,
                 characters=True, layers=None, decals=True):
    """Import a level's terrain, terrain.dat brushes and vegetation and its mission
    entities under a collection named after the level. mode: 'AUTO' / 'OBJECTS' /
    'INSTANCES'; terrain_spacing in metres (the level's own if that is coarser), or None for no terrain. A region_radius
    above 0 imports only what lies in the square around region_centre (x, y), snapped
    out to whole sectors, and adds full-resolution terrain there. characters False leaves
    out the characters (.cdf) entities place, decals False the roads and decals. layers: the layer names to import (any case;
    None: all), entities and brushes on no layer always coming in. converter (a
    command list) first converts the models whose .usda is missing or outdated,
    unpacking the level's own brush/N.cgf from the pak. Returns the level name, or
    None after report.fail()."""
    level_dir = os.path.dirname(level_pak_path)
    level = os.path.basename(level_dir)
    try:
        files = level_pak.open_level(level_pak_path)
        if files.terrain is None:
            report.fail(f"{level}: no terrain/terrain.dat in level.pak or terrain.pak")
            return None
        data = files.terrain
        header, tables, records = _terrain_objects(data)
        layer_names = level_pak.layer_names(files.leveldata) if header.version < PATH_LAYERS else {}
        placements = placements_from_terrain(tables, records, layer_names)
        square = region_square(region_centre, region_radius, header)
        if terrain_spacing:  # Some are stored coarser than the default (Crysis 3's EndGame: 32 m)
            terrain_spacing = max(terrain_spacing, int(header.unit_size))
        leaves = terrain_dat.read_leaves(data, tables.end, header) if terrain_spacing else None
        grids = _terrain_grids(leaves, header, terrain_spacing, square) if terrain_spacing else None
        surfaces = level_pak.surface_types(files.leveldata)
        detail_ratio = level_pak.detail_distance_ratio(files.mission)
        tod = time_of_day.read(files.mission)
        others = []
        scripts, archetypes = {}, {}
        if entities:
            scripts, archetypes = vehicle_import.catalogue(basedir)  # Crysis 3's AI take their character from archetypes
            found = mission.parse_mission(files.mission) + mission.parse_objects(level_pak.object_files(level_pak_path))
            entity_placements, others = flatten(with_archetype_models(found, archetypes))
            placements += entity_placements
        placements = [p for p in placements if in_region(p.matrix, square)]
        others = [other for other in others if in_region(other[1], square)]
        waters = water_volumes.gather(records, tables, layer_names, square)
        roads, projected = level_decals.gather(records, tables, layer_names, square) if decals else ({}, {})
        if layers is not None:
            picked = {name.lower() for name in layers}
            placements = [p for p in placements if not p.layer or p.layer.lower() in picked]
            others = [other for other in others if not other[0].layer or other[0].layer.lower() in picked]
            waters = {kind: volumes for kind, volumes in waters.items() if not kind.layer or kind.layer.lower() in picked}
            roads, projected = ({kind: group for kind, group in groups.items() if not kind[0] or kind[0].lower() in picked}
                                for groups in (roads, projected))
        parents = {name.lower(): parent for name, parent in level_pak.layer_parents(files.leveldata).items()}
        grouped, plants = _grouped_objects(level, level_pak_path, tables, square, report)
        placements += grouped  # After the layers are picked: these are on none
        titles = {}
        if header.version >= PATH_LAYERS:
            titles = _nest({p.layer for p in placements if p.layer} | {o[0].layer for o in others if o[0].layer}, parents)
        fields = [("Ground Cover", *found) for found in _ground_cover(level, level_pak_path, files.leveldata, tables, square, report)] if ground_cover else []
        fields += [("Fallen Leaves" if hlods.is_litter(placement.mesh) else "Vegetation", placement, arrays)
                   for placement, arrays in plants] if vegetation else []
    except ValueError as e:
        report.fail(f"{level}: {e}")
        return None
    if not vegetation:
        placements = [p for p in placements if p.kind != "vegetation"]
    if not characters:
        placements = [p for p in placements if not instancing.is_character(p)]

    def model_path(placement):
        """The model's source path on disk (.cgf/.cga): the level's own under its folder."""
        mesh = placement.mesh.replace("\\", "/")
        if mesh.lower().startswith(LEVEL_PREFIX):
            return os.path.normpath(os.path.join(level_dir, mesh[len(LEVEL_PREFIX):]))
        return cry_converter.model_file(os.path.normpath(os.path.join(basedir, mesh)))

    def usd_path(placement):
        return cry_converter.existing_usda(model_path(placement))

    vehicles = [other for other in others if vehicle_import.is_vehicle(other[0], scripts)]
    others = [other for other in others if not vehicle_import.is_vehicle(other[0], scripts)]
    vehicle_sources = vehicle_import.entity_sources([v[0] for v in vehicles], scripts, archetypes, basedir)
    items = weapons.item_models(basedir) if any(p.equipment for p in placements) else {}
    _convert_models(placements + [p for _, p, _ in fields], model_path, level_pak_path, level_dir, basedir, converter, report,
                    extra=vehicle_sources, items=items)
    vehicle_import.convert_clips(vehicle_sources, basedir, converter, report)

    root = _new_collection(level, bpy.context.scene.collection)
    sun = sky.add_sky(level, tod, root) if tod is not None else None
    prototypes = _new_collection(f"{level} Prototypes", root, exclude=True)
    ground = set()
    if grids is not None:
        ground = _add_terrain(*grids, header.ocean_level, root,
                              _ground_material(level, level_pak_path, leaves, header, surfaces, detail_ratio, basedir, report),
                              lambda: _ocean_material(level, tod, sun, basedir, report))
    cache = {}

    def prototype_for(placement):
        if instancing.is_character(placement):
            return None
        return instancing.load_prototype(usd_path(placement), prototypes, cache,
                                         override=override_mtl_path(placement.material), report=report)

    place = instancing.place_instances if use_instances(mode, len(placements)) else instancing.place_objects
    targets = {}  # key -> (collection, placements), in creation order

    def target(name, parent=root, exclude=False, key=None):
        key = key or name
        if key not in targets:
            targets[key] = (_new_collection(name, parent, exclude=exclude), [])
        return targets[key]

    def layer_target(layer, depth=0):
        """A layer's collection, under its parent layer's (Crysis 3 nests them) or Layers. Its key
        ignores case (CapitolCity's "Main" is "main" in leveldata.xml) and keeps a layer named
        "Vegetation" apart from our own collection."""
        name = layer or NO_LAYER
        parent = parents.get(name.lower()) if depth < MAX_LAYER_DEPTH else None
        return target(titles.get(name.lower(), name), layer_target(parent, depth + 1)[0] if parent else target("Layers")[0],
                      key=("layer", name.lower()))

    def layer_part(layer, name):
        """A collection of its own in a layer's, to hide it apart."""
        collection = layer_target(layer)[0]
        return target(f"{collection.name} {name}", collection)[0]

    proxies = {}  # prototype -> is a collision proxy: one check per model, not per placement
    for placement in placements:
        if placement.kind == "vegetation":
            target("Vegetation", exclude=True)[1].append(placement)
        elif _hidden_in_game(placement, prototype_for, proxies):
            target("Hidden In Game", exclude=True)[1].append(placement)
        elif placement.kind == "destroyed":
            target("Destroyed", exclude=True)[1].append(placement)
        else:
            layer_target(placement.layer)[1].append(placement)
    if waters:
        water_volumes.add(level, waters, grids[1] if grids is not None else None, tod, sun,
                          lambda layer: layer_target(layer)[0], basedir, report)
    if roads and grids is None:
        report.add_warning(f"{level}: its roads are left out, as they lie on the terrain, which isn't imported")
    elif roads:
        level_decals.add_roads(roads, grids[0], lambda layer: layer_part(layer, "Roads"), report)
    if others:
        _add_lights_and_report_others(others, layer_target, report, header.version >= PATH_LAYERS)

    # Vehicles and characters first: each is a USD import, which slows with every object already in the scene
    for parsed, matrix, _ in vehicles:
        root_object = vehicle_import.place_vehicle(parsed, matrix, scripts, archetypes,
                                                   layer_target(parsed.layer)[0], basedir, report)
        if root_object is not None:
            report.add_imported(parsed.name)
    missing = []
    # Characters first: each is a USD import, which slows with every object already in the scene (6 s vs 0.2 s)
    for collection, kind_placements in targets.values():
        missing += instancing.place_characters([p for p in kind_placements if instancing.is_character(p)],
                                               collection, basedir, report, items)[1]
    for collection, kind_placements in targets.values():
        models = [p for p in kind_placements if not instancing.is_character(p)]
        backdrops = [p for p in models if sky.is_sky_model(p)]
        placed, absent = instancing.place_objects(backdrops, collection, prototype_for)
        missing += absent
        for _, backdrop in placed:
            for obj in (backdrop, *backdrop.children):
                obj.visible_shadow = obj.visible_diffuse = False
        models = [p for p in models if not sky.is_sky_model(p)]
        if models:
            missing += place(models, collection, prototype_for)[1]
    for name, placement, (positions, matrices) in fields:
        prototype = prototype_for(placement)
        if prototype is None:
            report.add_skipped(placement.name, f"{placement.kind} model not found: {usd_path(placement)}")
        else:
            instancing.place_matrices(placement.name, positions, matrices, target(name, exclude=True)[0], prototype)
            report.add_imported(placement.name)
    if projected:  # On what is there by now
        bpy.context.view_layer.update()
        still = {o for o in root.all_objects if o.parent is None or o.parent.type != 'ARMATURE'}  # Not characters and vehicles
        level_decals.add_decals(projected, grids[0] if grids is not None else [], still - ground, lambda layer: layer_part(layer, "Decals"), report)
    skipped = set(map(id, missing))
    for _, kind_placements in targets.values():
        for placement in kind_placements:
            if id(placement) not in skipped:
                report.add_imported(placement.name)
    _add_placeholders(missing, root, level, usd_path, report)
    see_whole_level([bpy.context.scene.camera])
    return level


def see_whole_level(cameras):
    """Set the 3D views' and the camera objects' clip distances for a level, where they're still Blender's defaults."""
    views = [area.spaces.active for screen in bpy.data.screens for area in screen.areas if area.type == 'VIEW_3D']
    for view in views + [camera.data for camera in cameras if camera is not None and camera.type == 'CAMERA']:
        if round(view.clip_start, 4) in DEFAULT_CLIP_STARTS:
            view.clip_start = CLIP_START
        if view.clip_end in DEFAULT_CLIP_ENDS:
            view.clip_end = CLIP_END


def _ground_cover(level, level_pak_path, leveldata, tables, square, report):
    """[(placement naming the model, (positions, matrices))] per plant of the
    level's merged mesh sectors (Crysis 3's and KCD2's grass), only what lies in square. Plants of a
    type the level doesn't list are left out and reported (Canyon has 16, probably of a deleted type)."""
    models, terrain_pak = level_pak.vegetation_models(leveldata), level_pak.terrain_pak(level_pak_path)
    sectors_in = lambda pak, reach=None: level_pak.read_matching(pak, lambda name: merged_meshes.sector_wanted(name, reach)).values()
    cover, unlisted = [], 0
    if models and os.path.isfile(terrain_pak):
        found, unlisted = merged_meshes.read_groups(sectors_in(terrain_pak, square), models, square)
        cover = [(_field_of(model, "ground cover"), arrays) for model, arrays in sorted(found.items())]
    else:
        for index, arrays in sorted(merged_meshes.read_sectors(sectors_in(level_pak_path), square).items()):
            if index >= len(tables.vegetation):
                unlisted += len(arrays[0]) // 3
                continue
            cover.append((_field_of(tables.vegetation[index], "ground cover"), arrays))
    if unlisted:
        report.add_warning(f"{level}: {unlisted} ground cover plants left out: their type isn't in the level's list")
    return cover


def _field_of(mesh, kind):
    """A placement naming the model many instances share."""
    return Placement(mesh=mesh, matrix=IDENTITY, kind=kind, name=stem(mesh))


def _grouped_objects(level, level_pak_path, tables, square, report):
    """KCD2's models as placements whose layer is their group's path, and its plants as _ground_cover's:
    see hlods.py. None of either for another game's level, or one this can't read, which is reported."""
    found = level_pak.read_matching(level_pak_path, lambda name: name in (hlods.TREE, hlods.DATA))
    if len(found) < 2:
        return [], []
    try:
        placements, plants = hlods.read(found[hlods.TREE], found[hlods.DATA], tables, square)
    except ValueError as e:
        report.add_warning(f"{level}: its models and plants are left out: {e}")
        return [], []
    return placements, [(_field_of(tables.vegetation[index], "vegetation"), arrays) for index, arrays in plants.items()]


def _nest(paths, parents):
    """KCD2's layers and groups are named by their path ("Main/city/gate"): adds each to parents (as
    layers' are) under the one holding it. Returns {path in lower case: its last part, its collection's name}."""
    titles = {}
    for path in sorted(paths):
        while path and path.lower() not in titles:
            parent, _, titles[path.lower()] = path.rpartition("/")
            parents[path.lower()] = parent or None
            path = parent
    return titles


def _convert_models(placements, model_path, level_pak_path, level_dir, basedir, converter, report, extra=(), items=None):
    """Convert the placed models whose .usda is missing or outdated, in one converter
    run, first unpacking the level's own models from the pak (see
    conversion.convert_models). Failures import with their old .usda, or as boxes."""
    sources = {}
    for placement in placements:
        if instancing.is_character(placement):  # Converted as the models it's built from
            for path in instancing.character_sources(placement.mesh.replace("\\", "/"), basedir,
                                                     instancing.character_bindings(placement, basedir, items or {})):
                sources.setdefault(path, os.path.relpath(path, basedir).replace("\\", "/"))
        else:
            sources.setdefault(model_path(placement), placement.mesh.replace("\\", "/"))
    for path in extra:
        sources.setdefault(path, os.path.relpath(path, basedir).replace("\\", "/"))
    if converter:
        level_only = [os.path.relpath(path, level_dir) for path, mesh in sources.items()
                      if mesh.lower().startswith(LEVEL_PREFIX) and not os.path.isfile(path)]
        level_pak.extract_entries(level_pak_path, level_only, level_dir)
    def needs_converting(path):
        usda = cry_converter.usda_path(path)
        if sources[path].lower().startswith(LEVEL_PREFIX) and not os.path.isfile(path):
            return not os.path.isfile(usda)  # Still in the pak (only unpacked with a converter)
        return cry_converter.conversion_reason(path, usda) is not None

    conversion.convert_models([path for path in sources if needs_converting(path)], basedir, converter, report)


def _terrain_grids(leaves, header, spacing, square):
    """([(name, heights, holes, spacing, corner)], (heights, holes, spacing)): the
    terrain meshes' grids, and the whole level's (before any cut) for the ocean check.
    The meshes are the level at spacing and, with an import region coarser than the
    heightmap, the region at the heightmap's own resolution, cut out of the first."""
    heights, holes = terrain.height_grid(leaves, header, spacing)
    whole = (heights, holes, spacing)
    if square is None or spacing <= header.unit_size:
        return [("Terrain", heights, holes, spacing, (0, 0))], whole
    fine = header.unit_size
    detail, detail_holes = terrain.height_grid(leaves, header, fine, area=square)
    _follow_coarse_border(detail, int(round(spacing / fine)))
    x0, y0, x1, y1 = (int(round(v / spacing)) for v in square)
    cut = holes.copy()
    cut[x0 + 1:x1, y0 + 1:y1] = True  # Every coarse quad inside the region touches one of these
    return [("Terrain", heights, cut, spacing, (0, 0)), ("Terrain detail", detail, detail_holes, fine, square[:2])], whole


def _follow_coarse_border(heights, ratio):
    """Make the detail grid's border a straight line between every ratio-th point, as
    the coarse mesh's edges are, so the two meshes meet without cracks."""
    for edge in (heights[0, :], heights[-1, :], heights[:, 0], heights[:, -1]):
        steps = np.arange(len(edge))
        edge[:] = np.interp(steps, steps[::ratio], edge[::ratio])


def _ground_material(level, level_pak_path, leaves, header, surfaces, detail_ratio, basedir, report):
    """The terrain's material: the level's colour map (plain earth for a level without a readable one)
    under the detail textures of its surface types (surfaces: their id -> .mtl path)."""
    cover = None
    data = level_pak.terrain_cover(level_pak_path)
    if data is not None:
        try:
            cover = terrain_cover.read_cover(data)
        except ValueError as e:
            report.add_warning(f"{level}: the ground has no colour map: {e}")
    return terrain_material.build(f"{level} Ground", cover, header.sectors_per_side * header.sector_size,
                                  terrain.surface_grid(leaves, header), header.unit_size, surfaces, basedir, report,
                                  coloured=header.version >= 29, detail_ratio=detail_ratio)


def _ocean_material(level, tod, sun, basedir, report):
    """The ocean's water, in the colour the level's time of day gives it (black without one), following
    the sun's hour if the level's came in."""
    material, colour = water.build(f"{level} Ocean", tod.ocean_material if tod is not None else None, basedir, report)
    if tod is not None and tod.colour("Ocean fog color", tod.start) is not None:
        sky.shade(colour, lambda hour: [c * tod.exposure(hour) for c in tod.colour("Ocean fog color", hour)], tod, sun)
    return material


def _add_terrain(grids, whole, ocean_level, root, material, ocean_material):
    """A Terrain collection with each grid as a mesh in material (quads touching a hole dropped)
    and, if some terrain is below the ocean level, a flat Ocean plane out to the horizon, in
    ocean_material(). Nothing if the terrain is all holes. Returns the grids' objects."""
    meshes = [(name, _grid_mesh(name, heights, holes, spacing, corner))
              for name, heights, holes, spacing, corner in grids]
    meshes = [(name, mesh) for name, mesh in meshes if mesh is not None]
    if not meshes:
        return set()
    collection = _new_collection("Terrain", root)
    objects = {bpy.data.objects.new(name, mesh) for name, mesh in meshes}
    for obj in objects:
        obj.data.materials.append(material)
        collection.objects.link(obj)

    heights, holes, spacing = whole
    if (heights[~holes] < ocean_level).any():
        extent = (heights.shape[0] - 1) * spacing
        near, far = -OCEAN_REACH, extent + OCEAN_REACH
        plane = bpy.data.meshes.new("Ocean")
        plane.from_pydata([(near, near, 0), (far, near, 0), (far, far, 0), (near, far, 0)], [], [(0, 1, 2, 3)])
        plane.materials.append(ocean_material())
        ocean = bpy.data.objects.new("Ocean", plane)
        ocean.visible_shadow = False
        ocean.location.z = ocean_level
        collection.objects.link(ocean)
    return objects


def _grid_mesh(name, heights, holes, spacing, corner):
    """The grid as a quad mesh from corner (x, y), written with foreach_set; quads
    touching a hole are dropped. None if none are left."""
    ny = heights.shape[1]
    quad_holes = holes[:-1, :-1] | holes[1:, :-1] | holes[1:, 1:] | holes[:-1, 1:]
    i, j = np.nonzero(~quad_holes)
    if not len(i):
        return None
    # Each quad (i, j)-(i+1, j)-(i+1, j+1)-(i, j+1): counter-clockwise seen from above
    quads = (i * ny + j).astype(np.int32)[:, None] + np.array([0, ny, ny + 1, 1], np.int32)
    del i, j
    points = np.zeros(heights.size, bool)
    points[quads] = True
    used, loops = np.flatnonzero(points), (np.cumsum(points, dtype=np.int32) - 1)[quads]
    x, y = np.divmod(used, ny)
    co = np.stack([corner[0] + x * spacing, corner[1] + y * spacing, heights.ravel()[used]], axis=1)

    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(used))
    mesh.vertices.foreach_set("co", co.astype(np.float32).ravel())
    mesh.loops.add(loops.size)
    mesh.loops.foreach_set("vertex_index", loops.ravel())
    mesh.polygons.add(len(quads))
    mesh.polygons.foreach_set("loop_start", np.arange(0, loops.size, 4, dtype=np.int32))
    mesh.update(calc_edges=True)
    return mesh


def _terrain_objects(data):
    """terrain.dat's header, tables and object records."""
    header = terrain_dat.read_header(data)
    tables = terrain_dat.read_tables(data)
    return header, tables, terrain_dat.read_objects(data, terrain_dat.skip_terrain(data, tables.end, header), header.version)


def layer_list(level_pak_path):
    """The level dialog's layers: layer_rows over what the mission's entities and terrain.dat's
    brushes, water, roads and decals place on each (a terrain.dat this can't read counts none)."""
    files = level_pak.open_level(level_pak_path)
    counts = collections.Counter()

    def count(objects):
        for obj in objects:
            if obj.layer:
                counts[obj.layer] += 1
            count(obj.children)

    count(mission.parse_mission(files.mission) + mission.parse_objects(level_pak.object_files(level_pak_path)))
    parents = level_pak.layer_parents(files.leveldata)
    if files.terrain is not None:
        names = level_pak.layer_names(files.leveldata)
        try:
            header, _, records = _terrain_objects(files.terrain)
            if header.version >= PATH_LAYERS:
                names, parents = {}, {}  # Its roads' and decals' layers are the game's own, with GUIDs for names
                for path in list(counts):
                    while path:
                        parents[path] = path.rpartition("/")[0] or None
                        path = parents[path]
        except ValueError:
            records = []
        counts.update(names[r.layer] for r in records if isinstance(r, (BrushRecord, DecalRecord, RoadRecord, WaterRecord)) and r.layer in names)
    return layer_rows(parents, counts)


def _hidden_in_game(placement, prototype_for, proxies):
    """Editor helpers and invisible volumes: HiddenInGame entities, models drawn with
    the editor's nodraw material, terrain shadow casters, and collision proxies (proxies caches
    them by prototype)."""
    if placement.hidden or TERRAIN_SHADOW in placement.mesh.lower():
        return True
    material = (placement.material or "").replace("\\", "/")
    if material.rsplit("/", 1)[-1].lower() == NODRAW:
        return True
    if placement.kind == "vegetation":
        return False
    prototype = prototype_for(placement)
    if prototype not in proxies:
        proxies[prototype] = _is_collision_proxy(prototype)
    return proxies[prototype]


def _add_lights_and_report_others(others, layer_target, report, physical_lights=False):
    """Lights (not ambient ones) into their layer's collection; one report line per
    class of entity without a model."""
    skipped = collections.Counter()
    ambient = 0
    for obj, world, _ in others:
        if obj.type != "Entity":
            continue
        if obj.entity_class != "Light" or obj.hidden_in_game:
            skipped[obj.entity_class] += 1
            continue
        options = obj.properties.get("Options")
        if isinstance(options, dict) and "1" in (options.get("bAmbientLight"), options.get("bAmbient")):
            ambient += 1
            continue
        if physical_lights:
            if kcd2_lights.is_seen(obj.properties):
                kcd2_lights.add(obj, instancing.to_matrix(world), layer_target(obj.layer)[0])
                report.add_imported(f"Light/{obj.name}")
            else:
                skipped["Light"] += 1
            continue
        light = _make_light(obj, layer_target(obj.layer)[0], report)
        light.matrix_world = instancing.to_matrix(world)
    if ambient:
        report.add_skipped("Light", f"{ambient} ambient light{'s' if ambient != 1 else ''} (bAmbientLight) "
                                    f"not imported: CryEngine's stand-in for bounce lighting")
    for entity_class, count in sorted(skipped.items(), key=lambda item: str(item[0])):
        report.add_skipped(entity_class, f"{count} entit{'ies' if count != 1 else 'y'} without a model")


def _is_collision_proxy(prototype):
    """True if every material the converter tagged on the prototype's meshes comes
    from a collision_proxy .mtl: invisible in game, so imported hidden."""
    if prototype is None:
        return False
    meshes = [o for o in (prototype, *prototype.children_recursive) if o.type == 'MESH']
    mtls = [slot.get("mtl", "") for o in meshes for slot in o.get("cryengine_slots", ())]
    return bool(mtls) and all(COLLISION_PROXY in mtl.lower() for mtl in mtls)


def _add_placeholders(missing, root, level, usd_path, report):
    """A wireframe box, left out of renders, per placement whose model has no .usda (from its world AABB),
    and one report line per model."""
    if not missing:
        return
    collection = _new_collection(f"{level} Missing", root)
    mesh = bpy.data.meshes.get(PLACEHOLDER_MESH) or _unit_cube()
    for placement in missing:
        if placement.bounds is None:
            continue
        low, high = placement.bounds[:3], placement.bounds[3:]
        box = bpy.data.objects.new(placement.name, mesh)
        box.display_type = 'WIRE'
        box.hide_render = True
        box.location = [(a + b) / 2 for a, b in zip(low, high)]
        box.scale = [max(b - a, 0.01) for a, b in zip(low, high)]
        collection.objects.link(box)
    by_mesh = collections.defaultdict(list)
    for placement in missing:
        by_mesh[placement.mesh].append(placement)
    for mesh_path, group in by_mesh.items():
        count = len(group)
        report.add_skipped(group[0].name, f"no .usda for {mesh_path} ({usd_path(group[0])}); "
                                          f"{count} placement{'s' if count != 1 else ''} shown as boxes")


def _unit_cube():
    mesh = bpy.data.meshes.new(PLACEHOLDER_MESH)
    corners = [(x, y, z) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    mesh.from_pydata(corners, [], faces)
    return mesh


def _new_collection(name, parent, exclude=False):
    collection = bpy.data.collections.new(name)
    parent.children.link(collection)
    if exclude:
        layer = _find_layer_collection(bpy.context.view_layer.layer_collection, collection.name)
        if layer is not None:
            layer.exclude = True
    return collection
