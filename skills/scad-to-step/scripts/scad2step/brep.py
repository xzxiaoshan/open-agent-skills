# -*- coding: utf-8 -*-
"""Exact-surface building blocks on OCCT (FreeCAD's Part module).

Faces come from true planes, cylinders and cones, never from a mesh: a cross-section is an
outline (see outlines.py) and heights are z values.  A 45 deg plane meeting a 90 deg cone
shares a parabola, so after a boolean the edges are lines, circles and such conics.
"""

from __future__ import annotations

import importlib
import math
import struct
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import env
from .outlines import TINY, Element, Line, Outline, OutlineAt, Point, ccw_outline, outline_area, polar

FREECAD = env.import_freecad()
Part = importlib.import_module("Part")
Vector = FREECAD.Vector
Z_AXIS = Vector(0, 0, 1)

Shape = Any  # FreeCAD shapes are not typed


def vec(point: Point, z: float) -> Vector:
    return Vector(point[0], point[1], z)


def require_valid_solid(shape: Shape, what: str) -> Shape:
    """Fail loudly: a broken body or tool would silently produce a wrong part."""
    if len(shape.Solids) != 1:
        raise RuntimeError(f"{what}: expected 1 solid, got {len(shape.Solids)}")
    solid = shape.Solids[0]
    if not solid.isValid():
        raise RuntimeError(f"{what} is not a valid shape")
    try:
        solid.check(True)
    except Exception as error:
        raise RuntimeError(f"{what} fails OCCT's check: {error}") from error
    if solid.Volume <= TINY:
        raise RuntimeError(f"{what} has no volume")
    return solid


# ------------------------------------------------------------------- solids --
def element_edge(element: Element, z: float) -> Shape:
    if isinstance(element, Line):
        return Part.LineSegment(vec(element.start, z), vec(element.end, z)).toShape()
    if abs(element.a1 - element.a0) >= 360.0 - TINY:
        return Part.makeCircle(element.radius, vec(element.centre, z), Z_AXIS)
    points = [
        vec(polar(element.centre, element.radius, a), z)
        for a in (element.a0, (element.a0 + element.a1) / 2.0, element.a1)
    ]
    return Part.Arc(*points).toShape()


def outline_face(outline: Outline, z: float) -> Shape:
    """Planar face (normal +Z) of an outline at height z."""
    outline = ccw_outline(outline)
    face = Part.Face(Part.Wire([element_edge(element, z) for element in outline]))
    expected = outline_area(outline)
    if not face.isValid() or abs(face.Area - expected) > 1e-9 * max(1.0, expected):
        raise RuntimeError(f"planar face is not the outline: area {face.Area:.9f}, expected {expected:.9f}")
    return face


def prism(face: Shape, z0: float, z1: float) -> Shape:
    """Extrude a planar face so that the solid spans z0 .. z1, whatever height the face is at."""
    lifted = face.copy()
    lifted.translate(Vector(0, 0, z0 - face.BoundBox.ZMin))
    return lifted.extrude(Vector(0, 0, z1 - z0))


def edges_at(solid: Shape, level: float) -> list[Shape]:
    """The edges lying in the plane z = level."""
    return [edge for edge in solid.Edges if all(abs(vertex.Point.z - level) < TINY for vertex in edge.Vertexes)]


def chamfered_prism(
    outline: Outline, z0: float, z1: float, chamfer_bottom: float = 0.0, chamfer_top: float = 0.0, what: str = "prism"
) -> Shape:
    """Prism of the outline from z0 to z1 with 45 deg chamfers of the given sizes on the rims.
    OCCT's chamfer copes with sharp corners and with outlines whose elements meet smoothly."""
    blank = require_valid_solid(prism(outline_face(ccw_outline(outline), z0), z0, z1), f"{what} blank")
    solid = blank
    for level, chamfer in ((z0, chamfer_bottom), (z1, chamfer_top)):
        if chamfer > 0.0:
            solid = require_valid_solid(solid.makeChamfer(chamfer, edges_at(solid, level)), f"{what} chamfered")
    return solid


def flipped_in_z(shape: Shape, plane: float) -> Shape:
    """Copy of the shape mirrored in the plane z = plane.  Done through a placement
    (transformShape), which leaves planes, cylinders and cones what they are;
    transformGeometry() would turn the whole solid into B-splines."""
    result = shape.copy()
    matrix = FREECAD.Matrix()
    matrix.A33, matrix.A34 = -1.0, 2.0 * plane
    result.transformShape(matrix, True)
    return result


def pocket_tool(
    outline_at: OutlineAt, face: float, depth: float, chamfer: float, pad: float, what: str = "pocket"
) -> Shape:
    """Cutting solid of a pocket below z = face: the wall (the outline shrunk by the chamfer)
    from the floor up to the chamfer, a 45 deg flare from there to the mouth outline at the
    face, and the mouth outline carried `pad` above the face.
    The flare plus the overshoot is the mirror image of a prism standing on the face with its
    top rim chamfered, so OCCT's chamfer does the work and copes with sharp corners and
    concave arcs alike."""
    mouth = ccw_outline(outline_at(0.0))
    floor, foot = face - depth, face - chamfer
    if chamfer <= 0.0:
        return prism(outline_face(mouth, floor), floor, face + pad)
    wall = prism(outline_face(ccw_outline(outline_at(chamfer)), floor), floor, foot)
    raised = chamfered_prism(mouth, foot - pad, face, 0.0, chamfer, f"{what} flare")
    return fuse_all(wall, [flipped_in_z(raised, foot + chamfer / 2.0)], what)


def cylinder(centre: Point, radius: float, z0: float, z1: float) -> Shape:
    return Part.makeCylinder(radius, z1 - z0, vec(centre, z0), Z_AXIS)


def frustum(centre: Point, r0: float, r1: float, z0: float, z1: float) -> Shape:
    return Part.makeCone(r0, r1, z1 - z0, vec(centre, z0), Z_AXIS)


def fuse_all(body: Shape, additions: Sequence[Shape], what: str) -> Shape:
    return require_valid_solid(body.fuse(list(additions)).removeSplitter(), what) if additions else body


def cut_all(body: Shape, tools: Sequence[Shape], what: str) -> Shape:
    """Subtract every tool and merge the faces the booleans split."""
    return require_valid_solid(body.cut(list(tools)).removeSplitter(), what) if tools else body


# ---------------------------------------------------------------- reporting --
def surface_census(solid: Shape) -> dict[str, list[float]]:
    """{(surface kind, geometry, z-range): [count, area]} over all faces of the solid."""
    census: dict[str, list[float]] = {}
    for face in solid.Faces:
        surface = face.Surface
        kind = type(surface).__name__
        if kind == "Plane":
            axis, base = surface.Axis, surface.Position
            geometry = f"n=({axis.x:.3f},{axis.y:.3f},{axis.z:.3f}) d={axis.dot(base):.4f}"
        elif kind == "Cylinder":
            geometry = f"R={surface.Radius:.4f} @({surface.Center.x:.4f},{surface.Center.y:.4f})"
        elif kind == "Cone":
            geometry = (
                f"half-angle={math.degrees(surface.SemiAngle):.2f}deg apex-z={surface.Apex.z:.4f} "
                f"@({surface.Apex.x:.4f},{surface.Apex.y:.4f})"
            )
        else:
            geometry = "-"
        box = face.BoundBox
        key = " | ".join(str(part) for part in (kind, geometry, round(box.ZMin, 6), round(box.ZMax, 6)))
        entry = census.setdefault(key, [0, 0.0])
        entry[0] += 1
        entry[1] += face.Area
    return {key: [count, round(area, 6)] for key, (count, area) in sorted(census.items())}


def curve_kinds(solid: Shape) -> dict[str, int]:
    kinds: dict[str, int] = {}
    for edge in solid.Edges:
        name = type(edge.Curve).__name__
        kinds[name] = kinds.get(name, 0) + 1
    return dict(sorted(kinds.items()))


def surface_kinds(solid: Shape) -> dict[str, int]:
    kinds: dict[str, int] = {}
    for face in solid.Faces:
        name = type(face.Surface).__name__
        kinds[name] = kinds.get(name, 0) + 1
    return dict(sorted(kinds.items()))


def largest_radius(solid: Shape) -> float:
    """The widest curved surface, which sets how coarse a polygonal mesh of the part can be."""
    widest = 0.0
    for face in solid.Faces:
        surface = face.Surface
        if type(surface).__name__ in ("Cylinder", "Cone"):
            centre, axis = surface.Center, surface.Axis
            widest = max(widest, *(vertex.Point.sub(centre).cross(axis).Length for vertex in face.Vertexes))
    return widest


def max_tolerance(shape: Shape) -> float:
    """Largest tolerance OCCT had to give any sub-shape (1e-7 is the pristine value)."""
    return max(shape.getTolerance(1, kind) for kind in (Part.Vertex, Part.Edge, Part.Face))


def genus(solid: Shape) -> int:
    """Handles of the closed surface.  Euler for a B-rep: V - E + F - (inner wires) = 2 - 2g;
    every hole in a face needs a cut to make it a disc, which is the inner-wire term."""
    shell = solid.Shells[0]
    inner = sum(len(face.Wires) - 1 for face in shell.Faces)
    euler = len(shell.Vertexes) - len(shell.Edges) + len(shell.Faces) - inner
    return (2 - euler) // 2


def export_step(solid: Shape, path: Path, name: str) -> None:
    document = FREECAD.newDocument(name)
    feature = document.addObject("Part::Feature", name)
    feature.Label = name
    feature.Shape = solid
    document.recompute()
    importlib.import_module("Import").export([feature], str(path))
    FREECAD.closeDocument(document.Name)


def read_back(path: Path) -> dict[str, Any]:
    """Describe the STEP again after the round trip through the file."""
    solids = Part.read(str(path)).Solids
    if len(solids) != 1:
        raise RuntimeError(f"{path.name}: the STEP does not contain exactly 1 solid")
    solid = solids[0]
    return {
        "valid": solid.isValid(),
        "faces": len(solid.Faces),
        "edges": len(solid.Edges),
        "volume": solid.Volume,
        "curve_kinds": curve_kinds(solid),
        "surface_kinds": sorted(surface_kinds(solid)),
    }


def write_tessellation(solid: Shape, path: Path, deflection: float) -> int:
    """Binary STL of a tessellation of the solid (to compare it with OpenSCAD's meshes)."""
    points, facets = solid.tessellate(deflection)
    with open(path, "wb") as out:
        out.write(b"tessellation of the rebuilt STEP".ljust(80, b"\0"))
        out.write(struct.pack("<I", len(facets)))
        for a, b, c in facets:
            corners = [
                component for index in (a, b, c) for component in (points[index].x, points[index].y, points[index].z)
            ]
            out.write(struct.pack("<12fH", 0.0, 0.0, 0.0, *corners, 0))
    return len(facets)
