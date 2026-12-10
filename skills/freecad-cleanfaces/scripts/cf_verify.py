# -*- coding: utf-8 -*-
"""Independent geometric verification of a rebuilt solid against its source mesh.

Three checks, none of which reuses the code that built the solid:

* closed-form volume of the extracted profiles against the OCC volume,
* bounding box of mesh and solid,
* two-way surface distance (mesh samples -> solid, solid samples -> mesh).

The distance limit is derived from the mesh itself: a polygon inscribed in a
circle of radius r with angular step t sits r (1 - cos t/2) from it, so the
rebuilt analytic surface may not be further away than that.  A solid that was
taken from a file instead (verify_against_mesh) has no closed-form volume:
only its surfaces are checked, against the same limit.
"""
import math
from typing import Any

import numpy as np
import Part
from FreeCAD import Vector

import cf_profiles
import cf_segment

SAMPLE_SPACING = 0.5      # mm between samples on the faces of the rebuilt solid
MESH_SAMPLES_PER_EDGE = 2 # mesh triangles: vertices and edge mid points
MAX_MESH_SAMPLES = 80000  # stride sub-sampling above this many unique points
CHUNK = 2000
DISTANCE_MARGIN = 1.5     # allowed deviation = margin * (chord height or fit tolerance) ...
MIN_LIMIT = 0.02          # ... but never below this: tessellators also leave coarser rings inside faces
VOLUME_WARN = 1e-3        # closed form vs OCC: warn above this relative difference
VOLUME_FAIL = 1e-2        # ... and fail above this one
TWO_PI = 2.0 * math.pi

Segment = cf_profiles.Segment
Profile = cf_profiles.Profile
Feature = cf_profiles.Feature


def _arc_sweep_radians(seg: Segment) -> float:
    """Signed sweep of an arc segment: positive when walked counter-clockwise."""
    _, a, m, b, c, _ = seg
    a0 = math.atan2(a[1] - c[1], a[0] - c[0])
    am = math.atan2(m[1] - c[1], m[0] - c[0])
    a1 = math.atan2(b[1] - c[1], b[0] - c[0])
    span = (a1 - a0) % TWO_PI
    return span if (am - a0) % TWO_PI <= span else span - TWO_PI


def profile_area(segments: list[Segment]) -> float:
    """Area enclosed by a closed profile of lines and arcs."""
    if len(segments) == 1:
        return math.pi * segments[0][2] ** 2
    total = 0.0
    for k, seg in enumerate(segments):
        nxt = segments[(k + 1) % len(segments)]
        total += seg[1][0] * nxt[1][1] - nxt[1][0] * seg[1][1]
        if seg[0] == "arc":
            theta = _arc_sweep_radians(seg)
            total += seg[5] ** 2 * (theta - math.sin(theta))  # twice the circular segment area
    return total / 2.0


def _blend_point(p: Any, q: Any, t: float) -> Any:
    return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)


def _blend(s1: Segment, s2: Segment, t: float) -> Segment:
    """Linear blend of two corresponding segments: the mid profile of a ruled transition."""
    if s1[0] == "line":
        return ("line", _blend_point(s1[1], s2[1], t), _blend_point(s1[2], s2[2], t))
    if s1[0] == "circle":
        return ("circle", _blend_point(s1[1], s2[1], t), s1[2] + (s2[2] - s1[2]) * t)
    return (
        "arc",
        _blend_point(s1[1], s2[1], t),
        _blend_point(s1[2], s2[2], t),
        _blend_point(s1[3], s2[3], t),
        _blend_point(s1[4], s2[4], t),
        s1[5] + (s2[5] - s1[5]) * t,
    )


def loft_volume(items: list[Profile]) -> float:
    """Volume of a ruled loft, exact for lines/arcs (prismoid formula)."""
    volume = 0.0
    for a, b in zip(items, items[1:]):
        mid = [_blend(s1, s2, 0.5) for s1, s2 in zip(a["segments"], b["segments"])]
        areas = (profile_area(a["segments"]), profile_area(mid), profile_area(b["segments"]))
        volume += (b["z"] - a["z"]) / 6.0 * (areas[0] + 4.0 * areas[1] + areas[2])
    return volume


def expected_volume(features: list[Feature]) -> float:
    """Closed-form volume: largest feature minus the through-holes."""
    ordered = sorted(features, key=lambda f: -max(p["area"] for p in f["profiles"]))
    return loft_volume(ordered[0]["profiles"]) - sum(loft_volume(f["profiles"]) for f in ordered[1:])


def bbox_gap(a: Any, b: Any) -> float:
    names = ("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax")
    return max(abs(getattr(a, n) - getattr(b, n)) for n in names)


def mesh_triangles(mesh: Any) -> np.ndarray:
    points, facets = mesh.Topology
    return np.array(
        [[(points[i].x, points[i].y, points[i].z) for i in facet] for facet in facets], dtype=float
    )


def sample_mesh_points(mesh: Any) -> tuple[np.ndarray, np.ndarray]:
    """Unique sample points on every mesh triangle (vertices and edge mid points)."""
    tri = mesh_triangles(mesh)
    n = MESH_SAMPLES_PER_EDGE
    bary = [(i / n, j / n, (n - i - j) / n) for i in range(n + 1) for j in range(n + 1 - i)]
    samples = np.einsum("kb,fbj->fkj", np.array(bary), tri).reshape(-1, 3)
    unique = np.unique(np.round(samples, 7), axis=0)
    if len(unique) > MAX_MESH_SAMPLES:
        stride = int(math.ceil(len(unique) / MAX_MESH_SAMPLES))
        unique = unique[::stride]
    return unique, tri


def _extent(face: Any, u: float, v: float, eps: float) -> tuple[float, float]:
    p0 = face.valueAt(u, v)
    return p0.distanceToPoint(face.valueAt(u + eps, v)), p0.distanceToPoint(face.valueAt(u, v + eps))


def sample_solid_points(solid: Any) -> np.ndarray:
    """Exact surface points of the rebuilt solid: parameter grids on faces plus points on edges."""
    out: list[np.ndarray] = []
    for face in solid.Faces:
        u0, u1, v0, v1 = face.ParameterRange
        eps = 1e-4 * min(u1 - u0, v1 - v0)
        lu, lv = _extent(face, (u0 + u1) / 2.0, (v0 + v1) / 2.0, eps)
        nu = max(1, int(math.ceil(lu / eps * (u1 - u0) / SAMPLE_SPACING)))
        nv = max(1, int(math.ceil(lv / eps * (v1 - v0) / SAMPLE_SPACING)))
        pts = []
        for iu in range(nu + 1):
            u = u0 + (u1 - u0) * iu / nu
            for iv in range(nv + 1):
                v = v0 + (v1 - v0) * iv / nv
                if face.isPartOfDomain(u, v):
                    p = face.valueAt(u, v)
                    pts.append((p.x, p.y, p.z))
        if pts:
            out.append(np.array(pts))
    for edge in solid.Edges:
        count = max(1, int(math.ceil(edge.Length / SAMPLE_SPACING)))
        first, last = edge.FirstParameter, edge.LastParameter
        out.append(
            np.array([_xyz(edge.valueAt(first + (last - first) * k / count)) for k in range(count + 1)])
        )
    return np.vstack(out)


def _xyz(p: Any) -> tuple[float, float, float]:
    return (p.x, p.y, p.z)


def _segment_distance(p: np.ndarray, s: np.ndarray, e: np.ndarray) -> np.ndarray:
    d = e - s
    dd = np.maximum(np.einsum("ij,ij->i", d, d), 1e-300)
    t = np.clip(np.einsum("kfj,fj->kf", p[:, None, :] - s[None, :, :], d) / dd[None, :], 0.0, 1.0)
    return np.linalg.norm(p[:, None, :] - (s[None, :, :] + t[:, :, None] * d[None, :, :]), axis=2)


def point_triangle_distances(points: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Exact distance from every point to the closest triangle (chunked brute force)."""
    a, b, c = tri[:, 0, :], tri[:, 1, :], tri[:, 2, :]
    ab, ac = b - a, c - a
    normal = np.cross(ab, ac)
    nn = np.einsum("ij,ij->i", normal, normal)
    plane_unit = normal / np.sqrt(np.maximum(nn, 1e-300))[:, None]
    result = np.empty(len(points))
    for start in range(0, len(points), CHUNK):
        p = points[start : start + CHUNK]
        ap = p[:, None, :] - a[None, :, :]
        bp = p[:, None, :] - b[None, :, :]
        cp = p[:, None, :] - c[None, :, :]
        d1 = np.einsum("kfj,fj->kf", ap, ab)
        d2 = np.einsum("kfj,fj->kf", ap, ac)
        d3 = np.einsum("kfj,fj->kf", bp, ab)
        d4 = np.einsum("kfj,fj->kf", bp, ac)
        d5 = np.einsum("kfj,fj->kf", cp, ab)
        d6 = np.einsum("kfj,fj->kf", cp, ac)
        inside = ((d3 * d6 - d5 * d4) >= 0) & ((d5 * d2 - d1 * d6) >= 0) & ((d1 * d4 - d3 * d2) >= 0)
        best = np.where(inside, np.abs(np.einsum("kfj,fj->kf", ap, plane_unit)), np.inf)
        best = np.minimum(np.minimum(best, _segment_distance(p, a, b)), _segment_distance(p, b, c))
        best = np.minimum(best, _segment_distance(p, c, a))
        result[start : start + CHUNK] = best.min(axis=1)
    return result


def _stats(dist: np.ndarray) -> dict[str, float]:
    return {
        "samples": int(len(dist)),
        "max": float(dist.max()),
        "mean": float(dist.mean()),
        "p99": float(np.percentile(dist, 99)),
    }


def _check_bbox(mesh: Any, solid: Any, limit: float) -> float:
    """Largest difference between the bounding boxes; raises when it exceeds the limit."""
    gap = bbox_gap(mesh.BoundBox, solid.BoundBox)
    if gap > limit:
        raise ValueError("bounding boxes differ by %.3e mm (limit %.3e)" % (gap, limit))
    return gap


def _distance_report(mesh: Any, solid: Any, limit: float) -> dict[str, Any]:
    """Two-way surface distance between mesh and solid; raises when it exceeds the limit."""
    mesh_points, tri = sample_mesh_points(mesh)
    forward = np.array([_distance_to(solid, p) for p in mesh_points])
    if forward.max() > limit:
        k = int(forward.argmax())
        raise ValueError(
            "mesh point (%.4f, %.4f, %.4f) is %.5f mm from the rebuilt solid (limit %.5f)"
            % (mesh_points[k][0], mesh_points[k][1], mesh_points[k][2], forward[k], limit)
        )
    backward = point_triangle_distances(sample_solid_points(solid), tri)
    if backward.max() > limit:
        raise ValueError(
            "rebuilt surface is %.5f mm from the mesh at some point (limit %.5f)" % (backward.max(), limit)
        )
    return {"mesh_to_solid": _stats(forward), "solid_to_mesh": _stats(backward)}


def verify(mesh: Any, solid: Any, features: list[Feature], chord_height: float) -> dict[str, Any]:
    """Compare a rebuilt solid with its mesh; raises ValueError when they disagree.

    Real mistakes (wrong hole size, a square turned round, a missing feature)
    push points away by a good fraction of a millimetre; the limit only has to
    sit above whatever the tessellation itself is off from the true surface.
    """
    chord_limit = DISTANCE_MARGIN * max(chord_height, cf_segment.FIT_TOL)
    limit = max(chord_limit, MIN_LIMIT)
    report: dict[str, Any] = {"limit": limit, "chord_limit": chord_limit}
    closed_form = expected_volume(features)
    relative = abs(solid.Volume - closed_form) / max(abs(closed_form), 1e-9)
    report.update(
        volume_occ=solid.Volume, volume_closed_form=closed_form, volume_mesh=mesh.Volume, volume_relative=relative
    )
    if relative > VOLUME_FAIL:
        raise ValueError(
            "solid volume %.6f but closed form %.6f (%.2e relative)" % (solid.Volume, closed_form, relative)
        )
    report["volume_warning"] = relative > VOLUME_WARN
    report["bbox_gap"] = _check_bbox(mesh, solid, limit)
    report.update(_distance_report(mesh, solid, limit))
    return report


def verify_against_mesh(mesh: Any, solid: Any, chord_height: float) -> dict[str, Any]:
    """Compare a solid that was not rebuilt from the mesh (see cf_solid.load_exact_solid).

    No closed-form volume exists for such a solid, and its volume is not held
    against the mesh's: a coarse mesh is a little off from the exact part.  The
    surface distance is held to the same limit as after a rebuild.
    """
    chord_limit = DISTANCE_MARGIN * max(chord_height, cf_segment.FIT_TOL)
    limit = max(chord_limit, MIN_LIMIT)
    report: dict[str, Any] = {"limit": limit, "chord_limit": chord_limit}
    report["bbox_gap"] = _check_bbox(mesh, solid, limit)
    relative = abs(solid.Volume - mesh.Volume) / max(mesh.Volume, 1e-9)
    report.update(volume_occ=solid.Volume, volume_closed_form=None, volume_mesh=mesh.Volume, volume_relative=relative)
    report.update(_distance_report(mesh, solid, limit))
    return report


def _distance_to(solid: Any, point: np.ndarray) -> float:
    vertex = Part.Vertex(Vector(float(point[0]), float(point[1]), float(point[2])))
    return float(solid.distToShape(vertex)[0])
