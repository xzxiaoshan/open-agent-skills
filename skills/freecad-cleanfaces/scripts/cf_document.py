# -*- coding: utf-8 -*-
"""Write the rebuilt solid into a copy of a FreeCAD document.

Mesh objects and the Part objects made from them (shape-from-mesh shells,
refine results, converted solids) are removed.  When one of them is already a
solid it is kept as the target, so its name, label and appearance survive; its
shape is swapped for the rebuilt one.  Otherwise a new Part::Feature is added.

FreeCAD saves without its GUI when driven from a script, so GuiDocument.xml
(colours, camera, tree state) is copied over from the original file afterwards
and cut down to the surviving object.
"""
import hashlib
import math
import re
import zipfile
from typing import Any

import FreeCAD

DERIVED_TOL = 1e-4       # a Part object is mesh-made when every vertex sits this close to a mesh point
CELL = 1e-3              # grid size of the mesh point index
NEIGHBOURS = tuple((i, j, k) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1))
PLACEMENT_TOL = 1e-12
CHUNK = 1 << 20


def sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def is_identity(placement: Any) -> bool:
    return placement.Base.Length < PLACEMENT_TOL and abs(abs(placement.Rotation.Q[3]) - 1.0) < PLACEMENT_TOL


def _cell(p: Any) -> tuple[int, int, int]:
    return (math.floor(p.x / CELL), math.floor(p.y / CELL), math.floor(p.z / CELL))


def _index(mesh: Any) -> dict[tuple[int, int, int], list[tuple[float, float, float]]]:
    points, _ = mesh.Topology
    grid: dict[tuple[int, int, int], list[tuple[float, float, float]]] = {}
    for p in points:
        grid.setdefault(_cell(p), []).append((p.x, p.y, p.z))
    return grid


def _near(grid: dict[tuple[int, int, int], list[tuple[float, float, float]]], p: Any) -> bool:
    cell = _cell(p)
    for offset in NEIGHBOURS:
        for q in grid.get((cell[0] + offset[0], cell[1] + offset[1], cell[2] + offset[2]), ()):
            if math.dist(q, (p.x, p.y, p.z)) <= DERIVED_TOL:
                return True
    return False


def is_mesh_derived(shape: Any, mesh: Any) -> bool:
    """True when every vertex of the shape lies on a mesh point, i.e. it was made from that mesh."""
    vertices = shape.Vertexes
    if not vertices or not shape.Faces:
        return False
    grid = _index(mesh)
    return all(_near(grid, v.Point) for v in vertices)


def classify(doc: Any) -> dict[str, list[Any]]:
    """Split the document into mesh objects, Part objects and everything else."""
    result: dict[str, list[Any]] = {"meshes": [], "parts": [], "others": []}
    for obj in doc.Objects:
        if obj.isDerivedFrom("Mesh::Feature"):
            result["meshes"].append(obj)
        elif obj.isDerivedFrom("Part::Feature"):
            result["parts"].append(obj)
        else:
            result["others"].append(obj)
    return result


def open_document(path: str) -> Any:
    """FreeCAD.openDocument, but a file that is not a readable document raises ValueError, not OSError."""
    try:
        return FreeCAD.openDocument(path)
    except Exception as exc:  # noqa: BLE001 - an empty, truncated or non-FCStd file ends in OSError here
        raise ValueError("无法打开输入文件 %s: %s" % (path, exc)) from exc


def check_opens(path: str) -> None:
    """Open and close the document once: an unreadable file is refused by the path the user gave."""
    FreeCAD.closeDocument(open_document(path).Name)


def pick_mesh(doc: Any) -> Any:
    """The one imported mesh of the document."""
    meshes = [o for o in doc.Objects if o.isDerivedFrom("Mesh::Feature")]
    if len(meshes) != 1:
        names = [o.Name for o in meshes]
        raise ValueError("文档里有 %d 个网格对象（需要恰好 1 个）：%s" % (len(meshes), names))
    return meshes[0]


def describe_objects(doc: Any) -> list[str]:
    """Table of name, type, shape kind and face count of every object."""
    lines = ["  %-28s %-16s %-10s %s" % ("对象", "类型", "形状", "面数 / 顶点数")]
    for obj in doc.Objects:
        shape = getattr(obj, "Shape", None)
        if shape is not None and not shape.isNull():
            kind, info = shape.ShapeType, "%d 面 / %d 点" % (len(shape.Faces), len(shape.Vertexes))
        elif obj.isDerivedFrom("Mesh::Feature"):
            kind, info = "Mesh", "%d 三角形" % obj.Mesh.CountFacets
        else:
            kind, info = "-", ""
        lines.append("  %-28s %-16s %-10s %s" % (obj.Name, obj.TypeId, kind, info))
    return lines


def _dependency_order(objects: list[Any]) -> list[Any]:
    """Consumers before providers, so that no link is cut while its user still exists."""
    pending = list(objects)
    ordered: list[Any] = []
    while pending:
        ready = next(o for o in pending if not any(user in pending for user in o.InList))
        pending.remove(ready)
        ordered.append(ready)
    return ordered


SUB_ELEMENT_LINK_TYPES = ("App::PropertyLinkSub", "App::PropertyLinkSubList")


def _sub_element_links(user: Any, target: Any) -> bool:
    """True when one of the user's link properties points at faces or edges of the target."""
    for prop in user.PropertiesList:
        type_id = user.getTypeIdOfProperty(prop)
        if type_id not in SUB_ELEMENT_LINK_TYPES:
            continue
        value = getattr(user, prop)
        items = list(value) if type_id == "App::PropertyLinkSubList" else ([value] if value is not None else [])
        for item in items:
            linked, subs = item[0], item[1] if len(item) > 1 else ()
            if getattr(linked, "Name", None) == target.Name and subs:
                return True
    return False


def _assert_links_survive(removal: list[Any], target: Any) -> list[str]:
    """Refuse what the rebuild would break; return the names of features that are rebuilt on top."""
    outside = {user.Name for obj in removal for user in obj.InList if user not in removal}
    if outside:
        raise ValueError("these objects are built on the ones to remove and are not mesh-made: %s" % sorted(outside))
    dependents: set[str] = set()
    for user in target.InList:
        if user in removal:
            continue
        if _sub_element_links(user, target):
            raise ValueError(
                "%s refers to faces or edges of the faceted solid; such references do not survive the rebuild"
                % user.Name
            )
        dependents.add(user.Name)
    return sorted(dependents)


def _assert_recomputed(doc: Any, states_before: dict[str, list[str]]) -> None:
    """Features that were fine before must still be fine after being rebuilt on the new solid."""
    for obj in doc.Objects:
        before = states_before.get(obj.Name, [])
        was_clean = "Invalid" not in before and "Touched" not in before
        if was_clean and ("Invalid" in obj.State or "Touched" in obj.State):
            raise ValueError("%s could not be rebuilt on the new solid (state %s)" % (obj.Name, obj.State))


def apply_clean_solid(doc: Any, mesh_obj: Any, solid: Any) -> dict[str, Any]:
    """Swap the mesh-made objects of the open document for the rebuilt solid."""
    groups = classify(doc)
    if not is_identity(mesh_obj.Placement):
        raise ValueError("mesh %s has a non-identity placement; not supported" % mesh_obj.Name)
    derived = [o for o in groups["parts"] if is_mesh_derived(o.Shape, mesh_obj.Mesh)]
    solids = [o for o in derived if o.Shape.ShapeType == "Solid"]
    if solids and not is_identity(solids[0].Placement):
        raise ValueError("solid %s has a non-identity placement; not supported" % solids[0].Name)
    if solids:
        target = solids[0]
    else:
        target = doc.addObject("Part::Feature", mesh_obj.Name + "_solid")
        target.Label = mesh_obj.Label + " (Solid)"
        derived.append(target)
    before = {
        "objects": [(o.Name, o.TypeId) for o in doc.Objects],
        "solid_faces": len(solids[0].Shape.Faces) if solids else 0,
        "solid_volume": solids[0].Shape.Volume if solids else 0.0,
    }
    states_before = {o.Name: list(o.State) for o in doc.Objects}
    target.Shape = solid
    removal = [o for o in groups["meshes"] + derived if o is not target]
    dependents = _assert_links_survive(removal, target)
    removed: list[str] = []
    for obj in _dependency_order(removal):
        name = obj.Name
        doc.removeObject(name)
        removed.append(name)
    doc.recompute()
    _assert_recomputed(doc, states_before)
    if "Touched" in target.State:
        target.purgeTouched()
    return {
        "target": target.Name,
        "target_label": target.Label,
        "target_is_new": not solids,
        "removed": removed,
        "dependents": dependents,
        "before": before,
        "after": [(o.Name, o.TypeId) for o in doc.Objects],
    }


def kept_view_provider_block(gui_xml: bytes, name: str) -> bytes | None:
    """The <ViewProvider name="..."> block of one object, or None when it has none."""
    start_tag = ('<ViewProvider name="%s"' % name).encode("utf-8")
    start = gui_xml.find(start_tag)
    if start < 0:
        return None
    if gui_xml.find(start_tag, start + 1) >= 0:
        raise ValueError("duplicate ViewProvider for %r" % name)
    end = gui_xml.find(b"</ViewProvider>", start)
    if end < 0:
        raise ValueError("unterminated ViewProvider for %r" % name)
    end += len(b"</ViewProvider>")
    block = gui_xml[start:end]
    if b"<ViewProvider " in block[len(start_tag) :]:
        raise ValueError("nested ViewProvider element inside %r" % name)
    return block


def rebuild_gui_xml(gui_xml: bytes, kept: list[str]) -> bytes:
    """Keep header and camera of GuiDocument.xml and the ViewProviders of the surviving objects."""
    header_end = gui_xml.find(b"<ViewProviderData")
    data_end = gui_xml.find(b"</ViewProviderData>")
    if header_end < 0 or data_end < 0:
        raise ValueError("GuiDocument.xml has no ViewProviderData element")
    blocks = [block for block in (kept_view_provider_block(gui_xml, name) for name in kept) if block is not None]
    if blocks:
        data = b'<ViewProviderData Count="%d">\n        ' % len(blocks) + b"\n        ".join(blocks) + b"\n    "
    else:
        data = b'<ViewProviderData Count="0">\n    '
    trailer = gui_xml[data_end + len(b"</ViewProviderData>") :]
    return gui_xml[:header_end] + data + b"</ViewProviderData>" + trailer


def referenced_files(gui_xml: bytes, kept: list[str]) -> list[str]:
    """Colour and similar files the kept ViewProviders point at."""
    files: set[str] = set()
    for name in kept:
        block = kept_view_provider_block(gui_xml, name) or b""
        files.update(m.decode("ascii") for m in re.findall(rb'file="([^"]+)"', block))
    return sorted(files)


def add_gui_data(
    original: str, staged: str, final: str, kept: list[str], thumbnail: str | None = None
) -> dict[str, Any]:
    """Rebuild the zip: staged content + GUI data of the kept objects + optional thumbnail."""
    with zipfile.ZipFile(staged) as z_staged:
        entries = [(info.filename, z_staged.read(info.filename)) for info in z_staged.infolist()]
    names = [name for name, _ in entries]
    added: list[str] = []
    providers: list[str] = []
    with zipfile.ZipFile(original) as z_src:
        if "GuiDocument.xml" in z_src.namelist() and "GuiDocument.xml" not in names:
            gui_xml = z_src.read("GuiDocument.xml")
            entries.append(("GuiDocument.xml", rebuild_gui_xml(gui_xml, kept)))
            providers = [name for name in kept if kept_view_provider_block(gui_xml, name) is not None]
            for name in referenced_files(gui_xml, kept):
                if name not in names and name in z_src.namelist():
                    entries.append((name, z_src.read(name)))
    if thumbnail:
        with open(thumbnail, "rb") as fh:
            entries = [(n, d) for n, d in entries if n != "thumbnails/Thumbnail.png"]
            entries.append(("thumbnails/Thumbnail.png", fh.read()))
    with zipfile.ZipFile(final, "w", zipfile.ZIP_DEFLATED) as z_out:
        for name, data in entries:
            z_out.writestr(name, data)
            added.append(name)
    return {"entries": added, "providers": providers}
