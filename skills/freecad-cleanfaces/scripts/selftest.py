# -*- coding: utf-8 -*-
"""Self-test of cleanfaces.py on synthetic documents.

Usage (FreeCAD's own Python):
    "<FreeCAD>/bin/python.exe" -I -X utf8 selftest.py [--keep] [case ...]

Each case builds an analytic source solid, tessellates it, and writes a
document the way FreeCAD's GUI does after "import STL -> shape from mesh ->
convert to solid".  The pipeline must rebuild a solid with the expected face
count and volume, keep unrelated objects, refuse unsupported geometry with a
clear message, and its verifier must reject a deliberately wrong solid.
diagnose.py must end with a verdict instead of a traceback, --solid must put an
existing exact solid in place of the mesh, and the thumbnail must show the whole
part.

The first cases cover the start-up: FreeCAD is located without a hard-coded
path, find_freecad.py reports an interpreter that really works, and
make_sample.py writes documents the tools handle.
"""
import sys

_os = __import__("os")
SCRIPT_DIR = _os.path.dirname(_os.path.realpath(sys.argv[0]))
sys.path.insert(0, SCRIPT_DIR)
sys.dont_write_bytecode = True  # the skill folder stays as it is: no __pycache__ beside the scripts

import cf_bootstrap  # noqa: E402  (standard library only; it locates FreeCAD and must run before FreeCAD is imported)

cf_bootstrap.utf8_streams()  # readable output even when -X utf8 is missing
try:
    cf_bootstrap.add_freecad_to_path()
    import FreeCAD  # noqa: E402  (must come first: its start-up removes module names from __main__)
except (cf_bootstrap.BootstrapError, ImportError) as exc:
    sys.exit(cf_bootstrap.failure(exc))

# Everything else is imported after FreeCAD.
import math  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import io  # noqa: E402
import zipfile  # noqa: E402
from contextlib import contextmanager, redirect_stderr  # noqa: E402
from typing import Any, Callable, Iterator  # noqa: E402
from xml.etree import ElementTree  # noqa: E402

import Mesh  # noqa: E402
import MeshPart  # noqa: E402
import Part  # noqa: E402
from FreeCAD import Vector as V  # noqa: E402
from PIL import Image  # noqa: E402

import cf_bootstrap  # noqa: E402
import cf_cli  # noqa: E402
import cf_profiles  # noqa: E402
import cf_solid  # noqa: E402
import cf_thumbnail  # noqa: E402
import cf_validate  # noqa: E402
import cf_verify  # noqa: E402

DRIVER = os.path.join(SCRIPT_DIR, "cleanfaces.py")
DIAGNOSE = os.path.join(SCRIPT_DIR, "diagnose.py")
RUN_TIMEOUT = 600
ANGULAR = math.radians(5.0)
LINEAR = 0.01
VOLUME_REL_TOL = 1e-3
BBOX_TOL = 0.05
EXTRA_BOX_VOLUME = 1000.0
PLATE_FACES = 25  # body 6 + square 4 + hexagon 6 + slot 4 + chamfered round hole 3 + D-hole 2
FLANGE_FACES = 15  # faces 2 + rim 3 + centre hole 1 + three countersunk holes 3 each
BLIND_POCKET_FACES = 11  # box 6 + pocket floor 1 + pocket walls 4
ROUNDED_PLATE_FACES = 26  # plate 14 + edge chamfers 8 cones + corner walls 4 cylinders
MANY_LEVELS_FACES = 36  # plate 6 + ten chamfered round holes 3 each
COARSE_SEGMENTS = 18  # a circle of 18 chords: 2 % short in volume and short on some side of the box
THUMBNAIL_FILL = 0.8    # the longest projected box extent fills at least this share of the thumbnail
OPEN_TRIANGLE = [((0.0, 0.0, 0.0), (4.0, 0.0, 1.0), (0.0, 3.0, 2.0))]  # a mesh without any closed profile

log = cf_cli.console_logger("cleanfaces.selftest")
Case = tuple[str, Callable[[], list[str]]]


def prism(face: Any, height: float) -> Any:
    return face.extrude(V(0, 0, height))


def chamfered_hole(radius: float, chamfer: float, height: float, cx: float, cy: float) -> Any:
    """Cylinder plus 45 degree frustums on both faces, each frustum overshooting by 1 mm."""
    tool = Part.makeCylinder(radius, height + 2.0, V(cx, cy, -1.0))
    low = Part.makeCone(radius + chamfer, radius, chamfer, V(cx, cy, 0.0))
    low_pad = Part.makeCone(radius + chamfer + 1.0, radius + chamfer, 1.0, V(cx, cy, -1.0))
    high = Part.makeCone(radius, radius + chamfer, chamfer, V(cx, cy, height - chamfer))
    high_pad = Part.makeCone(radius + chamfer, radius + chamfer + 1.0, 1.0, V(cx, cy, height))
    return tool.fuse([low, low_pad, high, high_pad])


def _hexagon_corner(k: int) -> tuple[float, float, float]:
    angle = math.radians(30.0 + 60.0 * k)
    return (30.0 + 6.0 * math.cos(angle), 12.0 + 6.0 * math.sin(angle), -1.0)


def source_plate() -> Any:
    """60 x 40 x 6 plate: square, hexagon, slot, chamfered round hole and a D-shaped hole."""
    height = 6.0
    body = Part.makeBox(60.0, 40.0, height)
    square = Part.makeBox(8.0, 8.0, height + 2.0, V(8.0, 8.0, -1.0))
    hexagon = [_hexagon_corner(k) for k in range(6)]
    hexagon.append(hexagon[0])
    ends = [Part.makeCylinder(3.0, height + 2.0, V(x, 12.0, -1.0)) for x in (46.0, 54.0)]
    middle = Part.makeBox(8.0, 6.0, height + 2.0, V(46.0, 9.0, -1.0))
    slot = ends[0].fuse(ends[1:] + [middle])
    round_hole = chamfered_hole(4.0, 0.5, height, 14.0, 28.0)
    disc = Part.makeCylinder(5.0, height + 2.0, V(36.0, 28.0, -1.0))
    d_hole = disc.cut(Part.makeBox(5.0, 10.0, height + 2.0, V(36.0, 23.0, -1.0)))
    tools = [
        square,
        prism(Part.Face(Part.makePolygon([V(*p) for p in hexagon])), height + 2.0),
        slot,
        round_hole,
        d_hole,
    ]
    return body.cut(tools)


def source_flange() -> Any:
    """Disk of R25 with a 0.6 x 45 degree rim, a centre hole and three countersunk holes."""
    height = 5.0
    levels = [(0.0, 24.4), (0.6, 25.0), (4.4, 25.0), (5.0, 24.4)]
    wires = [Part.Wire(Part.Circle(V(0, 0, z), V(0, 0, 1), r).toShape()) for z, r in levels]
    body = Part.makeLoft(wires, True, True)
    centre = Part.makeCylinder(6.0, height + 2.0, V(0, 0, -1.0))
    countersunk = [
        _countersunk_hole(height, 120.0 * k) for k in range(3)
    ]
    return body.cut([centre] + countersunk)


def _countersunk_hole(height: float, angle_deg: float) -> Any:
    angle = math.radians(angle_deg)
    return chamfered_hole(2.25, 2.05, height, 17.0 * math.cos(angle), 17.0 * math.sin(angle))


def source_blind_pocket() -> Any:
    return Part.makeBox(30.0, 20.0, 8.0).cut(Part.makeBox(10.0, 6.0, 3.0, V(10.0, 7.0, 5.0)))


def source_notched_hole() -> Any:
    """30 x 20 x 6 plate with a chamfered rim and a chamfered hole.

    The hole's chamfer starts 0.1 mm further out over a quarter of it, which
    branches the hole profile at z = 5.5 and leaves loose ends at z = 5.75, while
    the rim of the plate, chamfered from the same height, stays a closed loop on z = 5.5.
    """
    base, up = V(15.0, 10.0, 5.5), V(0, 0, 1)
    plate = Part.makeBox(30.0, 20.0, 6.0)
    rim = [edge for edge in plate.Edges if edge.CenterOfMass.z > 5.9]
    hole = Part.makeCylinder(4.0, 8.0, V(15.0, 10.0, -1.0))
    quarter = Part.makeCylinder(6.0, 1.1, base, up, 90.0)
    chamfer = Part.makeCone(4.0, 5.1, 1.1, base).cut(quarter)
    offset = Part.makeCone(4.1, 5.2, 1.1, base).common(quarter)
    return plate.makeChamfer(0.5, rim).cut([hole, chamfer, offset])


def source_side_groove() -> Any:
    """30 x 20 x 8 block with a 0.2 x 0.2 groove along part of one side face.

    The groove opens in the middle of the outline's wall, a feature that does not
    span the height of the part.
    """
    return Part.makeBox(30.0, 20.0, 8.0).cut(Part.makeBox(0.2, 6.0, 0.2, V(0.0, 7.0, 4.0)))


def source_boss_plate() -> Any:
    """30 x 20 x 6 plate with a round boss (R5, 2 mm high), a hole through both and a hole through the plate.

    The plate and both holes are fine in themselves; only the boss keeps the part from being rebuilt.
    """
    boss = Part.makeCylinder(5.0, 2.0, V(15.0, 10.0, 6.0))
    through_both = Part.makeCylinder(2.0, 10.0, V(15.0, 10.0, -1.0))
    through_plate = Part.makeCylinder(2.0, 8.0, V(7.0, 10.0, -1.0))
    return Part.makeBox(30.0, 20.0, 6.0).fuse(boss).cut([through_both, through_plate])


def source_many_levels() -> Any:
    """60 x 40 x 6 plate with ten chamfered through-holes whose chamfers start at ten different depths.

    Nothing is wrong with the part, yet its z-levels number more than twenty.
    """
    height = 6.0
    holes = [chamfered_hole(1.5, 0.1 + 0.02 * k, height, 8.0 + 4.4 * k, 20.0) for k in range(10)]
    return Part.makeBox(60.0, 40.0, height).cut(holes)


def source_rounded_plate() -> Any:
    """40 x 25 x 6 plate with R4 corners and a 0.5 mm chamfer on the top and bottom edges: 26 faces once rebuilt."""
    box = Part.makeBox(40.0, 25.0, 6.0)
    vertical = [edge for edge in box.Edges if abs(edge.Vertexes[0].Point.z - edge.Vertexes[1].Point.z) > 1e-6]
    rounded = box.makeFillet(4.0, vertical)
    horizontal = [edge for edge in rounded.Edges if abs(edge.Vertexes[0].Point.z - edge.Vertexes[1].Point.z) < 1e-6]
    return rounded.makeChamfer(0.5, horizontal)


def source_collapsed_piece() -> Any:
    """A disc of R10, 3 mm thick, whose outline carries a 0.0004 mm straight piece around the point (10, 0).

    Both ends of the piece snap to that one point of the design grid.
    """
    half = math.asin(0.0002 / 10.0)
    ends = [V(10.0 * math.cos(half), sign * 10.0 * math.sin(half), 0.0) for sign in (-1.0, 1.0)]
    angles = [math.radians(5.0 * k) for k in range(1, 72)]
    ring = [V(10.0 * math.cos(a), 10.0 * math.sin(a), 0.0) for a in angles]
    return Part.Face(Part.makePolygon(ends + ring + ends[:1])).extrude(V(0.0, 0.0, 3.0))


def _square_wire(size: float, z: float) -> Any:
    half = size / 2.0
    corners = [V(10.0 + x * half, 10.0 + y * half, z) for x, y in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
    return Part.Wire(Part.makePolygon(corners + corners[:1]))


def source_square_hole(bottom: float, top: float, chamfer: float = 0.0) -> Any:
    """20 x 20 x 6 plate with a square through-hole, `bottom` mm wide at z = 0 and `top` mm wide at z = 6.

    Without a chamfer the hole widens over the full height (a draft); with one it stays straight
    up to `chamfer` below the top and widens only over the last stretch.
    """
    if chamfer:
        levels = [(bottom, -1.0), (bottom, 6.0 - chamfer), (top, 7.0)]
    else:
        levels = [(bottom, 0.0), (top, 6.0)]
    return Part.makeBox(20.0, 20.0, 6.0).cut(Part.makeLoft([_square_wire(size, z) for size, z in levels], True, True))


def write_mesh_document(
    solid: Any, path: str, with_solid: bool = True, extra_box: bool = False, angular: float = ANGULAR,
    linear: float = LINEAR,
) -> None:
    """Mimic: import STL -> create shape from mesh -> convert to solid."""
    mesh = MeshPart.meshFromShape(Shape=solid, LinearDeflection=linear, AngularDeflection=angular)
    doc = FreeCAD.newDocument("selftest")
    mesh_obj = doc.addObject("Mesh::Feature", "part")
    mesh_obj.Mesh = mesh
    shell = Part.Shape()
    shell.makeShapeFromMesh(mesh.Topology, 0.05, True)
    shape_obj = doc.addObject("Part::Feature", "part001")
    shape_obj.Shape = shell
    if with_solid:
        solid_obj = doc.addObject("Part::Feature", "part001_solid")
        solid_obj.Label = "part001 (Solid)"
        solid_obj.Shape = Part.makeSolid(Part.Shell(shell.Faces))
    if extra_box:
        doc.addObject("Part::Box", "unrelated_box").Placement.Base = V(200, 200, 0)
    doc.saveAs(path)
    FreeCAD.closeDocument(doc.Name)


def write_raw_mesh_document(facets: list, path: str) -> None:
    """A document holding only a Mesh::Feature built from raw facets; none gives an empty mesh."""
    doc = FreeCAD.newDocument("selftest")
    mesh_obj = doc.addObject("Mesh::Feature", "part")
    mesh_obj.Mesh = Mesh.Mesh(facets)
    doc.saveAs(path)
    FreeCAD.closeDocument(doc.Name)


def run_python(*args: str, utf8: bool = True) -> subprocess.CompletedProcess:
    """Run a script of this directory with the interpreter that runs the self-test.

    With utf8=False the -X utf8 flag is left out, as a user with a plain `python` would.
    """
    flags = ["-I", "-X", "utf8"] if utf8 else ["-I"]
    return subprocess.run(
        [sys.executable, *flags, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=RUN_TIMEOUT,
    )


def run_driver(source: str, target: str) -> subprocess.CompletedProcess:
    return run_python(DRIVER, source, target)


def run_diagnose(path: str) -> subprocess.CompletedProcess:
    return run_python(DIAGNOSE, path)


def _clean_refusal(result: subprocess.CompletedProcess, needle: str, what: str) -> list[str]:
    """A refusal is clean when it exits with 2, says why on stdout and prints no traceback."""
    output = result.stdout + result.stderr
    if result.returncode != 2 or needle not in result.stdout or "Traceback" in output:
        return ["%s: exit %d, expected 2 with %r in the output\n%s" % (what, result.returncode, needle, output[-700:])]
    return []


def bbox_of(shape: Any) -> tuple[float, ...]:
    b = shape.BoundBox
    return (b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax)


def _rebuilt_failures(shape: Any, source: Any, expected_faces: int) -> list[str]:
    failures: list[str] = []
    if len(shape.Faces) != expected_faces:
        failures.append("%d faces, expected %d" % (len(shape.Faces), expected_faces))
    if abs(shape.Volume - source.Volume) > VOLUME_REL_TOL * source.Volume:
        failures.append("volume %.4f, source %.4f" % (shape.Volume, source.Volume))
    if max(abs(a - b) for a, b in zip(bbox_of(shape), bbox_of(source))) > BBOX_TOL:
        failures.append("bounding box differs from the source")
    return failures


def check_rebuilt(out_path: str, source: Any, expected_faces: int, expected_objects: int) -> list[str]:
    failures: list[str] = []
    doc = FreeCAD.openDocument(out_path)
    try:
        if len(doc.Objects) != expected_objects:
            failures.append("%d objects, expected %d" % (len(doc.Objects), expected_objects))
        box = doc.getObject("unrelated_box")
        if box is not None and abs(box.Shape.Volume - EXTRA_BOX_VOLUME) > 1e-6:
            failures.append("unrelated box was modified")
        rebuilt = [o for o in doc.Objects if o.isDerivedFrom("Part::Feature") and o.Name != "unrelated_box"]
        if len(rebuilt) != 1:
            return failures + ["expected one rebuilt solid, found %d" % len(rebuilt)]
        failures.extend(_rebuilt_failures(rebuilt[0].Shape, source, expected_faces))
    finally:
        FreeCAD.closeDocument(doc.Name)
    return failures


def case_ok(
    name: str, scratch: str, source: Any, faces: int, with_solid: bool = True, extra_box: bool = False,
    angular: float = ANGULAR, linear: float = LINEAR,
) -> list[str]:
    src = os.path.join(scratch, name + "_in.FCStd")
    dst = os.path.join(scratch, name + "_out.FCStd")
    write_mesh_document(source, src, with_solid, extra_box, angular, linear)
    result = run_driver(src, dst)
    if result.returncode != 0:
        return ["exit code %d\n%s" % (result.returncode, result.stdout[-1500:] + result.stderr[-800:])]
    return check_rebuilt(dst, source, faces, 2 if extra_box else 1)


def case_verifier_rejects(scratch: str) -> list[str]:
    """cf_verify.verify must reject a solid whose round hole is 0.1 mm too wide."""
    src = os.path.join(scratch, "verifier_in.FCStd")
    write_mesh_document(source_plate(), src)
    doc = FreeCAD.openDocument(src)
    mesh = doc.getObject("part").Mesh
    FreeCAD.closeDocument(doc.Name)
    solid, report = cf_solid.build_solid(mesh)
    wrong = solid.cut(Part.makeCylinder(4.1, 8.0, V(14.0, 28.0, -1.0)))
    try:
        cf_verify.verify(mesh, wrong, report["features"], report["chord_height"])
    except ValueError as exc:
        return [] if "mesh point" in str(exc) else ["unexpected message: %s" % exc]
    return ["verify() accepted a solid with a 0.1 mm oversized hole"]


def _blind_pocket_input(path: str) -> None:
    write_mesh_document(source_blind_pocket(), path)


def _sphere_input(path: str) -> None:
    write_mesh_document(Part.makeSphere(10.0), path)


def _notched_input(path: str) -> None:
    write_mesh_document(source_notched_hole(), path)


def _side_groove_input(path: str) -> None:
    write_mesh_document(source_side_groove(), path)


def _boss_plate_input(path: str) -> None:
    write_mesh_document(source_boss_plate(), path)


def _empty_mesh_input(path: str) -> None:
    write_raw_mesh_document([], path)


def _open_triangle_input(path: str) -> None:
    write_raw_mesh_document(OPEN_TRIANGLE, path)  # one triangle, no level, no closed profile


def _unreadable_input(path: str) -> None:
    open(path, "wb").close()


def _collapsed_piece_input(path: str) -> None:
    write_mesh_document(source_collapsed_piece(), path)


def _rounded_plate_input(path: str) -> None:
    write_mesh_document(source_rounded_plate(), path)  # the default tessellation: 0.01 mm, 5 degrees


def write_native_document(path: str) -> None:
    doc = FreeCAD.newDocument("selftest")
    doc.addObject("Part::Box", "box")
    doc.saveAs(path)
    FreeCAD.closeDocument(doc.Name)


def write_document_with_dependent(path: str) -> None:
    """A boolean feature built on the faceted solid: it must be rebuilt on the new solid."""
    write_mesh_document(source_plate(), path)
    doc = FreeCAD.openDocument(path)
    tool = doc.addObject("Part::Feature", "cut_tool")
    tool.Shape = Part.makeBox(5.0, 5.0, 20.0, V(20.0, 30.0, -5.0))
    cut = doc.addObject("Part::Cut", "derived_cut")
    cut.Base = doc.getObject("part001_solid")
    cut.Tool = tool
    doc.recompute()
    doc.save()
    FreeCAD.closeDocument(doc.Name)


def write_document_with_face_reference(path: str) -> None:
    """An object that refers to one face of the faceted solid, as a fillet or chamfer feature would."""
    write_mesh_document(source_plate(), path)
    doc = FreeCAD.openDocument(path)
    ref = doc.addObject("Part::Feature", "face_reference")
    ref.addProperty("App::PropertyLinkSub", "Picked", "Test", "")
    ref.Picked = (doc.getObject("part001_solid"), ["Face1"])
    doc.recompute()
    doc.save()
    FreeCAD.closeDocument(doc.Name)


DEPENDENT_FACES = PLATE_FACES + 4  # the 5 x 5 through cut adds four planar walls


def case_dependent_recomputed(scratch: str) -> list[str]:
    """A boolean feature on the faceted solid is rebuilt on top of the clean solid."""
    name = "dependent_recomputed"
    src = os.path.join(scratch, name + "_in.FCStd")
    dst = os.path.join(scratch, name + "_out.FCStd")
    source = source_plate()
    write_document_with_dependent(src)
    result = run_driver(src, dst)
    if result.returncode != 0:
        return ["exit code %d\n%s" % (result.returncode, result.stdout[-1200:])]
    failures: list[str] = []
    doc = FreeCAD.openDocument(dst)
    try:
        names = [o.Name for o in doc.Objects]
        if names != ["part001_solid", "cut_tool", "derived_cut"]:
            failures.append("objects: %s" % names)
        cut = doc.getObject("derived_cut")
        if "Invalid" in cut.State or "Touched" in cut.State:
            failures.append("derived cut state %s" % cut.State)
        if len(cut.Shape.Faces) != DEPENDENT_FACES:
            failures.append("derived cut has %d faces, expected %d" % (len(cut.Shape.Faces), DEPENDENT_FACES))
        failures.extend(_rebuilt_failures(doc.getObject("part001_solid").Shape, source, PLATE_FACES))
        expected_volume = source.Volume - 5.0 * 5.0 * 6.0
        if abs(cut.Shape.Volume - expected_volume) > VOLUME_REL_TOL * expected_volume:
            failures.append("derived cut volume %.4f, expected %.4f" % (cut.Shape.Volume, expected_volume))
    finally:
        FreeCAD.closeDocument(doc.Name)
    return failures


def case_refused(name: str, scratch: str, write_input: Callable[[str], None], needle: str) -> list[str]:
    """The driver must refuse the document (exit code 2), say why and write no output."""
    src = os.path.join(scratch, name + "_in.FCStd")
    dst = os.path.join(scratch, name + "_out.FCStd")
    write_input(src)
    result = run_driver(src, dst)
    failures = _clean_refusal(result, needle, name)
    if os.path.exists(dst):
        failures.append("an output file was written although the case was refused")
    return failures


def case_diagnose_refuses_cleanly(scratch: str) -> list[str]:
    """diagnose.py ends with a verdict, not a traceback, for a missing file and for a mesh that is not 2.5D."""
    failures = _clean_refusal(run_diagnose(os.path.join(scratch, "does_not_exist.FCStd")), "找不到输入文件", "missing file")
    path = os.path.join(scratch, "sphere_in.FCStd")
    _sphere_input(path)
    checked = run_diagnose(path)
    failures.extend(_clean_refusal(checked, "不适用自动重建", "sphere"))
    verdict = checked.stdout.split("== 判定 ==")[-1]
    if "个高度上的轮廓也不是闭环" not in verdict:
        failures.append("the broken profiles of a sphere are not summed up:\n%s" % verdict[-400:])
    if verdict.count("not a closed loop") > 5:
        failures.append("the verdict lists every broken profile of a sphere instead of summing them up")
    for what, write, needle in (
        ("empty mesh", _empty_mesh_input, "the mesh is empty"),
        ("open triangle", _open_triangle_input, "no closed profile loop"),
        ("unreadable file", _unreadable_input, "无法打开输入文件"),
    ):
        path = os.path.join(scratch, "unreadable_%s.FCStd" % what.replace(" ", "_"))
        write(path)
        failures.extend(_clean_refusal(run_diagnose(path), needle, what))
    return failures


def case_diagnose_broken_profile(scratch: str) -> list[str]:
    """A branched profile and a groove in a side wall are reported with their levels, not judged applicable."""
    failures: list[str] = []
    verdicts: dict[str, str] = {}
    for what, write, needles in (
        ("notched hole", _notched_input, ("z=5.5", "not a closed loop")),
        ("side groove", _side_groove_input, ("z=4", "局部凹槽")),
    ):
        path = os.path.join(scratch, "diagnose_%s.FCStd" % what.replace(" ", "_"))
        write(path)
        checked = run_diagnose(path)
        verdicts[what] = checked.stdout
        failures.extend(_clean_refusal(checked, "不适用自动重建", what))
        missing = [needle for needle in needles if needle not in checked.stdout]
        if missing:
            failures.append("%s: the verdict does not mention %s:\n%s" % (what, missing, checked.stdout[-700:]))
    if "tessellation ring" in verdicts["notched hole"]:
        failures.append("notched hole: a stepped profile is explained as a tessellation ring")
    rim_kept = "feature c=(15.000, 10.000)  z=0..6，3 个高度"
    if rim_kept not in verdicts["notched hole"]:
        failures.append("notched hole: the closed loop of the rim was dropped next to the broken hole profile")
    return failures


def case_diagnose_boss_plate(scratch: str) -> list[str]:
    """With a boss on a plate the verdict names the boss, not the plate and the holes in it."""
    path = os.path.join(scratch, "boss_plate_in.FCStd")
    _boss_plate_input(path)
    checked = run_diagnose(path)
    failures = _clean_refusal(checked, "不适用自动重建", "boss plate")
    if "主体之外的凸台或台阶" not in checked.stdout or "主体只跨越" not in checked.stdout:
        failures.append("the verdict does not name the boss:\n%s" % checked.stdout[-500:])
    verdict = checked.stdout.split("== 判定 ==")[-1]
    if verdict.count("    - 只跨越 z=") != 1 or "凹槽" in verdict:
        failures.append(
            "the plate or one of its holes is reported although only the boss is the problem:\n%s" % verdict[-500:]
        )
    return failures


def case_exact_solid_swapped(scratch: str) -> list[str]:
    """--solid cleans a refused part with its exact solid, moved to where the mesh lies."""
    name = "exact_solid"
    src = os.path.join(scratch, name + "_in.FCStd")
    source = source_blind_pocket()
    moved = source.copy()
    moved.translate(V(100.0, 50.0, 0.0))
    write_mesh_document(moved, src)
    plain = run_driver(src, os.path.join(scratch, name + "_plain_out.FCStd"))
    failures = _clean_refusal(plain, "只跨越", "without --solid")
    for extension, writer in (("step", source.exportStep), ("brp", source.exportBrep)):
        exact = os.path.join(scratch, "%s.%s" % (name, extension))
        writer(exact)
        target = os.path.join(scratch, "%s_%s_out.FCStd" % (name, extension))
        result = run_python(DRIVER, src, target, "--solid", exact)
        if result.returncode != 0:
            failures.append("%s: exit code %d\n%s" % (extension, result.returncode, result.stdout[-1200:]))
            continue
        checked = check_rebuilt(target, moved, BLIND_POCKET_FACES, 1)
        failures.extend("%s: %s" % (extension, failure) for failure in checked)
    return failures


def _polygon_prism(segments: int) -> Any:
    """What a tessellator puts on a circle of R10 when it may use `segments` chords, as a 5 mm prism."""
    points = [V(10.0 * math.cos(2.0 * math.pi * k / segments), 10.0 * math.sin(2.0 * math.pi * k / segments), 0.0)
              for k in range(segments)]
    return Part.Face(Part.makePolygon(points + [points[0]])).extrude(V(0.0, 0.0, 5.0))


def _too_fine_to_matter(document: str, exact: Any) -> list[str]:
    """The coarse mesh of the --solid test must be coarse enough to catch a volume check and a corner alignment."""
    doc = FreeCAD.openDocument(document)
    try:
        mesh = doc.getObject("part").Mesh
        deficit = (exact.Volume - mesh.Volume) / exact.Volume
        names = ("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax")
        short = max(abs(getattr(mesh.BoundBox, n) - getattr(exact.BoundBox, n)) for n in names)
    finally:
        FreeCAD.closeDocument(doc.Name)
    if deficit < 0.01:
        return ["the coarse mesh is only %.2f %% short of the exact volume, so the case catches no volume check" % (
            100.0 * deficit)]
    if short < 0.1:
        return ["the coarse box is only %.3f mm short of the exact one, "
                "so the case catches no corner alignment" % short]
    return []


def _with_tolerance(shape: Any, value: float) -> Any:
    """A copy of the shape whose tolerance is set to `value`."""
    loose = shape.copy()
    loose.fixTolerance(value)
    return loose


def case_exact_solid_refused(scratch: str) -> list[str]:
    """--solid refuses what is not one analytic solid of the meshed part, and writes no output."""
    name = "exact_solid_refused"
    src = os.path.join(scratch, name + "_in.FCStd")
    write_mesh_document(source_blind_pocket(), src)
    files = {"missing": os.path.join(scratch, "nowhere.step")}
    writers = {
        "unreadable": lambda path: open(path, "w").close(),
        "two_solids": lambda path: Part.makeCompound(
            [Part.makeBox(5.0, 5.0, 5.0), Part.makeBox(5.0, 5.0, 5.0, V(20.0, 0.0, 0.0))]
        ).exportStep(path),
        "curved": lambda path: Part.makeSphere(10.0).exportStep(path),
        "other_part": lambda path: source_flange().exportStep(path),
        "no_pocket": lambda path: Part.makeBox(30.0, 20.0, 8.0).exportStep(path),
        "sloppy_tolerance": lambda path: _with_tolerance(Part.makeBox(30.0, 20.0, 8.0), 0.5).exportBrep(path),
    }
    for key, writer in writers.items():
        extension = "brp" if key == "sloppy_tolerance" else "step"  # a BREP file needs its own suffix
        files[key] = os.path.join(scratch, "%s_%s.%s" % (name, key, extension))
        writer(files[key])
    needles = {
        "missing": "找不到",
        "unreadable": "读成形状",
        "two_solids": "2 个实体",
        "curved": "曲面类型",
        "other_part": "bounding boxes differ",
        "no_pocket": "mm from the mesh",
        "sloppy_tolerance": "形状公差",
    }
    failures: list[str] = []
    for key, path in files.items():
        target = os.path.join(scratch, "%s_%s_out.FCStd" % (name, key))
        result = run_python(DRIVER, src, target, "--solid", path)
        failures.extend(_clean_refusal(result, needles[key], key))
        if os.path.exists(target):
            failures.append("%s: an output file was written although the case was refused" % key)
    return failures


GUARD_PROBE = """import sys
sys.path.insert(0, sys.argv[1])
sys.dont_write_bytecode = True
import FreeCAD  # first: its start-up removes the other names from __main__
import cf_document, cf_profiles, diagnose
doc = cf_document.open_document(sys.argv[2])


def failing(mesh, strict=True):
    raise ValueError("simulated failure of the analysis")


cf_profiles.analyze_mesh = failing
sys.exit(diagnose.diagnose(doc, False))
"""


def case_many_levels(scratch: str) -> list[str]:
    """Many z-levels are no reason to refuse: ten chamfered holes at different depths rebuild like any plate."""
    name = "many_levels"
    failures = case_ok(name, scratch, source_many_levels(), MANY_LEVELS_FACES, angular=math.radians(18.0))
    checked = run_diagnose(os.path.join(scratch, name + "_in.FCStd"))
    count = re.search(r"z 高度: (\d+) 个", checked.stdout)
    if checked.returncode != 0 or "适用：" not in checked.stdout:
        failures.append("diagnose refuses a plate with chamfered through-holes:\n%s" % checked.stdout[-500:])
    if count is None or int(count.group(1)) <= 20:
        failures.append("the sample no longer has more than twenty z-levels, so the case proves nothing")
    return failures


def case_grid_midpoint(scratch: str) -> list[str]:
    """A height exactly half-way on the fine design grid (1.03125 mm, 50/64 inch) is snapped, not refused."""
    failures: list[str] = []
    for value in (1.03125, 50.0 / 64.0 * 25.4):
        try:
            cf_profiles.snap(value, "z-level")
        except ValueError as exc:
            failures.append("%.5f mm is refused: %s" % (value, exc))
    name = "grid_midpoint"
    failures.extend(case_ok(name, scratch, Part.makeBox(20.0, 20.0, 1.03125), 6))
    checked = run_diagnose(os.path.join(scratch, name + "_in.FCStd"))
    if checked.returncode != 0 or "适用：" not in checked.stdout:
        failures.append("diagnose refuses a 1.03125 mm thick plate:\n%s" % checked.stdout[-400:])
    return failures


def case_collapsed_piece(scratch: str) -> list[str]:
    """A straight piece of an outline whose two ends snap to one grid point: both tools refuse it."""
    name = "collapsed_piece"
    failures = case_refused(name, scratch, _collapsed_piece_input, "shrank to a point")
    checked = run_diagnose(os.path.join(scratch, name + "_in.FCStd"))
    failures.extend(_clean_refusal(checked, "shrank to a point", "the diagnosis of the collapsed piece"))
    return failures


def case_polygon_transition(scratch: str) -> list[str]:
    """A polygon outline whose size changes between levels is refused, whatever its slope: no clean walls exist."""
    trials = (
        ("drafted_square", (10.0, 16.0), "多边形"),
        ("steep_square", (2.0, 14.0), "too steep"),
        ("chamfered_square", (6.0, 7.0, 0.5), "多边形"),
    )
    failures: list[str] = []
    for tag, arguments, needle in trials:
        source = source_square_hole(*arguments)
        write = lambda path, solid=source: write_mesh_document(solid, path)  # noqa: E731 - bound for case_refused
        failures.extend(case_refused(tag, scratch, write, needle))
    return failures


def case_rounded_plate(scratch: str) -> list[str]:
    """A rounded plate with chamfered edges rebuilds from a fine or a coarse mesh; at the default tessellation a
    row of vertices covers only the corner cones, and that is named as the reason."""
    source = source_rounded_plate()
    fine = case_ok("rounded_fine", scratch, source, ROUNDED_PLATE_FACES, angular=math.radians(2.0), linear=0.001)
    coarse = case_ok("rounded_coarse", scratch, source, ROUNDED_PLATE_FACES, angular=math.radians(20.0), linear=0.5)
    return fine + coarse + case_refused("rounded_ring", scratch, _rounded_plate_input, "tessellation ring")


def case_diagnose_guard(scratch: str) -> list[str]:
    """Whatever the lenient analysis still lets through ends as a verdict, not as a traceback."""
    path = os.path.join(scratch, "diagnose_guard_in.FCStd")
    write_mesh_document(source_blind_pocket(), path)
    result = run_python("-c", GUARD_PROBE, SCRIPT_DIR, path)
    return _clean_refusal(result, "simulated failure", "a failing analysis")


def _identity_placement_failures(path: str) -> list[str]:
    doc = FreeCAD.openDocument(path)
    try:
        placed = [obj.Name for obj in doc.Objects if not obj.Placement.isIdentity()]
    finally:
        FreeCAD.closeDocument(doc.Name)
    return ["the written object %s carries a placement" % name for name in placed]


def case_exact_solid_variants(scratch: str) -> list[str]:
    """--solid copes with what CAD systems really write: a placement kept in a BREP, split faces, a loose
    tolerance, a coarse mesh.  An empty mesh is refused."""
    name = "exact_solid_variants"
    pocket, plain_box = source_blind_pocket(), Part.makeBox(30.0, 20.0, 8.0)
    coarse = Part.makeCylinder(10.0, 5.0)
    placed, loose = pocket.copy(), pocket.copy()
    placed.translate(V(10.0, 20.0, 30.0))
    loose.fixTolerance(1e-5)
    normal = _with_tolerance(pocket, 1e-3)
    split = Part.makeBox(15.0, 20.0, 8.0).fuse(Part.makeBox(15.0, 20.0, 8.0, V(15.0, 0.0, 0.0)))
    documents = {"pocket": os.path.join(scratch, name + "_pocket_in.FCStd")}
    documents["box"] = os.path.join(scratch, name + "_box_in.FCStd")
    documents["coarse"] = os.path.join(scratch, name + "_coarse_in.FCStd")
    write_mesh_document(pocket, documents["pocket"])
    write_mesh_document(plain_box, documents["box"])
    write_mesh_document(_polygon_prism(COARSE_SEGMENTS), documents["coarse"])
    trials = (
        ("placed_brep", "pocket", placed.exportBrep, "brp", pocket, BLIND_POCKET_FACES),
        ("loose_tolerance", "pocket", loose.exportBrep, "brp", pocket, BLIND_POCKET_FACES),
        ("tolerance_1e-3", "pocket", normal.exportBrep, "brp", pocket, BLIND_POCKET_FACES),
        ("split_faces", "box", split.exportStep, "step", plain_box, 6),
        ("coarse_mesh", "coarse", coarse.exportStep, "step", coarse, 3),
    )
    failures: list[str] = []
    outputs: dict[str, str] = {}
    for tag, key, writer, extension, expected, faces in trials:
        exact = os.path.join(scratch, "%s_%s.%s" % (name, tag, extension))
        writer(exact)
        target = os.path.join(scratch, "%s_%s_out.FCStd" % (name, tag))
        result = run_python(DRIVER, documents[key], target, "--solid", exact)
        outputs[tag] = result.stdout
        if result.returncode != 0:
            failures.append("%s: exit code %d\n%s" % (tag, result.returncode, result.stdout[-900:]))
            continue
        checked = check_rebuilt(target, expected, faces, 1) + _identity_placement_failures(target)
        failures.extend("%s: %s" % (tag, failure) for failure in checked)
    if "已合并 4 个" not in outputs["split_faces"]:
        failures.append(
            "split_faces: the four redundant faces were not reported as merged:\n%s" % outputs["split_faces"][-500:]
        )
    if "形状公差 1.0e-03" not in outputs["tolerance_1e-3"]:
        failures.append("the tolerance of the swapped-in solid is not reported:\n%s" % outputs["tolerance_1e-3"][-400:])
    failures.extend(_too_fine_to_matter(documents["coarse"], coarse))
    empty = os.path.join(scratch, name + "_empty_in.FCStd")
    write_raw_mesh_document([], empty)
    result = run_python(DRIVER, empty, os.path.join(scratch, name + "_empty_out.FCStd"), "--solid", exact)
    failures.extend(_clean_refusal(result, "网格是空的", "empty mesh"))
    return failures


def _thumbnail_framing_failures(solid: Any, tag: str) -> list[str]:
    camera = cf_thumbnail.thumbnail_camera(solid)
    view = cf_thumbnail.View(camera)
    b = solid.BoundBox
    corners = [(x, y, z) for x in (b.XMin, b.XMax) for y in (b.YMin, b.YMax) for z in (b.ZMin, b.ZMax)]
    xy, _ = view.project(corners)
    side = cf_thumbnail.SIZE * cf_thumbnail.SCALE
    if not ((xy >= 0.0).all() and (xy <= side).all()):
        return ["%s: a corner of the solid falls outside the thumbnail" % tag]
    if float((xy.max(axis=0) - xy.min(axis=0)).max()) < THUMBNAIL_FILL * side:
        return ["%s: the solid does not fill the thumbnail" % tag]
    if view.up[2] < 0.5:
        return ["%s: the thumbnail does not look down on the part" % tag]
    return []


def case_thumbnail_framed(scratch: str) -> list[str]:
    """The thumbnail shows the whole solid, wherever it lies, seen from FreeCAD's default view direction."""
    far_away = source_plate()
    far_away.translate(V(400.0, -300.0, 0.0))
    failures = _thumbnail_framing_failures(source_flange(), "flange")
    failures.extend(_thumbnail_framing_failures(far_away, "plate away from the origin"))
    out = os.path.join(scratch, "thumbnail.png")
    cf_thumbnail.render_thumbnail(source_flange(), out)
    with Image.open(out) as image:
        if image.size != (cf_thumbnail.SIZE, cf_thumbnail.SIZE):
            failures.append("thumbnail is %s instead of %s" % (image.size, (cf_thumbnail.SIZE,) * 2))
        if image.convert("L").getextrema()[1] == 0:
            failures.append("the thumbnail is blank")
    return failures


GUI_XML_TEMPLATE = """<?xml version='1.0' encoding='utf-8'?>
<Document SchemaVersion="1" HasExpansion="1">
    <Expand />
    <ViewProviderData Count="2">
        <ViewProvider name="part" expanded="0" treeRank="1">
            <Properties Count="1">
                <Property name="Visibility" type="App::PropertyBool" status="1">
                    <Bool value="true"/>
                </Property>
            </Properties>
        </ViewProvider>
        <ViewProvider name="unrelated_box" expanded="0" treeRank="2">
            <Properties Count="1">
                <Property name="Visibility" type="App::PropertyBool" status="1">
                    <Bool value="false"/>
                </Property>
            </Properties>
        </ViewProvider>
    </ViewProviderData>
    <Camera settings="{camera}"/>
</Document>
"""

CAMERA = (  # a saved 3D view, as FreeCAD writes it into GuiDocument.xml
    "OrthographicCamera {{&#10;"
    "  position 126.07896 149.63182 -21.729733&#10;"
    "  orientation -0.95963144 0.25287947 0.12312392  2.4838095&#10;"
    "  height 64.132675&#10;&#10;}}&#10;"
)


def inject_gui_data(path: str) -> None:
    """Give a headless-made document a GuiDocument.xml, the way a save from the GUI would."""
    with zipfile.ZipFile(path) as source:
        entries = [(info.filename, source.read(info.filename)) for info in source.infolist()]
    gui_xml = GUI_XML_TEMPLATE.replace("{camera}", CAMERA).encode("utf-8")
    entries.append(("GuiDocument.xml", gui_xml))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
        for name, data in entries:
            target.writestr(name, data)


def case_gui_data_kept(scratch: str) -> list[str]:
    """View settings of an unrelated object survive; those of the mesh-made objects are dropped."""
    name = "gui_data_kept"
    src = os.path.join(scratch, name + "_in.FCStd")
    dst = os.path.join(scratch, name + "_out.FCStd")
    source = source_flange()
    write_mesh_document(source, src, extra_box=True)
    inject_gui_data(src)
    result = run_driver(src, dst)
    if result.returncode != 0:
        return ["exit code %d\n%s" % (result.returncode, result.stdout[-1200:])]
    with zipfile.ZipFile(dst) as archive:
        gui = ElementTree.fromstring(archive.read("GuiDocument.xml"))
        data = gui.find("ViewProviderData")
        providers = [p.get("name") for p in data.findall("ViewProvider")]
        box_visible = data.find("ViewProvider[@name='unrelated_box']/Properties/Property/Bool").get("value")
        has_thumbnail = "thumbnails/Thumbnail.png" in archive.namelist()
    failures = check_rebuilt(dst, source, FLANGE_FACES, 2)
    if providers != ["unrelated_box"]:
        failures.append("view providers: %s" % providers)
    if box_visible != "false":
        failures.append("unrelated box visibility is %s" % box_visible)
    if not has_thumbnail:
        failures.append("no thumbnail in the output although the document has a solid")
    return failures


def write_feature_document(shape: Any, path: str) -> None:
    """A document holding one Part::Feature with the shape exactly as given."""
    doc = FreeCAD.newDocument("selftest")
    doc.addObject("Part::Feature", "solid").Shape = shape
    doc.recompute()  # leaves the object Up-to-date, as the tools do
    doc.saveAs(path)
    FreeCAD.closeDocument(doc.Name)


def _as_delivered(path: str, **overrides: Any) -> dict[str, Any]:
    """What validate_file would have to find if the file were a correct output, read from the file itself."""
    doc = FreeCAD.openDocument(path)
    try:
        target = next(o for o in doc.Objects if o.isDerivedFrom("Part::Feature"))
        expected: dict[str, Any] = {
            "objects": [o.Name for o in doc.Objects],
            "target": target.Name,
            "label": target.Label,
            "faces": len(target.Shape.Faces),
            "volume": target.Shape.Volume,
            "gui": False,
            "providers": [],
            "thumbnail": False,
        }
    finally:
        FreeCAD.closeDocument(doc.Name)
    expected.update(overrides)
    return expected


def _complaints(path: str, **overrides: Any) -> list[str]:
    return cf_validate.validate_file(path, _as_delivered(path, **overrides))[0]


def _expect_rejection(failures: list[str], path: str, what: str, needle: str, **overrides: Any) -> None:
    found = _complaints(path, **overrides)
    if needle not in " ".join(found):
        failures.append("%s is not rejected with %r: %s" % (what, needle, found))


def case_validator_rejects_solids(scratch: str) -> list[str]:
    """Acceptance rejects solids that are not clean, and expectations that the file does not meet."""
    failures: list[str] = []
    plain = os.path.join(scratch, "validator_box.FCStd")
    write_feature_document(Part.makeBox(10.0, 10.0, 10.0), plain)
    if _complaints(plain):
        failures.append("a plain box is rejected: %s" % _complaints(plain))
    for what, overrides, needle in (
        ("another face count", {"faces": 7}, "face count is 6, expected 7"),
        ("another label", {"label": "renamed"}, "label is"),
        ("another volume", {"volume": 2000.0}, "volume differs"),
        ("a tighter tolerance", {"max_tolerance": 1e-9}, "shape tolerance is"),
        ("a missing object", {"target": "nowhere"}, "is missing"),
        ("interface data that is not there", {"gui": True}, "GuiDocument.xml is missing"),
    ):
        _expect_rejection(failures, plain, what, needle, **overrides)
    two = Part.makeCompound([Part.makeBox(5.0, 5.0, 5.0), Part.makeBox(5.0, 5.0, 5.0, V(6.0, 0.0, 0.0))])
    # the fuse leaves the shared faces split; Solids[0] is the solid itself, without the compound around it
    split = Part.makeBox(5.0, 10.0, 10.0).fuse(Part.makeBox(5.0, 10.0, 10.0, V(5.0, 0.0, 0.0))).Solids[0]
    loose = Part.makeBox(10.0, 10.0, 10.0)
    loose.fixTolerance(1e-5)
    for what, shape, needle in (
        ("a sphere", Part.makeSphere(5.0), "non-analytic surfaces"),
        ("a shell", Part.makeBox(10.0, 10.0, 10.0).Shells[0], "not a single solid"),
        ("two solids", two, "not a single solid"),
        ("a split face", split, "refine could still merge faces"),
        ("a loose tolerance", loose, "shape tolerance is"),
    ):
        path = os.path.join(scratch, "validator_%s.FCStd" % what.split(" ", 1)[1])
        write_feature_document(shape, path)
        _expect_rejection(failures, path, what, needle)
        if what == "a loose tolerance" and _complaints(path, max_tolerance=1e-5):
            failures.append("a loose tolerance is rejected although the expectation names it")
    return failures


def _rewrite_zip(path: str, edit: Callable[[str, bytes], bytes]) -> None:
    """Rewrite a zip, passing the name and data of every member through `edit`."""
    with zipfile.ZipFile(path) as source:
        entries = [(info.filename, edit(info.filename, source.read(info.filename))) for info in source.infolist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as target:
        for name, data in entries:
            target.writestr(name, data)


def _without_camera(name: str, data: bytes) -> bytes:
    """Rewrite rule for _rewrite_zip: drops the camera from GuiDocument.xml, leaves every other member alone."""
    if name != "GuiDocument.xml":
        return data
    return re.sub(rb"<Camera settings=[^>]*/>", b"", data)


def case_validator_rejects_archives(scratch: str) -> list[str]:
    """Acceptance rejects a damaged zip, a file that still holds a mesh, and lost view settings."""
    failures: list[str] = []
    view = os.path.join(scratch, "validator_view.FCStd")
    write_feature_document(Part.makeBox(10.0, 10.0, 10.0), view)
    inject_gui_data(view)
    settings = {"gui": True, "providers": ["part", "unrelated_box"], "thumbnail": True}
    if _complaints(view, **settings) != ["thumbnail is missing"]:
        failures.append("the view without a thumbnail: %s" % _complaints(view, **settings))
    no_camera = os.path.join(scratch, "validator_no_camera.FCStd")
    shutil.copyfile(view, no_camera)
    _rewrite_zip(no_camera, _without_camera)
    found = _complaints(no_camera, **settings)
    if "camera settings were not kept" not in found or len(found) != 2:
        failures.append("the view without its camera: %s" % found)
    _rewrite_zip(view, lambda name, data: data)  # stored uncompressed, so that a byte can be damaged below
    with open(view, "rb") as fh:
        blob = fh.read()
    damaged = blob.replace(b'<Objects Count="', b'<Objects Dount="', 1)
    if damaged == blob:
        failures.append("the stored Document.xml could not be located for the damage test")
    with open(view, "wb") as fh:
        fh.write(damaged)
    found = cf_validate.validate_file(view, _as_delivered(no_camera, **settings))[0]
    if found != ["zip integrity: corrupt entry Document.xml"]:
        failures.append("a damaged zip entry: %s" % found)
    with_mesh = os.path.join(scratch, "validator_mesh.FCStd")
    write_feature_document(Part.makeBox(10.0, 10.0, 10.0), with_mesh)
    doc = FreeCAD.openDocument(with_mesh)
    doc.addObject("Mesh::Feature", "part")
    doc.save()
    FreeCAD.closeDocument(doc.Name)
    _expect_rejection(failures, with_mesh, "a document with a mesh", "a mesh object is still in the file")
    _expect_rejection(failures, with_mesh, "a document with a mesh", "a mesh object is still in the document")
    return failures


@contextmanager
def _environment(**values: str | None) -> Iterator[None]:
    """Set environment variables for a block (None removes one) and restore what they were before."""
    saved = {name: os.environ.get(name) for name in values}
    for name, value in values.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def case_bootstrap_env_override(scratch: str) -> list[str]:
    """FREECAD_BIN names the directory holding the FreeCAD module: used when right, reported when wrong."""
    good = os.path.join(scratch, "freecad_with_module")
    bad = os.path.join(scratch, "freecad_without_module")
    os.makedirs(good)
    os.makedirs(bad)
    open(os.path.join(good, "FreeCAD.pyd"), "w").close()
    failures: list[str] = []
    saved_path = list(sys.path)
    try:
        with _environment(FREECAD_BIN=good):
            if cf_bootstrap.freecad_dirs() != [good]:
                failures.append("FREECAD_BIN was not used: %s" % cf_bootstrap.freecad_dirs())
            cf_bootstrap.add_freecad_to_path()
            if sys.path[0] != good:
                failures.append("%s is not the first sys.path entry" % good)
        with _environment(FREECAD_BIN=bad):
            try:
                cf_bootstrap.freecad_dirs()
                failures.append("a directory without the FreeCAD module was accepted")
            except cf_bootstrap.BootstrapError as exc:
                if cf_bootstrap.shown(bad) not in str(exc):
                    failures.append("the message does not name the directory: %s" % exc)
    finally:
        sys.path[:] = saved_path
    return failures


def case_bootstrap_search() -> list[str]:
    """Without FREECAD_BIN the FreeCAD that runs this test is found again, and the interpreter is the one in use."""
    expected = os.path.normcase(os.path.dirname(FreeCAD.__file__))
    failures: list[str] = []
    if "FREECAD_BIN" not in os.environ and cf_bootstrap.freecad_dirs() != []:
        failures.append("a running FreeCAD still needs a path entry: %s" % cf_bootstrap.freecad_dirs())
    found = cf_bootstrap.freecad_dirs(ignore_running=True)
    if [os.path.normcase(d) for d in found] != [expected]:
        failures.append("the search found %s, expected [%s]" % (found, expected))
    if os.path.normcase(cf_bootstrap.python_executable()) != os.path.normcase(sys.executable):
        failures.append("interpreter is %s instead of %s" % (cf_bootstrap.python_executable(), sys.executable))
    listed = cf_bootstrap.module_directories_from_installations()
    failures.extend("%s has no FreeCAD module" % d for d in listed if not cf_bootstrap.has_freecad(d))
    return failures


@contextmanager
def _foreign_interpreter(scratch: str, **environment: str | None) -> Iterator[None]:
    """Pretend the running interpreter is another Python that has not imported FreeCAD yet.

    An imported module is found by find_spec() whatever sys.path says, so FreeCAD is taken out of
    sys.modules for the time being; the same module object is put back afterwards.
    """
    module_dir = os.path.normcase(os.path.dirname(FreeCAD.__file__))
    module = sys.modules.pop("FreeCAD")
    saved_path, saved_executable = list(sys.path), sys.executable
    try:
        with _environment(**environment):
            sys.path[:] = [entry for entry in sys.path if os.path.normcase(entry) != module_dir]
            sys.executable = os.path.join(scratch, "some_other_python.exe")
            yield
    finally:
        sys.path[:] = saved_path
        sys.executable = saved_executable
        sys.modules["FreeCAD"] = module


@contextmanager
def _no_freecad_in_sight(installations: list[str]) -> Iterator[None]:
    """Hide the ways this machine leads to FreeCAD; the usual installation places report `installations` instead.

    Importing FreeCAD put its own bin folder on PATH, so the executable lookup is silenced as well.
    """
    saved_which = cf_bootstrap.shutil.which
    saved_installs = cf_bootstrap.module_directories_from_installations
    try:
        cf_bootstrap.shutil.which = lambda name: None
        cf_bootstrap.module_directories_from_installations = lambda: list(installations)
        yield
    finally:
        cf_bootstrap.shutil.which = saved_which
        cf_bootstrap.module_directories_from_installations = saved_installs


def case_bootstrap_foreign_interpreter(scratch: str) -> list[str]:
    """A Python that cannot import FreeCAD by itself is pointed to the Python bundled with FreeCAD.

    add_freecad_to_path() has just put a FreeCAD directory on sys.path, which makes the module look
    importable; the running interpreter must not be taken for the right one because of that.
    """
    fake_bin = os.path.join(scratch, "another_freecad", "bin")
    os.makedirs(fake_bin)
    for name in ("FreeCAD.pyd", "python.exe"):
        open(os.path.join(fake_bin, name), "w").close()
    with _foreign_interpreter(scratch, FREECAD_BIN=None), _no_freecad_in_sight([fake_bin]):
        cf_bootstrap.add_freecad_to_path()
        named = os.path.normcase(cf_bootstrap.python_executable())
    expected = os.path.normcase(os.path.join(fake_bin, "python.exe"))
    return [] if named == expected else ["interpreter is %s, expected the bundled %s" % (named, expected)]


def case_bootstrap_not_found() -> list[str]:
    """When nothing leads to FreeCAD, the error tells how to proceed instead of ending in an ImportError."""
    scratch = tempfile.mkdtemp(prefix="cleanfaces_no_freecad_")
    err = io.StringIO()
    message, code = "", 0
    try:
        with _foreign_interpreter(scratch, FREECAD_BIN=None), _no_freecad_in_sight([]), redirect_stderr(err):
            try:
                cf_bootstrap.freecad_dirs()
            except cf_bootstrap.BootstrapError as exc:
                code, message = cf_bootstrap.failure(exc), str(exc)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    failures: list[str] = []
    if "找不到 FreeCAD" not in message or "FREECAD_BIN" not in message:
        failures.append("the not-found message does not tell how to proceed: %r" % message)
    if code != 1 or message not in err.getvalue():
        failures.append("failure() returned %d and wrote %r" % (code, err.getvalue()[-200:]))
    return failures


def case_find_freecad_cli(scratch: str) -> list[str]:
    """find_freecad.py names an interpreter that works, checks it, and fails clearly when FREECAD_BIN is wrong."""
    script = os.path.join(SCRIPT_DIR, "find_freecad.py")
    nowhere = os.path.join(scratch, "no_freecad_here")
    os.makedirs(nowhere)
    failures: list[str] = []

    def run(*args: str, **environment: str) -> subprocess.CompletedProcess:
        with _environment(**environment):
            return run_python(script, *args)

    python = run("--python")
    if python.returncode != 0 or not os.path.isfile(python.stdout.strip()):
        failures.append("--python: exit %d, %r %r" % (python.returncode, python.stdout, python.stderr[-300:]))
    module = run("--bin")
    if module.returncode != 0 or not cf_bootstrap.has_freecad(module.stdout.strip()):
        failures.append("--bin: exit %d, %r %r" % (module.returncode, module.stdout, module.stderr[-300:]))
    checked = run("--check")
    report = checked.stdout.lower()
    if checked.returncode != 0 or not all(word in report for word in ("freecad", "numpy", "pillow")):
        failures.append("--check: exit %d\n%s%s" % (checked.returncode, checked.stdout[-300:], checked.stderr[-300:]))
    plain = run_python(script, "--check", utf8=False)
    tail = (plain.stdout + plain.stderr)[-300:]
    if plain.returncode != 0 or "检查通过" not in plain.stdout:
        failures.append("--check without -X utf8: exit %d\n%s" % (plain.returncode, tail))
    lost = run("--python", FREECAD_BIN=nowhere)
    if lost.returncode != 2 or "FREECAD_BIN" not in lost.stderr:
        failures.append("wrong FREECAD_BIN: exit %d, %r" % (lost.returncode, lost.stderr[-300:]))
    return failures


SAMPLES = (  # (sample, diagnose exit code, text of its verdict)
    ("flange", 0, "适用："),
    ("blind_pocket", 2, "不适用自动重建"),
    ("notched_hole", 2, "不适用自动重建"),
    ("side_groove", 2, "不适用自动重建"),
    ("boss_plate", 2, "不适用自动重建"),
)


def _exact_solid_failures(scratch: str, maker: str) -> list[str]:
    """--step writes the sample's exact solid next to it and overwrites neither file."""
    exact = os.path.join(scratch, "pocket_with_step.step")
    sample = os.path.join(scratch, "pocket_with_step.FCStd")
    made = run_python(maker, sample, "blind_pocket", "--step", exact)
    if made.returncode != 0 or not (os.path.isfile(sample) and os.path.isfile(exact)):
        return ["--step: make_sample exit %d\n%s" % (made.returncode, (made.stdout + made.stderr)[-400:])]
    again = run_python(maker, os.path.join(scratch, "another.FCStd"), "blind_pocket", "--step", exact)
    if again.returncode != 2:
        return ["--step: an existing STEP was overwritten"]
    shape = Part.read(exact)
    volume = source_blind_pocket().Volume
    if len(shape.Solids) != 1 or abs(shape.Volume - volume) > 1e-6 * volume:
        return [
            "--step: the STEP holds %d solids, volume %.6f instead of %.6f"
            % (len(shape.Solids), shape.Volume, volume)
        ]
    return []


def case_sample_documents(scratch: str) -> list[str]:
    """make_sample.py writes documents the tools handle, and --step the exact solid of a sample."""
    maker = os.path.join(SCRIPT_DIR, "make_sample.py")
    failures: list[str] = []
    for kind, expected_code, needle in SAMPLES:
        sample = os.path.join(scratch, "sample_%s.FCStd" % kind)
        made = run_python(maker, sample, kind)
        if made.returncode != 0 or not os.path.isfile(sample):
            failures.append("%s: make_sample exit %d\n%s" % (kind, made.returncode, (made.stdout + made.stderr)[-400:]))
            continue
        if run_python(maker, sample, kind).returncode != 2:
            failures.append("%s: an existing sample was overwritten" % kind)
        checked = run_diagnose(sample)
        outcome = "exit %d, expected %d with %r" % (checked.returncode, expected_code, needle)
        if checked.returncode != expected_code or needle not in checked.stdout:
            failures.append("%s: diagnose %s" % (kind, outcome))
    failures.extend(_exact_solid_failures(scratch, maker))
    return failures


def start_up_cases(scratch: str) -> list[Case]:
    """Finding FreeCAD, the command line of find_freecad.py and the bundled samples."""
    return [
        ("bootstrap_env_override", lambda: case_bootstrap_env_override(scratch)),
        ("bootstrap_search", lambda: case_bootstrap_search()),
        ("bootstrap_foreign_interpreter", lambda: case_bootstrap_foreign_interpreter(scratch)),
        ("bootstrap_not_found", lambda: case_bootstrap_not_found()),
        ("find_freecad_cli", lambda: case_find_freecad_cli(scratch)),
        ("sample_documents", lambda: case_sample_documents(scratch)),
    ]


def rebuild_cases(scratch: str) -> list[Case]:
    """The rebuild on documents it must manage or refuse, and on the objects around the solid."""
    return [
        ("plate_mixed_holes", lambda: case_ok("plate_mixed_holes", scratch, source_plate(), PLATE_FACES)),
        ("flange_countersunk", lambda: case_ok("flange_countersunk", scratch, source_flange(), FLANGE_FACES)),
        ("rounded_plate", lambda: case_rounded_plate(scratch)),
        (
            "mesh_only_document",
            lambda: case_ok("mesh_only_document", scratch, source_plate(), PLATE_FACES, with_solid=False),
        ),
        (
            "unrelated_object_kept",
            lambda: case_ok("unrelated_object_kept", scratch, source_flange(), FLANGE_FACES, extra_box=True),
        ),
        (
            "blind_pocket_refused",
            lambda: case_refused("blind_pocket", scratch, _blind_pocket_input, "只跨越"),
        ),
        ("sphere_refused", lambda: case_refused("sphere", scratch, _sphere_input, "无法处理")),
        ("many_levels", lambda: case_many_levels(scratch)),
        ("grid_midpoint", lambda: case_grid_midpoint(scratch)),
        ("collapsed_piece", lambda: case_collapsed_piece(scratch)),
        ("polygon_transition", lambda: case_polygon_transition(scratch)),
        ("verifier_rejects_error", lambda: case_verifier_rejects(scratch)),
        ("no_mesh_refused", lambda: case_refused("no_mesh", scratch, write_native_document, "网格对象")),
        ("gui_data_kept", lambda: case_gui_data_kept(scratch)),
        ("validator_rejects_solids", lambda: case_validator_rejects_solids(scratch)),
        ("validator_rejects_archives", lambda: case_validator_rejects_archives(scratch)),
        ("dependent_recomputed", lambda: case_dependent_recomputed(scratch)),
        (
            "face_reference_refused",
            lambda: case_refused("face_reference", scratch, write_document_with_face_reference, "faces or edges"),
        ),
    ]


def verdict_cases(scratch: str) -> list[Case]:
    """What diagnose.py says about a mesh, --solid, and the thumbnail."""
    return [
        ("diagnose_refuses_cleanly", lambda: case_diagnose_refuses_cleanly(scratch)),
        ("diagnose_broken_profile", lambda: case_diagnose_broken_profile(scratch)),
        (
            "notched_profile_refused",
            lambda: case_refused("notched", scratch, _notched_input, "not a closed loop"),
        ),
        ("side_groove_refused", lambda: case_refused("side_groove", scratch, _side_groove_input, "局部凹槽")),
        (
            "boss_plate_refused",
            lambda: case_refused("boss_plate", scratch, _boss_plate_input, "主体之外的凸台"),
        ),
        (
            "empty_mesh_refused",
            lambda: case_refused("empty_mesh", scratch, _empty_mesh_input, "the mesh is empty"),
        ),
        (
            "open_triangle_refused",
            lambda: case_refused("open_triangle", scratch, _open_triangle_input, "no closed profile loop"),
        ),
        (
            "unreadable_refused",
            lambda: case_refused("unreadable", scratch, _unreadable_input, "无法打开输入文件"),
        ),
        ("diagnose_boss_plate", lambda: case_diagnose_boss_plate(scratch)),
        ("diagnose_guard", lambda: case_diagnose_guard(scratch)),
        ("exact_solid_swapped", lambda: case_exact_solid_swapped(scratch)),
        ("exact_solid_refused", lambda: case_exact_solid_refused(scratch)),
        ("exact_solid_variants", lambda: case_exact_solid_variants(scratch)),
        ("thumbnail_framed", lambda: case_thumbnail_framed(scratch)),
    ]


def all_cases(scratch: str) -> list[Case]:
    return start_up_cases(scratch) + rebuild_cases(scratch) + verdict_cases(scratch)


def selected(cases: list[Case], wanted: list[str]) -> list[Case]:
    """The cases named on the command line, in the order of the list; a name that does not exist is reported."""
    unknown = [name for name in wanted if name not in dict(cases)]
    if unknown:
        log.info("没有这个名字的用例: %s。可用的用例: %s" % (", ".join(unknown), ", ".join(dict(cases))))
        return []
    return [case for case in cases if case[0] in wanted] if wanted else cases


def main() -> int:
    argv = sys.argv[1:]
    wanted = [argument for argument in argv if not argument.startswith("-")]
    scratch = tempfile.mkdtemp(prefix="cleanfaces_selftest_")
    cases = selected(all_cases(scratch), wanted)
    if wanted and not cases:
        shutil.rmtree(scratch, ignore_errors=True)
        return 1
    failed = 0
    try:
        for name, run in cases:
            try:
                failures = run()
            except Exception as exc:  # noqa: BLE001 - one broken case must not hide the results of the others
                failures = ["unexpected %s: %s" % (type(exc).__name__, exc)]
            failed += bool(failures)
            log.info("[%s] %s" % ("ok" if not failures else "FAIL", name))
            for failure in failures:
                log.info("    " + failure.replace("\n", "\n    "))
    finally:
        if "--keep" in argv:
            log.info("scratch kept: %s" % scratch)
        else:
            shutil.rmtree(scratch, ignore_errors=True)
    log.info("%d of %d cases passed" % (len(cases) - failed, len(cases)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
