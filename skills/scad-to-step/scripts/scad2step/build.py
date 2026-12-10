# -*- coding: utf-8 -*-
"""Build the solid from the features, check it, and write the STEP."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from . import brep, builder
from .features import closed_volume
from .model import DEFAULT_ALLOWED_CURVES, DEFAULT_ALLOWED_SURFACES, PICTURE_MESH_FILE, REPORT_FILE, Model

logger = logging.getLogger(__name__)

# mm sagitta of the mesh the pictures and the depth maps are drawn from: its chords may lie this
# far from the curved faces, so it has to stay well inside the depth maps' limit (render.DEPTH_GAP)
PICTURE_TESSELLATION = 0.0002
VOLUME_TOLERANCE = 1e-9  # relative: OCCT's volume against the closed form
METRICS_FILE = "metrics.json"


class BuildError(RuntimeError):
    """The solid is not what it should be, or cannot be written as a clean STEP."""


def build(model: Model, values: dict[str, Any]) -> dict[str, Any]:
    """Build, check, export and describe; raises BuildError instead of keeping a bad STEP."""
    for stale in (model.work / f"{model.name}.step", model.work / REPORT_FILE):
        stale.unlink(missing_ok=True)  # nothing of an earlier build may outlive this one
    additive, subtractive = model.features(values)
    solid = builder.build_solid(additive, subtractive, model.name)
    curves, surfaces = brep.curve_kinds(solid), brep.surface_kinds(solid)
    stray_curves = sorted(set(curves) - set(model.setting("ALLOWED_CURVES", DEFAULT_ALLOWED_CURVES)))
    stray_surfaces = sorted(set(surfaces) - set(model.setting("ALLOWED_SURFACES", DEFAULT_ALLOWED_SURFACES)))
    if stray_curves or stray_surfaces:
        raise BuildError(f"{model.name}: not exact geometry: surfaces {stray_surfaces}, curves {stray_curves}")
    expected = closed_volume(additive, subtractive)
    if abs(solid.Volume - expected) > VOLUME_TOLERANCE * expected:
        raise BuildError(
            f"{model.name}: OCCT's volume is {solid.Volume:.9f} mm3, the features add up to "
            f"{expected:.9f} mm3: a feature is built differently from what it describes"
        )
    metrics = _describe(solid, model.name, expected)
    metrics["features"] = {
        "additive": [feature.label for feature in additive],
        "subtractive": [feature.label for feature in subtractive],
    }
    step = model.work / f"{model.name}.step"
    brep.export_step(solid, step, model.name)
    metrics["step_roundtrip"] = _survives_round_trip(step, solid, metrics, curves, surfaces)
    metrics["tessellation"] = {  # what the pictures and the depth maps are drawn from
        "sagitta": PICTURE_TESSELLATION,
        "triangles": brep.write_tessellation(solid, model.work / PICTURE_MESH_FILE, PICTURE_TESSELLATION),
    }
    metrics["step_file"] = {
        "path": str(step),
        "bytes": step.stat().st_size,
        "sha256_without_timestamp": _step_digest(step),
    }
    metrics["source_sha256"] = model.info["source"]["sha256"]  # the .scad this STEP was built from
    (model.work / METRICS_FILE).write_text(json.dumps(metrics, indent=1, default=float), encoding="utf-8")
    return metrics


def _survives_round_trip(
    step: Path, solid: Any, metrics: dict[str, Any], curves: dict[str, int], surfaces: dict[str, int]
) -> dict[str, Any]:
    """Read the written STEP again; one that does not give the same model back is removed, so that
    nothing `deliver` finds can be a STEP that failed this check."""
    try:
        back = brep.read_back(step)
    except RuntimeError:
        step.unlink(missing_ok=True)
        raise
    same = (
        back["valid"]
        and back["faces"] == metrics["faces"]
        and back["curve_kinds"] == curves
        and abs(back["volume"] - solid.Volume) <= VOLUME_TOLERANCE * solid.Volume
        and all(kind in surfaces for kind in back["surface_kinds"])
    )
    if not same:
        step.unlink(missing_ok=True)
        raise BuildError(f"the round trip through the STEP file changed the model: {back}")
    return back


def _describe(solid: Any, name: str, expected: float) -> dict[str, Any]:
    box = solid.BoundBox
    return {
        "name": name,
        "valid": solid.isValid(),
        "faces": len(solid.Faces),
        "edges": len(solid.Edges),
        "vertices": len(solid.Vertexes),
        "volume": solid.Volume,
        "closed_volume": expected,
        "genus": brep.genus(solid),
        "area": solid.Area,
        "surface_kinds": brep.surface_kinds(solid),
        "curve_kinds": brep.curve_kinds(solid),
        "max_tolerance": brep.max_tolerance(solid),
        "z_levels": sorted({round(vertex.Point.z, 6) + 0.0 for vertex in solid.Vertexes}),
        "bbox": [box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax],
        "largest_radius": brep.largest_radius(solid),
        "faces_table": brep.surface_census(solid),
    }


def _step_digest(step: Path) -> str:
    """sha256 of the STEP text without its timestamp line: two builds of the same geometry
    give the same digest."""
    lines = [line for line in step.read_text(encoding="utf-8").splitlines() if not line.startswith("FILE_NAME(")]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
