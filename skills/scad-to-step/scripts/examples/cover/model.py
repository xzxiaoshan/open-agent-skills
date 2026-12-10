# -*- coding: utf-8 -*-
"""cover: a rounded plate with an oblong boss about two M8 bores, a stadium pocket in the boss,
two "kidney" pockets in the plate and two M4 countersunk holes; the back is flat.

Mirrors cover() of source.scad:

    difference() {
        plate_body() + boss_solid();
        2 x countersunk_m4_hole();  threaded_hole() at each end of the boss;
        kidney_pockets_cut();      mid_pocket_cutter();
    }

Three of the .scad's idioms render 0.01 mm away from what they mean; the STEP carries the
intended geometry and the differences are declared (TINY_OVERRIDES, ARTEFACT_MM, ARTEFACT_MM3):

* boss_solid() is the hull() of three thin slabs, the middle one sitting above the end of the
  wall: OpenSCAD's cone starts _EPS late (`late` describes that for the checks).
* waist_guard()'s cylinder reaches _EPS into its own cone: a _EPS ledge at the waist.
* kidney_hull_parts() stands in for two points with 0.002 mm squares.

The kidney pocket is "hull of four circles minus the waist disk": the waist circle is tangent
to the lower-left and lower-right circles, but its tangent points lie inside the hull, so it
cuts straight across the hull's bottom edge and ends in two kinks.  That is the .scad's real
geometry and the STEP keeps it (two Parabola edges per pocket).
"""

from __future__ import annotations

import math
from typing import Any

from scad2step import features as ft
from scad2step import outlines as ol

NAME = "cover"
FN_VARIABLES = ["$fn", "$SMOOTH"]  # holes use $fn, the outlines their own finer $SMOOTH
OWN_SEGMENTS = 64  # the coarser of the two
TINY_OVERRIDES = {"_EPS": 1e-5, "_DOT": 2e-5}
ARTEFACT_MM = {"own": 0.011, "hi": 0.011}  # a late chamfer, a ledge, "point" squares 0.001 mm
ARTEFACT_MM3 = {"own": 2.0, "hi": 0.5}  # what those add in volume

KIDNEY = (("k_A", "pocket_r_a"), ("k_B", "pocket_r_b"), ("k_T", "pocket_r_t"), ("k_L", "pocket_r_l"))


def plate_outline(values: dict[str, Any], inset: float) -> ol.Outline:
    """face_outline(c): the rounded rectangle shrunk by `inset`, its corners shrinking with it."""
    return ol.rounded_rect_outline(
        values["plate_length"] - 2 * inset,
        values["plate_width"] - 2 * inset,
        max(values["corner_radius"] - inset, 0.0),
        values["_EPS"],
    )


def kidney_disks(values: dict[str, Any]) -> list[ol.Disk]:
    return [(tuple(values[centre]), values[radius]) for centre, radius in KIDNEY]


def kidney_outline(values: dict[str, Any], shrink: float) -> ol.Outline:
    """The kidney pocket's cross-section, shrunk by `shrink` into the pocket, in the pocket's
    own frame (origin at the top-left corner of the mouth)."""
    disks = kidney_disks(values)
    hull = ol.hull_outline(disks, ol.hull_of_disks(disks), shrink)
    return ol.subtract_disk(hull, tuple(values["k_W"]), values["pocket_waist_radius"] + shrink)


def middle_outline(values: dict[str, Any], shrink: float) -> ol.Outline:
    """mid_stadium(s): the boss pocket's cross-section, in plate coordinates."""
    radius = max(values["mid_width"] / 2 - shrink, values["_EPS"])
    return ol.stadium_outline(tuple(values["slot_center"]), values["mid_angle"], values["mid_half_straight"], radius)


def _unit(vector: list[float]) -> list[float]:
    length = math.hypot(vector[0], vector[1])
    return [vector[0] / length, vector[1] / length]


def _clamp(value: float) -> float:
    return max(-1.0, min(1.0, value))


def _capped(value: float, cap: float) -> float:
    """At least 0 and at most `cap`: how the .scad keeps a size below its limit."""
    return min(max(value, 0.0), cap)


def _limited(value: float, *limits: float) -> float:
    """_capped by the smallest of the limits, and 0 when a limit itself is below 0."""
    return max(0.0, _capped(value, min(limits)))


def _expected_scalars(
    values: dict[str, Any], axis: list[float], waist_cos: float, hole_chamfer: float, pocket_chamfer: float
) -> dict[str, Any]:
    """The .scad's derived values that are single numbers."""
    base, eps, land = values["plate_thickness"], values["_EPS"], values["_MIN_LAND"]
    slope = math.tan(math.radians(values["m4_csk_angle"] / 2))
    return {
        "total_height": base + values["boss_height"],
        "mid_angle": math.degrees(math.atan2(axis[0], -axis[1])),
        "mid_half_straight": _capped(
            (values["mid_length"] - values["mid_width"]) / 2,
            values["boss_top_radius"] - values["mid_width"] / 2 - pocket_chamfer - land,
        ),
        "mid_reach": values["mid_half_straight"] + values["mid_width"] / 2 + pocket_chamfer,
        "chamfer": _limited(values["edge_chamfer"], base / 2 - eps),
        "boss_chamfer_eff": _limited(values["boss_chamfer"], values["boss_height"] - eps),
        "pocket_chamfer_eff": pocket_chamfer,
        "hole_chamfer_size": hole_chamfer,
        "opening_radius": values["hole_dia"] / 2 + hole_chamfer,
        "csk_depth": (values["m4_csk_dia"] - values["m4_hole_dia"]) / 2 / slope,
        "csk_k": slope,
        "k_waist_cos": waist_cos,
    }


def _expected_vectors(
    values: dict[str, Any], axis: list[float], rho: float, phi: float, tip_r: float, lobe_r: float
) -> dict[str, Any]:
    """The .scad's derived values that are points or directions."""
    upper = (values["boss_end_ur_x"], values["boss_end_ur_y"])
    lower = (values["boss_end_ll_x"], values["boss_end_ll_y"])
    lobe = values["k_L"]
    return {
        "slot_center": [(upper[0] + lower[0]) / 2, (upper[1] + lower[1]) / 2],
        "slot_axis": axis,
        "mid_n": [-axis[1], axis[0]],
        "k_A": [values["pocket_r_a"], -values["pocket_r_a"]],
        "k_B": [values["pocket_len"] - values["pocket_r_b"], -values["pocket_r_b"]],
        "k_T": [values["pocket_len"] - tip_r, -(values["pocket_height"] - tip_r)],
        "k_L": [lobe_r, -(values["pocket_height"] - lobe_r)],
        "k_W": [lobe[0] + rho * math.cos(phi), lobe[1] + rho * math.sin(phi)],
        "kidney_origin": [
            -values["plate_length"] / 2 + values["pocket_margin_side"],
            values["plate_width"] / 2 - values["pocket_margin_long"],
        ],
    }


def crosscheck(values: dict[str, Any]) -> dict[str, float]:
    """The .scad's own formulas for its derived values (guards the reading of dump and .scad)."""
    eps = values["_EPS"]
    upper = (values["boss_end_ur_x"], values["boss_end_ur_y"])
    lower = (values["boss_end_ll_x"], values["boss_end_ll_y"])
    axis = _unit([upper[0] - lower[0], upper[1] - lower[1]])
    waist_r, lobe_r, tip_r = (values[name] for name in ("pocket_waist_radius", "pocket_r_l", "pocket_r_t"))
    tip, lobe = values["k_T"], values["k_L"]
    v = [tip[0] - lobe[0], tip[1] - lobe[1]]
    span = math.hypot(*v)
    rho, reach = waist_r + lobe_r, tip_r + waist_r
    waist_cos = (rho**2 + span**2 - reach**2) / (2 * rho * span)  # cosine theorem in the triangle of three centres
    phi = math.atan2(v[1], v[0]) - math.acos(_clamp(waist_cos))
    hole_chamfer = _limited(values["hole_chamfer"], values["hole_dia"] / 2 - eps)
    pocket_chamfer = _limited(
        values["pocket_chamfer"], values["pocket_depth"] - eps, min(values[key] for _, key in KIDNEY) - eps
    )
    expected = _expected_scalars(values, axis, waist_cos, hole_chamfer, pocket_chamfer)
    expected.update(_expected_vectors(values, axis, rho, phi, tip_r, lobe_r))
    return {
        name: (
            max(abs(a - b) for a, b in zip(values[name], number, strict=True))
            if isinstance(number, list)
            else abs(values[name] - number)
        )
        for name, number in expected.items()
    }


def additive(values: dict[str, Any]) -> list[ft.Feature]:
    """plate_body(): the plate with a 45 deg chamfer on each rim.  boss_solid(): a stadium
    standing on the plate face; its middle slab sits above the end of the wall, which is why
    OpenSCAD's cone starts _EPS late (`late`, for the check against the default render)."""
    base = values["plate_thickness"]
    plate = ft.Prism(
        lambda inset: plate_outline(values, inset),
        0.0,
        base,
        chamfer_bottom=values["chamfer"],
        chamfer_top=values["chamfer"],
        label="plate",
    )
    foot = values["boss_top_radius"] + values["boss_chamfer_eff"]
    boss = ft.Prism(
        lambda inset: ol.stadium_between(
            (values["boss_end_ur_x"], values["boss_end_ur_y"]),
            (values["boss_end_ll_x"], values["boss_end_ll_y"]),
            foot - inset,
        ),
        base,
        values["total_height"],
        chamfer_top=values["boss_chamfer_eff"],
        late=values["_EPS"],
        label="boss",
    )
    return [plate, boss]


def subtractive(values: dict[str, Any]) -> list[ft.Feature]:
    base, total = values["plate_thickness"], values["total_height"]
    depth, chamfer, pad = values["pocket_depth"], values["pocket_chamfer_eff"], ft.OVERSHOOT
    tools: list[ft.Feature] = []
    for sign in (-1.0, 1.0):  # countersunk_m4_hole(): its cone keeps widening above the face
        tools += ft.countersunk_hole(
            (sign * values["m4_spacing"] / 2, 0.0),
            values["m4_hole_dia"] / 2,
            values["m4_csk_dia"] / 2,
            values["csk_k"],
            base,
            base,
            clipped=False,
            label="M4 countersunk hole",
        )
    for name, x, y in (
        ("M8 bore, upper right", "boss_end_ur_x", "boss_end_ur_y"),
        ("M8 bore, lower left", "boss_end_ll_x", "boss_end_ll_y"),
    ):
        centre = (values[x], values[y])
        tools.append(ft.Cylinder(centre, values["hole_dia"] / 2, 0.0, total, pad, pad, label=name))
        tools += ft.mouth_chamfer(centre, values["hole_dia"] / 2, values["hole_chamfer_size"], total)
    tools.append(ft.Pocket(lambda shrink: middle_outline(values, shrink), total, depth, chamfer, label="middle pocket"))
    origin = tuple(values["kidney_origin"])

    def upper(shrink: float) -> ol.Outline:
        """The kidney pocket in plate coordinates."""
        return ol.translated(kidney_outline(values, shrink), origin)

    tools.append(ft.Pocket(upper, base, depth, chamfer, label="kidney pocket"))
    tools.append(
        ft.Pocket(
            lambda shrink: ol.rotated(upper(shrink), 180.0),
            base,
            depth,
            chamfer,
            label="kidney pocket, turned 180 degrees",
        )
    )
    return tools
