# -*- coding: utf-8 -*-
"""Depth maps (numpy only): what the limits are and how they grow with a coarse reference mesh,
and that the comparison passes a mesh against itself and finds surfaces that lie too far."""

from __future__ import annotations

import math

import numpy as np
import pytest
from scad2step import render

pytestmark = pytest.mark.unit

Point3 = tuple[float, float, float]


def box(size: tuple[float, float, float] = (10.0, 8.0, 4.0), shift: Point3 = (0.0, 0.0, 0.0)) -> np.ndarray:
    """A box standing on z = 0 as 12 outward-facing triangles."""
    corners = {
        (a, b, c): (size[0] * a + shift[0], size[1] * b + shift[1], size[2] * c + shift[2])
        for a in (0, 1)
        for b in (0, 1)
        for c in (0, 1)
    }
    faces = [
        ((0, 0, 0), (0, 1, 0), (1, 1, 0)),
        ((0, 0, 0), (1, 1, 0), (1, 0, 0)),  # bottom
        ((0, 0, 1), (1, 0, 1), (1, 1, 1)),
        ((0, 0, 1), (1, 1, 1), (0, 1, 1)),  # top
        ((0, 0, 0), (1, 0, 0), (1, 0, 1)),
        ((0, 0, 0), (1, 0, 1), (0, 0, 1)),  # y = 0
        ((0, 1, 0), (0, 1, 1), (1, 1, 1)),
        ((0, 1, 0), (1, 1, 1), (1, 1, 0)),  # y = size
        ((0, 0, 0), (0, 0, 1), (0, 1, 1)),
        ((0, 0, 0), (0, 1, 1), (0, 1, 0)),  # x = 0
        ((1, 0, 0), (1, 1, 0), (1, 1, 1)),
        ((1, 0, 0), (1, 1, 1), (1, 0, 1)),  # x = size
    ]
    return np.array([[corners[a], corners[b], corners[c]] for a, b, c in faces])


def cylinder(radius: float, height: float, segments: int) -> np.ndarray:
    """A solid cylinder about the z axis from z = 0, its wall split into `segments` flat strips
    (what OpenSCAD renders for circle(r, $fn = segments))."""
    angles = np.linspace(0.0, 2.0 * np.pi, segments, endpoint=False)
    ring = np.column_stack([radius * np.cos(angles), radius * np.sin(angles)])
    lower = np.column_stack([ring, np.zeros(segments)])
    upper = np.column_stack([ring, np.full(segments, height)])
    following = np.roll(np.arange(segments), -1)
    wall = np.array(
        [[lower[k], lower[n], upper[n]] for k, n in zip(range(segments), following, strict=True)]
        + [[lower[k], upper[n], upper[k]] for k, n in zip(range(segments), following, strict=True)]
    )
    bottom = np.array([[(0.0, 0.0, 0.0), lower[n], lower[k]] for k, n in zip(range(segments), following, strict=True)])
    top = np.array([[(0.0, 0.0, height), upper[k], upper[n]] for k, n in zip(range(segments), following, strict=True)])
    return np.vstack([wall, bottom, top])


def test_limits_are_the_constants_for_a_reference_mesh_without_chords() -> None:
    assert render.limits(60.0) == {"silhouette_share": 2e-4, "depth_gap": 1.5e-3, "minimum_checked": 0.08}


def test_limits_grow_with_the_chord_of_a_coarse_reference_mesh() -> None:
    chord = 3.4 * (1.0 - math.cos(math.pi / 128))  # the sagitta of a 128-gon of radius 3.4 mm
    coarse = render.limits(24.0, chord)
    assert coarse["depth_gap"] == pytest.approx(0.0015 + render.DEPTH_PER_CHORD * chord)
    assert coarse["silhouette_share"] == pytest.approx(2e-4 + render.SILHOUETTE_PER_CHORD * chord / 24.0)
    assert coarse["minimum_checked"] == 0.08  # how much of the pictures is checked does not depend on it
    large = render.limits(240.0, chord)
    assert large["silhouette_share"] < coarse["silhouette_share"]  # the same chord moves fewer pixels of a large part


def test_depth_maps_of_a_mesh_against_itself_pass() -> None:
    report = render.compare(box(), box())
    assert report["passed"]
    assert (report["worst"]["silhouette_share"], report["worst"]["depth_gap"]) == (0.0, 0.0)
    assert report["limits"] == render.limits(10.0)  # the part's largest extent
    assert len(report["views"]) == 5


def test_depth_maps_find_a_surface_that_lies_too_far() -> None:
    report = render.compare(box(), box(shift=(0.0, 0.0, 0.3)))
    assert not report["passed"]
    assert report["views"]["top"]["depth_gap"] == pytest.approx(0.3, abs=1e-9)  # seen from above: the top face
    assert report["worst"]["depth_gap"] > 0.3  # at a slant the same shift is longer along the ray


def test_a_coarse_reference_mesh_passes_once_its_chord_is_declared() -> None:
    """A 32-gon next to a fine cylinder of radius 3.4 mm: its chords lie 0.016 mm inside the
    circle and, seen at a slant, several times further from the true surface."""
    fine, coarse = cylinder(3.4, 6.0, 360), cylinder(3.4, 6.0, 32)
    strict = render.compare(fine, coarse)
    assert not strict["passed"]
    assert strict["worst"]["depth_gap"] > 1.5e-3 or strict["worst"]["silhouette_share"] > 2e-4
    declared = render.compare(fine, coarse, chord=3.4 * (1.0 - math.cos(math.pi / 32)))
    assert declared["passed"], declared["worst"]
    assert declared["worst"]["depth_gap"] <= 1.5e-3 + render.DEPTH_PER_CHORD * 3.4 * (1.0 - math.cos(math.pi / 32))
