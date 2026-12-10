# -*- coding: utf-8 -*-
"""Features: what each one contributes at a height (curves), how much material it holds
(volume), and how OpenSCAD's epsilon trick shows in a prism's faithful cross-section.

The numbers are those of the bundled bracket and cover examples; every expected value is
derived here again from its own formula."""

from __future__ import annotations

import math

import pytest
from scad2step import features as ft  # noqa: E402
from scad2step import outlines as ol  # noqa: E402

pytestmark = pytest.mark.unit

BOSS = ft.Prism(lambda inset: ol.circle((0.0, 0.0), 7.0 - inset), 6.0, 9.0, chamfer_top=0.8, label="boss")
PLATE = ft.Prism(
    lambda inset: ol.rounded_rect_outline(60.0 - 2 * inset, 40.0 - 2 * inset, max(4.0 - inset, 0.0)),
    0.0,
    6.0,
    chamfer_bottom=0.6,
    chamfer_top=0.6,
    label="plate",
)
MIDDLE = ft.Pocket(
    lambda shrink: ol.stadium_between((-3.0, 0.0), (3.0, 0.0), 3.0 - shrink), 9.0, 1.2, 0.4, label="middle pocket"
)


def test_prism_inset_follows_the_two_chamfers() -> None:
    assert [PLATE.inset(z) for z in (0.0, 0.3, 0.6, 3.0, 5.4, 5.7, 6.0)] == pytest.approx(
        [0.6, 0.3, 0.0, 0.0, 0.0, 0.3, 0.6]
    )


def test_prism_curves_only_between_its_faces() -> None:
    assert BOSS.curves(5.9) == []
    assert BOSS.curves(9.1) == []
    foot = BOSS.curves(6.0)[0][0]
    top = BOSS.curves(9.0)[0][0]
    assert isinstance(foot, ol.Arc) and foot.radius == 7.0
    assert isinstance(top, ol.Arc) and top.radius == pytest.approx(6.2)


def test_prism_volume_of_a_chamfered_cylinder() -> None:
    radius, height, chamfer = 7.0, 3.0, 0.8
    cone = math.pi * (radius**2 * chamfer - radius * chamfer**2 + chamfer**3 / 3.0)  # integral of pi (r - t)^2
    assert BOSS.volume() == pytest.approx(math.pi * radius**2 * (height - chamfer) + cone, abs=1e-9)


def test_prism_with_a_late_cone_describes_the_rendered_not_the_intended_shape() -> None:
    late = ft.Prism(lambda inset: ol.circle((0.0, 0.0), 7.0 - inset), 6.0, 9.0, chamfer_top=0.8, late=0.01)
    assert late.inset(8.205) == pytest.approx(0.005)  # intended: the cone starts at 8.2
    assert late.inset(8.205, faithful=True) == 0.0  # OpenSCAD: the wall runs on to 8.21
    assert late.inset(8.455, faithful=True) == pytest.approx(0.8 * 0.245 / 0.79)
    assert late.inset(9.0, faithful=True) == pytest.approx(0.8)
    assert late.volume() == BOSS.volume()


def test_prism_refuses_what_it_cannot_build() -> None:
    with pytest.raises(ValueError, match="overlap"):
        ft.Prism(lambda inset: ol.circle((0.0, 0.0), 8.0 - inset), 0.0, 1.0, chamfer_bottom=0.6, chamfer_top=0.6)
    with pytest.raises(ValueError, match="late"):
        ft.Prism(lambda inset: ol.circle((0.0, 0.0), 8.0 - inset), 0.0, 2.0, chamfer_top=0.5, late=1.0)
    with pytest.raises(ValueError, match="above z0"):
        ft.Prism(lambda inset: ol.circle((0.0, 0.0), 8.0 - inset), 2.0, 2.0)


def test_cylinder() -> None:
    bore = ft.Cylinder((1.0, 2.0), 3.25, 0.0, 6.0, label="bore")
    assert not bore.is_additive
    assert bore.volume() == pytest.approx(math.pi * 3.25**2 * 6.0, abs=1e-9)
    assert len(bore.curves(3.0)) == 1
    assert bore.curves(3.0)[0][0].radius == 3.25
    assert bore.curves(7.0) == []


def test_cylinder_that_only_cuts_holds_no_material() -> None:
    assert ft.Cylinder((0.0, 0.0), 5.0, 6.0, 6.5, is_tool_only=True).volume() == 0.0


def test_cone() -> None:
    countersink = ft.Cone((11.0, 23.5), 2.65, 5.0, 3.65, 6.0)
    assert countersink.radius_at(3.65) == 2.65
    assert countersink.radius_at(6.0) == pytest.approx(5.0)
    assert countersink.radius_at(4.825) == pytest.approx(3.825)
    depth = 2.35
    assert countersink.volume() == pytest.approx(math.pi * depth / 3.0 * (2.65**2 + 2.65 * 5.0 + 5.0**2), abs=1e-9)
    assert countersink.curves(6.0)[0][0].radius == pytest.approx(5.0)


def test_mouth_chamfer_opens_upwards() -> None:
    tools = ft.mouth_chamfer((11.0, 33.0), 3.25, 0.5, 6.0)
    assert len(tools) == 1 and isinstance(tools[0], ft.Cone)
    assert (tools[0].z0, tools[0].z1, tools[0].r0, tools[0].r1, tools[0].extend_top) == pytest.approx(
        (5.5, 6.0, 3.25, 3.75, ft.OVERSHOOT)
    )
    assert tools[0].volume() == pytest.approx(math.pi * (3.25 * 0.5**2 + 0.5**3 / 3.0), abs=1e-9)
    assert ft.mouth_chamfer((0.0, 0.0), 3.25, 0.0, 6.0) == []


def test_countersunk_hole_clipped_above_the_face() -> None:
    hole = ft.countersunk_hole((11.0, 23.5), 2.65, 5.0, 1.0, 6.0, 6.0)
    assert len(hole) == 3
    assert [type(feature).__name__ for feature in hole] == ["Cylinder", "Cone", "Cylinder"]
    depth = 2.35  # (5.0 - 2.65) / slope
    assert sum(feature.volume() for feature in hole) == pytest.approx(
        math.pi * 2.65**2 * 6.0 + math.pi * (2.65 * depth**2 + depth**3 / 3.0), abs=1e-9
    )
    assert hole[0].curves(3.0)[0][0].radius == 2.65
    assert hole[1].curves(6.0)[0][0].radius == pytest.approx(5.0)
    assert hole[2].curves(6.5)[0][0].radius == pytest.approx(5.0)  # the clip holds the cone at its mouth radius
    assert hole[1].curves(6.5) == []  # the clipped cone stops at the face


def test_countersunk_hole_whose_cone_keeps_widening_above_the_face() -> None:
    hole = ft.countersunk_hole((11.0, 23.5), 2.65, 5.0, 1.0, 6.0, 6.0, clipped=False)
    assert [type(feature).__name__ for feature in hole] == ["Cylinder", "Cone"]
    assert hole[1].extend_top == ft.OVERSHOOT
    assert hole[1].curves(6.5)[0][0].radius == pytest.approx(5.5)  # half a millimetre above the face: 5.0 + slope
    assert sum(feature.volume() for feature in hole) == pytest.approx(
        math.pi * 2.65**2 * 6.0 + math.pi * (2.65 * 2.35**2 + 2.35**3 / 3.0), abs=1e-9
    )


def test_pocket_shrinks_from_the_mouth_to_the_wall() -> None:
    assert MIDDLE.curves(7.7) == []
    assert MIDDLE.curves(9.0)[0][0].radius == pytest.approx(3.0)  # the stadium's first arc, at the mouth
    assert MIDDLE.curves(8.9)[0][0].radius == pytest.approx(2.9)
    assert MIDDLE.curves(8.6)[0][0].radius == pytest.approx(2.6)
    assert MIDDLE.curves(7.8)[0][0].radius == pytest.approx(2.6)  # the wall
    # the stadium's area is pi r^2 + 12 r with r = 3 - s: the wall plus the integral over the chamfer
    wall, chamfer = (math.pi * 2.6**2 + 12 * 2.6) * 0.8, math.pi * (3.0**3 - 2.6**3) / 3.0 + 6.0 * (3.0**2 - 2.6**2)
    assert MIDDLE.volume() == pytest.approx(wall + chamfer, abs=1e-9)


def test_every_feature_names_itself_and_its_side() -> None:
    cuts = [MIDDLE, ft.Cylinder((0.0, 0.0), 1.0, 0.0, 1.0), ft.Cone((0.0, 0.0), 1.0, 2.0, 0.0, 1.0)]
    for feature in (BOSS, PLATE):
        assert feature.is_additive
    for feature in cuts:
        assert not feature.is_additive
    for feature in (BOSS, PLATE, *cuts):
        assert feature.label
        assert feature.volume() > 0.0


def test_features_are_immutable() -> None:
    with pytest.raises(AttributeError):
        BOSS.z0 = 7.0  # type: ignore[misc]
