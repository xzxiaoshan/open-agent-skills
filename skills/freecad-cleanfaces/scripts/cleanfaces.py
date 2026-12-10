# -*- coding: utf-8 -*-
"""Replace the mesh-made, faceted objects of a FreeCAD document by one clean analytic solid.

Usage (FreeCAD's own Python, isolated mode):
    "<FreeCAD>/bin/python.exe" -I -X utf8 cleanfaces.py <input.FCStd> <output.FCStd> [options]

Stages: inspect -> rebuild -> verify -> write -> finish -> validate -> deliver.
The input file is never written to.  See SKILL.md one level up (the freecad-cleanfaces skill).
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
import shutil  # noqa: E402
import tempfile  # noqa: E402
import traceback  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from typing import Any  # noqa: E402

import cf_cli  # noqa: E402
import cf_document  # noqa: E402
import cf_profiles  # noqa: E402
import cf_solid  # noqa: E402
import cf_thumbnail  # noqa: E402
import cf_validate  # noqa: E402
import cf_verify  # noqa: E402

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_UNSUPPORTED = 2
UNSUPPORTED_HINT = """可能的原因与下一步（详见 SKILL.md 的「不适用时怎么办」一节）：
  - 零件不是"沿 Z 轴拉伸/放样"的 2.5D 形体，或含盲孔、台阶孔、变截面的凸台；
  - 网格有破面、非流形边，或圆弧细分过粗（每段 > 20°）/过细（每段 < 0.5°）；
  - 某个高度的轮廓不是闭环，或侧面中间有局部凹槽：轮廓上带着小台阶；
  - 文档里有对象依赖这些碎面对象。
先运行 diagnose.py <文件.FCStd> 看每个高度上的轮廓和判定，再决定下一步。"""
SOLID_WAY_OUT = """已有这个零件的精确 STEP 或 BREP 文件时，用 --solid 把它换入：
  cleanfaces.py <输入.FCStd> <输出.FCStd> --solid <文件.step>"""
SOLID_REQUIREMENTS = """--solid 的文件需要：是 STEP 或 BREP；恰好 1 个有效的封闭实体；面只有平面、圆柱面、圆锥面；
和网格是同一个零件，方向一致（工具只把实体平移到网格所在的位置）。"""


def refusal_hint(solid_given: bool) -> str:
    """After a refusal: the general causes, then either the --solid way out or what --solid files must satisfy."""
    return "\n".join([UNSUPPORTED_HINT, SOLID_REQUIREMENTS if solid_given else SOLID_WAY_OUT])

log = cf_cli.console_logger("cleanfaces")


@dataclass(frozen=True)
class Rebuilt:
    """Result of stages 1 to 4."""

    solid: Any
    report: dict[str, Any]
    verification: dict[str, Any] | None
    mesh_volume: float
    staged: str
    change: dict[str, Any]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Replace mesh-made faceted objects by one clean solid.")
    parser.add_argument("input", help="source FCStd (never modified)")
    parser.add_argument("output", help="cleaned FCStd to create")
    parser.add_argument(
        "--solid",
        metavar="FILE",
        help="exact solid of the part (STEP or BREP) used instead of a rebuild from the mesh; "
        "it is moved to where the mesh lies and verified against it",
    )
    parser.add_argument("--force", action="store_true", help="overwrite an existing output file")
    parser.add_argument("--no-verify", action="store_true", help="skip the geometric comparison with the mesh")
    parser.add_argument("--no-thumbnail", action="store_true", help="do not render a thumbnail")
    parser.add_argument("--keep", action="store_true", help="keep the scratch directory")
    return parser.parse_args()


def print_features(report: dict[str, Any]) -> None:
    for feature in report["features"]:
        log.info("  " + cf_profiles.feature_tag(feature))
        for profile in feature["profiles"]:
            log.info("      " + cf_profiles.describe_profile(profile))


def print_solid(solid: Any) -> None:
    log.info(
        "  实体: %d 面, %d 边, %d 顶点  %s"
        % (len(solid.Faces), len(solid.Edges), len(solid.Vertexes), cf_solid.surface_kinds(solid))
    )


def print_rebuilt(solid: Any, report: dict[str, Any]) -> None:
    print_solid(solid)
    log.info(
        "  体积 %.6f mm3，拟合回退 %d 处，轮廓弦高 %.6f mm"
        % (report["volume"], report["fallbacks"], report["chord_height"])
    )


def print_verification(verification: dict[str, Any]) -> None:
    if verification["volume_closed_form"] is None:
        lost = 100.0 * (verification["volume_mesh"] - verification["volume_occ"]) / verification["volume_mesh"]
        log.info(
            "  体积 %.6f（网格 %.6f，相差 %.3f%%）"
            % (verification["volume_occ"], verification["volume_mesh"], lost)
        )
    else:
        log.info(
            "  闭式体积 %.6f（OCC 与之相差 %.2e）"
            % (verification["volume_closed_form"], verification["volume_relative"])
        )
    log.info("  包围盒差 %.3e mm" % verification["bbox_gap"])
    log.info(
        "  偏差限值 %.5f mm（按轮廓弦高推算 %.5f，下限 %.3f）"
        % (verification["limit"], verification["chord_limit"], cf_verify.MIN_LIMIT)
    )
    for key, title in (("mesh_to_solid", "网格 -> 实体"), ("solid_to_mesh", "实体 -> 网格")):
        stats = verification[key]
        log.info(
            "  %s: %d 点，最大 %.6f mm，平均 %.6f mm"
            % (title, stats["samples"], stats["max"], stats["mean"])
        )


def _print_change(change: dict[str, Any]) -> None:
    origin = "，新建对象" if change["target_is_new"] else ""
    log.info("  保留 %s（标签 %r）%s" % (change["target"], change["target_label"], origin))
    log.info("  移除 %s" % ", ".join(change["removed"]))
    if change["dependents"]:
        log.info("  在新实体上重算: %s" % ", ".join(change["dependents"]))


def take_solid(mesh: Any, solid_source: str | None) -> tuple[Any, dict[str, Any]]:
    """Stage 2: rebuild the solid from the mesh, or take the exact solid named by --solid."""
    if not solid_source:
        log.info("== 2/6 重建实体 ==")
        solid, report = cf_solid.build_solid(mesh)
        print_features(report)
        print_rebuilt(solid, report)
        return solid, report
    log.info("== 2/6 载入精确实体（不从网格重建）==")
    solid, report = cf_solid.load_exact_solid(solid_source, mesh)
    log.info("  来源: %s" % report["source"])
    if report["merged_faces"]:
        log.info("  已合并 %d 个被分割的面（同在一个面上的面合成一个）" % report["merged_faces"])
    print_solid(solid)
    log.info("  体积 %.6f mm3，已移到网格所在位置" % solid.Volume)
    log.info("  形状公差 %.1e mm（文件自带的；上限 %.0e mm）" % (report["tolerance"], cf_solid.MAX_LOADED_TOLERANCE))
    return solid, report


def rebuild_document(local: str, document_name: str, args: argparse.Namespace) -> Rebuilt:
    """Stages 1 to 4 on the copy: inspect, rebuild or take the solid, verify, write the document without GUI data."""
    doc = cf_document.open_document(local)
    try:
        for line in cf_document.describe_objects(doc):
            log.info(line)
        mesh_obj = cf_document.pick_mesh(doc)
        mesh_volume = mesh_obj.Mesh.Volume
        log.info("")
        solid, report = take_solid(mesh_obj.Mesh, args.solid)
        log.info("")
        log.info("== 3/6 几何校验 ==")
        verification = None
        if not args.no_verify:
            if args.solid:
                verification = cf_verify.verify_against_mesh(mesh_obj.Mesh, solid, report["chord_height"])
            else:
                verification = cf_verify.verify(mesh_obj.Mesh, solid, report["features"], report["chord_height"])
            print_verification(verification)
        log.info("")
        log.info("== 4/6 写回文档 ==")
        change = cf_document.apply_clean_solid(doc, mesh_obj, solid)
        _print_change(change)
        staged = os.path.join(os.path.dirname(os.path.dirname(local)), "staged.FCStd")
        doc.Label = document_name
        doc.saveAs(staged)
    finally:
        FreeCAD.closeDocument(doc.Name)
    return Rebuilt(solid, report, verification, mesh_volume, staged, change)


@dataclass(frozen=True)
class Finished:
    """Result of stage 5."""

    final: str
    has_gui: bool
    providers: list[str]
    has_thumbnail: bool


def surviving_objects(change: dict[str, Any]) -> list[str]:
    """Objects that stay in the document and therefore keep their view settings."""
    new = {change["target"]} if change["target_is_new"] else set()
    return [name for name, _ in change["after"] if name not in new]


def finish_document(scratch: str, local: str, rebuilt: Rebuilt, want_thumbnail: bool) -> Finished:
    """Stage 5: GUI data + thumbnail -> final file in the scratch directory."""
    final = os.path.join(scratch, "final.FCStd")
    thumbnail = None
    if want_thumbnail:
        thumbnail = os.path.join(scratch, "thumbnail.png")
        try:
            cf_thumbnail.render_thumbnail(rebuilt.solid, thumbnail)
        except Exception as exc:  # noqa: BLE001 - the thumbnail is cosmetic
            log.info("  缩略图未生成（%s）" % exc)
            thumbnail = None
    gui = cf_document.add_gui_data(local, rebuilt.staged, final, surviving_objects(rebuilt.change), thumbnail)
    return Finished(final, "GuiDocument.xml" in gui["entries"], gui["providers"], thumbnail is not None)


def expected_document(rebuilt: Rebuilt, finished: Finished) -> dict[str, Any]:
    """What validate must find in the final file."""
    change = rebuilt.change
    return {
        "objects": [name for name, _ in change["after"]],
        "target": change["target"],
        "label": change["target_label"],
        "faces": len(rebuilt.solid.Faces),
        "volume": rebuilt.solid.Volume,
        "gui": finished.has_gui,
        "providers": finished.providers,
        "thumbnail": finished.has_thumbnail,
        # a solid taken from a file keeps the tolerance its CAD system wrote
        "max_tolerance": max(cf_validate.MAX_SHAPE_TOLERANCE, rebuilt.report.get("tolerance", 0.0)),
    }


def print_summary(src: str, dst: str, rebuilt: Rebuilt, info: dict[str, Any]) -> None:
    before, verification = rebuilt.change["before"], rebuilt.verification
    log.info("")
    log.info("== 结果 ==")
    log.info("  输出: %s" % dst)
    log.info("  对象: %d -> %d" % (len(before["objects"]), len(info["objects"])))
    log.info("  实体: %d 面 -> %d 面 %s" % (before["solid_faces"], info["faces"], info["surface_kinds"]))
    log.info("  最小面面积 -> %.4f mm2" % info["smallest_face"])
    lost = 100.0 * (rebuilt.mesh_volume - info["volume"]) / rebuilt.mesh_volume
    log.info(
        "  体积: %.6f -> %.6f mm3（网格 %.6f，相差 %.3f%%）"
        % (before["solid_volume"], info["volume"], rebuilt.mesh_volume, lost)
    )
    log.info("  文件: %d -> %d 字节" % (os.path.getsize(src), os.path.getsize(dst)))
    if verification:
        log.info(
            "  与原网格的最大偏差: 网格->实体 %.5f mm，实体->网格 %.5f mm（限 %.5f）"
            % (verification["mesh_to_solid"]["max"], verification["solid_to_mesh"]["max"], verification["limit"])
        )
    else:
        log.info("  几何校验已跳过（--no-verify）")


def deliver(src: str, dst: str, final: str, digest: str) -> None:
    """Copy the validated file to its destination; the input must not have changed meanwhile."""
    if cf_document.sha256(src) != digest:
        raise RuntimeError("输入文件在处理期间被修改了；没有写出输出文件，请对新版本重新运行。")
    shutil.copyfile(final, dst)
    if cf_document.sha256(dst) != cf_document.sha256(final):
        raise RuntimeError("输出文件写入后校验不符")


def run(src: str, dst: str, args: argparse.Namespace, scratch: str) -> int:
    local = os.path.join(scratch, "in", "input.FCStd")
    os.makedirs(os.path.dirname(local))
    cf_document.check_opens(src)  # an unreadable file is refused by its real path, before anything is copied
    shutil.copyfile(src, local)
    digest = cf_document.sha256(src)
    log.info("== 1/6 检查文档 ==")
    log.info("  输入: %s（sha256 %s…）" % (src, digest[:12]))
    name = os.path.splitext(os.path.basename(dst))[0]
    rebuilt = rebuild_document(local, name, args)
    log.info("")
    log.info("== 5/6 界面数据与缩略图 ==")
    finished = finish_document(scratch, local, rebuilt, not args.no_thumbnail)
    log.info("  视图数据: %s；缩略图: %s" % ("已沿用" if finished.has_gui else "无", "已重绘" if finished.has_thumbnail else "无"))
    log.info("")
    log.info("== 6/6 验收 ==")
    failures, info = cf_validate.validate_file(finished.final, expected_document(rebuilt, finished))
    for failure in failures:
        log.info("  [失败] %s" % failure)
    if failures:
        log.info("  验收未通过，未写出输出文件。")
        return EXIT_FAILED
    deliver(src, dst, finished.final, digest)
    log.info("  全部通过")
    print_summary(src, dst, rebuilt, info)
    log.info("")
    log.info("注意: 原文件未改动。FreeCAD 里若还开着原文档，看到的仍是旧内容，请打开新文件。")
    return EXIT_OK


def _refuse(message: str) -> int:
    log.info(message)
    return EXIT_UNSUPPORTED


def main() -> int:
    args = parse_args()
    src, dst = os.path.abspath(args.input), os.path.abspath(args.output)
    if not os.path.isfile(src):
        return _refuse("找不到输入文件: %s" % src)
    if os.path.normcase(src) == os.path.normcase(dst):
        return _refuse("输出不能与输入相同：本工具永不覆盖原文件。")
    if os.path.exists(dst) and not args.force:
        return _refuse("输出文件已存在（加 --force 才会覆盖）: %s" % dst)
    if args.solid and not os.path.isfile(args.solid):
        return _refuse("找不到 --solid 指定的精确实体文件: %s" % os.path.abspath(args.solid))
    scratch = tempfile.mkdtemp(prefix="cleanfaces_")
    try:
        return run(src, dst, args, scratch)
    except ValueError as exc:
        log.info("")
        log.info("!! 无法处理: %s" % exc)
        log.info("")
        log.info(refusal_hint(bool(args.solid)))
        return EXIT_UNSUPPORTED
    except Exception:  # noqa: BLE001 - report everything else as a failure with its trace
        traceback.print_exc()
        return EXIT_FAILED
    finally:
        if args.keep:
            log.info("")
            log.info("临时目录已保留: %s" % scratch)
        else:
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
