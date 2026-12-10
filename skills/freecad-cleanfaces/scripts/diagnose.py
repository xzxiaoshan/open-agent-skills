# -*- coding: utf-8 -*-
"""Diagnose a FCStd before cleaning: what is in it, and can cleanfaces.py handle the mesh?

Usage (FreeCAD's own Python, isolated mode):
    "<FreeCAD>/bin/python.exe" -I -X utf8 diagnose.py <file.FCStd> [--verbose]

Lists every z-level profile of every feature (lines / arcs with snapped
values) and says whether the mesh is a 2.5D solid made of through features.
A mesh that cannot be rebuilt gets a verdict naming the reasons: a profile
that is no closed loop (with its level and position), a feature that does not
span the height (a blind pocket, a boss, a groove in a side wall).  With
--verbose every segment is printed, which gives the dimensions needed for
manual remodelling.

Exit codes: 0 applicable, 2 not applicable, no single mesh, or a file that cannot be opened.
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
import argparse  # noqa: E402
import os  # noqa: E402
from typing import Any  # noqa: E402

import cf_cli  # noqa: E402
import cf_document  # noqa: E402
import cf_profiles  # noqa: E402

EXIT_OK = 0
EXIT_NOT_APPLICABLE = 2
LISTED_PROFILES = 5    # broken profiles named in a verdict before the rest is summed up

log = cf_cli.console_logger("cleanfaces.diagnose")


def print_mesh(mesh: Any) -> None:
    bb = mesh.BoundBox
    log.info("  %d 个三角形，%d 个点，体积 %.3f mm3" % (mesh.CountFacets, mesh.CountPoints, mesh.Volume))
    log.info(
        "  包围盒 (%.3f, %.3f, %.3f) - (%.3f, %.3f, %.3f)"
        % (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)
    )
    flags = []
    if not mesh.isSolid():
        flags.append("不是封闭实体")
    if mesh.hasNonManifolds():
        flags.append("有非流形边")
    if mesh.hasSelfIntersections():
        flags.append("有自交")
    log.info("  网格检查: %s" % ("，".join(flags) if flags else "正常"))


def _describe_span(feature: dict[str, Any]) -> str:
    zs = [p["z"] for p in feature["profiles"]]
    areas = [p["area"] for p in feature["profiles"]]
    low = "%.3g" % zs[0] if zs else "?"
    high = "%.3g" % zs[-1] if zs else "?"
    area = "%.3f" % max(areas) if areas else "?"
    return "z=%s..%s，%d 个高度，最大面积 %s" % (low, high, feature["levels"], area)


def describe_feature(
    feature: dict[str, Any], z_min: float, z_max: float, verbose: bool, body: dict[str, Any] | None
) -> None:
    log.info("  %s  %s" % (cf_profiles.feature_tag(feature), _describe_span(feature)))
    for profile in feature["profiles"]:
        log.info("      " + cf_profiles.describe_profile(profile))
        if verbose:
            for line in cf_profiles.describe_segments(profile["segments"]):
                log.info("          " + line)
    for problem in cf_profiles.feature_problems(feature, z_min, z_max, body):
        log.info("      [问题] %s" % problem)


def judge(features: list[dict[str, Any]], context: dict[str, Any], body: dict[str, Any] | None) -> bool:
    """Print the verdict; True when cleanfaces.py can rebuild this mesh.  `body` is the largest feature."""
    z_min, z_max = context.get("z_min", 0.0), context.get("z_max", 0.0)
    broken = context.get("problems", [])
    problems: list[str] = [context["error"]] if context["error"] else []
    problems.extend(broken[:LISTED_PROFILES])
    if len(broken) > LISTED_PROFILES:
        problems.append("另有 %d 个高度上的轮廓也不是闭环" % (len(broken) - LISTED_PROFILES))
    for feature in features:
        problems.extend(cf_profiles.feature_problems(feature, z_min, z_max, body))
    fallbacks = sum(p["fallbacks"] for f in features for p in f["profiles"])
    log.info("")
    log.info("== 判定 ==")
    if problems:
        log.info("  不适用自动重建：")
        for problem in problems:
            log.info("    - %s" % problem)
        log.info("  处理办法见 SKILL.md 的「不适用时怎么办」一节：")
        log.info("    已有这个零件的精确 STEP 或 BREP 文件时，用 cleanfaces.py … --solid <文件> 直接换入；")
        log.info("    要手工建模时，加 --verbose 输出每个轮廓的尺寸。")
        return False
    log.info("  适用：主体加贯穿特征，轮廓均为直线和圆弧。")
    if fallbacks:
        log.info("  注意: %d 处轮廓未能用单段圆弧表达，将按多边形或多段圆弧重建（面数会偏多）。" % fallbacks)
    return True


def diagnose(doc: Any, verbose: bool) -> int:
    log.info("== 文档 ==")
    for line in cf_document.describe_objects(doc):
        log.info(line)
    try:
        mesh_obj = cf_document.pick_mesh(doc)
    except ValueError as exc:
        log.info("")
        log.info("== 判定 ==")
        log.info("  不适用自动重建：")
        log.info("    - %s" % exc)
        return EXIT_NOT_APPLICABLE
    log.info("")
    log.info("== 网格 %s ==" % mesh_obj.Name)
    print_mesh(mesh_obj.Mesh)
    try:
        features, context = cf_profiles.analyze_mesh(mesh_obj.Mesh, strict=False)
    except ValueError as exc:  # the diagnosis must end with a verdict, whatever the analysis still lets through
        features, context = [], {"error": str(exc), "problems": [], "levels": []}
    levels = ", ".join("%g" % z for z in context["levels"])
    log.info("  z 高度: %d 个 (%s)" % (len(context["levels"]), levels))
    log.info("")
    log.info("== 特征（按网格连接关系归组）==")
    ordered = sorted(features, key=lambda f: -max((p["area"] for p in f["profiles"]), default=0.0))
    body = ordered[0] if ordered else None  # the largest feature: what the others are judged against
    z_min, z_max = context.get("z_min", 0.0), context.get("z_max", 0.0)
    for feature in ordered:
        describe_feature(feature, z_min, z_max, verbose, body)
    return EXIT_OK if judge(features, context, body) else EXIT_NOT_APPLICABLE


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnose a FCStd before running cleanfaces.py.")
    parser.add_argument("input", help="FCStd file (opened read-only)")
    parser.add_argument("--verbose", action="store_true", help="print every segment of every profile")
    args = parser.parse_args()
    if not os.path.isfile(args.input):
        log.info("找不到输入文件: %s" % os.path.abspath(args.input))
        return EXIT_NOT_APPLICABLE
    try:
        doc = cf_document.open_document(args.input)
    except ValueError as exc:  # an empty, truncated or non-FCStd file
        log.info("%s" % exc)
        return EXIT_NOT_APPLICABLE
    try:
        return diagnose(doc, args.verbose)
    finally:
        FreeCAD.closeDocument(doc.Name)


if __name__ == "__main__":
    sys.exit(main())
