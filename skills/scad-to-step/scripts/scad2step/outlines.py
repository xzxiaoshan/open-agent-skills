# -*- coding: utf-8 -*-
"""Planar outlines as chains of exact elements (no CAD kernel needed).

An outline is a list of elements walked so that the region lies on the left (counter-clockwise
in ordinary x-right, y-up coordinates).  Arc.a1 > Arc.a0 turns counter-clockwise about the
centre, Arc.a1 < Arc.a0 clockwise.  Points are (x, y) in millimetres, angles in degrees.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import NamedTuple

Point = tuple[float, float]
Disk = tuple[Point, float]

TINY = 1e-9
DEGENERATE = 1e-7  # crossings closer than this to an element's end are not modelled


class Line(NamedTuple):
    """Straight element from start to end."""

    start: Point
    end: Point


class Arc(NamedTuple):
    """Circular element about a vertical axis through centre."""

    centre: Point
    radius: float
    a0: float
    a1: float


Element = Line | Arc
Outline = list[Element]
OutlineAt = Callable[[float], Outline]  # the outline shrunk into its region by the argument


# ------------------------------------------------------------------ vectors --
def polar(centre: Point, radius: float, degrees: float) -> Point:
    angle = math.radians(degrees)
    return (centre[0] + radius * math.cos(angle), centre[1] + radius * math.sin(angle))


def direction(degrees: float) -> Point:
    angle = math.radians(degrees)
    return (math.cos(angle), math.sin(angle))


def angle_of(vector: Point) -> float:
    return math.degrees(math.atan2(vector[1], vector[0]))


def sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1])


def add(a: Point, b: Point) -> Point:
    return (a[0] + b[0], a[1] + b[1])


def scaled(p: Point, factor: float) -> Point:
    return (p[0] * factor, p[1] * factor)


def dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1]


def cross(a: Point, b: Point) -> float:
    return a[0] * b[1] - a[1] * b[0]


def norm(p: Point) -> float:
    return math.hypot(p[0], p[1])


def lerp(p: Point, q: Point, t: float) -> Point:
    return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)


def _unit(vector: Point) -> Point:
    length = norm(vector)
    return (vector[0] / length, vector[1] / length)


def _clamp(value: float) -> float:
    return max(-1.0, min(1.0, value))


# ----------------------------------------------------------------- elements --
def element_ends(element: Element) -> tuple[Point, Point]:
    if isinstance(element, Line):
        return element.start, element.end
    return polar(element.centre, element.radius, element.a0), polar(element.centre, element.radius, element.a1)


def element_part(element: Element, t0: float, t1: float) -> Element:
    """The piece of the element between the parameters t0 and t1 (0..1 along the element)."""
    if isinstance(element, Line):
        return Line(lerp(element.start, element.end, t0), lerp(element.start, element.end, t1))
    return Arc(
        element.centre,
        element.radius,
        element.a0 + (element.a1 - element.a0) * t0,
        element.a0 + (element.a1 - element.a0) * t1,
    )


def element_reversed(element: Element) -> Element:
    if isinstance(element, Line):
        return Line(element.end, element.start)
    return Arc(element.centre, element.radius, element.a1, element.a0)


def element_green(element: Element) -> float:
    """Integral of x dy along the element; summed over a CCW outline it is the enclosed area."""
    if isinstance(element, Line):
        (x0, y0), (x1, y1) = element
        return (x0 + x1) * (y1 - y0) / 2.0
    (cx, _), radius, a0, a1 = element
    r0, r1 = math.radians(a0), math.radians(a1)
    return (
        cx * radius * (math.sin(r1) - math.sin(r0))
        + radius * radius * ((r1 - r0) + (math.sin(2.0 * r1) - math.sin(2.0 * r0)) / 2.0) / 2.0
    )


def _arc_position(arc: Arc, point: Point) -> float:
    """Degrees travelled from a0 towards the direction of `point`, along the arc's own way."""
    offset = (angle_of(sub(point, arc.centre)) - arc.a0) % 360.0
    return offset if arc.a1 >= arc.a0 else (360.0 - offset) % 360.0


def outline_area(outline: Outline) -> float:
    return sum(element_green(element) for element in outline)


def reversed_outline(outline: Outline) -> Outline:
    return [element_reversed(element) for element in reversed(outline)]


def ccw_outline(outline: Outline) -> Outline:
    return list(outline) if outline_area(outline) >= 0.0 else reversed_outline(outline)


def _mapped(outline: Outline, function: Callable[[Point], Point]) -> Outline:
    """Move every point (line ends and arc centres) with `function`; arcs keep their angles."""
    return [
        (
            Line(function(element.start), function(element.end))
            if isinstance(element, Line)
            else Arc(function(element.centre), element.radius, element.a0, element.a1)
        )
        for element in outline
    ]


def translated(outline: Outline, shift: Point) -> Outline:
    return _mapped(outline, lambda point: (point[0] + shift[0], point[1] + shift[1]))


def rotated(outline: Outline, degrees: float) -> Outline:
    """Turn the outline about the origin: points move and arc angles shift with them."""
    cosine, sine = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))

    def turn(point: Point) -> Point:
        return (point[0] * cosine - point[1] * sine, point[0] * sine + point[1] * cosine)

    return [
        (
            Line(element.start, element.end)
            if isinstance(element, Line)
            else Arc(element.centre, element.radius, element.a0 + degrees, element.a1 + degrees)
        )
        for element in _mapped(outline, turn)
    ]


def element_distance(element: Element, point: Point) -> float:
    """Exact distance from a point to the element."""
    if isinstance(element, Line):
        d = sub(element.end, element.start)
        length2 = dot(d, d)
        t = 0.0 if length2 < TINY else max(0.0, min(1.0, dot(sub(point, element.start), d) / length2))
        return norm(sub(point, lerp(element.start, element.end, t)))
    v = sub(point, element.centre)
    if _arc_position(element, point) <= abs(element.a1 - element.a0):
        return abs(norm(v) - element.radius)
    return min(norm(sub(point, end)) for end in element_ends(element))


def outline_distance(outline: Outline, point: Point) -> float:
    return min(element_distance(element, point) for element in outline)


def _arc_ray_crossings(arc: Arc, y: float, x_min: float) -> int:
    (cx, cy), radius = arc.centre, arc.radius
    if abs(y - cy) > radius:
        return 0
    dx = math.sqrt(max(radius * radius - (y - cy) ** 2, 0.0))
    return sum(
        1 for x in (cx - dx, cx + dx) if x >= x_min and _arc_position(arc, (x, y)) <= abs(arc.a1 - arc.a0) + 1e-9
    )


def contains_point(outline: Outline, point: Point) -> bool:
    """Even-odd rule on a ray towards +x (works for any simple outline, concave included)."""
    px, py = point
    crossings = 0
    for element in outline:
        if isinstance(element, Line):
            (x0, y0), (x1, y1) = element
            if (y0 > py) != (y1 > py) and x0 + (py - y0) * (x1 - x0) / (y1 - y0) >= px:
                crossings += 1
        else:
            crossings += _arc_ray_crossings(element, py, px)
    return crossings % 2 == 1


# ------------------------------------------------------------------ shapes --
def circle(centre: Point, radius: float) -> Outline:
    return [Arc(tuple(centre), radius, 0.0, 360.0)]


def polygon(points: Sequence[Point]) -> Outline:
    return [Line(points[k], points[(k + 1) % len(points)]) for k in range(len(points))]


def rounded_rect_outline(length: float, width: float, radius: float, limit: float = TINY) -> Outline:
    """OpenSCAD's offset(r = radius) square([length, width], center = true): a centred rectangle
    whose corners are arcs of `radius` (clamped to half the short side minus `limit`), walked
    counter-clockwise from the bottom-right corner."""
    r = max(0.0, min(radius, min(length, width) / 2.0 - limit))
    hx, hy = length / 2.0, width / 2.0
    if r <= 0.0:
        return polygon([(hx, -hy), (hx, hy), (-hx, hy), (-hx, -hy)])
    centres = [(hx - r, -hy + r), (hx - r, hy - r), (-hx + r, hy - r), (-hx + r, -hy + r)]
    outline = []
    for k, centre in enumerate(centres):
        a0, a1 = -90.0 + 90.0 * k, 90.0 * k
        outline.append(Arc(centre, r, a0, a1))
        outline.append(Line(polar(centre, r, a1), polar(centres[(k + 1) % 4], r, a1)))
    return outline


def _signed_area(points: Sequence[Point]) -> float:
    return sum(points[k - 1][0] * points[k][1] - points[k][0] * points[k - 1][1] for k in range(len(points))) / 2.0


def _shifted_corner(points: Sequence[Point], normals: Sequence[Point], k: int, inset: float) -> Point:
    """Where two edges, both shifted into the polygon by `inset`, meet; edges that continue
    straight on (a redundant corner) just keep their shifted corner."""
    count = len(points)
    first = _shifted((points[k - 1], points[k]), normals[k - 1], -inset)
    second = _shifted((points[k], points[(k + 1) % count]), normals[k], -inset)
    d1, d2 = sub(first[1], first[0]), sub(second[1], second[0])
    determinant = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(determinant) < TINY:
        return add(points[k], scaled(normals[k], -inset))
    t = ((second[0][0] - first[0][0]) * d2[1] - (second[0][1] - first[0][1]) * d2[0]) / determinant
    return add(first[0], scaled(d1, t))


def _shifted(edge: tuple[Point, Point], normal: Point, distance: float) -> tuple[Point, Point]:
    return add(edge[0], scaled(normal, distance)), add(edge[1], scaled(normal, distance))


def _corner(
    points: Sequence[Point], normals: Sequence[Point], k: int, radius: float
) -> tuple[Arc | None, Point, Point]:
    """Corner k of offset(r = radius) polygon(points): (the arc filling the corner or None for a
    sharp one, where the corner starts, where it ends)."""
    vertex = points[k]
    turn = cross(sub(vertex, points[k - 1]), sub(points[(k + 1) % len(points)], vertex))
    convex, concave = turn > TINY, turn < -TINY  # a left turn bulges outwards; no turn is no corner
    if (convex and radius > TINY) or (concave and radius < -TINY):
        # both rounded corners are arcs about the vertex itself: growing rounds a convex corner
        # outside it, shrinking rounds a concave corner inside it
        start, end = (add(vertex, scaled(normal, radius)) for normal in (normals[k - 1], normals[k]))
        a0 = angle_of(sub(start, vertex))
        sweep = (angle_of(sub(end, vertex)) - a0) % 360.0
        return Arc(vertex, abs(radius), a0, a0 + (sweep if convex else sweep - 360.0)), start, end
    corner = _shifted_corner(points, normals, k, -radius)
    return None, corner, corner


def offset_polygon(vertices: Sequence[Point], radius: float) -> Outline:
    """OpenSCAD's offset(r = radius) polygon(vertices): every point within `radius` of the
    polygon.  A positive radius rounds the convex corners with arcs about the vertices and moves
    the concave ones outward, where they stay sharp; a negative radius shrinks the polygon,
    leaving its convex corners sharp and rounding the concave ones.  Either orientation of
    `vertices` is accepted.  offset(r = R - inset) is the curve parallel to offset(r = R) at the
    distance inset inside it, which is how a chamfered plate's cross-sections are written."""
    points = list(vertices) if _signed_area(vertices) > 0.0 else list(vertices[::-1])
    normals = []
    for k in range(len(points)):
        edge = _unit(sub(points[(k + 1) % len(points)], points[k]))
        normals.append((edge[1], -edge[0]))  # outward normal of a CCW edge
    corners = [_corner(points, normals, k, radius) for k in range(len(points))]
    outline = []
    for k, (arc, _, end) in enumerate(corners):
        if arc is not None:
            outline.append(arc)
        next_start = corners[(k + 1) % len(points)][1]
        if norm(sub(next_start, end)) > TINY:
            outline.append(Line(end, next_start))
    return outline


def stadium_between(first: Point, second: Point, radius: float) -> Outline:
    """Hull of two equal circles: the arcs about `first` and `second` joined by their tangents."""
    if norm(sub(second, first)) <= TINY:
        return circle(first, radius)
    heading = angle_of(sub(second, first))
    return [
        Arc(tuple(second), radius, heading - 90.0, heading + 90.0),
        Line(polar(second, radius, heading + 90.0), polar(first, radius, heading + 90.0)),
        Arc(tuple(first), radius, heading + 90.0, heading + 270.0),
        Line(polar(first, radius, heading + 270.0), polar(second, radius, heading + 270.0)),
    ]


def stadium_outline(centre: Point, heading: float, reach: float, radius: float) -> Outline:
    """Hull of two equal circles: centres at centre +/- reach * direction(heading)."""
    u = direction(heading)
    return stadium_between(add(centre, scaled(u, -reach)), add(centre, scaled(u, reach)), radius)


# ------------------------------------------------------------- convex hulls --
def tangent_normal(first: Disk, second: Disk) -> float:
    """Outward normal (degrees) of the tangent line the hull of two disks shares when they
    follow each other counter-clockwise: (c2 - c1).n = r1 - r2."""
    v = sub(second[0], first[0])
    return angle_of(v) - math.degrees(math.acos(_clamp((first[1] - second[1]) / norm(v))))


def _is_redundant(disks: Sequence[Disk], index: int) -> bool:
    """A disk that another disk contains outright adds nothing to the hull (of two equal ones
    the later one is dropped)."""

    def contains(other: int) -> bool:
        return norm(sub(disks[index][0], disks[other][0])) + disks[index][1] <= disks[other][1] + 1e-12 and (
            disks[other][1] > disks[index][1] + 1e-12 or other < index
        )

    return any(contains(other) for other in range(len(disks)) if other != index)


def hull_of_disks(disks: Sequence[Disk]) -> list[tuple[int, float, float]]:
    """Hull of disks [(centre, radius)] as a counter-clockwise chain [(disk, a_start, a_end)]:
    arcs about the given disks (angles unwrapped, increasing) joined by their common tangents.
    Gift-wrapping: from the disk that faces the 0 deg direction, turn to the next tangent."""
    kept = [index for index in range(len(disks)) if not _is_redundant(disks, index)]
    if not kept:
        raise ValueError("hull_of_disks needs at least one disk")
    if len(kept) == 1:
        return [(kept[0], 0.0, 360.0)]
    first = max(kept, key=lambda index: disks[index][0][0] + disks[index][1])
    current, angle, chain = first, 0.0, []
    while True:
        best = None
        for other in kept:
            if other == current:
                continue
            turn = (tangent_normal(disks[current], disks[other]) - angle) % 360.0
            if turn < DEGENERATE:
                turn += 360.0
            if best is None or turn < best[0] - DEGENERATE:
                best = (turn, other)
            elif abs(turn - best[0]) <= DEGENERATE:
                raise RuntimeError("three disks share one hull tangent")
        assert best is not None
        turn, following = best
        chain.append((current, angle, angle + turn))
        if len(chain) > len(kept):
            raise RuntimeError("the hull walk does not close")
        current, angle = following, angle + turn
        if current == first:
            break
    chain[0] = (first, angle - 360.0, chain[0][2])  # the first arc straddles the 0 deg start
    return chain


def hull_outline(disks: Sequence[Disk], chain: Sequence[tuple[int, float, float]], shrink: float = 0.0) -> Outline:
    """Outline of the hull with every disk radius reduced by `shrink` (the parallel curve)."""
    if len(chain) == 1:
        centre, radius = disks[chain[0][0]]
        return [Arc(tuple(centre), radius - shrink, 0.0, 360.0)]
    outline = []
    for index, (disk, a_start, a_end) in enumerate(chain):
        centre, radius = disks[disk]
        following = chain[(index + 1) % len(chain)][0]
        outline.append(Arc(tuple(centre), radius - shrink, a_start, a_end))
        outline.append(
            Line(polar(centre, radius - shrink, a_end), polar(disks[following][0], disks[following][1] - shrink, a_end))
        )
    return outline


# --------------------------------------------------------- outline minus disk --
def _line_hits(element: Line, centre: Point, radius: float) -> list[tuple[float, Point]]:
    d, f = sub(element.end, element.start), sub(element.start, centre)
    a, b, c = dot(d, d), 2.0 * dot(f, d), dot(f, f) - radius * radius
    disc = b * b - 4.0 * a * c
    if disc <= 0.0 or a < TINY:
        return []
    root = math.sqrt(disc)
    return [(t, lerp(element.start, element.end, t)) for t in ((-b - root) / (2.0 * a), (-b + root) / (2.0 * a))]


def _arc_hits(element: Arc, centre: Point, radius: float) -> list[tuple[float, Point]]:
    c0, r0, a0, a1 = element.centre, element.radius, element.a0, element.a1
    v = sub(centre, c0)
    d = norm(v)
    if d < TINY or d > r0 + radius or d < abs(r0 - radius):
        return []
    along = (r0 * r0 - radius * radius + d * d) / (2.0 * d)
    height2 = r0 * r0 - along * along
    if height2 <= 0.0:
        return []
    u, h = scaled(v, 1.0 / d), math.sqrt(height2)
    foot, side = add(c0, scaled(u, along)), (-u[1], u[0])
    hits = []
    for sign in (-1.0, 1.0):
        point = add(foot, scaled(side, sign * h))
        offset = (angle_of(sub(point, c0)) - a0) % 360.0
        travel = offset if a1 > a0 else (360.0 - offset) % 360.0
        hits.append((travel / abs(a1 - a0), point))
    return hits


def _hits(element: Element, centre: Point, radius: float) -> list[tuple[float, Point]]:
    """(parameter 0..1, point) where the element crosses the circle."""
    finder = _line_hits if isinstance(element, Line) else _arc_hits
    return [(t, point) for t, point in finder(element, centre, radius) if 0.0 < t < 1.0]


def subtract_disk(outline: Outline, centre: Point, radius: float) -> Outline:
    """Outline of the region inside the (CCW) outline but outside the disk.
    Parts of the outline inside the disk are dropped and replaced by clockwise arcs of the disk."""
    hits = [_hits(element, centre, radius) for element in outline]
    if any(min(t, 1.0 - t) < DEGENERATE for cuts in hits for t, _ in cuts):
        raise ValueError("the disk touches an element's end: that degenerate case is not modelled")
    if not any(hits):
        if contains_point(outline, centre):
            raise ValueError(
                "the disk lies inside the outline: it would make a hole, " "cut a Cylinder or a Cone instead"
            )
        return list(outline)
    outside_start = [k for k, element in enumerate(outline) if norm(sub(element_ends(element)[0], centre)) > radius]
    if not outside_start:
        raise ValueError("the disk covers the whole outline")
    start = outside_start[0]  # walking starts outside the disk
    result: list[Element] = []
    entry: Point | None = None
    for step in range(len(outline)):
        element, cuts = outline[(start + step) % len(outline)], sorted(hits[(start + step) % len(outline)])
        inside = entry is not None
        if not cuts:
            if not inside:
                result.append(element)
            continue
        t_previous = 0.0
        for t, point in cuts:
            if inside:  # leaving the disk: close with the disk's arc
                a0 = angle_of(sub(entry, centre))
                result.append(Arc(tuple(centre), radius, a0, a0 - ((a0 - angle_of(sub(point, centre))) % 360.0)))
                entry, inside = None, False
            else:  # entering the disk: keep what lies before it
                result.append(element_part(element, t_previous, t))
                entry, inside = point, True
            t_previous = t
        if not inside:
            result.append(element_part(element, t_previous, 1.0))
    if entry is not None:
        raise RuntimeError("the disk subtraction does not close")
    return result
