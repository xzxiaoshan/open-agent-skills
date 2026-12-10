# -*- coding: utf-8 -*-
"""The reference meshes: what OpenSCAD itself renders from the unchanged .scad.

    own   the default render (the model's own $fn), as the OpenSCAD preview shows the part
    hi    every resolution variable raised to HIGH_SEGMENTS per circle: the mesh limit
    tiny  hi with the model's epsilon constants shrunk (only when the model names any):
          the same part without the 0.01 mm artefacts a hull-of-thin-slabs trick leaves

Everything the rebuilt STEP is checked against comes from here, so a wrong reading of the
.scad cannot pass: OpenSCAD is the referee.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

import numpy as np

from . import env, meshlib, scad_values
from .model import DEFAULT_HIGH_SEGMENTS, Model

logger = logging.getLogger(__name__)

OWN, HIGH, TINY = "own", "hi", "tiny"
SIGNIFICANT = 8  # vertices at a height; fewer means a mesh sampling a tilted or curved surface
MANIFOLD_LINE = re.compile(r"Top level object is an? (?:2D|3D) object \((manifold|non-manifold)\)")
BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
# OpenSCAD's resolution variables being set, from a number or from another special variable
RESOLUTION_ASSIGNMENT = re.compile(r"\$(fn|fa|fs)\s*=(?!=)\s*(\$\w+)?")
GENUS_LINE = re.compile(r"Genus:\s+(-?\d+)")


class MeshError(RuntimeError):
    """OpenSCAD did not render a closed solid from the .scad."""


class MeshInfo(NamedTuple):
    tag: str
    file: Path
    segments: int  # segments per circle this mesh was rendered with
    triangles: int
    volume: float
    genus: int | None  # what OpenSCAD itself reported (None when it did not)
    vertices: np.ndarray  # the distinct vertices


def mesh_plan(model: Model) -> dict[str, tuple[int, list[str]]]:
    """tag -> (segments per circle, -D overrides) of every reference mesh."""
    high = int(model.setting("HIGH_SEGMENTS", DEFAULT_HIGH_SEGMENTS))
    raised = [f"{variable}={high}" for variable in model.module.FN_VARIABLES]
    plan = {OWN: (int(model.module.OWN_SEGMENTS), []), HIGH: (high, raised)}
    tiny = dict(model.setting("TINY_OVERRIDES", {}))
    if tiny:
        plan[TINY] = (high, raised + [f"{name}={value}" for name, value in tiny.items()])
    return plan


def unlisted_resolution_variables(source: str, listed: Sequence[str]) -> list[tuple[int, str]]:
    """(line, variable) of every resolution variable the .scad sets that `listed` (the model's
    FN_VARIABLES) does not name, each once.  The fine meshes raise only the listed ones, so any
    other keeps the .scad's own value and that part of those meshes stays coarse."""
    code = BLOCK_COMMENT.sub(lambda match: re.sub(r"[^\n]", " ", match.group()), source)  # line numbers stay
    first_seen: dict[str, int] = {}
    for number, line in enumerate(code.splitlines(), start=1):
        for assignment in RESOLUTION_ASSIGNMENT.finditer(line.split("//", 1)[0]):
            names = (assignment.group(1), (assignment.group(2) or "").lstrip("$"))
            for name in names:
                if name and f"${name}" not in listed:
                    first_seen.setdefault(name, number)
    return [(number, f"${name}") for name, number in sorted(first_seen.items(), key=lambda item: item[1])]


def _read_mesh(tag: str, path: Path, segments: int, log: str) -> MeshInfo:
    if "non-manifold" in log:
        raise MeshError(f"OpenSCAD's {tag} render of the .scad is not a manifold 3D object:\n{log[-1500:]}")
    verdict = MANIFOLD_LINE.search(log)
    if verdict is None:  # another version's wording: the checks go ahead without OpenSCAD's own count
        logger.warning(
            "OpenSCAD's manifold summary line was not found in the log of the %s render: the mesh is "
            "checked as it is, and its number of through holes is not compared",
            tag,
        )
    triangles = meshlib.load_stl(path)
    if not len(triangles):
        raise MeshError(f"OpenSCAD wrote an empty {tag} mesh")
    vertices, _ = meshlib.unique_vertices(triangles)
    genus = GENUS_LINE.search(log)
    return MeshInfo(
        tag,
        path,
        segments,
        len(triangles),
        meshlib.mesh_volume(triangles),
        int(genus.group(1)) if genus else None,
        vertices,
    )


def _render_failure(openscad: Path, source: Path, overrides: list[str], work: Path, tag: str, name: str) -> MeshError:
    """Why OpenSCAD did not render.  It types its messages to a console, where no script sees
    them, but it also writes them into an .echo file: so the same run is made once more with
    that output to get its own words (an assert's message, file and line)."""
    echo = work / f"{tag}.echo"
    env.run([openscad, "-o", echo, *overrides, source], cwd=work)
    said = echo.read_text(encoding="utf-8", errors="replace") if echo.is_file() else ""
    errors, _ = scad_values.complaints(said)
    if errors:
        echo.unlink(missing_ok=True)
        return MeshError(f"OpenSCAD could not render {name} (mesh '{tag}'):\n" + "\n".join(errors))
    return MeshError(
        f"OpenSCAD could not render {name} (mesh '{tag}') and passed on no explanation.  Read its "
        f'messages yourself:  "{openscad}" -o "{echo}" "-D" ... "{source}"'
    )


def export_meshes(model: Model) -> dict[str, MeshInfo]:
    """Render every reference mesh with OpenSCAD (earlier ones are replaced)."""
    work = model.work
    for stale in (work / f"{tag}{suffix}" for tag in (OWN, HIGH, TINY) for suffix in (".stl", ".log")):
        stale.unlink(missing_ok=True)  # only this command's own files: the build's stay
    source = work / "source.scad"
    source.write_bytes(model.source.read_bytes())
    openscad = env.find_openscad()
    meshes: dict[str, MeshInfo] = {}
    for tag, (segments, overrides) in mesh_plan(model).items():
        target = work / f"{tag}.stl"
        arguments = [piece for override in overrides for piece in ("-D", override)]
        completed = env.run([openscad, "-o", target, *arguments, source], cwd=work)
        work.joinpath(f"{tag}.log").write_text(completed.output, encoding="utf-8")
        if completed.returncode != 0 or not target.is_file():
            raise _render_failure(openscad, source, arguments, work, tag, model.name)
        meshes[tag] = _read_mesh(tag, target, segments, completed.output)
    return meshes


def describe(mesh: MeshInfo) -> str:
    return (
        f"{mesh.tag}: {mesh.triangles} triangles, {mesh.segments} segments per circle, "
        f"volume {mesh.volume:.6f} mm3, genus {mesh.genus}"
    )


def z_level_counts(mesh: MeshInfo) -> tuple[list[tuple[float, int]], list[tuple[float, int]]]:
    """((height, vertices there), ...) twice: the heights where many vertices lie, which is where
    the part's features start and end, and the heights where only a few lie, which is a mesh's
    way of approximating a tilted or curved surface."""
    levels, counts = np.unique(np.round(mesh.vertices[:, 2], 6), return_counts=True)
    pairs = [(float(level), int(count)) for level, count in zip(levels, counts, strict=True)]
    return [pair for pair in pairs if pair[1] >= SIGNIFICANT], [pair for pair in pairs if pair[1] < SIGNIFICANT]
