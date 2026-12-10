# -*- coding: utf-8 -*-
"""Mesh toolkit on numpy: loading, volume, genus, exact point-to-mesh distances."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
import pytest
from scad2step import meshlib as ml  # noqa: E402

pytestmark = pytest.mark.unit

CORNERS = np.array([(x, y, z) for z in (0.0, 10.0) for y in (0.0, 10.0) for x in (0.0, 10.0)])
# a 10 mm cube as 12 outward-facing triangles
BOX = np.array(
    [
        [CORNERS[0], CORNERS[2], CORNERS[3]],
        [CORNERS[0], CORNERS[3], CORNERS[1]],  # bottom
        [CORNERS[4], CORNERS[5], CORNERS[7]],
        [CORNERS[4], CORNERS[7], CORNERS[6]],  # top
        [CORNERS[0], CORNERS[1], CORNERS[5]],
        [CORNERS[0], CORNERS[5], CORNERS[4]],  # y = 0
        [CORNERS[2], CORNERS[6], CORNERS[7]],
        [CORNERS[2], CORNERS[7], CORNERS[3]],  # y = 10
        [CORNERS[0], CORNERS[4], CORNERS[6]],
        [CORNERS[0], CORNERS[6], CORNERS[2]],  # x = 0
        [CORNERS[1], CORNERS[3], CORNERS[7]],
        [CORNERS[1], CORNERS[7], CORNERS[5]],  # x = 10
    ]
)


def test_mesh_volume_is_positive_for_outward_normals() -> None:
    assert ml.mesh_volume(BOX) == pytest.approx(1000.0, abs=1e-9)
    assert ml.mesh_volume(BOX[:, ::-1]) == pytest.approx(-1000.0, abs=1e-9)


def test_unique_vertices() -> None:
    points, inverse = ml.unique_vertices(BOX)
    assert len(points) == 8
    assert sorted(set(inverse.tolist())) == list(range(8))


def test_grid_distances_inside_and_outside() -> None:
    grid = ml.TriangleGrid(BOX, cell=4.0)
    distances = grid.distances([(5.0, 5.0, 15.0), (15.0, 5.0, 5.0), (5.0, 5.0, 5.0), (0.0, 0.0, 10.0)])
    assert distances == pytest.approx([5.0, 5.0, 5.0, 0.0], abs=1e-12)


def test_grid_distance_far_away() -> None:
    grid = ml.TriangleGrid(BOX, cell=4.0)
    assert grid.distances([(1000.0, 0.0, 0.0)])[0] == pytest.approx(990.0, abs=1e-9)


def test_load_binary_stl(tmp_path: Path) -> None:
    path = tmp_path / "box.stl"
    with open(path, "wb") as stream:
        stream.write(b"box".ljust(80, b"\0") + struct.pack("<I", len(BOX)))
        for a, b, c in BOX:
            stream.write(struct.pack("<12fH", 0.0, 0.0, 1.0, *a, *b, *c, 0))
    assert ml.load_stl(path) == pytest.approx(BOX)


def test_load_ascii_stl(tmp_path: Path) -> None:
    path = tmp_path / "box.stl"
    lines = ["solid box"]
    for a, b, c in BOX:
        lines.append("facet normal 0 0 1\nouter loop")
        lines += [f"vertex {point[0]:.17g} {point[1]:.17g} {point[2]:.17g}" for point in (a, b, c)]
        lines.append("endloop\nendfacet")
    lines.append("endsolid box")
    path.write_text("\n".join(lines), encoding="ascii")
    assert ml.load_stl(path) == pytest.approx(BOX)
