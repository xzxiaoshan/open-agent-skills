# -*- coding: utf-8 -*-
"""Features: what a part is made of, described so that both the CAD kernel and the checks can
read them.  A feature knows its cross-section at every height (curves), how much material it
holds (volume) and which side of the boolean it is on.  Pure Python: no CAD kernel here.

`faithful` switches a description from the geometry the designer meant to the one OpenSCAD
really renders (its epsilon tricks start a few chamfers a little late).  Only the level
check against OpenSCAD's meshes asks for the faithful description; the STEP carries the
intended one.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from . import volumes
from .outlines import TINY, Outline, OutlineAt, Point, circle

OVERSHOOT = 0.5  # how far a cutting tool reaches past the material, as OpenSCAD's cutters do


@runtime_checkable
class Feature(Protocol):
    """Anything a part is made of.  A feature of a type the builder knows (Prism, Cylinder,
    Cone, Pocket) gets its solid from the builder; any other class provides `solids()` itself."""

    label: str
    is_additive: bool

    def curves(self, z: float, faithful: bool = False) -> list[Outline]: ...

    def volume(self) -> float: ...


@runtime_checkable
class CustomFeature(Protocol):
    """A feature a model file defines itself: as Feature, plus the solids it adds or cuts."""

    label: str
    is_additive: bool

    def curves(self, z: float, faithful: bool = False) -> list[Outline]: ...

    def volume(self) -> float: ...

    def solids(self) -> list[object]: ...


def _in_span(z: float, z_low: float, z_high: float) -> bool:
    return z_low - TINY <= z <= z_high + TINY


@dataclass(frozen=True)
class Prism:
    """An extruded outline with optional 45 deg chamfers at its bottom and top rims
    (OpenSCAD: linear_extrude, or hull() of thin slabs).  outline_at(inset) is the
    cross-section shrunk into itself by inset, so inset 0 is the wall and the faces at the
    chamfered ends carry the larger insets.  `late` records an OpenSCAD artefact: with its
    hull-of-thin-slabs trick the top cone starts this much above where it was meant to;
    only the faithful description uses it."""

    outline_at: OutlineAt
    z0: float
    z1: float
    chamfer_bottom: float = 0.0
    chamfer_top: float = 0.0
    is_additive: bool = True
    late: float = 0.0
    label: str = "prism"

    def __post_init__(self) -> None:
        if self.z1 - self.z0 <= 0.0:
            raise ValueError(f"{self.label}: z1 must be above z0")
        if max(self.chamfer_bottom, 0.0) + max(self.chamfer_top, 0.0) > self.z1 - self.z0 + TINY:
            raise ValueError(f"{self.label}: the two chamfers overlap")
        if not 0.0 <= self.late < max(self.chamfer_top, TINY):
            raise ValueError(f"{self.label}: late must lie between 0 and the top chamfer")

    def inset(self, z: float, faithful: bool = False) -> float:
        """How far the cross-section is shrunk at height z."""
        inset = self.chamfer_bottom - (z - self.z0)
        if self.chamfer_top > 0.0:
            cone_start = self.z1 - self.chamfer_top + (self.late if faithful else 0.0)
            inset = max(inset, self.chamfer_top * (z - cone_start) / (self.z1 - cone_start))
        return max(0.0, inset)

    def curves(self, z: float, faithful: bool = False) -> list[Outline]:
        return [self.outline_at(self.inset(z, faithful))] if _in_span(z, self.z0, self.z1) else []

    def volume(self) -> float:
        return volumes.raised_volume(self.outline_at, self.z1 - self.z0, self.chamfer_bottom, self.chamfer_top)


@dataclass(frozen=True)
class Cylinder:
    """A round hole (or a round boss) from z0 to z1.  The cutting tool reaches pad_bottom below
    and pad_top above, through material or air, exactly like OpenSCAD's overshooting cutters.
    A tool-only cylinder is such an overshoot by itself and holds no material."""

    centre: Point
    radius: float
    z0: float
    z1: float
    pad_bottom: float = 0.0
    pad_top: float = 0.0
    is_additive: bool = False
    is_tool_only: bool = False
    label: str = "cylinder"

    def curves(self, z: float, faithful: bool = False) -> list[Outline]:
        span = (self.z0 - self.pad_bottom, self.z1 + self.pad_top)
        return [circle(self.centre, self.radius)] if _in_span(z, *span) else []

    def volume(self) -> float:
        return 0.0 if self.is_tool_only else math.pi * self.radius**2 * (self.z1 - self.z0)


@dataclass(frozen=True)
class Cone:
    """A frustum: radius r0 at z0 growing linearly to r1 at z1.  extend_top makes the cutting
    tool carry on with the same slope above z1 (a mouth chamfer keeps opening into the air).
    ring_only: the material inside r0 is already counted by the bore feature, so this cone
    only accounts for the ring it opens around it (as a chamfer at the mouth of a hole does)."""

    centre: Point
    r0: float
    r1: float
    z0: float
    z1: float
    extend_top: float = 0.0
    is_additive: bool = False
    ring_only: bool = False
    label: str = "cone"

    def slope(self) -> float:
        return (self.r1 - self.r0) / (self.z1 - self.z0)

    def radius_at(self, z: float) -> float:
        return self.r0 + self.slope() * (z - self.z0)

    def curves(self, z: float, faithful: bool = False) -> list[Outline]:
        if not _in_span(z, self.z0, self.z1 + self.extend_top):
            return []
        return [circle(self.centre, max(self.radius_at(z), 0.0))]

    def volume(self) -> float:
        if self.ring_only:
            return volumes.cone_extra(self.r0, self.slope(), self.z1 - self.z0)
        return volumes.frustum_volume(self.r0, self.r1, self.z1 - self.z0)


@dataclass(frozen=True)
class Pocket:
    """A pocket of `depth` below the face at z = face, with a 45 deg chamfer of size `chamfer`
    around its mouth.  outline_at(shrink) is the cross-section shrunk into the pocket by
    shrink: the mouth carries shrink 0, the wall shrink = chamfer."""

    outline_at: OutlineAt
    face: float
    depth: float
    chamfer: float
    is_additive: bool = False
    label: str = "pocket"

    def shrink(self, z: float) -> float:
        return min(max(self.face - z, 0.0), max(self.chamfer, 0.0))

    def curves(self, z: float, faithful: bool = False) -> list[Outline]:
        return [self.outline_at(self.shrink(z))] if _in_span(z, self.face - self.depth, self.face) else []

    def volume(self) -> float:
        return volumes.pocket_volume(self.outline_at, self.depth, self.chamfer)


def countersunk_hole(
    centre: Point,
    bore_radius: float,
    mouth_radius: float,
    slope: float,
    face: float,
    thickness: float,
    pad: float = OVERSHOOT,
    clipped: bool = True,
    label: str = "countersunk hole",
) -> list[Feature]:
    """A bore through a plate of `thickness` with face at z = thickness, opening into a cone of
    the given dr/dz up to mouth_radius.  clipped: the cone is cut off at the face (OpenSCAD:
    intersection() with a cylinder); otherwise it keeps widening `pad` above the face, as an
    unclipped OpenSCAD countersink() does."""
    depth = (mouth_radius - bore_radius) / slope
    tools: list[Feature] = [Cylinder(centre, bore_radius, 0.0, thickness, pad, pad, label=f"{label} bore")]
    ring = dict(ring_only=True, label=f"{label} cone")
    if clipped:
        tools += [
            Cone(centre, bore_radius, mouth_radius, face - depth, face, **ring),
            Cylinder(centre, mouth_radius, face, face + pad, is_tool_only=True, label=f"{label} clip"),
        ]
    else:
        tools += [Cone(centre, bore_radius, mouth_radius, face - depth, face, extend_top=pad, **ring)]
    return tools


def mouth_chamfer(
    centre: Point, radius: float, chamfer: float, top: float, pad: float = OVERSHOOT, label: str = "mouth chamfer"
) -> list[Cone]:
    """A 45 deg chamfer around the mouth of a bore of `radius` opening at z = top
    (OpenSCAD: mouth_chamfer).  Nothing when the chamfer size is not positive."""
    if chamfer <= 0.0:
        return []
    return [Cone(centre, radius, radius + chamfer, top - chamfer, top, extend_top=pad, ring_only=True, label=label)]


def closed_volume(additive: Sequence[Feature], subtractive: Sequence[Feature]) -> float:
    """The part's volume straight from the features: what they add minus what they take out.
    It holds while no two features overlap (holes inside material, pockets, bosses on faces)."""
    return sum(feature.volume() for feature in additive) - sum(feature.volume() for feature in subtractive)
