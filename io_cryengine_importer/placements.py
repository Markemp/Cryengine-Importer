"""Flat placements: every mesh a prefab, level or (later) .soc file puts in the world.

No bpy: parsers produce placements, and the instancing backend turns them into
Blender objects or Geometry Nodes instances. Matrices are row-major 3x4 tuples
(12 floats, translation in the 4th column), the layout terrain.dat brushes use.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Placement:
    mesh: str                       # .cgf/.cga path, as the source gives it
    matrix: tuple                   # World, row-major 3x4
    kind: str                       # "brush" / "vegetation" / "entity"
    name: str
    layer: Optional[str] = None     # Level layer (game mode); None for prefabs
    material: Optional[str] = None  # Material override (.mtl path, no extension), or None
    groups: tuple = ()              # Names of the enclosing prefab Groups, outermost first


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


def flatten(objects):
    """Parsed prefab/mission objects as world placements.
    Returns (placements for everything with a model, [(object, world matrix)] for the rest)."""
    placements, others = [], []
    for obj in objects:
        matrix = trs_matrix(obj.pos, obj.rotate, obj.scale)
        if obj.geometry_path:
            placements.append(Placement(mesh=obj.geometry_path, matrix=matrix,
                                        kind="brush" if obj.type == "Brush" else "entity",
                                        name=obj.name, material=obj.material))
        else:
            others.append((obj, matrix))
    return placements, others
