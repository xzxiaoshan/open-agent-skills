# -*- coding: utf-8 -*-
"""The tally behind `s2s volumes`: what the features add up to, against what OpenSCAD renders,
judged with the volume limit `verify` gives the STEP later.  It needs OpenSCAD but no CAD kernel,
so a misread .scad or an undeclared epsilon trick shows in seconds instead of at the end of `s2s all`.

Each mesh's volume is set against the features' total:

  own    the default render.  Its polygons are coarse and their chords alone move a volume by
         more than the limit, so it is reported and not judged.
  hi     fine, the .scad as written.
  tiny   fine, with the epsilon constants shrunk: the same part without OpenSCAD's 0.01 mm tricks.

So the tiny mesh meets the features whenever model.py reads the .scad right.  Where it does and
hi does not, the gap is what those tricks move in the default render: it is declared as
ARTEFACT_MM3, and the hint says how much.
"""

from __future__ import annotations

import logging
import math
from typing import Any

from .meshes import HIGH, OWN, TINY
from .volumes import mesh_volume_share

logger = logging.getLogger(__name__)

VOLUME_ABSOLUTE = 0.02  # mm3; a 1440-gon mesh is this far from the exact volume ...
VOLUME_RELATIVE = 2e-6  # ... plus this share of it
CHORD_MARGIN = 1.05  # a point may fall between two facets: one sagitta, and a little

MISREAD = (
    "The tiny mesh lies off the features too: either model.py misreads the .scad (tiny is OpenSCAD's render of "
    "the part without its epsilon tricks) or TINY_OVERRIDES leaves an epsilon constant unshrunk. Compare the "
    "VOLUME lines with the .scad one feature at a time: a cut too large or too small, a feature missing or "
    "described twice."
)
UNDECIDED = (
    "The fine mesh lies off the features. Either model.py misreads the .scad, or the .scad's epsilon tricks move "
    "that much volume in OpenSCAD's default render: declare TINY_OVERRIDES for its epsilon constants in model.py "
    "and run again. The tiny mesh is the same part without them and tells the two apart."
)


def volume_limit(total: float, segments: int, declared_mm3: float = 0.0) -> float:
    """How far a mesh of `segments` polygons per circle may lie from the part's volume: the chords
    of its inscribed polygons (a share of the volume that grows as their number falls), plus what
    the model declares for the epsilon tricks of OpenSCAD's default render."""
    chords = CHORD_MARGIN * mesh_volume_share(segments) * total
    return VOLUME_ABSOLUTE + VOLUME_RELATIVE * total + chords + declared_mm3


def round_up(value: float, digits: int = 2) -> float:
    """`value` rounded up to `digits` significant digits: a number to write into model.py."""
    if value <= 0.0:
        return 0.0
    scale = 10.0 ** (digits - 1 - math.floor(math.log10(value)))
    return math.ceil(value * scale - 1e-9) / scale


def _entry(tag: str, volume: float, total: float, segments: int, declared_mm3: float) -> dict[str, Any]:
    """One mesh against the features' total; the coarse default render is never the judge."""
    judged = tag != OWN
    difference = volume - total
    limit = volume_limit(total, segments, declared_mm3)
    return {
        "openscad": volume,
        "difference": difference,
        "limit": limit,
        "judged": judged,
        "passed": not judged or abs(difference) <= limit,
    }


def _artefact_hint(meshes: dict[str, dict[str, Any]], declared_mm3: dict[str, float]) -> str:
    """The tiny mesh meets the features and hi does not: name what to declare."""
    default = meshes[HIGH]
    excess = abs(default["difference"]) - default["limit"]
    suggestion = float(declared_mm3.get(HIGH, 0.0)) + round_up(excess)
    return (
        f"The tiny mesh lies {meshes[TINY]['difference']:+.6f} mm3 from the features and hi "
        f"{default['difference']:+.6f} mm3: OpenSCAD's default render moves that much volume through its epsilon "
        f'tricks. Declare ARTEFACT_MM3 = {{"hi": {suggestion:g}}} in model.py (the gap beyond the limit, rounded '
        "up), then run `s2s all`."
    )


def _hints(meshes: dict[str, dict[str, Any]], declared_mm3: dict[str, float]) -> list[str]:
    if TINY in meshes:
        return [_artefact_hint(meshes, declared_mm3)] if meshes[TINY]["passed"] else [MISREAD]
    return [UNDECIDED]


def compare(
    total: float, volumes: dict[str, float], segments: dict[str, int], declared_mm3: dict[str, float]
) -> dict[str, Any]:
    """Every mesh's volume (`segments` per circle) against the features' total, and what to do about
    a gap (`hints`)."""
    compared = {
        tag: _entry(tag, volume, total, int(segments.get(tag, 0)), float(declared_mm3.get(tag, 0.0)))
        for tag, volume in volumes.items()
    }
    failed = [tag for tag, entry in compared.items() if not entry["passed"]]
    return {
        "total": total,
        "meshes": compared,
        "failed": failed,
        "hints": _hints(compared, declared_mm3) if failed else [],
        "passed": not failed,
    }


def tail(entry: dict[str, Any]) -> str:
    """What follows the difference on a mesh's line: its limit, or why it has none."""
    if not entry["judged"]:
        return " (reported only: a coarse mesh's chords move a volume by themselves)"
    return f" (limit {entry['limit']:.6f})"


def log_verdict(report: dict[str, Any]) -> None:
    """The hints and the last line of `s2s volumes`: `TALLY PASS`, or `TALLY FAIL` with the meshes."""
    for hint in report["hints"]:
        logger.warning("HINT %s", hint)
    logger.info("TALLY   %s", "PASS" if report["passed"] else "FAIL: " + ", ".join(report["failed"]))
