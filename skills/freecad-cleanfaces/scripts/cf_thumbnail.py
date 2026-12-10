# -*- coding: utf-8 -*-
"""Render a 256x256 thumbnail of a solid the way FreeCAD renders its own.

Mimics FreeCAD's "Flat Lines" look (light grey faces, black edges) with a
head-light on a black background, using a z-buffer on a 4x supersampled canvas.
The camera is FreeCAD's default view direction fitted to the bounding box,
which is also how FreeCAD saves thumbnails: it does not use the saved 3D view,
and a view the user had zoomed into would crop the picture.
The thumbnail is cosmetic: FreeCAD replaces it the next time the file is saved
from its GUI.
"""
import math
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

SIZE = 256                           # final thumbnail size in pixels
SCALE = 4                            # supersampling factor
DEFLECTION = 0.02                    # tessellation deflection (mm)
EDGE_STEP = 0.03                     # mm between samples along BRep edges
EDGE_TOLERANCE = 0.05                # edge sample is visible when this close to the depth buffer
BASE_COLOUR = np.array([188.0, 196.0, 201.0])  # FreeCAD's default light grey
AMBIENT, DIFFUSE = 0.55, 0.34        # head-light model, calibrated on a FreeCAD thumbnail
LINE_WIDTH = 5                       # px on the supersampled canvas (1.25 px final)
DEFAULT_ORIENTATION = (0.446015, 0.119509, 0.229575, 0.856787)  # quaternion x, y, z, w: FreeCAD's default view
FIT_MARGIN = 1.1                     # the part fills the thumbnail up to this margin
DISTANCE = 1000.0                    # camera distance; an orthographic picture does not depend on it

Camera = tuple[list[float], list[float], float]


def _axis_angle(quaternion: tuple[float, float, float, float]) -> list[float]:
    """Rotation axis and angle of a unit quaternion."""
    x, y, z, w = quaternion
    norm = math.sqrt(x * x + y * y + z * z)
    return [x / norm, y / norm, z / norm, 2.0 * math.acos(max(-1.0, min(1.0, w)))]


ORIENTATION = _axis_angle(DEFAULT_ORIENTATION)


def thumbnail_camera(solid: Any) -> Camera:
    """Default view direction, the bounding box of the solid centred and filling the square image."""
    box = solid.BoundBox
    centre = np.array([(box.XMin + box.XMax) / 2.0, (box.YMin + box.YMax) / 2.0, (box.ZMin + box.ZMax) / 2.0])
    corners = np.array(
        [(x, y, z) for x in (box.XMin, box.XMax) for y in (box.YMin, box.YMax) for z in (box.ZMin, box.ZMax)]
    ) - centre
    rot = rotation(np.array(ORIENTATION[:3]), ORIENTATION[3])
    across, up = corners.dot(rot[:, 0]), corners.dot(rot[:, 1])
    half = max(float(abs(across).max()), float(abs(up).max()))
    position = centre + rot[:, 2] * DISTANCE
    return [float(v) for v in position], list(ORIENTATION), max(2.0 * half * FIT_MARGIN, 1e-9)


def rotation(axis: np.ndarray, angle: float) -> np.ndarray:
    """Rodrigues rotation matrix, the convention of a Coin3D camera orientation."""
    x, y, z = axis
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + math.sin(angle) * k + (1.0 - math.cos(angle)) * k.dot(k)


class View:
    """Orthographic projection from the camera onto the supersampled canvas."""

    def __init__(self, camera: Camera) -> None:
        position, orientation, height = camera
        rot = rotation(np.array(orientation[:3]), orientation[3])
        self.origin = np.array(position)
        self.right, self.up, self.forward = rot[:, 0], rot[:, 1], -rot[:, 2]
        self.scale = SIZE * SCALE / height

    def project(self, pts: list[tuple[float, float, float]]) -> tuple[np.ndarray, np.ndarray]:
        v = np.asarray(pts) - self.origin
        x = v.dot(self.right) * self.scale + SIZE * SCALE / 2.0
        y = SIZE * SCALE / 2.0 - v.dot(self.up) * self.scale
        return np.column_stack((x, y)), v.dot(self.forward)


def _paint_triangle(
    colour: np.ndarray, depth: np.ndarray, tri: np.ndarray, tri_z: np.ndarray, shade: np.ndarray
) -> None:
    n_px = depth.shape[0]
    x0, y0 = np.maximum(np.floor(tri.min(axis=0)).astype(int), 0)
    x1, y1 = np.minimum(np.ceil(tri.max(axis=0)).astype(int) + 1, n_px)
    if x1 <= x0 or y1 <= y0:
        return
    xs, ys = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
    (ax, ay), (bx, by), (cx, cy) = tri
    den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
    if abs(den) < 1e-12:
        return
    w0 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / den
    w1 = ((cy - ay) * (xs - cx) + (ax - cx) * (ys - cy)) / den
    w2 = 1.0 - w0 - w1
    inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
    if not inside.any():
        return
    tri_depth = w0 * tri_z[0] + w1 * tri_z[1] + w2 * tri_z[2]
    sub = depth[y0:y1, x0:x1]
    hit = inside & (tri_depth < sub)
    if hit.any():
        sub[hit] = tri_depth[hit]
        colour[y0:y1, x0:x1][hit] = shade


def _visible(depth: np.ndarray, point: tuple[float, float, float]) -> bool:
    ix, iy = int(point[0]), int(point[1])
    if 0 <= ix < depth.shape[0] and 0 <= iy < depth.shape[0]:
        return point[2] <= depth[iy, ix] + EDGE_TOLERANCE
    return False


def _draw_edges(draw: Any, depth: np.ndarray, solid: Any, view: View) -> None:
    for edge in solid.Edges:
        count = max(8, int(math.ceil(edge.Length / EDGE_STEP)) + 1)
        first, last = edge.FirstParameter, edge.LastParameter
        pts = [edge.valueAt(first + (last - first) * k / (count - 1)) for k in range(count)]
        xy, zz = view.project([(p.x, p.y, p.z) for p in pts])
        samples = [(float(a), float(b), float(c)) for a, b, c in zip(xy[:, 0], xy[:, 1], zz)]
        for p, q in zip(samples, samples[1:]):
            if _visible(depth, p) and _visible(depth, q):
                draw.line([(p[0], p[1]), (q[0], q[1])], fill=(0, 0, 0), width=LINE_WIDTH)


def render(solid: Any, camera: Camera) -> Any:
    """PIL image of the solid seen through the camera."""
    view = View(camera)
    n_px = SIZE * SCALE
    colour = np.zeros((n_px, n_px, 3))
    depth = np.full((n_px, n_px), np.inf)
    light = -view.forward
    for face in solid.Faces:
        verts, facets = face.tessellate(DEFLECTION)
        xyz, z = view.project([(v.x, v.y, v.z) for v in verts])
        normal = np.array(face.normalAt(0, 0))
        normal = normal / np.linalg.norm(normal)
        shade = BASE_COLOUR * (AMBIENT + DIFFUSE * abs(normal.dot(light)))  # two-sided lighting
        for ia, ib, ic in facets:
            _paint_triangle(
                colour, depth, np.array([xyz[ia], xyz[ib], xyz[ic]]), np.array([z[ia], z[ib], z[ic]]), shade
            )
    image = Image.fromarray(colour.clip(0, 255).astype(np.uint8), "RGB")
    _draw_edges(ImageDraw.Draw(image), depth, solid, view)
    return image.resize((SIZE, SIZE), Image.LANCZOS).convert("RGBA")


def render_thumbnail(solid: Any, out_png: str) -> None:
    """Render `solid` from FreeCAD's default view direction, fitted, and save it as PNG."""
    render(solid, thumbnail_camera(solid)).save(out_png, "PNG")
