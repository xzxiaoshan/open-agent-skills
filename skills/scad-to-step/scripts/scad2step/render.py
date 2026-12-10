# -*- coding: utf-8 -*-
"""Orthographic z-buffer renders in numpy: pictures of the rebuilt STEP for a look by eye
(written to PNG with Pillow), and its depth maps compared pixel by pixel with OpenSCAD's mesh
through the same renderer and the same cameras."""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import numpy as np

TINY = 1e-9
SIZE = (1400, 1000)  # width, height in pixels
LIGHT = np.array([-0.25, 0.35, 1.0]) / np.linalg.norm([-0.25, 0.35, 1.0])  # in view space
COLOUR = np.array([249.0, 211.0, 36.0])  # OpenSCAD's default yellow
TILT = 32.0  # deg; pockets need a tilt, seen straight from above their walls vanish
TURN_OVER = np.diag([1.0, -1.0, -1.0])  # the plate turned over about the x axis
FILL = 0.9  # of the picture the part's bounding box may take up
SILHOUETTE_SHARE = 2e-4  # of all pixels: edges of the two meshes fall differently (a reference mesh without chords)
SILHOUETTE_PER_CHORD = 20.0  # more per chord / size of the reference mesh: its chords lie inside the true circles
DEPTH_GAP = 0.0015  # mm, away from silhouettes and depth jumps: several times the sagitta of the picture mesh
DEPTH_PER_CHORD = (
    20.0  # mm more per mm of the reference mesh's chord: seen at a slant, a chord's error grows several-fold
)
MINIMUM_CHECKED = 0.08  # of all pixels must take part in the depth comparison


def limits(span: float, chord: float = 0.0) -> dict[str, float]:
    """What the depth maps may differ by.  `chord` is the sagitta of the reference mesh's own
    polygons and `span` the part's largest extent, both in mm.  A coarse reference mesh moves
    the silhouettes by a share that grows with chord / span, and seen at a slant its chords lie
    several chord widths away from the true surface, so both limits grow with the chord; with a
    reference mesh without chords they are the constants above."""
    return {
        "silhouette_share": SILHOUETTE_SHARE + SILHOUETTE_PER_CHORD * chord / max(span, TINY),
        "depth_gap": DEPTH_GAP + DEPTH_PER_CHORD * chord,
        "minimum_checked": MINIMUM_CHECKED,
    }


def frame(triangles: np.ndarray, matrix: np.ndarray, size: tuple[int, int] = SIZE) -> tuple[np.ndarray, float]:
    """Where to look (the middle of the bounding box) and the scale in pixels per mm that fits
    the part into FILL of the picture: parts need not sit at the origin."""
    points = triangles.reshape(-1, 3)
    low, high = points.min(axis=0), points.max(axis=0)
    corners = np.array(list(itertools.product(*zip(low, high, strict=True))))
    span = np.ptp(corners @ matrix.T, axis=0)  # the method ndarray.ptp() is gone in numpy 2
    return (low + high) / 2.0, min(FILL * size[0] / max(span[0], TINY), FILL * size[1] / max(span[1], TINY))


def rotation_x(degrees: float) -> np.ndarray:
    angle = np.radians(degrees)
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def rotation_z(degrees: float) -> np.ndarray:
    angle = np.radians(degrees)
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def views() -> dict[str, np.ndarray]:
    """View matrix M for each camera: camera coordinates are M @ point, the viewer looks along -z."""
    return {
        "top": np.eye(3),
        "bottom": TURN_OVER,
        "tilt_top": rotation_z(62.0) @ rotation_x(-TILT),
        "tilt_bottom": TURN_OVER @ rotation_x(-TILT),
        "iso": rotation_z(25.0) @ rotation_x(-55.0),
    }


def render(
    triangles: np.ndarray, matrix: np.ndarray, scale: float, centre: np.ndarray, size: tuple[int, int] = SIZE
) -> tuple[np.ndarray, np.ndarray]:
    """(depth map, shading map): NaN where nothing is drawn."""
    width, height = size
    points = (triangles.reshape(-1, 3) - centre) @ matrix.T
    screen = np.column_stack([width / 2.0 + points[:, 0] * scale, height / 2.0 - points[:, 1] * scale])
    depth = np.full((height, width), np.nan)
    shade = np.zeros((height, width))
    corners = screen.reshape(-1, 3, 2)
    z = points[:, 2].reshape(-1, 3)
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    light = matrix.T @ LIGHT
    facing = (normals @ light > 0.0) & (lengths > 0.0)
    unit = normals / np.maximum(lengths, 1e-300)[:, None]
    for index in np.flatnonzero(facing):
        (ax, ay), (bx, by), (cx, cy) = corners[index]
        x0, x1 = max(int(np.floor(min(ax, bx, cx))), 0), min(int(np.ceil(max(ax, bx, cx))), width)
        y0, y1 = max(int(np.floor(min(ay, by, cy))), 0), min(int(np.ceil(max(ay, by, cy))), height)
        if x1 <= x0 or y1 <= y0:
            continue
        denominator = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(denominator) < 1e-9:  # seen edge-on
            continue
        px, py = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        w0 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / denominator
        w1 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / denominator
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        if not inside.any():
            continue
        surface_z = w0 * z[index, 0] + w1 * z[index, 1] + w2 * z[index, 2]
        window = depth[y0:y1, x0:x1]
        closer = inside & ~(surface_z <= window)  # NaN windows take the first hit
        window[closer] = surface_z[closer]
        shade[y0:y1, x0:x1][closer] = unit[index] @ light
    return depth, np.clip(0.30 + 0.70 * shade, 0.0, 1.0)


def to_image(depth: np.ndarray, shade: np.ndarray, path: Path) -> None:
    from PIL import Image  # only the pictures need Pillow; the comparison itself is numpy alone

    lit = ~np.isnan(depth)
    pixels = np.full(depth.shape + (3,), 255.0)
    pixels[lit] = COLOUR * shade[lit][:, None]
    Image.fromarray(pixels.astype(np.uint8)).save(path)


def near_discontinuity(depth: np.ndarray, reach: int = 3, jump: float = 0.15) -> np.ndarray:
    """Pixels within `reach` of a silhouette or of a depth jump bigger than `jump`
    between direct neighbours (a real step is at least a chamfer's size)."""
    height, width = depth.shape
    padded = np.full((height + 2 * reach, width + 2 * reach), np.nan)
    padded[reach : reach + height, reach : reach + width] = depth

    def window(array: np.ndarray) -> np.ndarray:
        return array[reach : reach + height, reach : reach + width]

    edge = np.zeros(depth.shape, dtype=bool)
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        edge |= ~np.isclose(window(np.roll(padded, (dy, dx), axis=(0, 1))), depth, atol=jump, equal_nan=False)
    grown = np.zeros_like(edge)
    wide = np.zeros_like(padded, dtype=bool)
    wide[reach : reach + height, reach : reach + width] = edge
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            grown |= window(np.roll(wide, (dy, dx), axis=(0, 1)))
    return grown


def compare(step: np.ndarray, reference: np.ndarray, folder: Path | None = None, chord: float = 0.0) -> dict[str, Any]:
    """Both meshes through the same cameras: how many pixels differ in silhouette, and how
    far the surfaces lie apart away from silhouettes and depth jumps.  Pictures of the STEP
    go to `folder` when one is given.  `chord` is the sagitta of the reference mesh's own
    polygons: the limits grow with it (see limits())."""
    span = float(np.max(np.ptp(step.reshape(-1, 3), axis=0)))
    allowed = limits(span, chord)
    report = {}
    for view, matrix in views().items():
        centre, scale = frame(step, matrix)
        depth_step, shade_step = render(step, matrix, scale, centre)
        depth_reference, _ = render(reference, matrix, scale, centre)
        if folder is not None:
            folder.mkdir(parents=True, exist_ok=True)
            to_image(depth_step, shade_step, folder / f"step_{view}.png")
        lit_step, lit_reference = ~np.isnan(depth_step), ~np.isnan(depth_reference)
        differing = np.count_nonzero(lit_step != lit_reference)
        calm = lit_step & lit_reference & ~near_discontinuity(depth_step) & ~near_discontinuity(depth_reference)
        gap = np.abs(depth_step[calm] - depth_reference[calm])
        report[view] = {
            "silhouette_share": float(differing / depth_step.size),
            "depth_gap": float(gap.max()) if len(gap) else 0.0,
            "checked_share": float(np.count_nonzero(calm) / depth_step.size),
        }
    views_reported = list(report.values())
    worst = {key: max(view_report[key] for view_report in views_reported) for key in views_reported[0]}
    passed = (
        worst["silhouette_share"] <= allowed["silhouette_share"]
        and worst["depth_gap"] <= allowed["depth_gap"]
        and min(view_report["checked_share"] for view_report in views_reported) >= allowed["minimum_checked"]
    )
    return {"views": report, "worst": worst, "limits": allowed, "passed": bool(passed)}
