# -*- coding: utf-8 -*-
"""Line coverage of the whole kernel under FreeCAD's Python.

    "<the Python that scripts/find_freecad.py --python prints>" \
        -B -I -X utf8 scripts/tests/coverage_under_freecad.py [--quick]

pytest's coverage (scripts/tests) can only see the half of the kernel that needs no FreeCAD;
under the system's Python the rest shows 0 %.  Here that other half runs too (brep, builder,
build, verify, render, deliver, cli): the command line is driven end to end on a tiny
synthetic part (a fast full `s2s all`, all seven checks included, then every refusal of
`deliver`) and on a scratch copy of the bracket example (new, meshes, a dump that fails, dump, volumes,
build), and the bundled examples are rebuilt.  Every line executed is recorded with
sys.monitoring (Python 3.12 or later) and set against the statements of each module.
Branches are not judged, only lines.

Do not run this while `s2s all` or `s2s selftest` is running: they share the scratch folders.
Exit code 0 whatever the share (it is a report, not a gate).
"""

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# FreeCAD clears __main__'s globals when first imported, so load it before the rest of the imports.
from scad2step import env as _env  # noqa: E402

_env.import_freecad()

import ast  # noqa: E402
import contextlib  # noqa: E402
import importlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import logging  # noqa: E402
import os  # noqa: E402, F811
import shutil  # noqa: E402
import sys  # noqa: E402, F811
import tempfile  # noqa: E402
import types  # noqa: E402
from collections.abc import Callable, Iterator  # noqa: E402
from pathlib import Path  # noqa: E402
from types import CodeType  # noqa: E402

import scad2step  # noqa: E402
from scad2step import env, model, verify  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[1]

TOOL = sys.monitoring.COVERAGE_ID  # the id coverage tools are expected to use
MODULES = (
    "__init__",
    "env",
    "scad_values",
    "outlines",
    "meshlib",
    "volumes",
    "features",
    "model",
    "meshes",
    "tally",
    "brep",
    "builder",
    "build",
    "verify",
    "render",
    "deliver",
    "cli",
)
CHECKS = ("levels", "heights", "genus", "volume", "surface", "points", "depth maps")
EXAMPLE = "bracket"
TINY_NAME = "tiny_cov"
SHOWN = 12  # unexecuted lines listed per module

TINY_SCAD = """
plate_len = 24;
plate_wid = 16;
plate_h = 6;
corner_r = 3;
chamfer = 0.5;
hole_d = 5;
pocket_r = 3;
pocket_d = 1.2;
pocket_c = 0.4;
$fn = 32;
_EPS = 0.01;
_OVERSHOOT = 0.5;
module rect(s) offset(r = max(corner_r - s, 0))
    square([plate_len - 2 * corner_r, plate_wid - 2 * corner_r], center = true);
difference() {
    hull() {
        translate([0, 0, chamfer]) linear_extrude(plate_h - 2 * chamfer) rect(0);
        linear_extrude(_EPS) rect(chamfer);
        translate([0, 0, plate_h - _EPS]) linear_extrude(_EPS) rect(chamfer);
    }
    translate([-5, 0, -_OVERSHOOT]) cylinder(h = plate_h + 2 * _OVERSHOOT, d = hole_d);
    translate([5, 0, plate_h - pocket_d]) union() {
        cylinder(h = pocket_d - pocket_c + _EPS, r = pocket_r - pocket_c);
        translate([0, 0, pocket_d - pocket_c])
            cylinder(h = pocket_c + _OVERSHOOT, r1 = pocket_r - pocket_c, r2 = pocket_r + _OVERSHOOT);
    }
}
"""

TINY_DUMP = """
echo(str("P plate_len ", _s2s_sp(plate_len)));
echo(str("P plate_wid ", _s2s_sp(plate_wid)));
echo(str("P plate_h ", _s2s_sp(plate_h)));
echo(str("P corner_r ", _s2s_sp(corner_r)));
echo(str("P chamfer ", _s2s_sp(chamfer)));
echo(str("P hole_d ", _s2s_sp(hole_d)));
echo(str("P pocket_r ", _s2s_sp(pocket_r)));
echo(str("P pocket_d ", _s2s_sp(pocket_d)));
echo(str("P pocket_c ", _s2s_sp(pocket_c)));
"""

TINY_MODEL = """
from scad2step import features as ft, outlines as ol
NAME = "tiny_cov"
FN_VARIABLES = ["$fn"]
OWN_SEGMENTS = 32
HIGH_SEGMENTS = 128
def crosscheck(values):
    return {}
def additive(values):
    return [
        ft.Prism(
            lambda inset: ol.rounded_rect_outline(
                values["plate_len"] - 2 * inset, values["plate_wid"] - 2 * inset, max(values["corner_r"] - inset, 0.0)
            ),
            0.0,
            values["plate_h"],
            chamfer_bottom=values["chamfer"],
            chamfer_top=values["chamfer"],
            label="plate",
        )
    ]
def subtractive(values):
    return [
        ft.Cylinder(
            (-5.0, 0.0), values["hole_d"] / 2, 0.0, values["plate_h"], ft.OVERSHOOT, ft.OVERSHOOT, label="hole"
        ),
        ft.Pocket(
            lambda s: ol.circle((5.0, 0.0), values["pocket_r"] - s),
            values["plate_h"],
            values["pocket_d"],
            values["pocket_c"],
            label="pocket",
        ),
    ]
"""


def _is_docstring_or_ellipsis(node: ast.AST) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)


def statements(path: Path) -> set[int]:
    """First lines of the statements of a module, without docstrings, Protocol stubs and __future__."""
    lines = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if _is_docstring_or_ellipsis(node):
            continue
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            continue
        if isinstance(node, ast.stmt):
            lines.add(node.lineno)
    return lines


def _import_time_lines(tree: ast.Module) -> set[int]:
    """Lines that Python executes when a module is imported (top-level statements and class bodies)."""
    lines: set[int] = set()
    for node in tree.body:
        if _is_docstring_or_ellipsis(node):
            continue
        lines.add(node.lineno)
        if isinstance(node, ast.ClassDef):
            for member in node.body:
                if not _is_docstring_or_ellipsis(member):
                    lines.add(member.lineno)
    return lines


def live_code_objects(value: object, seen: set[CodeType], visited: set[int] | None = None) -> Iterator[CodeType]:
    """Every code object reachable from a module's namespace: functions, methods, properties and
    the code nested in them (lambdas, comprehensions)."""
    if visited is None:
        visited = set()
    identity = id(value)
    if identity in visited:
        return
    visited.add(identity)
    if isinstance(value, property):
        for accessor in (value.fget, value.fset, value.fdel):
            if accessor is not None:
                yield from live_code_objects(accessor, seen, visited)
        return
    if isinstance(value, (staticmethod, classmethod)):
        yield from live_code_objects(value.__func__, seen, visited)
        return
    code = getattr(value, "__code__", None)
    if isinstance(code, CodeType) and code not in seen:
        seen.add(code)
        yield code
        for constant in code.co_consts:
            yield from live_code_objects(types.SimpleNamespace(__code__=constant), seen, visited)
    if isinstance(value, type):
        for nested in value.__dict__.values():
            yield from live_code_objects(nested, seen, visited)


def start_monitoring() -> tuple[Callable[[CodeType, int], None], set[tuple[str, int]]]:
    """Turn line events on for every function of every module; import-time lines count as run."""
    executed: set[tuple[str, int]] = set()

    def on_line(code: CodeType, line: int) -> None:
        executed.add((os.path.normcase(code.co_filename), line))

    sys.monitoring.use_tool_id(TOOL, "s2s_coverage")
    sys.monitoring.register_callback(TOOL, sys.monitoring.events.LINE, on_line)
    folder = SCRIPTS / "scad2step"
    for name in MODULES:
        path = folder / f"{name}.py"
        module = importlib.import_module(f"scad2step.{name}")
        for attribute in vars(module).values():
            for code in live_code_objects(attribute, set()):
                sys.monitoring.set_local_events(TOOL, code, sys.monitoring.events.LINE)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for lineno in _import_time_lines(tree):
            executed.add((os.path.normcase(str(path)), lineno))
    return on_line, executed


class Driver:
    """Runs the commands in this process and fails loudly when one does not end as expected."""

    def __call__(self, *arguments: str, refused: bool = False) -> int:
        code = scad2step.main([*arguments])
        if refused == (code == 0):
            expected = "a refusal" if refused else "success"
            raise AssertionError(f"`s2s {' '.join(arguments)}` ended with {code}; {expected} was expected")
        return code


def _drive_tiny_all(scratch: Path, run: Driver) -> Path:
    """A fast end-to-end `s2s all` (all seven checks and the pictures included) on a tiny part."""
    scad = scratch / f"{TINY_NAME}.scad"
    scad.write_text(TINY_SCAD, encoding="utf-8")
    folder = scratch / TINY_NAME
    run("new", str(folder), str(scad), "--name", TINY_NAME)
    (folder / model.DUMP_FILE).write_text(TINY_DUMP, encoding="utf-8")
    (folder / model.MODEL_FILE).write_text(TINY_MODEL, encoding="utf-8")
    run("all", str(folder))
    return folder


def _drive_deliver(folder: Path, scratch: Path, run: Driver) -> None:
    """`deliver` on the verified tiny model: every refusal, then the copy itself."""
    user, work = scratch / "user", model.load_model(folder).work
    report, step = work / model.REPORT_FILE, work / f"{TINY_NAME}.step"
    run("deliver", str(folder), str(scratch / "nowhere"), refused=True)  # not a folder
    user.mkdir()
    run("deliver", str(folder), str(user), "--as", "in a folder/x.step", refused=True)  # not a plain file name
    run("deliver", str(folder), str(user), "--as", "no suffix", refused=True)  # not a STEP file name
    saved, stamped, reported = report.read_bytes(), step.stat(), report.stat().st_mtime
    report.unlink()
    run("deliver", str(folder), str(user), refused=True)  # never verified
    report.write_text(json.dumps({"passed": False, "failed": ["levels"]}), encoding="utf-8")
    run("deliver", str(folder), str(user), refused=True)  # the verification failed
    report.write_text(
        json.dumps({"passed": True, "failed": [], "model_folder": str(scratch / "elsewhere")}), encoding="utf-8"
    )
    run("deliver", str(folder), str(user), refused=True)  # verified for another model folder
    report.write_bytes(saved)
    later = max(stamped.st_mtime, reported) + 10.0  # newer than both, however long the checks took
    os.utime(step, (later, later))
    run("deliver", str(folder), str(user), refused=True)  # built again after it was verified
    os.utime(step, (stamped.st_atime, stamped.st_mtime))
    run("verify", str(folder))  # verified once more, as the step by step workflow does it
    run("deliver", str(folder), str(user))
    run("deliver", str(folder), str(user), refused=True)  # the target exists
    run("deliver", str(folder), str(user), "--as", "副本.step")
    run("deliver", str(scratch / "no_such_model"), str(user), refused=True)  # not a model folder
    (folder / model.SOURCE_FILE).write_text("// edited meanwhile\n", encoding="utf-8")
    run("deliver", str(folder), str(user), "--as", "late.step", refused=True)  # the source changed
    shutil.rmtree(work, ignore_errors=True)


def drive_command_line(scratch: Path, quick: bool, run: Driver) -> None:
    """The commands, on a tiny part and a scratch copy of the bracket example, refusals included."""
    env.clear_cache()
    run("env")
    _drive_deliver(_drive_tiny_all(scratch, run), scratch, run)
    example = SCRIPTS / "examples" / EXAMPLE
    copy = scratch / "copy"
    run("new", str(copy), str(example / model.SOURCE_FILE))
    run("new", str(copy), str(example / model.SOURCE_FILE), refused=True)  # the folder is not empty
    run("dump", str(copy), refused=True)  # the template's echo lines name values this .scad lacks
    run("verify", str(copy), refused=True)  # nothing is built yet
    name = model.load_model(copy).name
    shutil.copyfile(example / model.DUMP_FILE, copy / model.DUMP_FILE)
    (copy / model.MODEL_FILE).write_text(
        (example / model.MODEL_FILE).read_text(encoding="utf-8").replace(f'NAME = "{EXAMPLE}"', f'NAME = "{name}"'),
        encoding="utf-8",
    )
    run("meshes", str(copy))
    run("dump", str(copy))
    run("volumes", str(copy))
    run("build", str(copy))
    if not quick:
        run("verify", str(copy))
    for bundled in ("cover", EXAMPLE):
        run("selftest", "--quick", "--example", bundled)
    run("selftest", "--record", "--quick", refused=True)  # recording needs the full run
    run("selftest", "--example", "no_such_example", refused=True)
    shutil.rmtree(model.load_model(copy).work, ignore_errors=True)


def drive_diagnosis() -> None:
    """The reading of failed checks, fed every kind of failure."""
    for failing in (None, *CHECKS):
        checks: dict[str, object] = {
            name: {"passed": True, "step_only": [], "mesh_only": [], "meshes": {}} for name in CHECKS
        }
        if failing:
            checks[failing] = {
                "passed": False,
                "step_only": [1.0],
                "mesh_only": [2.0],
                "difference": 5.0,
                "limit": 1.0,
                "meshes": {"hi": {"difference": 5.0, "limit": 1.0}, "tiny": {"difference": -5.0, "limit": 1.0}},
            }
        verify.diagnose(checks)  # type: ignore[arg-type]
        verify._where({"passed": False, "farthest_point": [1.5, 2.5, 3.5]})  # noqa: SLF001
        verify._where({"passed": True, "farthest_point": [1.5, 2.5, 3.5]})  # noqa: SLF001


def report(executed: set[tuple[str, int]], quick: bool) -> None:
    total = done = 0
    print("\nLine coverage of the kernel under FreeCAD's Python%s" % (" (quick run)" if quick else ""))
    for name in MODULES:
        path = SCRIPTS / "scad2step" / f"{name}.py"
        lines = statements(path)
        hit = lines & {line for file_name, line in executed if file_name == os.path.normcase(str(path))}
        total, done = total + len(lines), done + len(hit)
        missed = sorted(lines - hit)
        listed = ",".join(str(line) for line in missed[:SHOWN]) + (" ..." if len(missed) > SHOWN else "")
        tail = f"  not executed: {listed}" if missed else ""
        share = 100 * len(hit) // max(len(lines), 1)
        print(f"  {name + '.py':<16} {share:3d} %  ({len(hit):3d} of {len(lines):3d}){tail}")
    print(f"TOTAL {100 * done // max(total, 1)} % ({done} of {total} statements)")


def main() -> int:
    quick = "--quick" in sys.argv[1:]
    monitored = hasattr(sys, "monitoring")
    executed: set[tuple[str, int]] = set()
    if monitored:
        _, executed = start_monitoring()
    scratch = Path(tempfile.mkdtemp(prefix="s2s_coverage_"))
    sink = io.StringIO()
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            drive_command_line(scratch, quick, Driver())
            drive_diagnosis()
    except BaseException:  # the commands' own words say what broke; they were kept out of the report
        print(sink.getvalue()[-6000:], file=sys.__stderr__)
        raise
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        logging.getLogger("scad2step").handlers.clear()
        if monitored:
            sys.monitoring.free_tool_id(TOOL)
    report(executed, quick)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
