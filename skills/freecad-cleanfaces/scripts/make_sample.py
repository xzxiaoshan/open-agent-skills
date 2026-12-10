# -*- coding: utf-8 -*-
"""Write a sample document to try the tools on.

Usage (FreeCAD's own Python, isolated mode):
    "<python.exe>" -I -X utf8 make_sample.py <output.FCStd> [sample] [--step <exact.step>]

The document is written the way FreeCAD's GUI leaves it after "import STL ->
shape from mesh -> convert to solid", from the synthetic parts of the self-test:

flange (default)  disk of R25 with a chamfered rim, a centre hole and three
                  countersunk holes: 15 faces once cleaned
plate             60 x 40 x 6 plate with square, hexagon, slot, chamfered round
                  and D-shaped holes: 25 faces once cleaned
blind_pocket      a box with a blind pocket: the rebuild refuses it (exit code 2);
                  --solid cleans it with the sample's own STEP file
notched_hole      a plate with a chamfered rim and a chamfered hole whose
                  chamfer starts 0.1 mm further out over a quarter of the
                  circumference: the hole's profile is no closed loop there, the
                  tools refuse it (exit code 2)
side_groove       a box with a shallow groove in the middle of one side face:
                  the tools refuse it (exit code 2)
boss_plate        a plate with a round boss and two holes (one through both,
                  one through the plate only): the verdict names the boss alone
                  (exit code 2)
rounded_plate     a plate with rounded corners and chamfered edges: refused at
                  the default tessellation, where a row of vertices covers only
                  the corner cones (exit code 2)

--step also writes the sample's exact solid as a STEP file, for trying
`cleanfaces.py ... --solid`.

An existing file is never overwritten.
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

import cf_cli  # noqa: E402
import selftest as samples  # noqa: E402  (the synthetic parts and the document writer of the self-test)

EXIT_OK = 0
EXIT_REFUSED = 2
SAMPLES = {
    "flange": "圆法兰：R25 的圆盘、0.6 x 45 度的外缘倒角、中心孔和三个沉孔；清理后是 15 个面",
    "plate": "平板：60 x 40 x 6，带方孔、六边形孔、长圆孔、双向倒角圆孔和 D 形孔；清理后是 25 个面",
    "blind_pocket": "盲孔方块：30 x 20 x 8，顶面有一个 10 x 6、深 3 的盲孔；重建会拒绝它（退出码 2），"
                    "--solid 可以用它的 STEP 清理",
    "notched_hole": "偏口倒角孔板：30 x 20 x 6 的倒角板，孔口倒角在四分之一圈上向外偏 0.1，"
                    "倒角下沿的轮廓不是闭环；"
                    "工具会拒绝它（退出码 2）",
    "side_groove": "侧面带槽方块：30 x 20 x 8，一个侧面的中间有一条 0.2 x 0.2 的浅槽；工具会拒绝它（退出码 2）",
    "boss_plate": "带凸台的板：30 x 20 x 6，上面有一个 R5、高 2 的圆凸台，一个孔贯穿凸台和底板，另一个只贯穿底板；"
                  "工具会拒绝它（退出码 2），判定只报凸台",
    "rounded_plate": "圆角板：40 x 25 x 6，R4 圆角，上下外缘各一圈 0.5 mm 倒角；默认的细分下圆角的圆锥面上多出一排"
                    "中间顶点，工具会拒绝它（退出码 2）",
}
MAKERS = {
    "flange": samples.source_flange,
    "plate": samples.source_plate,
    "blind_pocket": samples.source_blind_pocket,
    "notched_hole": samples.source_notched_hole,
    "side_groove": samples.source_side_groove,
    "boss_plate": samples.source_boss_plate,
    "rounded_plate": samples.source_rounded_plate,
}

log = cf_cli.console_logger("cleanfaces.sample")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Write a sample FCStd document for the cleanfaces tools.")
    parser.add_argument("output", help="FCStd file to create (an existing file is never overwritten)")
    parser.add_argument("kind", nargs="?", default="flange", choices=sorted(SAMPLES), help="which sample")
    parser.add_argument("--step", metavar="FILE", help="also write the sample's exact solid as this STEP file")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output = os.path.abspath(args.output)
    step = os.path.abspath(args.step) if args.step else None
    targets = [(what, path) for what, path in (("输出文件", output), ("STEP 文件", step)) if path is not None]
    for what, path in targets:
        if os.path.exists(path):
            log.info("%s已存在，没有覆盖: %s" % (what, path))
            return EXIT_REFUSED
    for _, path in targets:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    source = MAKERS[args.kind]()
    if step:
        source.exportStep(step)
    samples.write_mesh_document(source, output)
    log.info("已写入 %s" % output)
    if step:
        log.info("精确 STEP 已写入 %s" % step)
    log.info("%s" % SAMPLES[args.kind])
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
