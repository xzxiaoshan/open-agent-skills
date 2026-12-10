# -*- coding: utf-8 -*-
"""Acceptance checks for the cleaned FCStd file, run on the file that will be delivered."""
import io
import re
import zipfile
from typing import Any
from xml.etree import ElementTree

import FreeCAD
from PIL import Image

from cf_solid import ALLOWED_SURFACES, surface_kinds

MAX_SHAPE_TOLERANCE = 1e-6
VOLUME_TOL = 1e-6        # relative: the shape in the file must be the one that was verified
# a solid taken from a file keeps its own, looser tolerance: expected["max_tolerance"] then names it
THUMBNAIL_SIZE = (256, 256)

Expected = dict[str, Any]


def _object_names(document_xml: bytes) -> list[tuple[str, str]]:
    objects = ElementTree.fromstring(document_xml).find("Objects").findall("Object")
    return [(o.get("type", ""), o.get("name", "")) for o in objects]


def archive_checks(path: str, expected: Expected) -> tuple[list[str], list[str]]:
    """Structural checks on the zip itself -> (failures, notes)."""
    failures: list[str] = []
    notes: list[str] = []
    with zipfile.ZipFile(path) as archive:
        corrupt = archive.testzip()
        if corrupt is not None:  # reading a damaged entry only raises, so stop at the first one
            return ["zip integrity: corrupt entry %s" % corrupt], notes
        names = archive.namelist()
        document_xml = archive.read("Document.xml")
        objects = _object_names(document_xml)
        if [name for _, name in objects] != expected["objects"]:
            failures.append("objects in file %s differ from expected %s" % (objects, expected["objects"]))
        if any(type_.startswith("Mesh::") for type_, _ in objects):
            failures.append("a mesh object is still in the file")
        shape_files = [f.decode() for f in re.findall(rb'file="([^"]+)"', document_xml)]
        missing = [name for name in shape_files if name not in names]
        if missing:
            failures.append("files referenced by Document.xml are missing: %s" % missing)
        if expected["gui"]:
            failures.extend(_gui_checks(archive, names, expected["providers"]))
        else:
            notes.append("no GuiDocument.xml (the source file had none)")
        if expected["thumbnail"]:
            failures.extend(_thumbnail_checks(archive, names))
    return failures, notes


def _thumbnail_checks(archive: zipfile.ZipFile, names: list[str]) -> list[str]:
    if "thumbnails/Thumbnail.png" not in names:
        return ["thumbnail is missing"]
    image = Image.open(io.BytesIO(archive.read("thumbnails/Thumbnail.png")))
    return [] if image.size == THUMBNAIL_SIZE else ["thumbnail is not %dx%d" % THUMBNAIL_SIZE]


def _gui_checks(archive: zipfile.ZipFile, names: list[str], expected_providers: list[str]) -> list[str]:
    if "GuiDocument.xml" not in names:
        return ["GuiDocument.xml is missing"]
    failures: list[str] = []
    gui = ElementTree.fromstring(archive.read("GuiDocument.xml"))
    providers = [p.get("name") for p in gui.find("ViewProviderData").findall("ViewProvider")]
    if providers != expected_providers:
        failures.append(
            "GuiDocument.xml lists view providers %s but %s were expected" % (providers, expected_providers)
        )
    refs = sorted({m.decode() for m in re.findall(rb'file="([^"]+)"', archive.read("GuiDocument.xml"))})
    missing = [r for r in refs if r not in names]
    if missing:
        failures.append("files referenced by GuiDocument.xml are missing: %s" % missing)
    if gui.find("Camera") is None:
        failures.append("camera settings were not kept")
    return failures


def _shape_checks(shape: Any, expected: Expected) -> tuple[list[str], dict[str, Any]]:
    """The solid itself: topology, validity, surfaces, and identity with the verified solid."""
    failures: list[str] = []
    kinds = surface_kinds(shape)
    info: dict[str, Any] = {
        "faces": len(shape.Faces),
        "edges": len(shape.Edges),
        "vertexes": len(shape.Vertexes),
        "surface_kinds": kinds,
        "volume": shape.Volume,
        "area": shape.Area,
        "smallest_face": min((f.Area for f in shape.Faces), default=0.0),
        "tolerance": max(shape.getTolerance(1), shape.getTolerance(2), shape.getTolerance(3)),
    }
    if shape.ShapeType != "Solid" or len(shape.Shells) != 1:
        failures.append("target is not a single solid with one shell")
    if not (shape.isValid() and shape.isClosed()):
        failures.append("target shape is not valid and closed")
    try:
        shape.check(True)  # boolean-operation check
    except Exception as exc:  # noqa: BLE001 - report any BOP complaint as a failure
        failures.append("boolean check: %s" % exc)
    if set(kinds) - ALLOWED_SURFACES:
        failures.append("non-analytic surfaces in the solid: %s" % sorted(set(kinds) - ALLOWED_SURFACES))
    if len(shape.Faces) != expected["faces"]:
        failures.append("face count is %d, expected %d" % (len(shape.Faces), expected["faces"]))
    if abs(shape.Volume - expected["volume"]) > VOLUME_TOL * max(abs(expected["volume"]), 1.0):
        failures.append("volume differs from the verified solid")
    if info["tolerance"] > expected.get("max_tolerance", MAX_SHAPE_TOLERANCE):
        failures.append("shape tolerance is %.3e" % info["tolerance"])
    remaining = len(shape.removeSplitter().Faces)
    info["refine_removes_faces"] = remaining != len(shape.Faces)
    if info["refine_removes_faces"]:
        failures.append("refine could still merge faces (%d remain)" % remaining)
    return failures, info


def model_checks(path: str, expected: Expected) -> tuple[list[str], dict[str, Any]]:
    """Open the file with FreeCAD and check document and solid -> (failures, info)."""
    failures: list[str] = []
    info: dict[str, Any] = {}
    doc = FreeCAD.openDocument(path)
    try:
        info["objects"] = [(o.Name, o.TypeId) for o in doc.Objects]
        if [name for name, _ in info["objects"]] != expected["objects"]:
            failures.append("objects differ from expected")
        if any(o.isDerivedFrom("Mesh::Feature") for o in doc.Objects):
            failures.append("a mesh object is still in the document")
        target = doc.getObject(expected["target"])
        if target is None:
            return failures + ["target object %s is missing" % expected["target"]], info
        if target.Label != expected["label"]:
            failures.append("label is %r, expected %r" % (target.Label, expected["label"]))
        if "Up-to-date" not in target.State:
            failures.append("target state is %s" % target.State)
        shape_failures, shape_info = _shape_checks(target.Shape, expected)
    finally:
        FreeCAD.closeDocument(doc.Name)
    info.update(shape_info)
    return failures + shape_failures, info


def validate_file(path: str, expected: Expected) -> tuple[list[str], dict[str, Any]]:
    """Run all checks on the delivered file -> (failures, info)."""
    failures, notes = archive_checks(path, expected)
    if any(failure.startswith("zip integrity") for failure in failures):
        return failures, {"notes": notes}  # FreeCAD cannot open a damaged file either
    model_failures, info = model_checks(path, expected)
    info["notes"] = notes
    return failures + model_failures, info
