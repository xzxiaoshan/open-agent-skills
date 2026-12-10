# -*- coding: utf-8 -*-
"""Closed-form volumes of chamfered prisms and pockets (the numbers are those of the bundled
bracket and cover examples; the expected values are derived here again from their formulas)."""

from __future__ import annotations

import math

import pytest
from scad2step import outlines as ol  # noqa: E402
from scad2step import volumes  # noqa: E402

pytestmark = pytest.mark.unit


def test_integrate_is_exact_for_polynomials() -> None:
    assert volumes.integrate(lambda x: x * x, 0.0, 1.0) == pytest.approx(1.0 / 3.0, abs=1e-12)
    assert volumes.integrate(lambda x: x**3 - 2.0 * x + 1.0, -2.0, 3.0) == pytest.approx(16.25, abs=1e-12)


def test_integrate_of_a_circle_growth_matches_the_closed_form() -> None:
    assert volumes.integrate(lambda t: math.pi * (7.0 - t) ** 2, 0.0, 0.8) == pytest.approx(
        math.pi * (7.0**3 - 6.2**3) / 3.0, abs=1e-9
    )


def test_cone_extra_is_what_the_cone_takes_on_top_of_the_bore() -> None:
    radius, slope, depth = 2.65, 1.0, 2.35
    frustum = math.pi * depth / 3.0 * (radius**2 + radius * (radius + slope * depth) + (radius + slope * depth) ** 2)
    assert volumes.cone_extra(radius, slope, depth) == pytest.approx(frustum - math.pi * radius**2 * depth, abs=1e-9)
    assert volumes.cone_extra(radius, slope, depth) == pytest.approx(
        math.pi * (slope * radius * depth**2 + slope**2 * depth**3 / 3.0), abs=1e-12
    )


def test_frustum_volume() -> None:
    assert volumes.frustum_volume(3.0, 3.0, 2.0) == pytest.approx(18.0 * math.pi, abs=1e-12)
    assert volumes.frustum_volume(0.0, 3.0, 2.0) == pytest.approx(6.0 * math.pi, abs=1e-12)


def test_a_mesh_of_inscribed_polygons_is_smaller_by_the_predicted_share() -> None:
    """Measured on OpenSCAD's own renders of a disc of radius 30 and height 20: the mesh came out
    0.179434 mm3 (1440 segments) and 0.717735 mm3 (720 segments) smaller than pi r^2 h; the
    STL's rounded coordinates account for the last digits."""
    disc = math.pi * 30.0**2 * 20.0
    assert volumes.mesh_volume_share(1440) * disc == pytest.approx(0.179434, abs=1e-4)
    assert volumes.mesh_volume_share(720) * disc == pytest.approx(0.717735, abs=1e-4)
    assert volumes.mesh_volume_share(1440) * disc > 0.02 + 2e-6 * disc  # beyond the fixed part of the limit
    assert volumes.mesh_volume_share(4) == pytest.approx(1.0 - 2.0 / math.pi)  # a square inscribed in a circle


def test_raised_volume_of_a_chamfered_cylinder() -> None:
    radius, height, chamfer = 7.0, 3.0, 0.8
    cone = math.pi * (radius**2 * chamfer - radius * chamfer**2 + chamfer**3 / 3.0)
    boss = volumes.raised_volume(lambda inset: ol.circle((0.0, 0.0), radius - inset), height, chamfer_top=chamfer)
    assert boss == pytest.approx(math.pi * radius**2 * (height - chamfer) + cone, abs=1e-9)
    assert volumes.raised_volume(lambda inset: ol.circle((0.0, 0.0), radius - inset), height) == pytest.approx(
        math.pi * radius**2 * height, abs=1e-9
    )


def test_raised_volume_with_chamfers_at_both_ends_equals_the_plate_formula() -> None:
    # a rounded rectangle shrunk by t keeps its straight sides parallel and its corner radius minus t
    length, width, corner, thick, chamfer = 60.0, 40.0, 4.0, 6.0, 0.6

    def outline_at(inset: float) -> ol.Outline:
        return ol.rounded_rect_outline(length - 2 * inset, width - 2 * inset, max(corner - inset, 0.0))

    full = length * width - (4.0 - math.pi) * corner**2
    rectangle = length * width * chamfer - (length + width) * chamfer**2 + 4.0 / 3.0 * chamfer**3
    corners = (4.0 - math.pi) * (corner**3 - (corner - chamfer) ** 3) / 3.0
    expected = full * (thick - 2 * chamfer) + 2.0 * (rectangle - corners)
    assert volumes.raised_volume(outline_at, thick, chamfer_bottom=chamfer, chamfer_top=chamfer) == pytest.approx(
        expected, abs=1e-9
    )


def test_pocket_volume_of_a_stadium_against_a_dense_integral() -> None:
    radius, half_straight = 3.0, 3.0

    def area(shrink: float) -> float:
        return math.pi * (radius - shrink) ** 2 + 4.0 * half_straight * (radius - shrink)

    depth, chamfer = 1.2, 0.4
    steps = 200000
    integral = sum(
        (area(k / steps * chamfer) + area((k + 1) / steps * chamfer)) / 2.0 * chamfer / steps for k in range(steps)
    )
    closed_form = math.pi * (radius**3 - (radius - chamfer) ** 3) / 3.0 + 2.0 * half_straight * (
        radius**2 - (radius - chamfer) ** 2
    )
    assert integral == pytest.approx(closed_form, abs=1e-6)

    def outline_at(shrink: float) -> ol.Outline:
        return ol.stadium_between((-half_straight, 0.0), (half_straight, 0.0), radius - shrink)

    assert volumes.pocket_volume(outline_at, depth, chamfer) == pytest.approx(
        area(chamfer) * (depth - chamfer) + integral, abs=1e-6
    )
    assert volumes.pocket_volume(outline_at, depth, chamfer) == pytest.approx(
        area(chamfer) * (depth - chamfer) + closed_form, abs=1e-9
    )


def test_pocket_volume_without_chamfer() -> None:

    def outline_at(shrink: float) -> ol.Outline:
        return ol.stadium_between((-3.0, 0.0), (3.0, 0.0), 3.0 - shrink)

    assert volumes.pocket_volume(outline_at, 1.2, 0.0) == pytest.approx((math.pi * 9.0 + 36.0) * 1.2, abs=1e-9)
