# -*- coding: utf-8 -*-
"""Find FreeCAD and say how to run the tools.  Works with any Python 3, FreeCAD's or not.

Usage:
    python find_freecad.py            # where FreeCAD is and which interpreter runs the tools
    python find_freecad.py --python   # only that interpreter, for a shell variable
    python find_freecad.py --bin      # only the directory that holds the FreeCAD module, for FREECAD_BIN
    python find_freecad.py --check    # also start the interpreter and import what the tools need

Exit code: 0 when FreeCAD was found (and the check passed), 1 when the check failed,
2 when FreeCAD was not found.
"""
import argparse
import json
import subprocess
import sys

_os = __import__("os")
sys.path.insert(0, _os.path.dirname(_os.path.realpath(sys.argv[0])))
sys.dont_write_bytecode = True  # the skill folder stays as it is: no __pycache__ beside the scripts

import cf_bootstrap  # noqa: E402  (standard library only; no FreeCAD is imported here)

CHECK_TIMEOUT = 300  # seconds: the first start of FreeCAD can be slow
CHECK_CODE = (
    "import FreeCAD\n"  # first: its start-up removes the module names imported before it
    "import json, sys\n"
    "import Mesh, MeshPart, Part, numpy, PIL\n"
    "print(json.dumps({'freecad': '.'.join(str(n) for n in FreeCAD.Version()[:3]), 'python': sys.version.split()[0],\n"
    "                  'numpy': numpy.__version__, 'pillow': PIL.__version__}))\n"
)


def check(python: str) -> tuple[int, str]:
    """Start `python` and import what the tools need -> (exit code, report)."""
    command = [python, "-I", "-X", "utf8", "-c", CHECK_CODE]
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=CHECK_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "启动 %s 失败：%s" % (cf_bootstrap.shown(python), exc)
    if done.returncode != 0:
        return 1, "在 %s 里导入失败：\n%s" % (cf_bootstrap.shown(python), (done.stderr or done.stdout).strip()[-600:])
    info = json.loads(done.stdout.strip().splitlines()[-1])
    return 0, "检查通过：FreeCAD %s，Python %s，numpy %s，Pillow %s" % (
        info["freecad"],
        info["python"],
        info["numpy"],
        info["pillow"],
    )


def main() -> int:
    cf_bootstrap.utf8_streams()
    parser = argparse.ArgumentParser(description="Find FreeCAD and say how to run the tools.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--python", action="store_true", help="print only the interpreter to run the tools with")
    mode.add_argument("--bin", action="store_true", help="print only the directory that holds the FreeCAD module")
    mode.add_argument("--check", action="store_true", help="start the interpreter and import what the tools need")
    args = parser.parse_args()
    try:
        cf_bootstrap.add_freecad_to_path()
        directory, python = cf_bootstrap.module_directory(), cf_bootstrap.python_executable()
    except cf_bootstrap.BootstrapError as exc:
        sys.stderr.write("%s\n" % exc)
        return 2
    if args.python:
        print(cf_bootstrap.shown(python))
        return 0
    if args.bin:
        print(cf_bootstrap.shown(directory))
        return 0
    code, report = check(python) if args.check else (0, "")
    print("FreeCAD 模块目录: %s" % cf_bootstrap.shown(directory))
    print("运行工具用的 Python: %s" % cf_bootstrap.shown(python))
    if args.check:
        print(report)
    print('PY="%s"' % cf_bootstrap.shown(python))
    return code


if __name__ == "__main__":
    sys.exit(main())
