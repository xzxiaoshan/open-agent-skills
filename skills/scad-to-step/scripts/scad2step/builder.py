# -*- coding: utf-8 -*-
"""From the feature lists to one solid: fuse what the part is made of, cut what is taken out."""

from __future__ import annotations

from collections.abc import Sequence

from . import brep
from . import features as ft
from .outlines import ccw_outline

Shape = brep.Shape


def _cone_tool(feature: ft.Cone) -> Shape:
    """The frustum, carried on above z1 with its own slope when the feature says so
    (a cone that narrows stops where its radius reaches 0)."""
    z_top = feature.z1 + feature.extend_top
    if feature.slope() < 0.0:
        z_top = max(feature.z1, feature.z0 - feature.r0 / feature.slope())
    return brep.frustum(feature.centre, feature.r0, feature.radius_at(z_top), feature.z0, z_top)


def feature_solids(feature: ft.Feature) -> list[Shape]:
    """The solids a feature brings in: what it adds, or the tools that cut it away."""
    if isinstance(feature, ft.CustomFeature):
        return list(feature.solids())
    if isinstance(feature, ft.Prism):
        return [
            brep.chamfered_prism(
                ccw_outline(feature.outline_at(0.0)),
                feature.z0,
                feature.z1,
                feature.chamfer_bottom,
                feature.chamfer_top,
                feature.label,
            )
        ]
    if isinstance(feature, ft.Cylinder):
        return [
            brep.cylinder(feature.centre, feature.radius, feature.z0 - feature.pad_bottom, feature.z1 + feature.pad_top)
        ]
    if isinstance(feature, ft.Cone):
        return [_cone_tool(feature)]
    if isinstance(feature, ft.Pocket):
        return [
            brep.pocket_tool(
                feature.outline_at, feature.face, feature.depth, feature.chamfer, ft.OVERSHOOT, feature.label
            )
        ]
    raise TypeError(f"{feature!r} is not a feature the builder knows: give the class a solids() method")


def build_solid(additive: Sequence[ft.Feature], subtractive: Sequence[ft.Feature], name: str) -> Shape:
    """The finished solid: additive features fused in order, then every subtractive one cut.
    Features that merely touch (a boss standing on a plate) fuse without any overlap."""
    if not additive:
        raise ValueError("a part needs at least one additive feature")
    body = brep.require_valid_solid(feature_solids(additive[0])[0], additive[0].label)
    for feature in additive[1:]:
        body = brep.fuse_all(body, feature_solids(feature), f"{feature.label} on {additive[0].label}")
    tools = [solid for feature in subtractive for solid in feature_solids(feature)]
    return brep.cut_all(body, tools, name)
