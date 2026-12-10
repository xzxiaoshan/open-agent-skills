# -*- coding: utf-8 -*-
"""Rebuild a faceted 2.5D mesh as a solid made of exact planes, cylinders and cones.

The feature with the largest footprint becomes the body (a ruled loft through
its profiles); every other feature is a through-hole that is cut out with a
ruled loft.  Hole tools are extended slightly beyond both faces so that the
boolean never has to deal with coplanar end caps.

When the mesh cannot be rebuilt but its exact solid exists as a STEP or BREP
file, load_exact_solid() takes that solid instead; the rest of the pipeline
(verification, write-back, acceptance) is the same for both ways.
"""
import math
from typing import Any

import FreeCAD
import Part
from FreeCAD import Vector as V

import cf_profiles as profiles

TOOL_OVERSHOOT = 1.0      # how far hole tools stick out of the body (mm)
MIN_TOOL_OVERSHOOT = 1e-4 # a taper that cannot be extended this far is rejected
TANGENT_TOL = 1e-3        # a line passing this close to an arc radius is tangent to it
JUNCTION_TOL = 5e-4       # recomputed junctions must stay this close to the mesh vertices
VOLUME_TOL = 2e-4         # relative tolerance of the "holes really were cut out" check
PLACEMENT_TOL = 1e-9      # a moved solid must keep the identity placement
MOVED_TOL = 1e-6          # mm: after the move the solid must be centred on the mesh this exactly
TWO_PI = 2.0 * math.pi
MAX_LOADED_TOLERANCE = 1e-2  # mm; a solid from a file keeps its own tolerance up to half the smallest distance limit

ALLOWED_SURFACES = {"Plane", "Cylinder", "Cone"}  # what build_solid yields and load_exact_solid accepts

Pt = profiles.Pt
Segment = profiles.Segment
Profile = profiles.Profile
Feature = profiles.Feature


def surface_kinds(shape: Any) -> dict[str, int]:
    """How many faces of each surface type a shape has."""
    kinds: dict[str, int] = {}
    for face in shape.Faces:
        name = type(face.Surface).__name__
        kinds[name] = kinds.get(name, 0) + 1
    return kinds  # in the order the faces come: the same line the tools always printed


def _in_place(shape: Any) -> bool:
    """True when the shape carries no placement: its geometry already lies where the shape is."""
    placement = shape.Placement
    return placement.Base.Length < PLACEMENT_TOL and abs(abs(placement.Rotation.Q[3]) - 1.0) < PLACEMENT_TOL


def _without_placement(solid: Any) -> Any:
    """The same solid with its placement baked into the geometry; BREP files keep a placement, STEP files do not."""
    try:
        return Part.Solid(Part.Shell(solid.Faces))
    except Exception as exc:  # noqa: BLE001 - OCC reports its complaint through an exception
        raise ValueError("无法去掉精确实体自带的摆放（%s），请在 CAD 里重新导出这个零件" % exc) from exc


def _tolerance(solid: Any) -> float:
    return max(solid.getTolerance(1), solid.getTolerance(2), solid.getTolerance(3))


def _centre(box: Any) -> tuple[float, float, float]:
    return ((box.XMin + box.XMax) / 2.0, (box.YMin + box.YMax) / 2.0, (box.ZMin + box.ZMax) / 2.0)


def moved_to_mesh(solid: Any, mesh: Any) -> Any:
    """A copy of the solid whose bounding box is centred on the mesh's.

    The centres are aligned rather than the corners: a mesh of a coarse circle is up
    to one chord height short of the true circle on every side.  A placement the
    file carried (BREP keeps one, STEP does not) is baked into the geometry first,
    and so is the translation, because shape.translate() would only move the
    placement and transformGeometry() turns analytic faces into B-splines.
    """
    if not _in_place(solid):
        solid = _without_placement(solid)
    a, b = mesh.BoundBox, solid.BoundBox
    delta = tuple(x - y for x, y in zip(_centre(a), _centre(b)))
    matrix = FreeCAD.Matrix(
        1.0, 0.0, 0.0, delta[0],
        0.0, 1.0, 0.0, delta[1],
        0.0, 0.0, 1.0, delta[2],
        0.0, 0.0, 0.0, 1.0,
    )
    moved = solid.transformed(matrix, True)
    same = _in_place(moved) and surface_kinds(moved) == surface_kinds(solid) and len(moved.Faces) == len(solid.Faces)
    same = same and abs(moved.Volume - solid.Volume) <= 1e-9 * max(abs(solid.Volume), 1.0)
    gap = max(abs(x - y) for x, y in zip(_centre(moved.BoundBox), _centre(a)))
    if not same or gap > MOVED_TOL:
        raise ValueError("无法把精确实体移到网格所在的位置（摆放或包围盒不符合预期），请在 CAD 里重新导出这个零件")
    return moved


def mesh_chord_height(mesh: Any) -> float:
    """Sagitta of the longest chord among the mesh profiles, read leniently (broken profiles are skipped).

    It sets the verification limit of a solid that was not rebuilt from the mesh, the same way
    the extracted profiles do after a rebuild.
    """
    features, _ = profiles.analyze_mesh(mesh, strict=False)
    return max((p["chord_height"] for f in features for p in f["profiles"]), default=0.0)


def _single_solid(path: str) -> Any:
    """The one solid a STEP or BREP file holds; anything else is refused."""
    try:
        shape = Part.read(path)
    except Exception as exc:  # noqa: BLE001 - missing, empty and non-CAD files all raise here
        raise ValueError("无法把 %s 读成形状（需要 STEP 或 BREP 文件）: %s" % (path, exc)) from exc
    solids = shape.Solids
    if len(solids) != 1:
        raise ValueError("%s 里有 %d 个实体，需要恰好 1 个" % (path, len(solids)))
    return solids[0]


def _refined(solid: Any) -> tuple[Any, int]:
    """The solid with redundant faces merged (two halves of one cylinder, pieces of one plane) -> (solid, merged)."""
    try:
        merged = solid.removeSplitter()
    except Exception as exc:  # noqa: BLE001 - OCC reports its complaint through an exception
        raise ValueError("无法合并精确实体里被分割的面（%s）：请在 CAD 里先合并这些面再导出" % exc) from exc
    if len(merged.Faces) == len(solid.Faces):
        return solid, 0
    same = len(merged.Solids) == 1 and merged.isValid() and merged.isClosed()
    same = same and abs(merged.Volume - solid.Volume) <= 1e-9 * max(abs(solid.Volume), 1.0)
    if not same:
        raise ValueError("精确实体里有被分割的面，合并后不再是有效的实体：请在 CAD 里先合并这些面再导出")
    return merged.Solids[0], len(solid.Faces) - len(merged.Faces)


def _check_usable(solid: Any, path: str) -> None:
    """What the acceptance stage would demand anyway, checked before the slow verification."""
    if not (solid.isValid() and solid.isClosed() and len(solid.Shells) == 1):
        raise ValueError("%s 里的实体不是恰好一个有效的封闭实体，请在 CAD 里检查后再导出" % path)
    extra = sorted(set(surface_kinds(solid)) - ALLOWED_SURFACES)
    if extra:
        raise ValueError("精确实体里有本工具不交付的曲面类型 %s（只接受平面、圆柱面、圆锥面）" % extra)
    try:
        solid.check(True)  # the boolean-operation check of the acceptance stage
    except Exception as exc:  # noqa: BLE001 - OCC reports its complaint through an exception
        raise ValueError("精确实体通不过布尔运算检查（%s）：请在 CAD 里检查后再导出" % exc) from exc


def load_exact_solid(path: str, mesh: Any) -> tuple[Any, dict[str, Any]]:
    """The one analytic solid of a STEP or BREP file, moved to where the mesh lies -> (solid, report).

    Only the position is adapted, so the solid must already have the mesh's
    orientation; cf_verify compares the two surfaces afterwards.
    """
    solid = _single_solid(path)
    _check_usable(solid, path)
    if not mesh.BoundBox.isValid():
        raise ValueError("文档里的网格是空的，没有东西可以和精确实体对照")
    solid, merged = _refined(solid)
    tolerance = _tolerance(solid)
    if tolerance > MAX_LOADED_TOLERANCE:
        raise ValueError(
            "精确实体的形状公差是 %.3g mm，超过上限 %.3g mm，它的几何不可靠：请在 CAD 里检查后再导出"
            % (tolerance, MAX_LOADED_TOLERANCE)
        )
    solid = moved_to_mesh(solid, mesh)
    report: dict[str, Any] = {
        "source": path,
        "features": [],
        "volume": solid.Volume,
        "chord_height": mesh_chord_height(mesh),
        "fallbacks": 0,
        "merged_faces": merged,
        "tolerance": _tolerance(solid),
    }
    return solid, report


def _dist(p: Pt, q: Pt) -> float:
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _line_circle(p: Pt, q: Pt, c: Pt, r: float, near: Pt, tag: str) -> Pt:
    """Point where the line p->q meets the circle (c, r); the one closest to `near`."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    t_closest = (c[0] - p[0]) * ux + (c[1] - p[1]) * uy
    foot = (p[0] + t_closest * ux, p[1] + t_closest * uy)
    gap = _dist(foot, c)
    if abs(gap - r) <= TANGENT_TOL:
        return foot
    if gap > r:
        raise ValueError("%s: line misses the arc by %.3e" % (tag, gap - r))
    half = math.sqrt(r * r - gap * gap)
    candidates = [
        (p[0] + (t_closest + s * half) * ux, p[1] + (t_closest + s * half) * uy) for s in (-1.0, 1.0)
    ]
    return min(candidates, key=lambda pt: _dist(pt, near))


def _circle_circle(c1: Pt, r1: float, c2: Pt, r2: float, near: Pt, tag: str) -> Pt:
    d = _dist(c1, c2)
    if d < 1e-12:
        raise ValueError("%s: concentric arcs cannot meet" % tag)
    a = (r1 * r1 - r2 * r2 + d * d) / (2.0 * d)
    h_sq = r1 * r1 - a * a
    if h_sq < 0.0:
        raise ValueError("%s: arcs do not intersect" % tag)
    h = math.sqrt(max(h_sq, 0.0))
    ux, uy = (c2[0] - c1[0]) / d, (c2[1] - c1[1]) / d
    mid = (c1[0] + a * ux, c1[1] + a * uy)
    candidates = [(mid[0] - s * h * uy, mid[1] + s * h * ux) for s in (-1.0, 1.0)]
    return min(candidates, key=lambda pt: _dist(pt, near))


def _circle_of(seg: Segment) -> tuple[Pt, float]:
    return seg[4], seg[5]


def junction_point(prev: Segment, nxt: Segment, near: Pt, tag: str) -> Pt:
    """Exact shared point of two consecutive snapped segments (the one closest to `near`)."""
    if prev[0] == "line" and nxt[0] == "line":
        return near
    if prev[0] == "line":
        return _line_circle(prev[1], prev[2], *_circle_of(nxt), near, tag)
    if nxt[0] == "line":
        return _line_circle(nxt[1], nxt[2], *_circle_of(prev), near, tag)
    return _circle_circle(*_circle_of(prev), *_circle_of(nxt), near, tag)


def make_wire(segments: list[Segment], z: float) -> Any:
    """Build a closed wire from snapped segments.

    Every vertex is recomputed from the neighbouring primitives so that the
    same junction has exactly the same direction on every z-level; otherwise
    the loft cannot see coaxial arcs / coplanar strips and falls back to
    B-spline surfaces.
    """
    count = len(segments)
    if count == 1:
        if segments[0][0] != "circle":
            raise ValueError("single-segment profile is not a circle")
        c, r = segments[0][1], segments[0][2]
        return Part.Wire(Part.Circle(V(c[0], c[1], z), V(0, 0, 1), r).toShape())
    tag = "wire at z=%.3g" % z
    starts: list[Pt] = []
    for k in range(count):
        near = segments[k][1]
        point = junction_point(segments[(k - 1) % count], segments[k], near, tag)
        if _dist(point, near) > JUNCTION_TOL:
            raise ValueError("%s: junction %d is %.3e away from the mesh vertex" % (tag, k, _dist(point, near)))
        starts.append(point)
    edges = []
    for k, seg in enumerate(segments):
        p0, p1 = starts[k], starts[(k + 1) % count]
        if seg[0] == "line":
            edges.append(Part.LineSegment(V(p0[0], p0[1], z), V(p1[0], p1[1], z)).toShape())
        else:
            c, r = seg[4], seg[5]
            a0 = math.atan2(p0[1] - c[1], p0[0] - c[0])
            am = math.atan2(seg[2][1] - c[1], seg[2][0] - c[0])
            a1 = math.atan2(p1[1] - c[1], p1[0] - c[0])
            ccw = (am - a0) % TWO_PI < (a1 - a0) % TWO_PI
            circle = Part.Circle(V(c[0], c[1], z), V(0, 0, 1), r)
            edges.append((Part.ArcOfCircle(circle, a0, a1) if ccw else Part.ArcOfCircle(circle, a1, a0)).toShape())
    wire = Part.Wire(edges)
    if len(wire.Edges) != count or not wire.isClosed():
        raise ValueError("%s is not closed (%d of %d edges)" % (tag, len(wire.Edges), count))
    return wire


def _loft(items: list[Profile]) -> Any:
    """Ruled solid loft through the profiles; every lateral face stays analytic."""
    shape = Part.makeLoft([make_wire(p["segments"], p["z"]) for p in items], True, True)
    if not shape.isValid() or shape.ShapeType != "Solid":
        raise ValueError("loft is not a valid solid")
    return shape


def _shift(outer: Pt, inner: Pt, s: float) -> Pt:
    return (outer[0] + (outer[0] - inner[0]) * s, outer[1] + (outer[1] - inner[1]) * s)


def _extrapolate(outer: Segment, inner: Segment, s: float) -> Segment:
    """Continue the outer<-inner trend of a segment by s (in units of the level distance)."""
    if outer[0] == "line":
        return ("line", _shift(outer[1], inner[1], s), _shift(outer[2], inner[2], s))
    if outer[0] == "circle":
        return ("circle", _shift(outer[1], inner[1], s), outer[2] + (outer[2] - inner[2]) * s)
    return (
        "arc",
        _shift(outer[1], inner[1], s),
        _shift(outer[2], inner[2], s),
        _shift(outer[3], inner[3], s),
        _shift(outer[4], inner[4], s),
        outer[5] + (outer[5] - inner[5]) * s,
    )


def _allowed_pad(outer: Profile, inner: Profile) -> float:
    """How far a hole profile may be extended outwards before an arc radius turns negative."""
    dz = abs(inner["z"] - outer["z"])
    pad = TOOL_OVERSHOOT
    for a, b in zip(outer["segments"], inner["segments"]):
        if a[0] not in ("arc", "circle"):
            continue
        shrink = b[-1] - a[-1]          # positive when the hole is wider inside than at the face
        if shrink > 0.0:
            pad = min(pad, 0.5 * a[-1] * dz / shrink)
    if pad < MIN_TOOL_OVERSHOOT:
        raise ValueError("%s: the taper is too steep to extend the hole tool beyond the face" % outer_tag(outer))
    return pad


def outer_tag(profile: Profile) -> str:
    return "hole profile at z=%.3g c=(%.3f, %.3f)" % (profile["z"], profile["centroid"][0], profile["centroid"][1])


def _has_collapsed_piece(segments: list[Segment]) -> bool:
    return any(seg[0] == "line" and _dist(seg[1], seg[2]) < 1e-12 for seg in segments)


def _hole_tool(feature: Feature) -> Any:
    """Loft through the hole's profiles, extended past both faces along its own trend."""
    items = feature["profiles"]
    bottom, second, before, top = items[0], items[1], items[-2], items[-1]
    pad_bottom = _allowed_pad(bottom, second)
    pad_top = _allowed_pad(top, before)
    s_bottom = pad_bottom / (second["z"] - bottom["z"])
    s_top = pad_top / (top["z"] - before["z"])
    lower = {
        "z": bottom["z"] - pad_bottom,
        "segments": [_extrapolate(a, b, s_bottom) for a, b in zip(bottom["segments"], second["segments"])],
    }
    upper = {
        "z": top["z"] + pad_top,
        "segments": [_extrapolate(a, b, s_top) for a, b in zip(top["segments"], before["segments"])],
    }
    for item, profile in ((lower, bottom), (upper, top)):  # these profiles skip the snapping stage
        if _has_collapsed_piece(item["segments"]):
            raise ValueError("%s: the taper is too steep to extend the hole tool beyond the face" % outer_tag(profile))
    return _loft([lower] + items + [upper])


def _check_supported(feature: Feature, z_min: float, z_max: float, body: Feature) -> None:
    """A feature must span the whole height or the body's range, and must not open in the middle of a wall."""
    problems = profiles.feature_problems(feature, z_min, z_max, body)
    if problems:
        raise ValueError(problems[0])


def _cut(solid: Any, tool: Any, tag: str) -> Any:
    result = solid.cut(tool)
    if not result.isValid():
        raise ValueError("cutting %s produced an invalid shape" % tag)
    if len(result.Solids) != 1:
        raise ValueError("cutting %s split the result into %d solids" % (tag, len(result.Solids)))
    return result.Solids[0]


def _volume_report(solid: Any, body_volume: float, hole_volumes: list[float]) -> None:
    """The removed volume must equal the holes: catches holes that missed the body."""
    expected = body_volume - sum(hole_volumes)
    tolerance = VOLUME_TOL * (sum(hole_volumes) + 1e-9)
    if abs(solid.Volume - expected) > tolerance:
        raise ValueError(
            "volume %.6f differs from body minus holes %.6f; a hole does not lie inside the body"
            % (solid.Volume, expected)
        )


def _check_analytic(solid: Any) -> None:
    """Refuse B-spline walls here: the acceptance would refuse them too, after the slow verification and with exit 1."""
    extra = sorted(set(surface_kinds(solid)) - ALLOWED_SURFACES)
    if extra:
        raise ValueError(
            "重建的实体带有 %s：多边形轮廓在各个高度之间大小不同时（带斜度或倒角的方孔之类），侧面只能是这种面；"
            "本工具只交付平面、圆柱面、圆锥面" % extra
        )


def build_solid(mesh: Any) -> tuple[Any, dict[str, Any]]:
    """mesh (Mesh.MeshObject) -> (Part.Solid, report)."""
    features, context = profiles.analyze_mesh(mesh)
    z_min, z_max = context["z_min"], context["z_max"]
    features.sort(key=lambda f: -max(p["area"] for p in f["profiles"]))
    body_feature, holes = features[0], features[1:]
    for feature in holes:  # named first: a boss or a blind pocket says more than "the body does not reach the top"
        _check_supported(feature, z_min, z_max, body_feature)
    _check_supported(body_feature, z_min, z_max, body_feature)
    solid = _loft(body_feature["profiles"])
    body_volume = solid.Volume
    hole_volumes: list[float] = []
    for hole in holes:
        solid = _cut(solid, _hole_tool(hole), profiles.feature_tag(hole))
        hole_volumes.append(_loft(hole["profiles"]).Volume)
    _volume_report(solid, body_volume, hole_volumes)
    _check_analytic(solid)
    if solid.Volume <= 0:
        raise ValueError("result has non-positive volume")
    report: dict[str, Any] = {
        "z_min": z_min,
        "z_max": z_max,
        "levels": context["levels"],
        "body": {"tag": profiles.feature_tag(body_feature), "volume": body_volume},
        "holes": [{"tag": profiles.feature_tag(h), "volume": v} for h, v in zip(holes, hole_volumes)],
        "features": features,
        "volume": solid.Volume,
        "chord_height": max(p["chord_height"] for f in features for p in f["profiles"]),
        "fallbacks": sum(p["fallbacks"] for f in features for p in f["profiles"]),
    }
    return solid, report
