# -*- coding: utf-8 -*-
"""Volumes of chamfered solids and pockets from their outlines (independent of any CAD kernel:
the build refuses a solid whose volume disagrees with what is computed here)."""

from __future__ import annotations

import math
from collections.abc import Callable

from .outlines import OutlineAt, outline_area

Function = Callable[[float], float]


def integrate(function: Function, a: float, b: float, intervals: int = 400) -> float:
    """Composite Simpson rule; the integrands here are smooth, so this is exact to about 1e-12."""
    if intervals % 2:
        intervals += 1
    step = (b - a) / intervals
    odd = sum(function(a + k * step) for k in range(1, intervals, 2))
    even = sum(function(a + k * step) for k in range(2, intervals, 2))
    return step / 3.0 * (function(a) + function(b) + 4.0 * odd + 2.0 * even)


def cone_extra(radius: float, slope: float, depth: float) -> float:
    """What a cone opening from `radius` with dr/dz = slope takes away on top of the bore,
    over the height `depth`."""
    return math.pi * (slope * radius * depth**2 + slope**2 * depth**3 / 3.0)


def frustum_volume(r0: float, r1: float, height: float) -> float:
    return math.pi * height / 3.0 * (r0 * r0 + r0 * r1 + r1 * r1)


def mesh_volume_share(segments: int) -> float:
    """By this share the volume of a mesh of inscribed n-gons falls short of the round part's:
    for x = 2 pi / n the n-gon's area is (sin(x) / x) times the circle's, about x^2 / 6 less.
    A hole works the other way round, so a part's mesh differs from the part by up to this share
    of its volume, whatever its size."""
    x = 2.0 * math.pi / segments
    return 1.0 - math.sin(x) / x


def _chamfer_integral(outline_at: OutlineAt, chamfer: float) -> float:
    return 0.0 if chamfer <= 0.0 else integrate(lambda t: outline_area(outline_at(t)), 0.0, chamfer)


def raised_volume(outline_at: OutlineAt, height: float, chamfer_bottom: float = 0.0, chamfer_top: float = 0.0) -> float:
    """A solid of `height` with a 45 deg chamfer at each named end; outline_at(inset) is its
    cross-section shrunk into itself by inset (the full outline for the straight part)."""
    straight = height - max(chamfer_bottom, 0.0) - max(chamfer_top, 0.0)
    return (
        outline_area(outline_at(0.0)) * straight
        + _chamfer_integral(outline_at, chamfer_bottom)
        + _chamfer_integral(outline_at, chamfer_top)
    )


def pocket_volume(outline_at: OutlineAt, depth: float, chamfer: float) -> float:
    """A pocket `depth` deep with a 45 deg chamfer of size `chamfer` around its mouth;
    outline_at(shrink) is the cross-section shrunk into the pocket by shrink (the shrunk
    outline for the straight part)."""
    chamfer = max(chamfer, 0.0)
    return outline_area(outline_at(chamfer)) * (depth - chamfer) + _chamfer_integral(outline_at, chamfer)
