# -*- coding: utf-8 -*-
"""Decompose a closed polygon loop into straight and circular segments.

STL coordinates are float32, so a circle fitted through only three short chords
is far too inaccurate to test a fourth point against.  Segmentation therefore
relies on the turning angle at each vertex (noise insensitive) and every curved
chain is fitted by least squares over all of its points.

A chain is only accepted as an arc when each of its interior turns stays below
ARC_MAX_STEP_DEG.  Coarser corners belong to a polygon on purpose: the corners
of a square are concyclic, so without this guard a square hole would silently
become a round one.

Segments use indices into the loop:
    ("line",   ia, ib)                     straight edge points[loop[ia]] -> points[loop[ib]]
    ("arc",    ia, im, ib, cx, cy, r)      circular arc through interior point im
    ("circle", ia, cx, cy, r)              full circle
"""
import math
from typing import Any

STRAIGHT_TURN_DEG = 0.5   # vertices turning less than this are interior to a straight edge
ARC_MAX_STEP_DEG = 20.0   # chords of a real arc are finer than this
LEN_MATCH = 0.05          # the two edges of an arc-interior vertex differ by less than this fraction
FIT_TOL = 1e-3            # max distance of a chain point from its fitted primitive
MIN_ARC_EDGES = 3         # below three chords a circle through the points is not constrained
MIN_SPLIT_ARC_EDGES = 3

Segment = tuple[Any, ...]
LoopInfo = dict[str, Any]


def turning_angles(points: list[Any], loop: list[int]) -> list[float]:
    """Signed turning angle (radians) at every vertex of the loop."""
    count = len(loop)
    turns: list[float] = []
    for k in range(count):
        p0 = points[loop[(k - 1) % count]]
        p1 = points[loop[k]]
        p2 = points[loop[(k + 1) % count]]
        a = math.atan2(p1.y - p0.y, p1.x - p0.x)
        b = math.atan2(p2.y - p1.y, p2.x - p1.x)
        turns.append((b - a + math.pi) % (2.0 * math.pi) - math.pi)
    return turns


def _solve3(matrix: list[list[float]], rhs: list[float]) -> list[float]:
    rows = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    for col in range(3):
        pivot = max(range(col, 3), key=lambda r: abs(rows[r][col]))
        if abs(rows[pivot][col]) < 1e-15:
            raise ValueError("singular system")
        rows[col], rows[pivot] = rows[pivot], rows[col]
        for r in range(3):
            if r != col:
                factor = rows[r][col] / rows[col][col]
                for c in range(col, 4):
                    rows[r][c] -= factor * rows[col][c]
    return [rows[i][3] / rows[i][i] for i in range(3)]


def fit_circle_lsq(points: list[Any], idxs: list[int]) -> tuple[float, float, float, float]:
    """Algebraic least-squares circle -> (cx, cy, r, max deviation).

    Coordinates are centred on their mean first, which keeps the normal
    equations of u^2 + v^2 + A u + B v + C = 0 well conditioned.
    """
    count = float(len(idxs))
    mx = sum(points[i].x for i in idxs) / count
    my = sum(points[i].y for i in idxs) / count
    su = sv = suu = svv = suv = s0 = s1 = s2 = 0.0
    for i in idxs:
        u, v = points[i].x - mx, points[i].y - my
        w = u * u + v * v
        su += u
        sv += v
        suu += u * u
        svv += v * v
        suv += u * v
        s0 += w
        s1 += u * w
        s2 += v * w
    matrix = [[suu, suv, su], [suv, svv, sv], [su, sv, count]]
    a, b, c = _solve3(matrix, [-s1, -s2, -s0])
    cx, cy = mx - a / 2.0, my - b / 2.0
    radius = math.sqrt(max(a * a / 4.0 + b * b / 4.0 - c, 0.0))
    deviation = 0.0
    for i in idxs:
        deviation = max(deviation, abs(math.hypot(points[i].x - cx, points[i].y - cy) - radius))
    return cx, cy, radius, deviation


def _edge_length(points: list[Any], a: int, b: int) -> float:
    return math.hypot(points[b].x - points[a].x, points[b].y - points[a].y)


def _edge_lengths(points: list[Any], loop: list[int]) -> list[float]:
    count = len(loop)
    return [_edge_length(points, loop[k], loop[(k + 1) % count]) for k in range(count)]


def _vertex_classes(points: list[Any], loop: list[int], turns: list[float]) -> tuple[list[bool], list[bool]]:
    """(is_straight, is_arc_interior) per vertex.

    Uniform chords make an arc-interior vertex turn by a small angle between
    two equally long edges.  Where an arc ends, one neighbour is a short chord
    and the other a long straight edge (or the edges meet in a corner), so
    tangent points and corners are never interior, however their turning
    angles compare.
    """
    count = len(loop)
    straight_limit = math.radians(STRAIGHT_TURN_DEG)
    arc_limit = math.radians(ARC_MAX_STEP_DEG)
    lengths = _edge_lengths(points, loop)
    is_straight = [abs(t) < straight_limit for t in turns]
    is_interior: list[bool] = []
    for k in range(count):
        previous, following = lengths[(k - 1) % count], lengths[k]
        equal_edges = abs(previous - following) <= LEN_MATCH * max(previous, following)
        is_interior.append((not is_straight[k]) and abs(turns[k]) <= arc_limit and equal_edges)
    return is_straight, is_interior


def _chains(flags: list[bool]) -> list[tuple[int, int, bool]]:
    """Split a cyclic boolean list into maximal runs -> list of (start, length, value)."""
    count = len(flags)
    if all(flags):
        return [(0, count, True)]
    if not any(flags):
        return [(0, count, False)]
    start = next(k for k in range(count) if not flags[k] and flags[(k - 1) % count])
    runs: list[tuple[int, int, bool]] = []
    k = start
    while True:
        value = flags[k]
        length = 0
        while flags[(k + length) % count] == value:
            length += 1
        runs.append((k, length, value))
        k = (k + length) % count
        if k == start:
            break
    return runs


def _turns_form_arc(turns: list[float]) -> bool:
    limit = math.radians(ARC_MAX_STEP_DEG)
    return bool(turns) and all(abs(t) <= limit for t in turns) and all(t * turns[0] > 0.0 for t in turns)


def _dist_point_line(p: Any, a: Any, b: Any) -> float:
    return abs((b.x - a.x) * (a.y - p.y) - (a.x - p.x) * (b.y - a.y)) / math.hypot(b.x - a.x, b.y - a.y)


def _line_deviation(points: list[Any], idxs: list[int]) -> float:
    a, b = points[idxs[0]], points[idxs[-1]]
    return max((_dist_point_line(points[i], a, b) for i in idxs[1:-1]), default=0.0)


def _arc_segment(points: list[Any], idxs: list[int]) -> Segment | None:
    """Fit one circle through the whole chain; None when the points are not on it."""
    cx, cy, radius, deviation = fit_circle_lsq(points, idxs)
    if deviation > FIT_TOL or radius <= 0.0:
        return None
    if len(set(idxs)) == len(idxs) - 1:  # first index repeats at the end: a whole loop
        return ("circle", idxs[0], cx, cy, radius)
    return ("arc", idxs[0], idxs[len(idxs) // 2], idxs[-1], cx, cy, radius)


def _chord_height(radius: float, turns: list[float]) -> float:
    """Sagitta of the longest chord: how far the polygon can sit from the true arc."""
    if not turns or radius <= 0.0:
        return 0.0
    return radius * (1.0 - math.cos(max(abs(t) for t in turns) / 2.0))


def _split_chain(
    points: list[Any], idxs: list[int], interior_turns: list[float], closed: bool = False
) -> tuple[list[Segment], float]:
    """Fallback for a chain that is neither one arc nor one line.

    Walks from the start and takes the longest prefix (at least MIN_SPLIT_ARC_EDGES
    edges, fine turns, one circle) it can fit; otherwise a single line edge.
    `interior_turns[j]` is the turn at vertex idxs[j + 1].  A chain that closes
    on itself (a polygon loop) and lies on one circle becomes a full circle.
    Returns (segments, chord height).
    """
    pieces: list[Segment] = []
    chord = 0.0
    edges = len(idxs) - 1
    s = 0
    while s < edges:
        found = None
        for e in range(edges, s + MIN_SPLIT_ARC_EDGES - 1, -1):
            run = idxs[s : e + 1]
            turns = interior_turns[s : e - 1]
            if not _turns_form_arc(turns):
                continue
            cx, cy, radius, deviation = fit_circle_lsq(points, run)
            if deviation <= FIT_TOL:
                chord = max(chord, _chord_height(radius, turns))
                if closed and s == 0 and e == edges:
                    return [("circle", idxs[0], cx, cy, radius)], chord
                found = ("arc", run[0], run[len(run) // 2], run[-1], cx, cy, radius)
                break
        if found is None:
            pieces.append(("line", idxs[s], idxs[s + 1]))
            s += 1
        else:
            pieces.append(found)
            s = e
    return pieces, chord


def decompose_loop(points: list[Any], loop: list[int]) -> tuple[list[Segment], LoopInfo]:
    """Return (segments, info) for the closed loop."""
    count = len(loop)
    turns = turning_angles(points, loop)
    is_straight, is_interior = _vertex_classes(points, loop, turns)
    arc_edge = [is_interior[k] or is_interior[(k + 1) % count] for k in range(count)]
    segments: list[Segment] = []
    info: LoopInfo = {"max_dev": 0.0, "fallbacks": 0, "chord_height": 0.0}
    for start, length, curved in _chains(arc_edge):
        idxs = [loop[(start + j) % count] for j in range(length + 1)]
        positions = range(count) if length == count else range(start + 1, start + length)
        interior_turns = [turns[p % count] for p in positions]
        segment = None
        if curved and length >= MIN_ARC_EDGES and _turns_form_arc(interior_turns):
            segment = _arc_segment(points, idxs)
            if segment is not None:
                info["chord_height"] = max(info["chord_height"], _chord_height(segment[-1], interior_turns))
        elif not curved and length < count and _line_deviation(points, idxs) <= FIT_TOL:
            segment = ("line", idxs[0], idxs[-1])
            info["max_dev"] = max(info["max_dev"], _line_deviation(points, idxs))
        if segment is not None:
            segments.append(segment)
            continue
        closed = length == count
        pieces, chord = _split_chain(points, idxs, interior_turns, closed=closed)
        if any(piece[0] == "arc" for piece in pieces) or not closed:
            info["fallbacks"] += 1  # a plain polygon loop is the intended reading, not a fallback
        info["chord_height"] = max(info["chord_height"], chord)
        segments.extend(pieces)
    return segments, info
