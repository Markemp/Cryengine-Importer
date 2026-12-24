"""Check io_cryengine_importer/terrain_dat.py against real levels (not a unit test).

Usage: python check_terrain_dat.py <Levels folder>   e.g. D:/depot/MWO/Levels

Every level.pak with a terrain.dat must parse to the last byte, and the four
levels the plan inventories must give its brush and vegetation counts.
"""
import glob
import importlib.util
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "terrain_dat", os.path.join(HERE, "..", "..", "..", "io_cryengine_importer", "terrain_dat.py"))
terrain_dat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(terrain_dat)

EXPECTED = {"mechlab": (793, 0), "forestcolony": (5080, 4197), "CapitolCity": (30646, 48804), "alpinepeaks": (1991, 0)}

failures = 0
levels = 0
for pak in sorted(glob.glob(os.path.join(sys.argv[1], "**", "level.pak"), recursive=True)):
    archive = zipfile.ZipFile(pak)
    names = [n for n in archive.namelist() if n.lower().endswith("terrain/terrain.dat")]
    if not names:
        continue
    level = os.path.basename(os.path.dirname(pak))
    levels += 1
    try:
        data = archive.read(names[0])
        header = terrain_dat.read_header(data)
        tables = terrain_dat.read_tables(data)
        octree = terrain_dat.skip_terrain(data, tables.end, header)
        records = []
        end = terrain_dat._read_object_node(data, octree, records)
        brushes = sum(isinstance(r, terrain_dat.BrushRecord) for r in records)
        vegetation = len(records) - brushes
        problems = []
        if end != len(data):
            problems.append(f"octree ends at {end} of {len(data)}")
        if level in EXPECTED and (brushes, vegetation) != EXPECTED[level]:
            problems.append(f"expected {EXPECTED[level]}")
        if any(r.index >= len(tables.brushes if isinstance(r, terrain_dat.BrushRecord) else tables.vegetation)
               for r in records):
            problems.append("record index past its table")
    except ValueError as e:
        brushes = vegetation = "?"
        problems = [str(e)]
    failures += bool(problems)
    print(f"{'FAIL' if problems else 'ok  '} {level}: {brushes} brushes, {vegetation} vegetation {'; '.join(problems)}")

print(f"{levels - failures} of {levels} levels parsed cleanly")
sys.exit(1 if failures else 0)
