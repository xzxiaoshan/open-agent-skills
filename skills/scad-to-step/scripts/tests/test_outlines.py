# -*- coding: utf-8 -*-
"""Outlines: areas, hulls, disk subtraction, distances, offsets.

The numbers are those of the cover example's kidney pocket (see scripts/examples/cover); every
expected value is derived here again, from a formula of its own."""

from __future__ import annotations

import math

import pytest
from scad2step import outlines as ol

pytestmark = pytest.mark.unit

# the kidney pocket's four circles: A (top left), B (top right), T (bottom right), L (bottom left)
KIDNEY = [
    ((4.0, -4.0), 4.0, "A"),
    ((17.5, -2.5), 2.5, "B"),
    ((16.5, -5.5), 3.5, "T"),
    ((3.0, -6.0), 3.0, "L"),
]
WAIST_CENTRE = (9.579268031276378, -8.390236844462208)
WAIST_RADIUS = 4.0
SQUARE = [(-5.0, -5.0), (5.0, -5.0), (5.0, 5.0), (-5.0, 5.0)]
UNIT_SQUARE = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]


def kidney_disks() -> list[ol.Disk]:
    return [(centre, radius) for centre, radius, _ in KIDNEY]


def kidney(shrink: float, waist_radius: float) -> ol.Outline:
    disks = kidney_disks()
    hull = ol.hull_outline(disks, ol.hull_of_disks(disks), shrink)
    return ol.subtract_disk(hull, WAIST_CENTRE, waist_radius)


def kinds(outline: ol.Outline) -> list[str]:
    return [type(element).__name__ for element in outline]


# ----------------------------------------------------------------------- areas --
def test_circle_area() -> None:
    assert ol.outline_area(ol.circle((3.0, -2.0), 4.0)) == pytest.approx(math.pi * 16.0, abs=1e-9)


def test_rounded_rectangle_loses_only_the_corners() -> None:
    outline = ol.rounded_rect_outline(64.0, 44.0, 5.0)
    assert kinds(outline) == ["Arc", "Line"] * 4
    assert ol.outline_area(outline) == pytest.approx(64.0 * 44.0 - (4.0 - math.pi) * 5.0**2, abs=1e-9)


def test_rounded_rectangle_without_radius_is_a_polygon() -> None:
    outline = ol.rounded_rect_outline(10.0, 6.0, 0.0)
    assert kinds(outline) == ["Line"] * 4
    assert ol.outline_area(outline) == pytest.approx(60.0, abs=1e-12)


def test_stadium_is_circle_plus_rectangle() -> None:
    assert ol.outline_area(ol.stadium_between((-3.0, 0.0), (3.0, 0.0), 3.0)) == pytest.approx(
        math.pi * 9.0 + 36.0, abs=1e-9
    )
    assert ol.outline_area(ol.stadium_between((-3.0, 0.0), (3.0, 0.0), 2.6)) == pytest.approx(
        math.pi * 2.6**2 + 31.2, abs=1e-9
    )


def test_stadium_of_coincident_centres_is_a_circle() -> None:
    outline = ol.stadium_between((1.0, 1.0), (1.0, 1.0), 2.0)
    assert kinds(outline) == ["Arc"]
    assert ol.outline_area(outline) == pytest.approx(4.0 * math.pi, abs=1e-9)


def test_polygon_area_follows_orientation() -> None:
    assert ol.outline_area(ol.polygon(UNIT_SQUARE)) == pytest.approx(100.0, abs=1e-12)
    assert ol.outline_area(ol.polygon(UNIT_SQUARE[::-1])) == pytest.approx(-100.0, abs=1e-12)
    assert ol.outline_area(ol.reversed_outline(ol.polygon(UNIT_SQUARE))) == pytest.approx(-100.0, abs=1e-12)
    assert ol.outline_area(ol.ccw_outline(ol.polygon(UNIT_SQUARE[::-1]))) == pytest.approx(100.0, abs=1e-12)


def test_translating_moves_every_point() -> None:
    moved = ol.translated([ol.Line((0.0, 0.0), (4.0, 0.0)), ol.Arc((4.0, 0.0), 1.0, 0.0, 90.0)], (10.0, -2.0))
    assert moved[0].end == (14.0, -2.0)
    assert moved[1].centre == (14.0, -2.0)


def test_moving_an_outline_keeps_its_shape() -> None:
    outline = ol.stadium_between((-3.0, 0.0), (3.0, 0.0), 3.0)
    shift, turn = (10.0, -4.0), 37.0
    moved = ol.rotated(ol.translated(outline, shift), turn)

    def moved_point(point: ol.Point) -> ol.Point:
        return ol.rotated(ol.translated([ol.Line(point, point)], shift), turn)[0].start

    assert ol.outline_area(moved) == pytest.approx(ol.outline_area(outline), abs=1e-9)
    for element in outline:
        for point in ol.element_ends(element):
            assert ol.outline_distance(moved, moved_point(point)) == pytest.approx(0.0, abs=1e-9)
            assert ol.outline_distance(moved, point) > 1.0


def test_rotating_shifts_arc_angles() -> None:
    turned = ol.rotated([ol.Arc((1.0, 0.0), 2.0, 10.0, 80.0)], 90.0)
    assert turned[0].centre == pytest.approx((0.0, 1.0))
    assert (turned[0].a0, turned[0].a1) == pytest.approx((100.0, 170.0))
    assert ol.outline_distance(turned, ol.polar((0.0, 1.0), 2.0, 100.0)) == pytest.approx(0.0, abs=1e-9)
    assert ol.outline_distance(turned, ol.polar((0.0, 1.0), 2.0, 10.0)) > 0.1


def assert_elements_join_up(outline: ol.Outline) -> None:
    """Each element ends where the next one starts (a sewn shell or a wire needs that)."""
    for element, following in zip(outline, outline[1:] + outline[:1], strict=True):
        assert ol.element_ends(element)[1] == pytest.approx(ol.element_ends(following)[0], abs=1e-9)


L_SHAPE = [(0.0, 0.0), (20.0, 0.0), (20.0, 8.0), (10.0, 8.0), (10.0, 16.0), (0.0, 16.0)]  # area 240, perimeter 72


def test_offset_grows_a_polygon_and_rounds_its_convex_corners() -> None:
    # offset(r = 2) of the 10 x 10 square: area + perimeter x r + pi r^2, as OpenSCAD computes it
    outline = ol.offset_polygon(SQUARE, 2.0)
    assert ol.outline_area(outline) == pytest.approx(100.0 + 40.0 * 2.0 + math.pi * 4.0, abs=1e-9)
    assert kinds(outline) == ["Arc", "Line"] * 4
    assert_elements_join_up(outline)
    assert ol.outline_distance(outline, (7.0, 0.0)) == pytest.approx(0.0, abs=1e-9)


def test_offset_with_zero_radius_is_the_polygon_itself() -> None:
    assert kinds(ol.offset_polygon(SQUARE, 0.0)) == ["Line"] * 4
    assert ol.outline_area(ol.offset_polygon(SQUARE, 0.0)) == pytest.approx(100.0, abs=1e-9)


def test_negative_offset_shrinks_and_keeps_convex_corners_sharp() -> None:
    assert kinds(ol.offset_polygon(SQUARE, -1.0)) == ["Line"] * 4
    assert ol.outline_area(ol.offset_polygon(SQUARE, -1.0)) == pytest.approx(64.0, abs=1e-9)


def test_offset_polygon_equals_the_rounded_rectangle() -> None:
    """rounded_rect_outline is offset(r) square(); both must give the same curve at every inset."""
    rectangle = [(-7.0, -3.0), (7.0, -3.0), (7.0, 3.0), (-7.0, 3.0)]
    for inset in (0.0, 0.4, 0.9, 1.2, 1.5):
        shrunk = ol.rounded_rect_outline(20.0 - 2 * inset, 12.0 - 2 * inset, max(3.0 - inset, 0.0))
        assert ol.outline_area(ol.offset_polygon(rectangle, 3.0 - inset)) == pytest.approx(
            ol.outline_area(shrunk), abs=1e-9
        )


def test_offset_of_an_l_shape_rounds_the_outer_corners_and_moves_the_inner_one_out() -> None:
    outline = ol.offset_polygon(L_SHAPE, 2.0)
    # the grown L with sharp corners is 390 (a 24 x 20 rectangle minus the notch and five corner
    # triangles); each of the five arcs puts back a quarter disk minus its triangle
    assert ol.outline_area(outline) == pytest.approx(390.0 + 5.0 * (math.pi - 2.0), abs=1e-9)
    assert kinds(outline) == ["Arc", "Line"] * 3 + ["Line"] + ["Arc", "Line"] * 2
    assert_elements_join_up(outline)
    assert ol.contains_point(outline, (11.9, 9.9))  # just outside the old notch: grown
    assert not ol.contains_point(outline, (12.1, 10.1))  # the notch moved out to (12, 10) and stays sharp
    assert ol.outline_distance(outline, (12.0, 10.0)) == pytest.approx(0.0, abs=1e-9)


def test_negative_offset_of_an_l_shape_rounds_the_inner_corner() -> None:
    # checked against OpenSCAD's own render of offset(r = -1): the shrunken L is an 18 x 6 strip,
    # an 8 x 8 strip and the 1 x 1 square at the old inner vertex (173), of which the arc about
    # that vertex takes the quarter disk
    outline = ol.offset_polygon(L_SHAPE, -1.0)
    assert ol.outline_area(outline) == pytest.approx(173.0 - math.pi / 4.0, abs=1e-9)
    assert kinds(outline) == ["Line"] * 3 + ["Arc"] + ["Line"] * 3
    assert_elements_join_up(outline)
    assert ol.contains_point(outline, (5.0, 5.0)) and ol.contains_point(outline, (5.0, 11.0))
    assert ol.contains_point(outline, (8.5, 7.5)) and not ol.contains_point(outline, (9.5, 7.5))
    assert not ol.contains_point(outline, (0.5, 4.0)) and not ol.contains_point(outline, (11.0, 12.0))


def test_offset_polygon_accepts_either_orientation() -> None:
    for radius in (2.0, -1.0):
        assert ol.outline_area(ol.offset_polygon(L_SHAPE[::-1], radius)) == pytest.approx(
            ol.outline_area(ol.offset_polygon(L_SHAPE, radius)), abs=1e-9
        )


def test_offset_polygon_tolerates_a_redundant_collinear_corner() -> None:
    with_a_corner = L_SHAPE[:2] + [(20.0, 4.0)] + L_SHAPE[2:]
    for radius in (2.0, -1.0):
        assert ol.outline_area(ol.offset_polygon(with_a_corner, radius)) == pytest.approx(
            ol.outline_area(ol.offset_polygon(L_SHAPE, radius)), abs=1e-9
        )


# ----------------------------------------------------------------------- hulls --
def hull_area_by_steiner(shrink: float = 0.0) -> float:
    """The hull of the four circles, from first principles: a 20 x 9 rectangle whose four corners
    the circles round and, by Steiner's formula, the curve parallel to it `shrink` inside."""
    radii = [radius for _, radius in kidney_disks()]
    rectangle = 20.0 * 9.0 - (1.0 - math.pi / 4.0) * sum(radius**2 for radius in radii)
    straight = (17.5 - 4.0) + (5.5 - 2.5) + (16.5 - 3.0) + (6.0 - 4.0)  # top, right, bottom, left
    perimeter = straight + math.pi / 2.0 * sum(radii)
    return rectangle - shrink * perimeter + math.pi * shrink**2


def disk_above_line(centre: ol.Point, radius: float, line: float) -> float:
    """The part of a circle that lies above the horizontal line y = line, which cuts it."""
    drop = centre[1] - line  # the line lies this far below the centre
    below = radius**2 * math.acos(drop / radius) - drop * math.sqrt(radius**2 - drop**2)
    return math.pi * radius**2 - below


def test_hull_walk_runs_counter_clockwise() -> None:
    chain = ol.hull_of_disks(kidney_disks())
    assert [KIDNEY[disk][2] for disk, _, _ in chain] == ["B", "A", "L", "T"]
    assert [end for _, _, end in chain] == pytest.approx([90.0, 180.0, 270.0, 360.0], abs=1e-9)
    assert chain[0][1] == pytest.approx(chain[-1][2] - 360.0)


def test_hull_area() -> None:
    disks = kidney_disks()
    chain = ol.hull_of_disks(disks)
    assert ol.outline_area(ol.hull_outline(disks, chain)) == pytest.approx(hull_area_by_steiner(), abs=1e-9)
    assert ol.outline_area(ol.hull_outline(disks, chain, 0.4)) == pytest.approx(hull_area_by_steiner(0.4), abs=1e-9)


def test_shrinking_a_hull_moves_every_arc_inward_by_the_same_amount() -> None:
    disks = kidney_disks()
    chain = ol.hull_of_disks(disks)
    for arc, (disk, _, _) in zip(ol.hull_outline(disks, chain, 0.4)[::2], chain, strict=True):
        assert arc.radius == pytest.approx(disks[disk][1] - 0.4)


def test_hull_of_two_disks_is_a_stadium() -> None:
    disks = [((0.0, 0.0), 2.0), ((6.0, 0.0), 2.0)]
    hull = ol.hull_outline(disks, ol.hull_of_disks(disks))
    assert kinds(hull) == ["Arc", "Line", "Arc", "Line"]
    assert ol.outline_area(hull) == pytest.approx(4.0 * math.pi + 24.0, abs=1e-9)


def test_a_disk_inside_another_adds_nothing_to_the_hull() -> None:
    chain = ol.hull_of_disks([((0.0, 0.0), 5.0), ((1.0, 0.0), 1.0), ((0.0, 0.0), 1.0)])
    assert [disk for disk, _, _ in chain] == [0]
    assert ol.outline_area(ol.hull_outline([((0.0, 0.0), 5.0)], chain)) == pytest.approx(25.0 * math.pi, abs=1e-9)


def test_hull_needs_a_disk() -> None:
    with pytest.raises(ValueError, match="at least one disk"):
        ol.hull_of_disks([])


def test_tangent_normal_of_equal_circles_is_perpendicular_to_the_centres() -> None:
    assert ol.tangent_normal(((0.0, 0.0), 3.0), ((0.0, 4.0), 3.0)) == pytest.approx(0.0)


def test_tangent_normal_of_unequal_circles() -> None:
    assert ol.tangent_normal(((0.0, 0.0), 2.0), ((5.0, 0.0), 1.0)) == pytest.approx(-math.degrees(math.acos(0.2)))


# ------------------------------------------------------------- outline minus disk --
def test_waist_cuts_across_the_bottom_edge() -> None:
    bottom = -6.0 - 3.0  # the hull's bottom tangent line: L's centre minus L's radius
    for shrink in (0.0, 0.4):
        radius = WAIST_RADIUS + shrink
        outline = kidney(shrink, radius)
        assert kinds(outline) == ["Arc", "Line"] * 5  # 5 arcs and 5 lines: the waist replaces part of the bottom
        expected = hull_area_by_steiner(shrink) - disk_above_line(WAIST_CENTRE, radius, bottom + shrink)
        assert ol.outline_area(outline) == pytest.approx(expected, abs=1e-9)
        assert_elements_join_up(outline)
        waist = [element for element in outline if isinstance(element, ol.Arc) and element.centre == WAIST_CENTRE][0]
        # the circle meets the line phi below the horizontal through its centre; the arc runs clockwise over the top
        phi = math.degrees(math.asin((WAIST_CENTRE[1] - (bottom + shrink)) / radius))
        assert (waist.a0, waist.a1) == pytest.approx((-180.0 + phi, -360.0 - phi), abs=1e-9)
        assert waist.a1 < waist.a0  # clockwise: material bulges into the pocket


def test_a_waist_far_away_leaves_the_outline_alone() -> None:
    disks = kidney_disks()
    hull = ol.hull_outline(disks, ol.hull_of_disks(disks))
    assert ol.subtract_disk(hull, (0.0, -60.0), 5.0) == hull


def test_a_disk_inside_the_outline_would_be_a_hole_and_is_refused() -> None:
    with pytest.raises(ValueError, match="hole"):
        ol.subtract_disk(ol.polygon(UNIT_SQUARE), (5.0, 5.0), 1.0)


def test_a_disk_that_leaves_nothing_of_the_outline_is_refused() -> None:
    # radius 20 about the square's centre: no edge is cut, and the centre lies inside the outline
    with pytest.raises(ValueError):
        ol.subtract_disk(ol.polygon(UNIT_SQUARE), (5.0, 5.0), 20.0)


def test_a_disk_cutting_a_corner_of_a_square() -> None:
    cut = ol.subtract_disk(ol.polygon(UNIT_SQUARE), (10.0, 0.0), 2.0)
    assert ol.outline_area(cut) == pytest.approx(100.0 - math.pi, abs=1e-9)
    assert kinds(cut) == ["Line", "Arc", "Line", "Line", "Line"]
    assert_elements_join_up(cut)


# ------------------------------------------------------------------- distances --
def test_circle_distance() -> None:
    circle = ol.circle((1.0, 2.0), 3.0)
    assert ol.outline_distance(circle, (1.0, 5.0)) == pytest.approx(0.0, abs=1e-12)
    assert ol.outline_distance(circle, (1.0, 7.0)) == pytest.approx(2.0, abs=1e-12)
    assert ol.outline_distance(circle, (1.0, 0.5)) == pytest.approx(1.5, abs=1e-12)


def test_arc_distance_inside_and_outside_its_range() -> None:
    arc = [ol.Arc((0.0, 0.0), 2.0, 0.0, 90.0)]
    assert ol.outline_distance(arc, ol.polar((0.0, 0.0), 3.0, 45.0)) == pytest.approx(1.0, abs=1e-12)
    assert ol.outline_distance(arc, (0.0, -1.0)) == pytest.approx(math.sqrt(5.0), abs=1e-12)


def test_line_distance() -> None:
    line = [ol.Line((0.0, 0.0), (4.0, 0.0))]
    assert ol.outline_distance(line, (1.0, 2.0)) == pytest.approx(2.0, abs=1e-12)
    assert ol.outline_distance(line, (6.0, 0.0)) == pytest.approx(2.0, abs=1e-12)


@pytest.mark.parametrize(
    "outline, inside, outside",
    [
        (ol.polygon(SQUARE), [(0.0, 0.0), (3.0, 3.0), (-4.9, 4.9)], [(30.0, 0.0), (0.0, -30.0), (5.5, 0.0)]),
        (
            ol.rounded_rect_outline(10.0, 10.0, 2.5),
            [(0.0, 0.0), (3.0, 3.0), (4.9, 0.0)],
            [(30.0, 0.0), (0.0, -30.0), (5.0, 5.0)],
        ),
        (ol.circle((0.0, 0.0), 5.0), [(0.0, 0.0), (3.0, 3.0)], [(30.0, 0.0), (0.0, -30.0), (4.0, 4.0)]),
        (
            ol.stadium_between((-2.0, 0.0), (2.0, 0.0), 5.0),
            [(0.0, 0.0), (3.0, 3.0)],
            [(30.0, 0.0), (0.0, -30.0), (7.1, 0.0)],
        ),
        (kidney(0.0, WAIST_RADIUS), [(4.0, -4.0), (16.0, -4.0)], [(30.0, 0.0), (0.0, -30.0), (9.5, -7.0)]),
    ],
)
def test_contains_point_by_ray_casting(outline: ol.Outline, inside: list[ol.Point], outside: list[ol.Point]) -> None:
    for point in inside:
        assert ol.contains_point(outline, point), (point, outline)
    for point in outside:
        assert not ol.contains_point(outline, point), (point, outline)
