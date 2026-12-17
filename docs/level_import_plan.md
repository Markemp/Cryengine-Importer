# Plan: import a whole CryEngine level into Blender

Status: research and plan only. Nothing in the repo or under `D:\depot` was changed.
The research scripts are in `docs/level_import/`: `scripts/` = format decoding, `bench/` = Blender benchmarks.
They were run from a temporary folder, so their hard-coded paths need adjusting. The extracted level data (~220 MB)
and raw benchmark output (~350 MB, results.jsonl and check renders) weren't kept; `scripts/extract.py` regenerates the extraction.

Test machine: Ryzen 7 5800X, 32 GB RAM, RTX 3060 Ti, Blender 5.1.2 in background mode (`-b --factory-startup`).

## 1. Short version

- The expensive thing is **not** the geometry. It is calling the USD importer once per instance and creating one Blender object per instance.
- A level has few distinct meshes: forestcolony places 17,919 instances of 467 meshes; CapitolCity places 84,299 instances of 1,043 meshes.
- Importing each distinct mesh once and instancing the rest with Geometry Nodes builds **all of forestcolony in 7.4 s / 627 MB** and **all of CapitolCity in 14.6 s / 737 MB** (process commit, materials included, terrain excluded).
- The current prefab approach (one USD import per instance) took **60 s for 1,000 instances** and gets slower with every import. Extrapolated, forestcolony would take hours (inference, see 3.2).
- `terrain.dat` is now fully decoded for what we need: brush table, vegetation table, material table, heightmap, and every object record. The parser consumes all 38 MWO levels that have a `level.pak` to the last byte with no unknown record types.
- Recommendation: one instancing backend fed by a flat list of placements. Prefabs, levels and later `.soc` files all produce placements. Small imports become ordinary linked-duplicate objects (editable); large ones become Geometry Nodes instances.

## 2. Inventory

### 2.1 Three levels in detail

| | mechlab | forestcolony | CapitolCity | alpinepeaks |
|---|---|---|---|---|
| level.pak | 0.07 MB | 40.9 MB | 60.5 MB | 57.2 MB |
| terrain.dat | 0.11 MB | 12.2 MB | 22.2 MB | 14.4 MB |
| Terrain size | 128 m (all holes) | 8,192 m | 8,192 m | 8,192 m |
| Heightmap grid (full) | 128 x 128 @ 1 m | 4096 x 4096 @ 2 m | 4096 x 4096 @ 2 m | 4096 x 4096 @ 2 m |
| Heightmap samples actually stored | 74 | 4.67 M | 6.31 M | 6.13 M |
| Brush instances (terrain.dat) | 793 | 5,080 | 30,646 | 1,991 |
| Distinct brush meshes | 81 | 350 | 999 | 190 |
| Vegetation instances (terrain.dat) | 0 | 4,197 | 48,804 | 0 |
| Distinct vegetation meshes | 0 | 21 | 4 | 0 |
| Decals / roads / water volumes (terrain.dat) | 0 / 0 / 0 | 455 / 393 / 7 | 190 / 2,637 / 22 | 339 / 322 / 0 |
| Mission entities | 128 | 9,395 | 6,709 | 2,341 |
| Entities carrying a mesh | 81 (15 meshes) | 8,642 (98 meshes) | 4,849 (49 meshes) | 1,835 (63 meshes) |
| **Total mesh instances** | **874** | **17,919** | **84,299** | **3,826** |
| **Distinct meshes** | **90** | **467** | **1,043** | **253** |
| Distinct meshes with a .usda on disk | 82 | 222 | 350 | 158 |
| .usda size of those | 12.7 MB | 193.3 MB | 107.2 MB | 156.5 MB |
| Triangles, distinct meshes | 0.06 M | 0.73 M | 0.43 M | 0.64 M |
| Triangles, all instances | 0.3 M | 30.4 M | 97.2 M | 11.2 M |
| Lights (entities) | 26 + 1 env | 37 + 1 env | 6 + 2 env | 7 + 1 env |
| ParticleEffect entities | 3 | 177 | 1,587 | 111 |
| Mission `<Object>` (editor objects) | 22 | 504 (447 decals, 51 groups, 6 occluders) | 251 | 373 |
| Distinct textures / on disk | 121 / 67 MB | 283 / 184 MB | 324 / 197 MB | 223 / 118 MB |

Entity classes, largest first:

- forestcolony: MWBreakable 7,093 (trees, mostly), MWDestructable 767, GeomEntity 442, MWEscortTriggerArea 231, MWBlockerWall 230, ParticleEffect 177, MWOSpawnPoint 153, then 30 classes under 50 each.
- CapitolCity: MWBreakable 4,785, ParticleEffect 1,587, MWOSpawnPoint 105, then 19 classes under 50 each.
- alpinepeaks: MWDestructable 740, MWBreakable 594, MWBlockerWall 269, MWOSpawnPoint 153, MWEscortTriggerArea 138, GeomEntity 124, ParticleEffect 111.
- mechlab: MWCollisionWall 49, GeomEntity 28, Light 26, CameraSource 10.

Where the triangles are:

- CapitolCity: vegetation is 83.8 M of 97.2 M triangles. Three grass meshes (2,400-2,600 triangles each, 32,318 instances) are 84% of the level. Brushes are 10.4 M, entities 3.0 M.
- forestcolony: brushes 13.3 M, entities 11.2 M (breakable trees), vegetation 5.9 M. No single mesh is more than 6%.
- alpinepeaks: 63% is five meshes (the dropship `leopard.cga` at 45,677 triangles x 39, and four `militarizedzone_wall` pieces at 15-22 k triangles each).

Entity layers are game modes. forestcolony: main 6,681, incursion 1,896, escort 290, conquest 159, domination 108, assault 100, skirmish 94, scouting 56, traininggrounds 11. Loading only `main` drops 29% of the entities.

### 2.2 All levels

`level_research\out\all_levels.csv` has one row per level. Across the 38 levels with a `level.pak`:

- Brushes: median 1,810, max 30,646.
- Vegetation: median 0, max 48,804.
- Total mesh instances: median 3,826. Only four levels exceed 17,000 (tutorial_forestcolony, forestcolony, islandmetropolis 21,714, CapitolCity 84,299).
- 25 level folders have no `level.pak` (test and temp levels).

### 2.3 Gaps in the converted assets

"Every .cgf has a .usda" does not hold for levels:

- `%level%/Brush/N.cgf` meshes (editor-made solids, each used once) live only inside `level.pak` and have no .usda: 4 in mechlab, 210 in forestcolony, 684 in CapitolCity, 67 in alpinepeaks. alpinepeaks has loose `brush\N.cgf` + `.dae` copies, but no `.usda`.
- Ordinary meshes with no .usda: 4 (mechlab), 35 (forestcolony), 9 (CapitolCity), 28 (alpinepeaks). Examples: `objects/gamemodes/drill_platform/drill_platform_boringheads.cgf` (has a `.dae`, no `.usda`), `objects/gamemodes/assault_wall/assault_wall_thick_a.cgf`.
- Instances affected: forestcolony 1,076 of 17,919 (866 of them entities); alpinepeaks 897 of 3,826; CapitolCity 717 of 84,299.

### 2.4 terrain.dat format (chunk version 24)

All little-endian. Verified unless marked inferred. Reference implementation: `level_research\scripts\tparse.py`, `tdat_full.py`, `heightmap.py`.

**Header, 32 bytes**

| Offset | Type | Meaning |
|---|---|---|
| 0 | int8 | version (24 in every MWO level) |
| 1 | int8 | unused |
| 2 | int8 | flags (2) |
| 3 | int8 | flags2 |
| 4 | int32 | chunk size = file size |
| 8 | int32 | heightmap size in units (4096) |
| 12 | int32 | unit size in metres (2) |
| 16 | int32 | sector size in metres (64) |
| 20 | int32 | sectors per side (128) |
| 24 | float | HeightmapZRatio (not needed for decoding) |
| 28 | float | ocean water level |

**Other games' headers** (checked against each level's `levelinfo.xml`): Pandemic Express writes version 28 and KCD2 version 29. Both keep the same 32-byte layout, except that version 29 stores the unit size as a float (`1.0`, not `1`). Bodies after the header are only verified for version 24.

KCD2 differences that matter for opening a level:

- `terrain.dat` is in a separate `terrain.pak` next to `level.pak` (which still holds `mission_mission0.xml`, `leveldata.xml`, `levelinfo.xml`). It is large: 460 MB for kutnohorsko, against 12 MB for an MWO level.
- Python's `zipfile` refuses that entry, because its local header spells the path with a backslash (`terrain\\terrain.dat`) while the central directory uses a slash. Reading the raw entry at its header offset works.
- KCD2 levels are 2048 or 4096 units at 1 m with 64 m sectors. Copies of klaster, kutnohorsko and trosecko (`level.pak` + `terrain.pak`) are in `D:\depot\KCD2\Levels`.

**Tables, straight after the header**

1. `int32 nVeg`, then `nVeg` x 336 bytes: `char name[256]` (the .cgf path) + 80 bytes of group parameters (not decoded, not needed).
2. `int32 nBrush`, then `nBrush` x `char[256]` .cgf paths. `%level%/Brush/N.cgf` means `brush/N.cgf` inside `level.pak`.
3. `int32 nMat`, then `nMat` x `char[256]` material paths.

**Terrain quadtree**, depth = log2(sectors per side), pre-order, 4 children per node, every node present. Per node:

| Offset | Type | Meaning |
|---|---|---|
| 0 | int16 | node version (7) |
| 2 | int16 | holes flag (0 none, 1 some, 2 all: inferred) |
| 4 | 6 float | AABB min xyz, max xyz |
| 28 | float | fOffset |
| 32 | float | fRange |
| 36 | int32 | nSize |
| 40 | int32 | nSurfaceTypes |
| 44 | uint16[nSize*nSize] | height samples, padded to 4 bytes |
| | float[log2(sector/unit)] | LOD errors (5 floats in MWO), skip |
| | uint8[nSurfaceTypes] | surface type ids, padded to 4 bytes |

- Only leaves (one per 64 m sector) carry samples. `nSize` varies per leaf: 2, 3, 5, 9, 17 or 33. That is the engine's own adaptive resolution.
- Sample order is `[x][y]` (x is the slow index). Leaf covers its AABB xy exactly; edge samples are shared with neighbours.
- Height = `fOffset + (sample >> 4) * step`, where `step = 0.05 m`, doubled until `4095 * step >= fRange * 65535`.
  - This was derived by fitting shared edges of neighbouring sectors: 32,000 edges across three levels gave step 0.0500 (sd 0.0004) below a 204.75 m sector height range and 0.1000 / 0.2000 above.
  - Cross-check: all 4,197 forestcolony vegetation instances sit within 0.25 m of the decoded terrain (median -0.02 m).
- Low 4 bits of a sample = index into the leaf's surface type list. Value 15 = hole (inferred from mechlab, which is all 15 with an empty list).

**Object octree**, straight after the quadtree, runs to end of file. Per node:

| Offset | Type | Meaning |
|---|---|---|
| 0 | int16 | version (4) |
| 2 | int16 | child mask (8 bits) |
| 4 | 6 float | AABB |
| 28 | int32 | object block size in bytes |
| 32 | bytes | object records |

Then one node per set bit of the child mask, recursively.

Every object record starts the same way:

| Offset | Type | Meaning |
|---|---|---|
| 0 | int32 | type |
| 4 | 6 float | world AABB |
| 28 | uint16 | layer id (matches `Id` in `leveldata.xml` `<Layer>`) |
| 30 | 2 bytes | shadow LOD bias, pad |
| 32 | uint32 | render flags |
| 36 | uint16 | **object index** (brush table or vegetation table) |
| 38 | uint8, uint8 | view distance ratio, LOD ratio |
| 40 | int32 | 0 |

| Type | Name | Size | Rest of the record |
|---|---|---|---|
| 1 | Brush | 104 | +44 Matrix34 (12 floats, row-major, translation in the 4th column); +92 int32 0; +96 int32 material table index, -1 = mesh default; +100 int32 0 |
| 2 | Vegetation | 64 | +44 position (3 floats); +56 float uniform scale; +60 uint8 brightness; +61 uint8 angle |
| 7 | Decal | 120 | position, projection basis, radius, material index. Sized, fields only partly identified |
| 9 | Water volume | 124 + 12 x (n1 + n2) | n1 at +108, n2 at +120, then two vertex lists |
| 11 | Road | 72 + 12 x n | n at +44, then n vertices (pairs = left/right edge) |
| 12 | Distance cloud | 72 | position, size x/y, rotation, material index |

- The brush object index was verified against `Prefabs\mechlab.xml`: of 486 brushes matched by position, 474 have the same mesh file name (the other 12 are stacked pieces where nearest-position matching picks the neighbour).
- Vegetation angle is assumed to be `angle / 255 * 360` degrees about Z. Not checked against the game.
- Brush matrices in the four levels: 0 sheared, 0 mirrored, 14 with non-uniform scale. Position + quaternion + scale reproduces them exactly.
- The earlier "705 instances at a 104-byte stride" finding was right about the stride. The real count for mechlab is 793.

**Other files**

- `mission_mission0.xml` is plain text XML in all 38 levels. `<Objects>` holds `<Entity>` (Name, Pos, Rotate, Scale, EntityClass, Layer, ParentId, `<Properties>`; mesh in `Geometry` or `Properties/@objModel` / `@object_Model`) and `<Object>` (editor decals, groups). It is the same shape `prefabs._parse_object` already reads.
- `leveldata.xml`: layers and terrain surface types. `levelinfo.xml` repeats the terrain header.
- `level.pak` opens with Python's `zipfile` for all 38 levels. No extraction step is needed.
- Not decoded: `terrain\cover.ctc` (30-45 MB baked terrain colour texture), `indoor.dat` (vis areas), time of day.

## 3. Measurements

### 3.1 Importing each distinct mesh once

| Level | .usda files | Time | Memory added | Meshes | Materials (distinct names) | Images |
|---|---|---|---|---|---|---|
| mechlab | 82 | 1.5 s | 100 MB | 92 | 140 (74) | 122 |
| forestcolony | 222 | 9.4 s | 308 MB | 310 | 493 (232) | 284 |
| forestcolony, no materials | 222 | 6.6 s | 219 MB | 310 | 0 | 0 |
| alpinepeaks | 158 | 7.6 s | 267 MB | 205 | 477 (294) | 224 |
| CapitolCity | 350 | 20.7 s (14 s in later runs) | 365 MB | 400 | 1,084 (488) | 325 |

- About 40 ms per file. The slowest single file is `leopard.cga` (12 MB, 45,677 triangles) at 0.3-0.45 s.
- Materials are 30% of the time.
- The USD importer makes a new copy of a material every time a file references it, so about half the materials are duplicates. Images are already shared by path.
- Every import also leaves 4-5 hierarchy empties (1,093 for forestcolony).

### 3.2 One USD import per instance (what `prefabs.py` does today)

1,000 imports of one small grass mesh (1,190 triangles):

- 59.7 s total. Time per 100 imports climbs steadily: 1.0, 1.6, 2.3, 3.4, 4.6, 6.1, 7.9, 9.2, 10.9, 12.7 s.
- 1,001 meshes, 1,002 materials, +359 MB, 5.4 MB .blend.
- The growth is close to quadratic (about 0.6 s x (N/100)^2). Extrapolated: roughly 1.5 hours for forestcolony's 9,277 terrain.dat instances and not practical at all for CapitolCity. This is an extrapolation from 1,000 imports, not a measurement.

### 3.3 Ways to place N copies of one mesh

Same grass mesh, one import, then N copies. Memory is process commit after the first dependency graph update.

| N | Method | Create | First update | Memory added | Workbench frame | Save / load .blend |
|---|---|---|---|---|---|---|
| 10,000 | Linked-duplicate objects | 0.23 s | 0.47 s | 376 MB | 0.58 s | 0.03 / 0.59 s |
| 10,000 | Collection-instance empties | 0.23 s | 0.37 s | 265 MB | 0.47 s | 0.02 / 0.47 s |
| 10,000 | Geometry Nodes (points + Instance on Points) | 0.002 s | 0.001 s | 15 MB | 0.03 s | 0.01 / 0.01 s |
| 50,000 | Linked-duplicate objects | 3.3 s | 2.5 s | 1,681 MB | 3.1 s | 0.14 / 3.2 s |
| 50,000 | Collection-instance empties | 3.4 s | 1.9 s | 1,281 MB | 2.6 s | 0.11 / 2.6 s |
| 50,000 | Geometry Nodes | 0.005 s | 0.001 s | 34 MB | 0.11 s | 0.01 / 0.01 s |

- A Blender object costs about 34 KB once evaluated; a collection-instance empty about 25 KB; a Geometry Nodes instance under 1 KB.
- "Workbench frame" is a second 640 x 360 Workbench render of the scene. It is a stand-in for viewport cost, because background mode has no viewport. It includes per-render scene sync, so it overstates pure draw time.
- All three methods render the same image (`out\r_*_10000.png`).

### 3.4 Whole levels, real transforms

Brushes + vegetation + entity meshes, materials on, no terrain. "Frame" is a second 1280 x 1280 Workbench render.

| Level | Method | Build | Memory after build | Objects | Frame | Frame, brushes only | Load .blend |
|---|---|---|---|---|---|---|---|
| forestcolony (16,843 placed) | Linked duplicates | 13.1 s | 1,400 MB | 24,659 | 1.62 s | 0.45 s | 1.8 s |
| forestcolony | Collection instances | 9.3 s | 1,024 MB | 17,152 | 0.95 s | 0.31 s | 1.2 s |
| forestcolony | Geometry Nodes, one object per mesh | **7.4 s** | **627 MB** | 533 | **0.20 s** | 0.12 s | 0.4 s |
| CapitolCity (83,582 placed) | Linked duplicates | 60.8 s | 3,576 MB | 86,776 | 5.49 s | 1.82 s | 6.1 s |
| CapitolCity | Geometry Nodes, one object per mesh | **14.6 s** | **737 MB** | 758 | **0.39 s** | 0.19 s | 0.4 s |
| CapitolCity | Geometry Nodes, one object per mesh per 512 m cell | 15.2 s | 920 MB | 3,600 | 0.71 s | 0.40 s | 0.7 s |

- In the Geometry Nodes builds, 7.2 s (forestcolony) and 14.1 s (CapitolCity) of the build is the distinct-mesh import. Placing the instances takes 0.07 s and 0.24 s.
- Excluding the vegetation and entity collections from the view layer took 0.03-0.06 s with Geometry Nodes and 0.36-1.5 s with linked duplicates. Re-including took 0.03-0.07 s against 1.1-4.1 s.
- Use one shared node group with the prototype collection as a modifier input. One node group per object cost 800 MB extra on CapitolCity with cells.
- Peak memory during a Workbench render was 1.4-1.8 GB with Geometry Nodes and 2.9-6.8 GB with linked duplicates.
- .blend size is 16-27 MB either way.
- Check renders: `out\level_CapitolCity_gn.png` is recognisably the city street grid; `out\level_forestcolony_gn.png` matches the island in `out\terrain_forestcolony_4.png`.

### 3.5 One "stage" .usda that references every asset

A generated text file that references each asset .usda, imported with a single `usd_import` call.

| Level | Stage contents | Stage file | Import | Memory after | Result in Blender |
|---|---|---|---|---|---|
| forestcolony | One instanceable Xform per instance | 8.4 MB | 3.9 s | 1,163 MB | 16,843 collection-instance empties |
| forestcolony | One PointInstancer | 3.0 MB | **1.4 s** | 688 MB | 1 point cloud + Geometry Nodes |
| forestcolony | PointInstancer per 1 km cell, shared prototypes | 3.0 MB | 1.4 s | 749 MB | 44 point clouds, meshes still shared |
| CapitolCity | One instanceable Xform per instance | 41.3 MB | 10.2 s | 3,104 MB | 83,582 collection-instance empties |
| CapitolCity | One PointInstancer | 13.4 MB | **1.6 s** | 843 MB | 1 point cloud + Geometry Nodes |

- This is the fastest route by a wide margin: the 222-350 separate importer calls cost 7-14 s, the same assets through one call cost about 1.3 s.
- Drawbacks:
  - Blender decides the object layout. The prototypes keep their hierarchy empties and helper meshes (dependency graph shows 90,330 instances for forestcolony against 24,883 in our own build).
  - USD PointInstancer orientations are half-precision quaternions. Not measured, but that is about 0.001 rad of error, around 5 cm at the end of a 50 m piece.
  - The rule from `prefabs.py` that a single-node mesh ignores its own node transform would have to be applied to the prototypes after import.

### 3.6 Terrain mesh from the heightmap (forestcolony)

Parsing `terrain.dat` takes 0.05 s and building the height grid 0.7-1.3 s in numpy, at any resolution.

| Spacing | Grid | Quads | Mesh build | Memory added | Peak commit | Frame | .blend |
|---|---|---|---|---|---|---|---|
| 32 m | 257^2 | 0.07 M | 0.04 s | 41 MB | 0.3 GB | 0.03 s | 1.8 MB |
| 16 m | 513^2 | 0.26 M | 0.17 s | 101 MB | 0.4 GB | 0.03 s | 7.1 MB |
| 8 m | 1025^2 | 1.05 M | 0.70 s | 224 MB | 0.5 GB | 0.15 s | 28.6 MB |
| 4 m | 2049^2 | 4.19 M | 3.5 s | 565 MB | 1.3 GB | 0.35 s | 116 MB |
| 2 m (full) | 4097^2 | 16.8 M | 15.7 s | 1,820 MB | 3.9 GB | 1.58 s | 477 MB |

Full resolution rendering peaked at 6.8 GB.

### 3.7 Textures and library linking

- Textures are not read until something needs pixels. Solid viewport mode never loads them.
- Forcing every image to load: about 1 s and +650 MB RAM for forestcolony (283 images, 131 megapixels; 179 are 512 px, 54 are 1024 px, 6 are 2048 px). Estimated 670 MB of GPU memory uncompressed with mipmaps. CapitolCity is the same size.
- Linking all distinct meshes from a pre-built library .blend: 0.4 s (forestcolony, 25 MB library) and 0.5 s (CapitolCity, 14.5 MB), against 7-14 s for separate USD imports.

### 3.8 Not measured

- Real viewport frame rate, bounding-box display and Simplify. Background mode has no viewport and I did not open a second windowed Blender on your desktop. `level_research\bench\viewport_bench.py` is a ready script for that; `out\level_forestcolony_gn.blend` and `out\level_CapitolCity_gn.blend` are ready to open.
- Simplify is unlikely to help: it limits subdivision, particles and texture size, not instance counts.

## 4. Plan

### 4.1 One model, one backend

```
prefab XML  --parse_prefabs_library-->  ParsedPrefab/ParsedObject --+
mission XML --parse_mission----------->  ParsedObject (flat)       --+--> flatten() --> [Placement] --> instancing backend --> Blender
terrain.dat --parse_terrain_dat------->  brush + vegetation records --+                 lights/other --> existing handlers
.soc (later) --parse_soc--------------->  ParsedObject               --+
```

- `Placement` is a new plain dataclass in the parser layer (no `bpy`): `mesh` (.cgf path), `matrix` (world, 12 floats), `kind` ("brush" / "vegetation" / "entity"), `layer`, `name`, `material` (override or None).
- `flatten(objects)` walks `ParsedObject` trees, composes Group and Parent transforms, and returns placements for everything with a `geometry_path`, plus the leftover non-geometry objects (lights and so on) with world transforms.
- `ParsedObject` gains one optional field, `layer`.
- The backend takes placements and a base directory and does three things: import each distinct mesh once into a hidden prototype collection, clean the prototype (strip empties, apply the single-node transform rule, drop helper meshes), and place instances.

### 4.2 How instances are created

| Option | For | Against |
|---|---|---|
| A. Linked-duplicate objects (shared mesh data) | Every instance selectable and movable. Same result the prefab importer gives now. | 34 KB per object. CapitolCity: 61 s, 3.6 GB, 5.5 s frames. |
| B. Collection-instance empties | Editable. Handles multi-mesh assets without a container empty. | 25 KB each. Only about 25% better than A. |
| C. Geometry Nodes, one point object per mesh per collection | 14.6 s and 737 MB for CapitolCity. Toggling a collection is instant. | Single instances are not selectable. |
| D. Stage .usda with PointInstancers | 1.4-1.6 s. Least Blender-side code. | Layout decided by Blender's importer, half-precision rotations, helper meshes and node-transform rule need a post-pass. |

Recommendation:

- Build C as the level path and A as the small-import path, behind one setting: `Objects` / `Instances` / `Auto`. Auto picks Objects under about 5,000 placements (prefabs, mechlab) and Instances above.
- Add a "Make instances real" step later for a selected point object, so a part of a level can be turned into editable objects. Blender's own Make Instances Real may already cover it.
- Keep D in reserve. The only thing it buys over C is the 7-14 s of separate importer calls. If that matters, the smaller change is to import the prototypes through one generated stage file and keep our own placement code.

### 4.3 Grouping

| Option | For | Against |
|---|---|---|
| By kind and layer (collections), one point object per mesh inside | Matches how the level is authored. Game-mode layers and vegetation toggle with one click. 533-758 objects. | No spatial control. |
| By spatial cell (512 m) as well | Cells can be hidden or shown as boxes by distance. | 3,600 objects, +180 MB, frames 0.71 s against 0.39 s when everything is shown. |
| By distance from a point, at import | No extra structure. Smaller scene. | Re-import to change the region. |

Recommendation: collections by kind and layer, one point object per mesh in each. Region is an import option (centre + radius, default everything). Cells only if distance toggling turns out to be wanted after using it.

Proposed collection tree:

```
<level>
  Terrain
  Brushes            (terrain.dat brushes; sub-collection per layer id when a level uses more than one)
  Vegetation         (excluded from the view layer by default)
  Entities
    main, incursion, escort, ...   (non-main layers excluded by default)
  Lights
  Prototypes         (hidden; the distinct meshes)
```

### 4.4 Partial and lazy loading

Given 7-15 s and under 1 GB for a whole level, deferred loading of meshes is not needed for load time. What still needs control is how much the viewport draws (30-97 M triangles).

In order of value:

1. Import options: what to include (terrain, brushes, vegetation, entity layers, lights) and a region. Vegetation off drops CapitolCity from 97 M to 13 M triangles.
2. Collections excluded by default for vegetation and non-main layers. Measured cost to flip: 0.03-0.07 s.
3. A viewport switch inside the shared node group (full mesh / bounding box per instance, using the Is Viewport node) so the viewport draws boxes while renders use full meshes. Not built or measured yet.
4. Placeholders for meshes with no .usda: a box from the record's world AABB (terrain.dat gives one per instance), so gaps are visible rather than silent.

Not recommended now:

- A cached library .blend of prototypes. Linking is 0.4 s against 7-14 s, but it adds a cache to keep in step with the converter, and the stage-file route gets most of the gain without one.
- Proxy meshes swapped for full meshes on demand. The full meshes are only 0.4-0.7 M triangles per level; the cost is instance count, which proxies do not change.

### 4.5 Materials and textures

- Merge duplicate materials after the prototype import (493 to 232 on forestcolony, 1,084 to 488 on CapitolCity). Material names come from the .mtl file name plus sub-material name, without the directory, so merge only when name and texture paths both match.
- Leave textures alone. They load on demand, and a full level is about 650 MB.
- If texture memory becomes a problem, point at Blender's own Preferences > Viewport > Texture Limit Size before writing any downscaling code.
- An "import without materials" option saves about 30% of the prototype import. Low priority.
- Brush material overrides (140 of 793 brushes in mechlab carry one) are ignored in the first version and counted in the import report.

### 4.6 Terrain

| Option | For | Against |
|---|---|---|
| Regular grid mesh, chosen spacing | Simple. 8 m is 1 M quads, 0.7 s, 224 MB. | Full 2 m is 16.8 M vertices, 15.7 s, 3.9 GB peak. |
| Coarse grid everywhere + fine grid in the region of interest | Detail where the user works. A 1 km square at 2 m is 0.25 M quads. | Two meshes with a visible seam. |
| The file's own per-sector resolution (2 to 33 samples per 64 m) | Exactly what the engine stores, 4.7-6.3 M samples. | Neighbouring sectors differ in resolution, so it needs stitching. More code. |
| Plane + Displace modifier from a height image | Small .blend. | Needs the same subdivision to show detail, so no saving in the viewport. |

Recommendation: regular grid with a spacing option (default 8 m), plus full resolution inside the import region when a region is set. Drop quads touching hole samples. Add a flat water plane at the header's ocean level. Materials for terrain come later (surface type per sample is available; the baked colour texture is not decoded).

### 4.7 Vegetation, lights, other entities

- Vegetation goes through the same backend as `kind="vegetation"`. No separate scatter system.
- Breakable trees (7,093 MWBreakable in forestcolony) are entities with `objModel`; same backend.
- Lights reuse `_handle_entity_light` unchanged. Counts are tiny (6-37). Ambient lights (`bAmbientLight="1"`, radius 150) probably should be skipped; needs a look in Blender.
- Skipped in the first version, counted in the report: ParticleEffect, area shapes, spawn points, game-mode logic, decals, roads, water volumes, distance clouds, time of day.

## 5. Milestones

Each step is one function or one behaviour, test first. Pure-Python steps run with `python test_*.py` like the existing tests; Blender steps run with `blender -b --factory-startup --python`.

**M1. terrain.dat parser** (new `io_cryengine_importer\terrain_dat.py`, no `bpy`)

1. `read_header(bytes)`. Test: bytes built with `struct.pack` give the right fields.
2. `read_tables(bytes)`. Test: two vegetation, three brush and one material name round-trip; returns the offset after the tables.
3. `skip_terrain(bytes, offset, header)` returns the octree offset. Test: a hand-built 1-level quadtree with a 3 x 3 leaf (checks the padding rule).
4. `read_objects(bytes, offset)` yields brush and vegetation records and skips types 7, 9, 11, 12 by size. Test: one node holding a brush, a road and a vegetation record; unknown type raises with the type number.
5. Check script (not a unit test) against real paks: mechlab 793 brushes, forestcolony 5,080 / 4,197, parser ends at end of file.

**M2. Placements** (parser layer)

1. `Placement` dataclass and `flatten()` for a flat list. Test: position, rotation, scale become the expected matrix.
2. Nested groups and `Parent` links. Test: child world matrix = parent x local, using a case from `Prefabs\mechlab.xml`.
3. `placements_from_terrain(parsed)`. Test: brush matrix passes through; vegetation position, scale and angle become a matrix.

**M3. Backend, Objects mode** (new `instancing.py`)

1. `load_prototype(usda)` imports once and caches by path. Test: two calls, one mesh datablock.
2. Prototype cleanup: empties removed, single-node transform rule applied. Test: the `industrial_catwalkpiece_d` case from the `prefabs.py` comment.
3. `place_objects(placements)`. Test: 3 placements of 1 mesh give 3 objects sharing 1 mesh, with matching world matrices.
4. Switch `_handle_geometry` in `prefabs.py` to the backend. Test: the mechlab prefab imports with the same object names and matrices as before, and at most 81 USD imports.

**M4. Backend, Instances mode**

1. Shared node group builder. Test: one node group regardless of how many point objects.
2. `place_instances(placements)`. Test: the evaluated dependency graph has the same set of world matrices as Objects mode for the same placements.
3. `Auto` threshold. Test: pure function of placement count.

**M5. Level operator, first cut**

1. `open_level(path)` reads `level.pak` with `zipfile` and returns terrain bytes and mission XML. Test: a zip built in the test.
2. `import_level()`: terrain.dat brushes and vegetation through the backend into the collection tree. Test on mechlab in background Blender: 789 placed, 4 reported missing.
3. Missing .usda handling: AABB box placeholder plus report line.
4. File > Import menu entry and options panel.

**M6. Mission entities**

1. `parse_mission(xml)` to `ParsedObject` with `layer`. Test: an entity with `objModel`, one with `Geometry`, one light.
2. `ParentId` resolution. Test: 27 parented entities in forestcolony resolve.
3. Collections per layer; non-main excluded. Lights through the existing handler.

**M7. Terrain**

1. `leaf_heights()` with the step rule. Test: two synthetic leaves whose shared edge must agree.
2. `height_grid(parsed, spacing)`. Test: resampling a 3 x 3 leaf to 33 x 33 is bilinear; hole mask propagates.
3. Mesh build with `foreach_set`, holes removed, water plane.

**M8. Scale controls**

1. Region filter (centre + radius) applied to placements before the backend. Pure function, easy test.
2. Material merge after prototype import.
3. Viewport box/full switch in the node group.
4. Set the 3D view clip end to cover the level (terrain is 8 km across).

**Later, separate decisions**: spatial cells, roads and water volumes as meshes, decals, terrain surface materials, prototype import through one stage file, Star Citizen `.soc` parser (emits `ParsedObject`; nothing else changes).

## 6. Risks

- **Level-only brushes are missing** (210 in forestcolony, 684 in CapitolCity). In a city these are likely real geometry. Needs the converter run over `level.pak`'s `brush\*.cgf`.
- **Helper meshes inside the .usda files.** `fc_cliff_boulder_a.usda` contains an `_occlusion_boulder_a` mesh and a `_physics_proxy_` node. An instanced occluder would be drawn 339 times. The prefab importer probably shows these today through its multi-mesh branch.
- **Breakable assets** (`*_brk`) contain the intact and broken pieces together (trunk and stump). Not checked visually.
- **Single-node transform rule.** The benchmarks kept each mesh's node transform. The check renders look right at level scale, but the rule in `prefabs.py` says to ignore it; the backend must apply the same rule in both modes.
- **Viewport speed is unmeasured.** The 0.2-0.4 s Workbench frames suggest full-detail navigation will be slow with everything visible, which is why vegetation is off by default.
- **Inferred, not verified**: vegetation angle encoding, hole marker (15), holes flag values, decal and distance-cloud field meanings, the hours-long extrapolation for per-instance imports.
- **Material merge key.** Material names omit the .mtl directory, so two different materials can share a name.
- **Geometry Nodes API.** The node group is built from Python by node type names; Blender has renamed sockets between versions before.

## 7. Questions for you

1. Level-only brushes: can Cryengine Converter be pointed at the `brush\*.cgf` files inside `level.pak`, and where should the .usda files go? I would look for `Levels\<level>\brush\N.usda` next to the pak.
2. The 9-35 ordinary meshes per level with no .usda (for example `drill_platform_boringheads.cgf`, `assault_wall_thick_*.cgf`): converter failures, or not run on those folders?
3. Helper meshes (`_occlusion_*`, `_physics_proxy_*`): filter by name in the addon, or stop the converter exporting them?
4. Do you need individual level objects to be selectable and movable, or is "look at it, render it, convert a piece to real objects when needed" enough? This decides whether Auto is the right default.
5. Is switching the prefab importer to the shared backend in M3 acceptable, given that it changes working code? The gain is 82 imports in place of 793 for mechlab.
6. Terrain default: 8 m spacing everywhere, or full 2 m detail limited to a region?
7. Test fixtures: synthetic bytes built in the tests (my preference, no game data in the repo), or is committing the 112 KB mechlab `terrain.dat` acceptable?
8. Which entity layers should be visible by default: `main` only, or `main` plus one game mode?

### Decisions (2026-12-17)

| # | Question | Decision |
|---|---|---|
| 1 | Level-only brushes | Extract `brush/*.cgf` next to the pak and convert; the importer looks for `Levels/<level>/brush/N.usda`. |
| 2 | Ordinary meshes with no .usda | Not reconverted yet: reconvert those folders with converter 2.1.1. |
| 3 | Helper meshes | Filter by name in the addon during prototype cleanup. |
| 4 | Editability | Auto: objects below about 5,000 placements, Geometry Nodes instances above. |
| 5 | Prefab importer on the shared backend | Yes, switch it in M3. |
| 6 | Terrain default | 8 m everywhere, full 2 m inside the import region. |
| 7 | Test fixtures | Synthetic bytes in the tests; check script against real paks. |
| 8 | Default visible layers | `main` only; other layers imported but excluded. |
