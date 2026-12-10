# -*- coding: utf-8 -*-
"""Small STL toolkit on numpy (no scipy or trimesh needed): loading, volume and exact
point-to-mesh distances through a grid of cells."""

from __future__ import annotations

import itertools
import re
from pathlib import Path

import numpy as np

VERTEX = re.compile(r"vertex\s+(\S+)\s+(\S+)\s+(\S+)")
CELLS_PER_AXIS = 1 << 12  # cell coordinates are shifted so that packed keys stay positive


def load_stl(path: Path) -> np.ndarray:
    """Triangles of an ASCII or binary STL as an (n, 3, 3) float64 array."""
    with open(path, "rb") as stream:
        head = stream.read(512)
    if head.lstrip().startswith(b"solid") and b"facet" in head:
        text = Path(path).read_text(encoding="ascii", errors="replace")
        return np.array(VERTEX.findall(text), dtype=np.float64).reshape(-1, 3, 3)
    raw = np.fromfile(path, dtype=np.uint8, offset=84)
    count = len(raw) // 50
    floats = raw[: count * 50].reshape(count, 50)[:, :48].copy().view("<f4").reshape(count, 4, 3)
    return floats[:, 1:].astype(np.float64)


def mesh_volume(triangles: np.ndarray) -> float:
    """Signed volume by the divergence theorem (positive for outward normals)."""
    triple = np.einsum("ij,ij->i", triangles[:, 0], np.cross(triangles[:, 1], triangles[:, 2]))
    return float(triple.sum() / 6.0)


def unique_vertices(triangles: np.ndarray, decimals: int = 9) -> tuple[np.ndarray, np.ndarray]:
    """(distinct vertices, for every corner the index of its vertex)."""
    flat = np.round(triangles.reshape(-1, 3), decimals)
    points, inverse = np.unique(flat, axis=0, return_inverse=True)
    return points, inverse.reshape(-1)


def _segment_distance2(point: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    segment = b - a
    length2 = np.maximum((segment * segment).sum(axis=1), 1e-300)
    t = np.clip(((point - a) * segment).sum(axis=1) / length2, 0.0, 1.0)
    return ((a + t[:, None] * segment - point) ** 2).sum(axis=1)


def point_triangles_distance2(point: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Squared distance from `point` to each triangle (a[i], b[i], c[i])."""
    best = np.minimum.reduce(
        [_segment_distance2(point, a, b), _segment_distance2(point, a, c), _segment_distance2(point, b, c)]
    )
    u, v, w = b - a, c - a, point - a
    uu, uv, vv = (u * u).sum(axis=1), (u * v).sum(axis=1), (v * v).sum(axis=1)
    wu, wv = (w * u).sum(axis=1), (w * v).sum(axis=1)
    determinant = uu * vv - uv * uv
    usable = determinant > 1e-300
    x = np.zeros_like(uu)
    y = np.zeros_like(uu)
    x[usable] = (wu * vv - wv * uv)[usable] / determinant[usable]
    y[usable] = (wv * uu - wu * uv)[usable] / determinant[usable]
    inside = usable & (x >= -1e-9) & (y >= -1e-9) & (x + y <= 1.0 + 1e-9)
    if inside.any():
        normal = np.cross(u, v)
        height2 = (w * normal).sum(axis=1) ** 2 / np.maximum((normal * normal).sum(axis=1), 1e-300)
        best[inside] = np.minimum(best[inside], height2[inside])
    return best


def _cell_keys(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
    size = 2 * CELLS_PER_AXIS
    return ((x + CELLS_PER_AXIS) * size + (y + CELLS_PER_AXIS)) * size + (z + CELLS_PER_AXIS)


def _bucket(triangles: np.ndarray, cell: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Sorted cell key, triangle index, and start/end slot of every cell."""
    low = np.floor(triangles.min(axis=1) / cell).astype(np.int64)
    size = np.floor(triangles.max(axis=1) / cell).astype(np.int64) - low + 1
    counts = size.prod(axis=1)
    first = np.concatenate([[0], np.cumsum(counts)[:-1]])
    offset = np.arange(int(counts.sum())) - np.repeat(first, counts)
    layers, dz = np.divmod(offset, np.repeat(size[:, 2], counts))
    dx, dy = np.divmod(layers, np.repeat(size[:, 1], counts))
    shifted = (np.repeat(low[:, axis], counts) + step for axis, step in enumerate((dx, dy, dz)))
    keys = _cell_keys(*shifted)
    order = np.argsort(keys, kind="stable")
    keys, indices = keys[order], np.repeat(np.arange(len(triangles)), counts)[order]
    unique, starts = np.unique(keys, return_index=True)
    return unique, indices, starts, np.append(starts[1:], len(keys))


class TriangleGrid:
    """Triangles bucketed into cubic cells: exact distance from points to the nearest triangle."""

    ENTRY_BUDGET = 1_500_000  # point-triangle pairs evaluated at a time

    def __init__(self, triangles: np.ndarray, cell: float = 0.5) -> None:
        self.a, self.b, self.c = (part.copy() for part in np.moveaxis(triangles, 1, 0))
        self.cell = cell
        self.keys, self.indices, self.starts, self.ends = _bucket(triangles, cell)

    def distances(self, points: np.ndarray) -> np.ndarray:
        """Distance from every point to the closest triangle."""
        return np.sqrt(self._squared(np.atleast_2d(np.asarray(points, dtype=np.float64))))

    def _squared(self, points: np.ndarray) -> np.ndarray:
        """Every triangle within radius * cell of a point is registered in the block of cells
        searched with that radius, so a distance found there is final as soon as it is below
        radius * cell."""
        result = np.full(len(points), np.inf)
        settled = np.zeros(len(points), dtype=bool)
        for radius in (1, 3, 9, 27, 81):
            pending = np.flatnonzero(~settled)
            if not len(pending):
                return result
            found = self._best_in_block(points[pending], radius)
            result[pending] = np.minimum(result[pending], found)
            settled[pending[found <= (radius * self.cell) ** 2]] = True
        for index in np.flatnonzero(~settled):  # farther than 81 cells from everything
            result[index] = point_triangles_distance2(points[index], self.a, self.b, self.c).min()
        return result

    def _best_in_block(self, points: np.ndarray, radius: int) -> np.ndarray:
        """Squared distance from each point to the nearest triangle registered in the
        surrounding block of (2 * radius + 1)^3 cells; inf where there is none."""
        candidates, owner = self._candidates(points, radius)
        best = np.full(len(points), np.inf)
        for start in range(0, len(candidates), self.ENTRY_BUDGET):
            piece = slice(start, start + self.ENTRY_BUDGET)
            best2 = point_triangles_distance2(
                points[owner[piece]], self.a[candidates[piece]], self.b[candidates[piece]], self.c[candidates[piece]]
            )
            np.minimum.at(best, owner[piece], best2)
        return best

    def _candidates(self, points: np.ndarray, radius: int) -> tuple[np.ndarray, np.ndarray]:
        """Triangle indices registered around each point, as flat arrays (and their owners)."""
        span = np.arange(-radius, radius + 1)
        offsets = np.array(list(itertools.product(span, span, span)))
        centre = np.floor(points / self.cell).astype(np.int64)
        keys = _cell_keys(*(centre[:, None, axis] + offsets[None, :, axis] for axis in range(3)))
        keys = keys.reshape(-1)
        slot = np.minimum(np.searchsorted(self.keys, keys), len(self.keys) - 1)
        hit = self.keys[slot] == keys
        lengths = np.where(hit, self.ends[slot] - self.starts[slot], 0)
        position = np.arange(int(lengths.sum())) - np.repeat(np.cumsum(lengths) - lengths, lengths)
        candidates = self.indices[np.repeat(np.where(hit, self.starts[slot], 0), lengths) + position]
        count = lengths.reshape(len(points), -1).sum(axis=1)
        return candidates, np.repeat(np.arange(len(points)), count)
