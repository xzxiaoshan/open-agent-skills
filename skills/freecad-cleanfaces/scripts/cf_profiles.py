# -*- coding: utf-8 -*-
"""From mesh triangles to snapped line/arc profiles grouped into features.

The mesh must be a 2.5D solid: every vertex lies on one of a few z-levels and
every closed loop on a level splits into straight edges and circular arcs.
Loops that belong together from level to level form one feature (the outline
of the body or of a hole).  All dimensions are snapped to a 0.001 mm grid so
that float32 noise from the STL does not leak into the rebuilt geometry.
"""
import math
from collections import Counter
from typing import Any

import cf_profile as mesh_tools
import cf_segment as seg_tools

GRID_DIGITS = 3          # design values are snapped to this many decimals ...
MAX_SNAP_DEV = 2e-4      # ... when they already lie this close to the grid
FINE_GRID_DIGITS = 4     # otherwise a 0.0001 mm grid is tried ...
FINE_SNAP_DEV = 5e-5     # ... with a correspondingly tighter tolerance
SNAP_SLACK = 1e-9        # mm; a value exactly half-way on the fine grid misses it by float rounding alone
ARC_END_TOL = 1e-3       # arc end points must sit this close to their fitted circle
CONTINUITY_TOL = 5e-4    # neighbouring segments must meet within this distance
COAXIAL_TOL = 1e-9
PARALLEL_TOL = 1e-6
LEVEL_TOL = 1e-9
REDUNDANT_TOL = 5e-4    # a profile this close to the blend of its neighbours is redundant
COLLAPSED_TOL = 1e-12    # a straight piece this short has both ends on one point of the design grid

Pt = tuple[float, float]
Segment = tuple[Any, ...]
Profile = dict[str, Any]
Feature = dict[str, Any]


def snap(value: float, what: str) -> float:
    """Snap a measured value to the design grid it came from."""
    snapped = round(value, GRID_DIGITS)
    if abs(snapped - value) <= MAX_SNAP_DEV + SNAP_SLACK:
        return snapped
    fine = round(value, FINE_GRID_DIGITS)
    if abs(fine - value) <= FINE_SNAP_DEV + SNAP_SLACK:
        return fine
    raise ValueError(
        "%s = %.6f is %.1e away from the %.0e mm grid; the value is noisy or not a design value" % (
            what, value, abs(snapped - value), 10.0 ** -GRID_DIGITS
        )
    )


def _pt(p: Any) -> Pt:
    return (p.x, p.y)


def _snap_segments(points: list[Any], segs: list[Segment], tag: str) -> list[Segment]:
    """Index based segments -> absolute segments with snapped primitive parameters."""
    out: list[Segment] = []
    for seg in segs:
        if seg[0] == "line":
            a, b = points[seg[1]], points[seg[2]]
            out.append(("line", (snap(a.x, "x"), snap(a.y, "y")), (snap(b.x, "x"), snap(b.y, "y"))))
        elif seg[0] == "circle":
            out.append(("circle", (seg[2], seg[3]), seg[4]))
        else:
            a, m, b = points[seg[1]], points[seg[2]], points[seg[3]]
            for p, name in ((a, "start"), (b, "end")):
                dev = abs(math.hypot(p.x - seg[4], p.y - seg[5]) - seg[6])
                if dev > ARC_END_TOL:
                    raise ValueError("%s: arc %s point is %.2e off its fitted circle" % (tag, name, dev))
            out.append(("arc", _pt(a), _pt(m), _pt(b), (seg[4], seg[5]), seg[6]))
    # Only the primitive parameters are snapped; line end points are rebuilt
    # from the primitives afterwards so that everything meets exactly.
    snapped: list[Segment] = []
    for seg in out:
        if seg[0] == "line":
            snapped.append(seg)
        elif seg[0] == "circle":
            snapped.append(("circle", (snap(seg[1][0], "cx"), snap(seg[1][1], "cy")), snap(seg[2], "r")))
        else:
            snapped.append(
                ("arc", seg[1], seg[2], seg[3], (snap(seg[4][0], "cx"), snap(seg[4][1], "cy")), snap(seg[5], "r"))
            )
    return snapped


def _reverse(segs: list[Segment]) -> list[Segment]:
    out: list[Segment] = []
    for seg in reversed(segs):
        if seg[0] == "line":
            out.append(("line", seg[2], seg[1]))
        elif seg[0] == "arc":
            out.append(("arc", seg[3], seg[2], seg[1], seg[4], seg[5]))
        else:
            out.append(seg)
    return out


def _sort_key(seg: Segment) -> tuple[float, ...]:
    if seg[0] == "line":
        return (seg[1][0], seg[1][1])
    return (seg[4][0], seg[4][1], seg[1][0], seg[1][1])


def _rotate_to_start(segs: list[Segment]) -> list[Segment]:
    """Rotate the segment cycle so that it starts with the segment of smallest sort key."""
    best = min(range(len(segs)), key=lambda k: _sort_key(segs[k]))
    return segs[best:] + segs[:best]


def _check_continuity(segs: list[Segment], tag: str) -> None:
    """Neighbouring segments must meet exactly, and no straight piece may have shrunk to a point.

    Both the rebuild and the diagnosis come through here, so they refuse such a profile alike;
    its length is zero and the intersections with the neighbouring arcs would divide by it.
    """
    count = len(segs)
    for k in range(count):
        a, b = segs[k], segs[(k + 1) % count]
        if a[0] == "line" and _dist(a[1], a[2]) < COLLAPSED_TOL:
            raise ValueError(
                "%s: piece %d of the profile shrank to a point when it was snapped to the design grid" % (tag, k)
            )
        if a[0] == "circle" or b[0] == "circle":
            if not (a[0] == "circle" and b[0] == "circle" and count == 1):
                raise ValueError("%s: full circle mixed with other segments" % tag)
            continue
        end_a = a[3] if a[0] == "arc" else a[2]
        gap = math.hypot(end_a[0] - b[1][0], end_a[1] - b[1][1])
        if gap > CONTINUITY_TOL:
            raise ValueError("%s: gap of %.2e between segment %d and %d" % (tag, gap, k, (k + 1) % count))


def profile_entry(points: list[Any], loop: list[int], z: float) -> Profile:
    """Decompose, snap and orient one closed loop; raises ValueError when it is not lines/arcs."""
    segs, info = seg_tools.decompose_loop(points, loop)
    area = mesh_tools.loop_signed_area(points, loop)
    cx = sum(points[i].x for i in loop) / len(loop)
    cy = sum(points[i].y for i in loop) / len(loop)
    tag = "loop at z=%.3g c=(%.3f, %.3f)" % (z, cx, cy)
    segs = _snap_segments(points, segs, tag)
    if area < 0:
        segs = _reverse(segs)
    if len(segs) > 1:
        segs = _rotate_to_start(segs)
    _check_continuity(segs, tag)
    return {
        "z": z,
        "area": abs(area),
        "centroid": (cx, cy),
        "segments": segs,
        "vertices": len(loop),
        "fit_dev": info["max_dev"],
        "fallbacks": info["fallbacks"],
        "chord_height": info["chord_height"],
    }


Node = tuple[int, int]  # (level index, loop index)
LoopsByLevel = list[tuple[float, list[list[int]]]]


def _dist(p: Pt, q: Pt) -> float:
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _closed_loops(edges: list[tuple[int, int]]) -> tuple[list[list[int]], list[list[tuple[int, int]]]]:
    """The closed loops of one level, and the connected parts of its profile that are no loop."""
    if not mesh_tools.has_odd_vertex(edges):
        return mesh_tools.chain_loops(edges), []
    loops: list[list[int]] = []
    broken: list[list[tuple[int, int]]] = []
    for part in mesh_tools.edge_components(edges):
        try:
            loops.extend(mesh_tools.chain_loops(part))
        except ValueError:
            broken.append(part)
    return loops, broken


def loops_per_level(
    points: list[Any],
    edge_facets: dict[tuple[int, int], list[int]],
    normals: list[Any | None],
    level_index: dict[float, list[int]],
    strict: bool = True,
) -> tuple[LoopsByLevel, list[str]]:
    """Closed profile loops on every z-level, lowest level first, and why the parts that are no loop cannot be used."""
    out: LoopsByLevel = []
    broken: list[tuple[float, list[tuple[int, int]]]] = []
    for z_raw in sorted(level_index):
        edges = mesh_tools.profile_edges_at_level(points, edge_facets, normals, z_raw)
        loops, parts = _closed_loops(edges)
        out.append((z_raw, loops))
        broken.extend((z_raw, part) for part in parts)
    branched = any(mesh_tools.has_branch_point(part) for _, part in broken)
    problems = [mesh_tools.broken_profile_text(points, level, part, branched) for level, part in broken]
    if strict and problems:
        raise ValueError(problems[0])
    return out, problems


def flat_face_loops(
    edge_facets: dict[tuple[int, int], list[int]], normals: list[Any | None], per_level: LoopsByLevel
) -> set[Node]:
    """The loops that are the rim of a horizontal face, such as a floor, a step or a face of the part."""
    return {
        (level, k)
        for level, (_, loops) in enumerate(per_level)
        for k, loop in enumerate(loops)
        if mesh_tools.lies_on_flat_face(loop, edge_facets, normals)
    }


def link_loops(per_level: LoopsByLevel, bands: list[dict[str, set[Any]]]) -> dict[Node, set[Node]]:
    """Loops that lie on the same side band belong to one feature.

    The band runs from the loop on its lower boundary up to the loop on its
    upper one; every profile loop in between is a crease across it.
    """
    owner: dict[int, Node] = {}
    for level, (_, loops) in enumerate(per_level):
        for k, loop in enumerate(loops):
            for v in loop:
                owner[v] = (level, k)
    links: dict[Node, set[Node]] = {}
    for band in bands:
        touched: set[Node] = set()
        for a, b in band["edges"]:
            node = owner.get(a)
            if node is not None and node == owner.get(b):
                touched.add(node)
        nodes = sorted(touched)
        for i, low in enumerate(nodes):
            for high in nodes[i + 1 :]:
                links.setdefault(low, set()).add(high)
    return links


def group_loops(per_level: LoopsByLevel, links: dict[Node, set[Node]]) -> list[list[Node]]:
    """Features are the connected components of the loop-to-loop links (union-find)."""
    parent: dict[Node, Node] = {
        (level, k): (level, k) for level, (_, loops) in enumerate(per_level) for k in range(len(loops))
    }

    def find(node: Node) -> Node:
        while parent[node] != node:
            node = parent[node]
        return node

    for low, highs in links.items():
        for high in highs:
            parent[find(high)] = find(low)
    components: dict[Node, list[Node]] = {}
    for node in parent:
        components.setdefault(find(node), []).append(node)
    return sorted(sorted(nodes) for nodes in components.values())


def _lerp(p: Pt, q: Pt, t: float) -> Pt:
    return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)


def _between(a: Segment, m: Segment, b: Segment, t: float) -> bool:
    """Segment m is the linear blend (at parameter t) of segments a and b."""
    if a[0] == "line":
        return _dist(_lerp(a[1], b[1], t), m[1]) <= REDUNDANT_TOL and _dist(_lerp(a[2], b[2], t), m[2]) <= REDUNDANT_TOL
    radius = a[-1] + (b[-1] - a[-1]) * t
    return _dist(_lerp(a[-2], b[-2], t), m[-2]) <= REDUNDANT_TOL and abs(radius - m[-1]) <= REDUNDANT_TOL


def drop_redundant_levels(profiles: list[Profile]) -> list[Profile]:
    """Remove profiles that are the linear blend of their neighbours.

    Tessellators scatter such rings over cones; keeping them would split one
    conical face into several.
    """
    kept = list(profiles)
    changed = True
    while changed and len(kept) > 2:
        changed = False
        for i in range(1, len(kept) - 1):
            a, m, b = kept[i - 1], kept[i], kept[i + 1]
            t = (m["z"] - a["z"]) / (b["z"] - a["z"])
            if all(_between(sa, sm, sb, t) for sa, sm, sb in zip(a["segments"], m["segments"], b["segments"])):
                del kept[i]
                changed = True
                break
    return kept


def _check_feature(profiles: list[Profile], tag: str) -> None:
    """Every level of a feature must keep the same segment structure."""
    zs = [p["z"] for p in profiles]
    if any(b <= a for a, b in zip(zs, zs[1:])):
        raise ValueError("%s: two profiles on the same height (a step or counterbore?)" % tag)
    first = profiles[0]["segments"]
    for entry in profiles[1:]:
        segs = entry["segments"]
        if len(segs) != len(first):
            raise ValueError(
                "%s: %d segments at z=%.3g but %d at z=%.3g; the outline changes shape between levels" % (
                    tag, len(segs), entry["z"], len(first), profiles[0]["z"]
                )
            )
        for k, (a, b) in enumerate(zip(first, segs)):
            _check_pair(a, b, k, tag)


def _check_pair(a: Segment, b: Segment, k: int, tag: str) -> None:
    if a[0] != b[0]:
        raise ValueError("%s: segment %d is a %s on one level and a %s on another" % (tag, k, a[0], b[0]))
    if a[0] in ("arc", "circle"):
        if _dist(a[-2], b[-2]) > COAXIAL_TOL:
            raise ValueError("%s: segment %d is not coaxial between levels" % (tag, k))
        return
    da = (a[2][0] - a[1][0], a[2][1] - a[1][1])
    db = (b[2][0] - b[1][0], b[2][1] - b[1][1])
    cross = da[0] * db[1] - da[1] * db[0]
    if abs(cross) > PARALLEL_TOL * max(1.0, math.hypot(*da) * math.hypot(*db)):
        raise ValueError("%s: segment %d is not parallel between levels" % (tag, k))


def _loop_centroid(points: list[Any], loop: list[int]) -> Pt:
    return (sum(points[i].x for i in loop) / len(loop), sum(points[i].y for i in loop) / len(loop))


def _build_feature(
    points: list[Any], per_level: LoopsByLevel, nodes: list[Node], strict: bool, flat: set[Node] = frozenset()
) -> Feature:
    """Decompose every loop of one group into a profile; collect instead of raising when lenient."""
    z0, loops0 = per_level[nodes[0][0]]
    feature: Feature = {
        "profiles": [],
        "errors": [],
        "centroid": _loop_centroid(points, loops0[nodes[0][1]]),
        "levels": len(nodes),
    }
    for level, k in nodes:
        z_raw, loops = per_level[level]
        try:
            entry = profile_entry(points, loops[k], snap(z_raw, "z-level"))
            entry["on_flat_face"] = (level, k) in flat
            feature["profiles"].append(entry)
        except ValueError as exc:
            if strict:
                raise
            feature["errors"].append("z=%.3g: %s" % (snap(z_raw, "z-level"), exc))
    feature["profiles"].sort(key=lambda p: p["z"])
    return feature


def _check_and_simplify(feature: Feature, strict: bool) -> None:
    """Profiles must keep one segment structure over the levels; redundant levels are dropped."""
    if len(feature["profiles"]) < 2:
        return
    try:
        _check_feature(feature["profiles"], feature_tag(feature))
        feature["profiles"] = drop_redundant_levels(feature["profiles"])
    except ValueError as exc:
        if strict:
            raise
        feature["errors"].append(str(exc))


def analyze_mesh(mesh: Any, strict: bool = True) -> tuple[list[Feature], dict[str, Any]]:
    """Return (features, context); each feature holds its profiles ordered by z.

    With strict=False nothing is raised: problems are collected per feature in
    "errors", and per level in context["problems"], so that a diagnosis can
    list everything that is wrong at once.  A level whose profile is no closed
    loop keeps its closed loops; the rest is left out of the features.
    """
    points, facets, edge_facets = mesh_tools.load_mesh_topology(mesh)
    level_index = mesh_tools.vertex_levels(points)
    levels = sorted(snap(z, "z-level") for z in level_index)
    context: dict[str, Any] = {
        "levels": levels,
        "points": len(points),
        "facets": len(facets),
        "error": None,
        "problems": [],
    }
    if len(levels) < 2:
        if not levels:
            message = "the mesh is empty"
        else:
            message = "all mesh vertices lie on one z-level; this is not a 2.5D solid"
        if strict:
            raise ValueError(message)
        context["error"] = message
        return [], context
    normals = mesh_tools.facet_normals(points, facets)
    per_level, problems = loops_per_level(points, edge_facets, normals, level_index, strict)
    context["problems"] = problems
    flat = flat_face_loops(edge_facets, normals, per_level)
    bands = mesh_tools.side_components(facets, edge_facets, normals)
    groups = group_loops(per_level, link_loops(per_level, bands))
    if not groups:
        message = "no closed profile loop was found on any level; the mesh is not a 2.5D solid"
        if strict:
            raise ValueError(message)
        context["error"] = message
        return [], context
    features = [_build_feature(points, per_level, nodes, strict, flat) for nodes in groups]
    for feature in features:
        _check_and_simplify(feature, strict)
    context["z_min"], context["z_max"] = levels[0], levels[-1]
    return features, context


def feature_tag(feature: Feature) -> str:
    return "feature c=(%.3f, %.3f)" % feature["centroid"]


def describe_profile(profile: Profile) -> str:
    """One line per profile; detailed segments come from cf_segment.describe_segments."""
    segs = profile["segments"]
    if len(segs) == 1 and segs[0][0] == "circle":
        c, r = segs[0][1], segs[0][2]
        return "z=%-8.3g circle  c=(%.4f, %.4f) r=%.4f" % (profile["z"], c[0], c[1], r)
    kinds = Counter(s[0] for s in segs)
    summary = ", ".join("%d x %s" % (n, kind) for kind, n in sorted(kinds.items()))
    return "z=%-8.3g %d segments (%s) area=%.3f" % (profile["z"], len(segs), summary, profile["area"])


def describe_segments(segments: list[Segment]) -> list[str]:
    """One line per segment with its snapped geometry (for manual remodelling)."""
    out: list[str] = []
    for seg in segments:
        if seg[0] == "line":
            out.append("line (%.4f, %.4f) -> (%.4f, %.4f)" % (seg[1][0], seg[1][1], seg[2][0], seg[2][1]))
        elif seg[0] == "circle":
            out.append("circle c=(%.4f, %.4f) r=%.4f" % (seg[1][0], seg[1][1], seg[2]))
        else:
            out.append(
                "arc c=(%.4f, %.4f) r=%.4f from (%.4f, %.4f) to (%.4f, %.4f)"
                % (seg[4][0], seg[4][1], seg[5], seg[1][0], seg[1][1], seg[3][0], seg[3][1])
            )
    return out


def _spans(zs: list[float], low: float, high: float) -> bool:
    return bool(zs) and abs(zs[0] - low) <= LEVEL_TOL and abs(zs[-1] - high) <= LEVEL_TOL


def feature_problems(feature: Feature, z_min: float, z_max: float, body: Feature | None = None) -> list[str]:
    """Why a feature cannot be rebuilt by the pipeline; empty when it can.

    A feature has to span the whole height.  When the largest feature, the body,
    does not because something sits on it, the other features are judged against
    the body's range instead; `body` is that feature, as the diagnosis and the rebuild both pass it.
    """
    problems: list[str] = list(feature["errors"])
    zs = [p["z"] for p in feature["profiles"]]
    body_zs = [p["z"] for p in body["profiles"]] if body is not None else []
    if not zs or _spans(zs, z_min, z_max):
        span = None
    elif body_zs and body is not feature and _spans(zs, body_zs[0], body_zs[-1]):
        span = None  # through the body, like a hole in a plate that carries a boss
    elif body_zs and body is not feature:
        inside = zs[0] >= body_zs[0] - LEVEL_TOL and zs[-1] <= body_zs[-1] + LEVEL_TOL
        what = "盲孔、台阶孔或凹槽" if inside else "主体之外的凸台或台阶"
        span = "只跨越 z=%.3g..%.3g（主体是 z=%.3g..%.3g）：%s，不支持" % (zs[0], zs[-1], body_zs[0], body_zs[-1], what)
    elif body_zs:
        span = "主体只跨越 z=%.3g..%.3g（整体是 %.3g..%.3g）：主体之上或之下还有凸台、台阶，不支持" % (
            zs[0], zs[-1], z_min, z_max
        )
    else:
        span = "只跨越 z=%.3g..%.3g（整体是 %.3g..%.3g）：盲孔、台阶孔或凸台，不支持" % (zs[0], zs[-1], z_min, z_max)
    if span:
        problems.append(span)
    inner = ["%.3g" % p["z"] for p in feature["profiles"][1:-1] if p.get("on_flat_face")]
    if inner:
        problems.append(
            "z=%s 的轮廓围着一个水平面，却不在特征两端（特征是 z=%.3g..%.3g）：侧面上的局部凹槽、凸台或台阶，不支持"
            % ("、".join(inner), zs[0], zs[-1])
        )
    return problems
