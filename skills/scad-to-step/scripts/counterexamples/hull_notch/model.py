# -*- coding: utf-8 -*-
"""hull_notch: the bracket example with its plate chamfered by hull() of thin slabs -- the
counter-example of SKILL.md.  The features are the bracket's; the point is what `s2s all` says
about a .scad whose hull() fills the concave corner of the L (see source.scad).

Mirrors bracket() of source.scad:

    difference() {
        plate_body() + boss();
        through_hole(hole_dia) + mouth_chamfer(hole_dia, hole_chamfer);
        countersunk_hole(csk_bore, csk_dia);
        pocket_cutter();
        side_bore();
    }
"""

from __future__ import annotations

import math
from typing import Any

from scad2step import features as ft
from scad2step import outlines as ol

NAME = "hull_notch"
FN_VARIABLES = ["$fn"]  # the .scad has one resolution variable
OWN_SEGMENTS = 48  # its default $fn
HIGH_SEGMENTS = 720  # its chamfers come from minkowski(), which is slow at 1440


def corners(values: dict[str, Any]) -> list[ol.Point]:
    """corners(): the sharp L, inset by the corner radius."""
    r, length, width, leg = (values[name] for name in ("corner_radius", "length", "width", "leg"))
    return [(r, r), (length - r, r), (length - r, leg - r), (leg + r, leg - r), (leg + r, width - r), (r, width - r)]


def plate_outline(values: dict[str, Any], inset: float) -> ol.Outline:
    """face(inset): offset(r = corner_radius - inset) polygon(corners()), the rounded L shrunk
    by `inset` (its convex arcs lose `inset` from their radius, the inner corner moves out)."""
    return ol.offset_polygon(corners(values), max(values["corner_radius"] - inset, 0.0))


def pocket_outline(values: dict[str, Any], shrink: float) -> ol.Outline:
    """offset(delta = -shrink) square(pocket, center = true), moved to the pocket's centre."""
    half_x, half_y = values["pocket_0"] / 2, values["pocket_1"] / 2
    square = [(-half_x, -half_y), (half_x, -half_y), (half_x, half_y), (-half_x, half_y)]
    return ol.translated(ol.offset_polygon(square, -shrink), (values["pocket_x"], values["pocket_y"]))


def crosscheck(values: dict[str, Any]) -> dict[str, float]:
    """The .scad's own formulas for its derived values (guards the reading of dump and .scad)."""
    eps = values["_EPS"]
    shortest_side = min(values["pocket_0"], values["pocket_1"])
    expected = {
        "chamfer": max(0.0, min(values["edge_chamfer"], values["thickness"] / 2 - eps)),
        "boss_chamfer_eff": max(0.0, min(values["boss_chamfer"], values["boss_height"] - eps)),
        "pocket_chamfer_eff": max(
            0.0, min(values["pocket_chamfer"], values["pocket_depth"] - eps, shortest_side / 2 - eps)
        ),
        "csk_depth": (values["csk_dia"] - values["csk_bore"]) / 2 / math.tan(math.radians(values["csk_angle"] / 2)),
        "csk_k": math.tan(math.radians(values["csk_angle"] / 2)),
    }
    return {name: abs(values[name] - number) for name, number in expected.items()}


class SideBore:
    """side_bore(): a cylinder turned 90 degrees about y, running along x through the whole part.

    A feature the kernel does not know, so it does what every feature must: say what it cuts
    at every height (curves), how much it takes out (volume) and which side of the boolean it
    is on; and, since the builder cannot guess its solid, hand that solid over itself.
    """

    is_additive = False

    def __init__(self, y: float, z: float, radius: float, x_min: float, x_max: float) -> None:
        self.y, self.z, self.radius = y, z, radius
        self.x_min, self.x_max = x_min, x_max

    @property
    def label(self) -> str:
        return f"side bore d={2 * self.radius:g}"

    def curves(self, z: float, faithful: bool = False) -> list[ol.Outline]:
        """At height z the bore is a slot: two straight edges at y = centre +/- half, joined by
        the part's end faces; above and below the bore nothing changes."""
        half = math.sqrt(max(self.radius**2 - (z - self.z) ** 2, 0.0))
        return [
            ol.polygon(
                [
                    (self.x_min, self.y - half),
                    (self.x_max, self.y - half),
                    (self.x_max, self.y + half),
                    (self.x_min, self.y + half),
                ]
            )
        ]

    def volume(self) -> float:
        return math.pi * self.radius**2 * (self.x_max - self.x_min)

    def solids(self) -> list[Any]:
        from scad2step import brep  # FreeCAD is loaded here, not when model.py is imported

        return [
            brep.Part.makeCylinder(
                self.radius, self.x_max - self.x_min, brep.Vector(self.x_min, self.y, self.z), brep.Vector(1, 0, 0)
            )
        ]


def additive(values: dict[str, Any]) -> list[ft.Feature]:
    thick = values["thickness"]
    plate = ft.Prism(
        lambda inset: plate_outline(values, inset),
        0.0,
        thick,
        chamfer_bottom=values["chamfer"],
        chamfer_top=values["chamfer"],
        label="plate",
    )
    boss = ft.Prism(
        lambda inset: ol.circle((values["boss_x"], values["boss_y"]), values["boss_dia"] / 2 - inset),
        thick,
        thick + values["boss_height"],
        chamfer_top=values["boss_chamfer_eff"],
        label="boss",
    )
    return [plate, boss]


def subtractive(values: dict[str, Any]) -> list[ft.Feature]:
    thick, pad = values["thickness"], ft.OVERSHOOT
    bore = (values["hole_x"], values["hole_y"])
    tools: list[ft.Feature] = [ft.Cylinder(bore, values["hole_dia"] / 2, 0.0, thick, pad, pad, label="bore")]
    tools += ft.mouth_chamfer(bore, values["hole_dia"] / 2, values["hole_chamfer"], thick)
    tools += ft.countersunk_hole(
        (values["csk_x"], values["csk_y"]), values["csk_bore"] / 2, values["csk_dia"] / 2, values["csk_k"], thick, thick
    )  # clipped at the plate face, as the .scad's intersection() does
    tools.append(
        ft.Pocket(
            lambda shrink: pocket_outline(values, shrink),
            thick,
            values["pocket_depth"],
            values["pocket_chamfer_eff"],
            label="pocket",
        )
    )
    tools.append(SideBore(values["side_y"], values["side_z"], values["side_dia"] / 2, 0.0, values["length"]))
    return tools
