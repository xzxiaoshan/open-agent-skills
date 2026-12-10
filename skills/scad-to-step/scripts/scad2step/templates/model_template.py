# -*- coding: utf-8 -*-
"""__NAME__: rebuilt from source.scad for scad-to-step.

This file tells the kernel what the part is made of.  Fill in the three functions; the
examples in scripts/examples/ show complete ones.  Run `s2s dump` first: it prints every
value OpenSCAD computes, and `values` below is exactly that dictionary.
"""

from __future__ import annotations

from typing import Any

from scad2step import features as ft
from scad2step import outlines as ol

NAME = "__NAME__"  # the STEP's product name and file name (ASCII letters, digits, - _ .)
FN_VARIABLES = ["$fn"]  # every resolution variable the .scad uses, e.g. ["$fn", "$FN_OUTLINE"]
OWN_SEGMENTS = 96  # segments of the coarsest circle in the default render (its $fn)
HIGH_SEGMENTS = 1440  # segments per circle for the reference meshes (keep unless very slow)

# Only when the .scad hides epsilon constants behind hull() tricks, and the check against
# OpenSCAD's default render then shows 0.01 mm steps (see references/how-it-works.md):
# TINY_OVERRIDES = {"_EPS": 1e-5, "_DOT": 2e-5}
# ARTEFACT_MM = {"own": 0.011, "hi": 0.011}     # how far the default render may sit off
# ARTEFACT_MM3 = {"own": 1.0, "hi": 0.3}        # how much volume those steps may move


def crosscheck(values: dict[str, Any]) -> dict[str, float]:
    """Re-derive the derived values from the raw ones with the .scad's own formulas and return
    {name: |OpenSCAD's value - recomputed|}.  It guards the reading of both the dump and the
    .scad; an empty dict means nothing is derived."""
    return {}


def additive(values: dict[str, Any]) -> list[ft.Feature]:
    """What the part is made of, bottom up (plate, bosses, ...)."""
    raise NotImplementedError("describe the solid: e.g. ft.Prism(lambda inset: ..., 0.0, values['thickness'])")


def subtractive(values: dict[str, Any]) -> list[ft.Feature]:
    """What is cut out of it (holes, pockets, ...)."""
    raise NotImplementedError("describe the cuts: e.g. ft.countersunk_hole(...)")
