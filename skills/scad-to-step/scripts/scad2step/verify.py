# -*- coding: utf-8 -*-
"""The checks that prove the rebuilt STEP against what OpenSCAD itself renders.

Every check compares the STEP with a mesh OpenSCAD made from the unchanged .scad, so a
misread .scad cannot pass.  In the order they are run:

  levels      every vertex of every mesh lies on a cross-section curve derived for its height
  z levels    the heights where the STEP's edges lie are the heights OpenSCAD's vertices lie
  genus       handles (through holes) of the STEP and of OpenSCAD's own count agree
  volume      the fine meshes' volumes meet the STEP's to within the mesh's chord error
  surface     points on the STEP's faces are within a chord of the reference mesh
  points      OpenSCAD's vertices are within a chord of the STEP's surfaces
  depth maps  both meshes drawn through the same cameras: silhouettes and depths agree

"Within a chord" is the sagitta of the mesh's own polygons: r (1 - cos(pi / segments)).  A
model may declare ARTEFACT_MM / ARTEFACT_MM3 for what OpenSCAD's default render does
differently on purpose (epsilon tricks); the tiny mesh, rendered with those shrunk, does
without.
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from . import brep, meshlib, render
from .features import Feature
from .meshes import HIGH, OWN, TINY, MeshInfo, describe
from .model import PICTURE_MESH_FILE, REPORT_FILE, Model
from .outlines import Outline, Point, element_distance
from .tally import CHORD_MARGIN, volume_limit

logger = logging.getLogger(__name__)

LEVEL_TOLERANCE = 5e-5  # mm on top of the chord: polygon crossings of the fine meshes
OWN_LEVEL_TOLERANCE = 0.0  # mm on top of the chord (a coarse mesh's vertices can sit on a chord)
TINY_ARTEFACT = 1.5e-5  # mm; the tiny mesh still carries its shrunk epsilon
SAMPLE_DENSITY = 2.5  # points per mm^2 on every face of the STEP
MINIMUM_PER_FACE = 40
MESH_QUERIES = 40000  # points of a fine mesh measured exactly against the STEP
NEARBY = 0.05  # mm; only faces this close to a point are asked for its distance
DEEP_SAMPLE = 2000  # of the points with no face near them, how many are measured against all faces
Z_LEVEL_TOLERANCE = 1e-6  # mm; heights of edges that are not epsilon ledges
QUERY_SEED = 20261206  # fixed, so that repeated runs measure the same points of a mesh


class VerifyError(RuntimeError):
    """The STEP is not there or not one solid, so there is nothing to check."""


def sagitta(radius: float, segments: int) -> float:
    """How far the middle of a chord of an inscribed n-gon lies inside the circle."""
    return radius * (1.0 - math.cos(math.pi / segments))


def artefact_mm(model: Model, tag: str) -> float:
    """How far OpenSCAD's `tag` render is allowed to sit from the intended geometry."""
    declared = dict(model.setting("ARTEFACT_MM", {}))
    return float(declared.get(tag, TINY_ARTEFACT if tag == TINY else 0.0))


def _artefact_mm3(model: Model, tag: str) -> float:
    return float(dict(model.setting("ARTEFACT_MM3", {})).get(tag, 0.0))


def _where(entry: dict[str, Any]) -> str:
    """The suffix `, farthest at (x, y, z)` of a distance check that failed: where to look first."""
    if entry["passed"] or "farthest_point" not in entry:
        return ""
    x, y, z = entry["farthest_point"]
    return f", farthest at ({x:.4f}, {y:.4f}, {z:.4f})"


# ------------------------------------------------------------------- levels --
def _curves_at(features: Sequence[Feature]) -> Callable[[float], list[Outline]]:
    def curves(z: float) -> list[Outline]:
        return [outline for feature in features for outline in feature.curves(z, faithful=True)]

    return curves


def _distance_to_curves(curves: Sequence[Outline], point: Point) -> float:
    best = math.inf
    for outline in curves:
        for element in outline:
            best = min(best, element_distance(element, point))
            if best <= 1e-9:
                return best
    return best


def level_check(vertices: np.ndarray, curves_at: Callable[[float], list[Outline]], tolerance: float) -> dict[str, Any]:
    """Every vertex must lie on one of the outlines the features have at its height."""
    levels = np.round(vertices[:, 2], 9)
    distances = np.empty(len(vertices))
    for level in np.unique(levels):
        selection = np.flatnonzero(levels == level)
        curves = curves_at(float(level))
        for index in selection:
            distances[index] = _distance_to_curves(curves, (float(vertices[index, 0]), float(vertices[index, 1])))
    beyond = np.flatnonzero(distances > tolerance)
    farthest = vertices[int(np.argmax(distances))]
    return {
        "vertices": int(len(vertices)),
        "levels": int(len(np.unique(levels))),
        "farthest": float(distances.max()),
        "farthest_point": [float(value) for value in farthest],
        "limit": tolerance,
        "beyond": int(len(beyond)),
        "passed": not len(beyond),
    }


def _level_checks(
    meshes: dict[str, MeshInfo],
    curves_at: Callable[[float], list[Outline]],
    model: Model,
    radius: float,
) -> dict[str, Any]:
    """How far a vertex may lie from the curves at its height: a chord of its own mesh (a
    vertex can sit on a chord, not only on the circle) plus what the model declares."""
    report = {}
    for tag, mesh in meshes.items():
        base = OWN_LEVEL_TOLERANCE if tag == OWN else LEVEL_TOLERANCE
        limit = base + CHORD_MARGIN * sagitta(radius, mesh.segments) + artefact_mm(model, tag)
        report[tag] = level_check(mesh.vertices, curves_at, limit)
        entry = report[tag]
        logger.info(
            "LEVELS %-4s %6d vertices on %2d heights, farthest %.3e mm (limit %.2e), beyond %d%s",
            tag,
            entry["vertices"],
            entry["levels"],
            entry["farthest"],
            limit,
            entry["beyond"],
            _where(entry),
        )
    return {"passed": all(entry["passed"] for entry in report.values()), "meshes": report}


# ----------------------------------------------------------------- heights --
def _z_level_check(solid: Any, mesh: MeshInfo, model: Model, radius: float) -> dict[str, Any]:
    """Edges of the STEP sit at heights of its vertices; OpenSCAD's mesh has its vertices
    where the cross-section changes.  A height only the STEP has is a feature at the wrong
    place.  A height only the mesh has is a feature missing from the STEP, unless its vertices
    merely sample a sloped surface of the STEP that passes through that height (a mesh
    approximates a cone or a tilted cylinder with vertices at heights of its own)."""
    tolerance = Z_LEVEL_TOLERANCE + max(artefact_mm(model, tag) for tag in (OWN, HIGH))
    # a coarse mesh's vertices lie a chord off the surface they sample
    reach = OWN_LEVEL_TOLERANCE + CHORD_MARGIN * sagitta(radius, mesh.segments) + artefact_mm(model, mesh.tag)
    step_levels = sorted({round(vertex.Point.z, 6) for vertex in solid.Vertexes})
    rounded = np.round(mesh.vertices[:, 2], 6)
    mesh_levels = sorted(float(level) for level in np.unique(rounded))
    step_only = [z for z in step_levels if not any(abs(z - other) <= tolerance for other in mesh_levels)]
    unexplained: list[float] = []
    on_surfaces: list[float] = []
    for z in mesh_levels:
        if any(abs(z - other) <= tolerance for other in step_levels):
            continue
        on_surface = bool(np.all(exact_distances(solid, mesh.vertices[rounded == z]) <= reach))
        (on_surfaces if on_surface else unexplained).append(z)
    sampled = ""
    if on_surfaces:
        sampled = (
            f"; OpenSCAD vertices sampling sloped surfaces of the STEP at {len(on_surfaces)} heights, "
            f"{on_surfaces[0]:.4f} to {on_surfaces[-1]:.4f}"
        )
    logger.info(
        "HEIGHTS  STEP %d, OpenSCAD %d; only in STEP %s; only in OpenSCAD %s%s "
        "(a height counts as the same within %.4f mm)",
        len(step_levels),
        len(mesh_levels),
        step_only,
        unexplained,
        sampled,
        tolerance,
    )
    if unexplained:
        logger.warning(
            "OpenSCAD has edges at heights the STEP has not: a feature is missing in the STEP, or the .scad "
            "uses an epsilon trick (then declare ARTEFACT_MM in model.py)"
        )
    return {
        "step": step_levels,
        "openscad": mesh_levels,
        "step_only": step_only,
        "mesh_only": unexplained,
        "on_surfaces": on_surfaces,
        "passed": not step_only and not unexplained,
    }


# --------------------------------------------------------------- quantities --
def _genus_check(solid: Any, mesh: MeshInfo) -> dict[str, Any]:
    step_genus = brep.genus(solid)
    logger.info("GENUS    STEP %d, OpenSCAD %s", step_genus, mesh.genus)
    return {"step": step_genus, "openscad": mesh.genus, "passed": mesh.genus in (None, step_genus)}


def _volume_check(step_volume: float, fine: dict[str, MeshInfo], model: Model) -> dict[str, Any]:
    """The fine meshes' volumes against the STEP's.  A mesh of inscribed polygons is smaller than
    the round part by `volumes.mesh_volume_share` of it (a disc of 60 mm and 20 mm thick by
    0.18 mm3 at 1440 segments), so its limit grows with that share as well."""
    report = {}
    for tag, mesh in fine.items():
        limit = volume_limit(step_volume, mesh.segments, _artefact_mm3(model, tag))
        report[tag] = {
            "openscad": mesh.volume,
            "difference": mesh.volume - step_volume,
            "limit": limit,
            "passed": abs(mesh.volume - step_volume) <= limit,
        }
        logger.info(
            "VOLUME %-4s OpenSCAD %.6f, STEP %.6f, difference %+.6f mm3 (limit %.6f)",
            tag,
            mesh.volume,
            step_volume,
            mesh.volume - step_volume,
            limit,
        )
    return {"meshes": report, "passed": all(entry["passed"] for entry in report.values())}


# ---------------------------------------------------------------- distances --
def _parameter_lengths(face: Any) -> tuple[float, float]:
    """Extent of the face's parameter range along u and v, expressed in millimetres."""
    u0, u1, v0, v1 = face.ParameterRange
    surface = face.Surface
    kind = type(surface).__name__
    if kind == "Cylinder":
        return surface.Radius * (u1 - u0), v1 - v0
    if kind == "Cone":
        slope = math.sin(surface.SemiAngle)  # radius(v) = Radius + v * slope
        largest = max(abs(surface.Radius + v * slope) for v in (v0, v1))
        return largest * (u1 - u0), math.hypot(v1 - v0, slope * (v1 - v0))
    return u1 - u0, v1 - v0


def surface_samples(solid: Any, density: float = SAMPLE_DENSITY) -> np.ndarray:
    """Points exactly on the faces' surfaces (parameter grids, kept inside the trim)."""
    samples = []
    for face in solid.Faces:
        u0, u1, v0, v1 = face.ParameterRange
        length_u, length_v = _parameter_lengths(face)
        count_u = max(int(math.ceil(abs(length_u) * density)) + 1, 8)
        count_v = max(int(math.ceil(abs(length_v) * density)) + 1, max(4, MINIMUM_PER_FACE // count_u))
        for u in np.linspace(u0, u1, count_u):
            for v in np.linspace(v0, v1, count_v):
                point = face.valueAt(float(u), float(v))
                if face.isInside(point, 1e-7, True):
                    samples.append((point.x, point.y, point.z))
    return np.array(samples)


def exact_distances(solid: Any, points: np.ndarray) -> np.ndarray:
    """Distance from each point to the solid's boundary, measured by OCCT.  Only the faces near
    a point are asked; a point with no face near it lies deep inside or far outside, and a
    sample of those is measured against the whole solid (the rest stay at infinity)."""
    faces, boxes = solid.Faces, [face.BoundBox for face in solid.Faces]
    everything = brep.Part.makeCompound(faces)
    result = np.full(len(points), np.inf)
    deep: list[int] = []
    for index, (x, y, z) in enumerate(points):
        nearby = [
            face
            for face, box in zip(faces, boxes, strict=True)
            if (
                box.XMin - NEARBY <= x <= box.XMax + NEARBY
                and box.YMin - NEARBY <= y <= box.YMax + NEARBY
                and box.ZMin - NEARBY <= z <= box.ZMax + NEARBY
            )
        ]
        if not nearby:
            deep.append(index)
            continue
        target = brep.Part.makeCompound(nearby) if len(nearby) < len(faces) else everything
        result[index] = target.distToShape(brep.Part.Vertex(float(x), float(y), float(z)))[0]
    for index in deep[:DEEP_SAMPLE]:
        x, y, z = points[index]
        result[index] = everything.distToShape(brep.Part.Vertex(float(x), float(y), float(z)))[0]
    return result


def mesh_queries(mesh: MeshInfo, limit: int = MESH_QUERIES) -> np.ndarray:
    """OpenSCAD's vertices and triangle centres (a random subset when there are many)."""
    points = np.vstack([mesh.vertices, meshlib.load_stl(mesh.file).mean(axis=1)])
    if len(points) > limit:
        points = points[np.random.default_rng(QUERY_SEED).choice(len(points), limit, replace=False)]
    return points


def _surface_check(solid: Any, reference: MeshInfo, radius: float, model: Model) -> dict[str, Any]:
    limit = CHORD_MARGIN * sagitta(radius, reference.segments) + artefact_mm(model, reference.tag)
    points = surface_samples(solid)
    distances = meshlib.TriangleGrid(meshlib.load_stl(reference.file), cell=0.5).distances(points)
    beyond = int(np.count_nonzero(distances > limit))
    entry = {
        "mesh": reference.tag,
        "points": int(len(points)),
        "farthest": float(distances.max()),
        "limit": limit,
        "farthest_point": [float(value) for value in points[int(np.argmax(distances))]],
        "beyond": beyond,
        "passed": not beyond,
    }
    logger.info(
        "SURFACE %-4s %6d points on the STEP, farthest %.3e mm from OpenSCAD's mesh (limit %.2e), beyond %d%s",
        reference.tag,
        entry["points"],
        entry["farthest"],
        limit,
        beyond,
        _where(entry),
    )
    return entry


def _point_check(solid: Any, meshes: dict[str, MeshInfo], radius: float, model: Model) -> dict[str, Any]:
    report = {}
    for tag, mesh in meshes.items():
        limit = CHORD_MARGIN * sagitta(radius, mesh.segments) + artefact_mm(model, tag)
        points = mesh_queries(mesh)
        distances = exact_distances(solid, points)
        beyond = int(np.count_nonzero(distances > limit))
        measured = np.flatnonzero(np.isfinite(distances))
        farthest = points[measured[np.argmax(distances[measured])]]
        report[tag] = {
            "points": int(len(points)),
            "farthest": float(distances[measured].max()),
            "limit": limit,
            "farthest_point": [float(value) for value in farthest],
            "beyond": beyond,
            "passed": not beyond,
        }
        logger.info(
            "POINTS %-4s %6d points of OpenSCAD's mesh, farthest %.3e mm from the STEP (limit %.2e), beyond %d%s",
            tag,
            len(points),
            distances[measured].max(),
            limit,
            beyond,
            _where(report[tag]),
        )
    return {"meshes": report, "passed": all(entry["passed"] for entry in report.values())}


# ------------------------------------------------------------------ meaning --
def _volume_hints(volumes: dict[str, dict[str, Any]]) -> list[str]:
    """Why the volumes do not meet (each entry carries its `difference` and its `limit`).  A tiny
    mesh that meets the STEP while the default render does not leaves one cause: the epsilon
    tricks of the default render, which are to be declared."""
    tiny_meets_the_step = TINY in volumes and abs(volumes[TINY]["difference"]) <= volumes[TINY]["limit"]
    if tiny_meets_the_step:
        return [
            "The tiny mesh meets the STEP but the default render does not: the gap is what the .scad's epsilon "
            "tricks move in OpenSCAD's default render. Declare it as ARTEFACT_MM3 in model.py; `s2s volumes` names "
            "the number."
        ]
    hints = []
    if any(entry["difference"] > entry["limit"] for entry in volumes.values()):
        hints.append(
            "OpenSCAD's render holds more material than the STEP although every cross-section matches: "
            "either a chamfer made with hull() over an outline that has a concave corner (hull() then "
            "fills the notch: see what SKILL.md says about parts the skill does not apply to, and "
            "references/writing-a-model.md, section 1), "
            "an additive feature that model.py leaves out, a hole of the .scad that does not go "
            "through (GENUS differs then), or a chamfer that OpenSCAD starts late through its epsilon "
            "tricks (declare TINY_OVERRIDES as well: the tiny mesh shows the part without them, and "
            "`s2s volumes` names the ARTEFACT_MM3 to declare)."
        )
    if any(-entry["difference"] > entry["limit"] for entry in volumes.values()):
        hints.append("The STEP holds more material than OpenSCAD's render: a cut is missing or too small in model.py.")
    return hints


def diagnose(checks: dict[str, Any]) -> list[str]:
    """What a failed run usually means, read off the checks that passed and those that did not.
    The order matters: the cross-sections are the foundation, so look at them first."""
    hints = []
    if not checks["levels"]["passed"]:
        hints.append(
            "LEVELS failed: a cross-section differs from OpenSCAD's at some height.  The farthest point says "
            "where; compare the HEIGHT lines of `s2s meshes` with the outline model.py describes there "
            "(a diameter, a chamfer size, a position, or an outline that is not the parallel curve the "
            "feature assumes)."
        )
        return hints
    heights = checks["heights"]
    if heights["step_only"]:
        hints.append("HEIGHTS lists heights only the STEP has: a feature in model.py sits at the wrong height.")
    if heights["mesh_only"]:
        hints.append(
            "HEIGHTS lists heights only OpenSCAD has: a feature of the .scad is missing in model.py "
            "(find it among the HEIGHT lines of `s2s meshes`)."
        )
    volumes = checks["volume"]["meshes"]
    if not checks["volume"]["passed"]:
        hints += _volume_hints(volumes)
    if not checks["genus"]["passed"]:
        hints.append("GENUS differs: the STEP and the .scad do not have the same number of through holes.")
    if not checks["surface"]["passed"]:
        hints.append(
            "SURFACE: part of the STEP's surface is not in OpenSCAD's render (the farthest point says where): "
            "a feature in model.py that the .scad does not have, or built differently."
        )
    if not checks["points"]["passed"]:
        hints.append(
            "POINTS: part of OpenSCAD's render is not on the STEP's surface: a feature of the .scad that "
            "model.py leaves out or builds too small."
        )
    if not checks["depth maps"]["passed"]:
        hints.append("DEPTH MAPS differ: look at the pictures in the scratch folder's render directory.")
    return hints


def _log_depth_maps(depth: dict[str, Any], pictures: Path) -> None:
    """The DEPTH MAPS line: how far the two renders depart, and where the pictures are."""
    logger.info(
        "DEPTH MAPS  worst silhouette difference %.4f %% of the pixels (limit %.4f %%), worst depth gap "
        "%.2e mm away from edges (limit %.2e), at least %.1f %% of each picture checked "
        "(limit %.0f %%); pictures in %s",
        100.0 * depth["worst"]["silhouette_share"],
        100.0 * depth["limits"]["silhouette_share"],
        depth["worst"]["depth_gap"],
        depth["limits"]["depth_gap"],
        100.0 * min(view["checked_share"] for view in depth["views"].values()),
        100.0 * depth["limits"]["minimum_checked"],
        pictures,
    )


# ------------------------------------------------------------------- whole --
def verify(model: Model, values: dict[str, Any], meshes: dict[str, MeshInfo]) -> dict[str, Any]:
    """Run every check on the built STEP and write report.json into the work folder."""
    step = model.work / f"{model.name}.step"
    if not step.is_file():
        raise VerifyError(f"no STEP built for {model.name}: run `s2s build` (or `s2s all`) first")
    solids = brep.Part.read(str(step)).Solids
    if len(solids) != 1:
        raise VerifyError(f"{step} holds {len(solids)} solids: build first (`s2s build`)")
    solid = solids[0]
    additive, subtractive = model.features(values)
    fine = {tag: mesh for tag, mesh in meshes.items() if tag != OWN}
    reference = fine.get(TINY) or fine[HIGH]
    radius = brep.largest_radius(solid)
    checks = {
        "levels": _level_checks(meshes, _curves_at((*additive, *subtractive)), model, radius),
        "heights": _z_level_check(solid, meshes[OWN], model, radius),
        "genus": _genus_check(solid, meshes[OWN]),
        "volume": _volume_check(solid.Volume, fine, model),
        "surface": _surface_check(solid, reference, radius, model),
        "points": _point_check(solid, meshes, radius, model),
        "depth maps": render.compare(
            meshlib.load_stl(model.work / PICTURE_MESH_FILE),
            meshlib.load_stl(reference.file),
            model.work / "render",
            chord=sagitta(radius, reference.segments),
        ),
    }
    _log_depth_maps(checks["depth maps"], model.work / "render")
    failed = [name for name, entry in checks.items() if not entry["passed"]]
    hints = diagnose(checks)
    for hint in hints:
        logger.warning("HINT %s", hint)
    report = {
        "model": model.name,
        "model_folder": str(model.directory),
        "checks": checks,
        "failed": failed,
        "passed": not failed,
        "diagnosis": hints,
        "meshes": {tag: describe(mesh) for tag, mesh in meshes.items()},
        "step": str(step),
    }
    (model.work / REPORT_FILE).write_text(json.dumps(report, indent=1, default=float), encoding="utf-8")
    return report
