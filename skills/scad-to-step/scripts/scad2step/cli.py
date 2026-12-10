# -*- coding: utf-8 -*-
"""The commands of the scad-to-step kernel (run through scripts/s2s).

    s2s env                                   where the tools are
    s2s new <model folder> <file.scad>        start a conversion: copy the .scad, add the templates
    s2s meshes <model folder>                 what OpenSCAD renders from the .scad (reference meshes)
    s2s dump <model folder>                   every value OpenSCAD computes, at full precision
    s2s volumes <model folder>                in seconds: what the features add up to, against fresh meshes
    s2s build <model folder>                  the solid, its checks and the STEP
    s2s verify <model folder>                 the STEP against OpenSCAD's meshes
    s2s all <model folder>                    dump, build and verify in one go
    s2s deliver <model folder> <folder>       copy the STEP into the user's folder, carefully
    s2s selftest                              the bundled examples reproduce their recorded numbers

Exit code 0 when everything passed, 1 when something failed (the last line says what),
2 when a tool or a library is missing.  A mistyped command line ends with 2 as well, after
printing its usage.
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import re
import struct
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from . import env, meshlib, model, scad_values, tally
from .features import closed_volume
from .meshes import (
    HIGH,
    OWN,
    TINY,
    MeshInfo,
    describe,
    export_meshes,
    mesh_plan,
    unlisted_resolution_variables,
    z_level_counts,
)
from .model import DUMP_FILE, EXPECTED_FILE, Model

EXIT_OK, EXIT_FAILED, EXIT_ENVIRONMENT = 0, 1, 2
CROSSCHECK_TOLERANCE = 1e-9  # the dump's derived values must meet the formulas copied from the .scad
UNDEFINED_LINE = re.compile(r'^ECHO: "[PD] (\w+) undef"\s*$', re.MULTILINE)
EXACT_KEYS = ("faces", "edges", "genus", "curve_kinds", "surface_kinds")  # of an example: compared exactly
VOLUME_TOLERANCE = 1e-9  # relative: a rebuilt example's volume against its recorded one
RECORDED_KEYS = (*EXACT_KEYS, "volume")
SCRIPTS = Path(__file__).resolve().parents[1]
EXAMPLES = SCRIPTS / "examples"
logger = logging.getLogger("scad2step")


class DumpError(RuntimeError):
    """OpenSCAD did not print the values, or they disagree with the .scad's formulas."""


class UsageError(RuntimeError):
    """The command's options do not go together; nothing was done."""


# ------------------------------------------------------------------ plumbing --
def configure_logging(verbose: bool) -> None:
    """Information to stdout without decoration (the lines carry their own labels),
    warnings and errors to stderr; tracebacks only when asked for.  The handlers are set up by
    the first call: a program that drives several commands in one process keeps them, while
    the verbosity follows each call."""
    for stream in (sys.stdout, sys.stderr):  # UTF-8 whatever the console's code page is
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    if logger.handlers:
        return
    out = logging.StreamHandler(sys.stdout)
    out.setFormatter(logging.Formatter("%(message)s"))
    out.addFilter(lambda record: record.levelno < logging.WARNING)
    err = logging.StreamHandler(sys.stderr)
    err.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    err.setLevel(logging.WARNING)
    logger.addHandler(out)
    logger.addHandler(err)


def load_model(directory: str) -> Model:
    return model.load_model(Path(directory))


def dump_values(model_: Model) -> dict[str, Any]:
    """Run OpenSCAD on the .scad plus the echo lines and return what it printed.  The .scad is
    passed on byte for byte (a file that is not UTF-8 text reaches OpenSCAD as it is)."""
    work = model_.work
    dump_scad = scad_values.write_dump_source(
        work / "dump.scad",
        model_.source.read_text(encoding="utf-8", errors="surrogateescape"),
        scad_values.DUMP_HELPERS,
        (model_.directory / DUMP_FILE).read_text(encoding="utf-8", errors="surrogateescape"),
    )
    target = work / "dump.echo"
    openscad = env.find_openscad()
    completed = env.run([openscad, "-o", target, dump_scad], cwd=work)
    printed = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
    errors, warnings = scad_values.complaints(completed.output, printed)
    for warning in warnings:
        logger.warning("OpenSCAD: %s", warning)
    if completed.returncode != 0 or not target.is_file() or errors:
        raise DumpError(
            "OpenSCAD failed on the dump.  "
            + (
                "\n".join(errors)
                if errors
                else "No explanation reached this script.  If `s2s meshes` works, the .scad itself is fine and "
                "OpenSCAD rejects the echo lines in dump_append.scad: a name the .scad does not define, or a "
                "value its formulas cannot compute.  To read OpenSCAD's own words (it prints them to a console "
                "only), run this yourself:\n" + f'  "{openscad}" -o "{target}" "{dump_scad}"'
            )
        )
    undefined = UNDEFINED_LINE.findall(printed)
    if undefined:
        raise DumpError(
            f"OpenSCAD printed 'undef' for {undefined}: an echo line names a variable or function "
            "the .scad does not have"
        )
    return _checked_values(model_, target)


def _checked_values(model_: Model, target: Path) -> dict[str, Any]:
    values = scad_values.parse_dump(target)
    if not values:
        raise DumpError("OpenSCAD printed no values: dump_append.scad has no echo lines of its own")
    try:
        gaps = model_.module.crosscheck(values)
    except KeyError as error:
        raise DumpError(
            f"crosscheck() in model.py needs the value {error}, but dump_append.scad does not make " "OpenSCAD print it"
        ) from error
    differences = {name: float(gap) for name, gap in gaps.items()}
    worst = max(differences.values(), default=0.0)
    if worst > CROSSCHECK_TOLERANCE:
        raise DumpError(
            "the dump disagrees with the formulas copied from the .scad "
            f"(largest gap {worst:g} in {max(differences, key=differences.get)}): one of the two was misread"
        )
    (model_.work / "values.json").write_text(json.dumps(values, indent=1), encoding="utf-8")
    return values


# ------------------------------------------------------------------ commands --
def pillow_version() -> str:
    """Pillow's version: the kernel draws its pictures and its depth maps with it.  MissingTool
    when the Python running the script does not have it."""
    try:
        module = importlib.import_module("PIL")
    except ImportError as error:
        raise env.MissingTool(
            f"the Python running this script ({sys.executable}) cannot import Pillow ({error}). FreeCAD's "
            "own Python normally brings it along; otherwise install it into that Python"
        ) from error
    return str(getattr(module, "__version__", "unknown"))


def command_env(arguments: argparse.Namespace) -> int:
    openscad = env.find_openscad()
    logger.info("OpenSCAD   %s (%s)", openscad, env.run([openscad, "--version"]).output.strip())
    logger.info("scratch    %s", env.work_root())
    if not str(env.work_root()).isascii():
        logger.warning("the scratch folder's path is not ASCII: OpenSCAD may refuse it (set TEMP to an ASCII folder)")
    try:
        freecad_python = env.find_freecad_python()
    except env.MissingTool as error:
        logger.error("%s", error)
        return EXIT_ENVIRONMENT
    logger.info("FreeCAD    %s (module directory %s)", freecad_python, env.free_cad_bin(freecad_python))
    from . import brep  # loads FreeCAD, so only now that it is found

    try:
        pillow = pillow_version()
    except env.MissingTool as error:
        logger.error("%s", error)
        return EXIT_ENVIRONMENT
    logger.info(
        "           FreeCAD %s, Python %s, numpy %s, Pillow %s, %d bit",
        ".".join(str(part) for part in brep.FREECAD.Version()[:3]),
        ".".join(str(part) for part in sys.version_info[:3]),
        np.__version__,
        pillow,
        struct.calcsize("P") * 8,
    )
    return EXIT_OK


def command_new(arguments: argparse.Namespace) -> int:
    folder = model.scaffold(Path(arguments.model_dir), Path(arguments.source), arguments.name)
    name = model.load_model(folder).name
    logger.info("MODEL %s in %s (source copied, its sha256 recorded)", name, folder)
    logger.info(
        "Next: put every resolution variable of the .scad into FN_VARIABLES of model.py (the template lists $fn "
        "only); `s2s meshes` then shows what OpenSCAD renders, after which come dump_append.scad and model.py"
    )
    if not arguments.name and Path(arguments.source).stem != name:
        logger.warning(
            "the .scad's own name could not be used as it is, so the model is called %s: give it the name you "
            "want with --name (ASCII letters, digits, '-', '_' and '.')",
            name,
        )
    return EXIT_OK


def _warn_unlisted_resolution_variables(model_: Model) -> None:
    """The fine meshes raise only the variables FN_VARIABLES lists; any other one the .scad uses keeps
    the .scad's own value there, so that much of those meshes stays coarse."""
    source = model_.source.read_text(encoding="utf-8", errors="replace")  # never keeps the renders from running
    for line, variable in unlisted_resolution_variables(source, list(model_.module.FN_VARIABLES)):
        logger.warning(
            "the .scad sets a resolution from %s (line %d) and FN_VARIABLES in model.py does not list it: the "
            "fine meshes keep the .scad's own value there. Add it to FN_VARIABLES, then run `meshes` again",
            variable,
            line,
        )


def command_meshes(arguments: argparse.Namespace) -> int:
    model_ = load_model(arguments.model_dir)
    _warn_unlisted_resolution_variables(model_)
    meshes = export_meshes(model_)
    for mesh in meshes.values():
        logger.info("MESH %s", describe(mesh))
    major, minor = z_level_counts(meshes[OWN])
    for height, count in major:
        logger.info("HEIGHT z=%-10.6f %5d vertices", height, count)
    if minor:
        logger.info(
            "HEIGHT and %d more heights from %.6f to %.6f with at most %d vertices each: "
            "a mesh sampling a tilted or curved surface",
            len(minor),
            minor[0][0],
            minor[-1][0],
            max(count for _, count in minor),
        )
    logger.info(
        "OpenSCAD puts vertices only where the cross-section changes: these heights are where the "
        "part's features start and end"
    )
    return EXIT_OK


def command_dump(arguments: argparse.Namespace) -> int:
    values = dump_values(load_model(arguments.model_dir))
    for name in sorted(values):
        logger.info("VALUE %-32s %s", name, values[name])
    return EXIT_OK


def _log_volumes(
    model_: Model,
    additive: list[Any],
    subtractive: list[Any],
    rendered: dict[str, MeshInfo] | None = None,
    declared_mm3: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Every feature's volume, what they add up to, and how OpenSCAD's meshes compare with that,
    judged as `verify` judges the STEP later (the comparison is returned).  The meshes are those
    of `rendered`, or the ones `s2s meshes` left in the work folder."""
    for feature in (*additive, *subtractive):
        logger.info("VOLUME %s %-32s %14.6f mm3", "+" if feature.is_additive else "-", feature.label, feature.volume())
    total = closed_volume(additive, subtractive)
    logger.info("TOTAL   the features add up to %.6f mm3", total)
    volumes = {tag: mesh.volume for tag, mesh in (rendered or {}).items()}
    segments = {tag: mesh.segments for tag, mesh in (rendered or {}).items()}
    plan = mesh_plan(model_)
    for tag in (OWN, HIGH, TINY):
        mesh = model_.work / f"{tag}.stl"
        if tag not in volumes and tag in plan and mesh.is_file():  # one that `s2s meshes` left behind
            volumes[tag] = meshlib.mesh_volume(meshlib.load_stl(mesh))
            segments[tag] = plan[tag][0]
    report = tally.compare(total, volumes, segments, declared_mm3 or {})
    for tag, entry in report["meshes"].items():
        logger.info(
            "MESH    %-4s OpenSCAD %.6f mm3, difference %+.6f mm3%s",
            tag,
            entry["openscad"],
            entry["difference"],
            tally.tail(entry),
        )
    tally.log_verdict(report)
    return report


def command_volumes(arguments: argparse.Namespace) -> int:
    """Seconds instead of the minutes of `all`: do the features add up to what OpenSCAD renders?
    Needs no FreeCAD.  OpenSCAD renders the meshes afresh, so they follow the model.py of this
    moment, FN_VARIABLES and TINY_OVERRIDES included.  Exit code 1 when a fine mesh does not meet
    the features."""
    model_ = load_model(arguments.model_dir)
    additive, subtractive = model_.features(dump_values(model_))
    declared = {tag: float(value) for tag, value in dict(model_.setting("ARTEFACT_MM3", {})).items()}
    report = _log_volumes(model_, additive, subtractive, export_meshes(model_), declared)
    return EXIT_OK if report["passed"] else EXIT_FAILED


def _log_step(metrics: dict[str, Any], name: str, extra: str = "") -> None:
    """What was built: its size and the kinds of its faces and edges (the numbers to report)."""
    low = tuple(f"{round(value, 4) + 0.0:.4f}" for value in metrics["bbox"][:3])  # + 0 drops -0.0
    high = tuple(f"{round(value, 4) + 0.0:.4f}" for value in metrics["bbox"][3:])
    logger.info(
        "STEP %s: one solid, %d faces, %d edges, genus %d, volume %.6f mm3%s",
        name,
        metrics["faces"],
        metrics["edges"],
        metrics["genus"],
        metrics["volume"],
        extra,
    )
    logger.info("SURFACES %s", metrics["surface_kinds"])
    logger.info("CURVES   %s", metrics["curve_kinds"])
    logger.info("HEIGHTS of the STEP's edges: %s", metrics["z_levels"])
    logger.info("SIZE     from %s to %s mm, largest tolerance %.1e", low, high, metrics["max_tolerance"])


def command_build(arguments: argparse.Namespace) -> int:
    from . import build  # loads FreeCAD

    model_ = load_model(arguments.model_dir)
    metrics = build.build(model_, dump_values(model_))
    _log_step(metrics, model_.name, f" (the features add up to {metrics['closed_volume']:.6f})")
    return EXIT_OK


def _log_verdict(report: dict[str, Any]) -> int:
    logger.info("VERDICT %s", "PASS" if report["passed"] else "FAIL: " + ", ".join(report["failed"]))
    return EXIT_OK if report["passed"] else EXIT_FAILED


def command_verify(arguments: argparse.Namespace) -> int:
    from . import verify  # loads FreeCAD

    pillow_version()  # the pictures need it: a missing one is reported now, not after minutes of rendering
    model_ = load_model(arguments.model_dir)
    if not (model_.work / f"{model_.name}.step").is_file():  # looked for before minutes of rendering
        raise verify.VerifyError(f"no STEP built for {model_.name}: run `s2s build` (or `s2s all`) first")
    report = verify.verify(model_, dump_values(model_), export_meshes(model_))
    logger.info("REPORT   %s", model_.work / verify.REPORT_FILE)
    return _log_verdict(report)


def command_all(arguments: argparse.Namespace) -> int:
    from . import build, verify  # loads FreeCAD

    pillow_version()  # the pictures need it: a missing one is reported now, not after minutes of rendering
    model_ = load_model(arguments.model_dir)
    values = dump_values(model_)
    metrics = build.build(model_, values)
    _log_step(metrics, model_.name)
    return _log_verdict(verify.verify(model_, values, export_meshes(model_)))


def command_deliver(arguments: argparse.Namespace) -> int:
    from . import deliver  # loads FreeCAD only when the copy is read back

    deliver.deliver(load_model(arguments.model_dir), Path(arguments.folder), arguments.as_name)
    return EXIT_OK


def _compare_expected(metrics: dict[str, Any], expected: dict[str, Any]) -> list[str]:
    """Where a rebuilt example departs from its recorded numbers: everything exactly, the volume
    to within rounding."""
    problems = [
        f"{key}: {metrics[key]} instead of {expected[key]}" for key in EXACT_KEYS if metrics[key] != expected[key]
    ]
    if abs(metrics["volume"] - expected["volume"]) > VOLUME_TOLERANCE * expected["volume"]:
        problems.append(f"volume {metrics['volume']!r} instead of {expected['volume']!r}")
    return problems


def _selftest_one(directory: Path, quick: bool, record: bool) -> list[str]:
    from . import build, verify  # loads FreeCAD

    model_ = model.load_model(directory)
    values = dump_values(model_)
    metrics = build.build(model_, values)
    expected = model.expected(model_)
    if expected is None and not record:
        return [f"{model_.name}: no {EXPECTED_FILE} (only the bundled examples are self-tested)"]
    report = None if quick and not record else verify.verify(model_, values, export_meshes(model_))
    passed = report is None or report["passed"]
    if record:
        if not passed:
            return [f"{model_.name}: not recorded, the verification against OpenSCAD did not pass"]
        recorded = {key: metrics[key] for key in RECORDED_KEYS}
        recorded["step_sha256_without_timestamp"] = metrics["step_file"]["sha256_without_timestamp"]
        (directory / EXPECTED_FILE).write_text(json.dumps(recorded, indent=1) + "\n", encoding="utf-8")
        logger.info("RECORDED %s in %s", model_.name, directory / EXPECTED_FILE)
        return []
    problems = _compare_expected(metrics, expected)
    if metrics["step_file"]["sha256_without_timestamp"] != expected.get("step_sha256_without_timestamp"):
        logger.warning(
            "%s: the STEP text differs from the recorded one while the numbers agree (another OCCT "
            "version writes the same geometry differently)",
            model_.name,
        )
    if not passed:
        problems.append("the verification against OpenSCAD's meshes failed")
    logger.info("%s %s", "EXAMPLE-OK" if not problems else "EXAMPLE-FAILED", model_.name)
    return [f"{model_.name}: {problem}" for problem in problems]


def command_selftest(arguments: argparse.Namespace) -> int:
    if arguments.record and arguments.quick:
        raise UsageError("--record needs the full run: numbers are recorded only once the verification passed")
    examples = sorted(path.parent for path in EXAMPLES.glob("*/model.py"))
    if arguments.example:
        examples = [path for path in examples if path.name == arguments.example]
        if not examples:
            raise UsageError(f"no example called {arguments.example!r} in {EXAMPLES}")
    problems = [
        problem for directory in examples for problem in _selftest_one(directory, arguments.quick, arguments.record)
    ]
    if problems:
        for problem in problems:
            logger.error("%s", problem)
        logger.error(
            "SELFTEST-FAILED %d of %d examples", len({problem.split(":")[0] for problem in problems}), len(examples)
        )
        return EXIT_FAILED
    logger.info("SELFTEST-OK %d examples%s", len(examples), " (quick: without the meshes)" if arguments.quick else "")
    return EXIT_OK


# --------------------------------------------------------------------- main --
def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="s2s",
        description="Turn an OpenSCAD model into an exact STEP and prove it "
        "against OpenSCAD's own meshes (see SKILL.md).",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="show tracebacks")
    _add_commands(parser.add_subparsers(dest="command", required=True, metavar="<command>"))
    return parser


def _add_commands(commands: Any) -> None:
    """Every command.  Each accepts -v after its name as well; left out there, -v keeps the value
    given before the command."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS, help="show tracebacks")
    commands.add_parser("env", help="where OpenSCAD and FreeCAD are", parents=[common]).set_defaults(
        handler=command_env
    )
    new = commands.add_parser("new", help="start a conversion from a .scad", parents=[common])
    new.add_argument("model_dir", metavar="model_folder", help="folder to create (must be empty or absent)")
    new.add_argument("source", metavar="file.scad", help="the model to convert (it is copied, never changed)")
    new.add_argument(
        "--name",
        help="STEP product and file name; default: the .scad's name with what is not ASCII replaced "
        "(by 'part' when nothing is left)",
    )
    new.set_defaults(handler=command_new)
    for name, help_text, handler in (
        ("meshes", "render what OpenSCAD makes of the .scad: heights, volume, genus", command_meshes),
        ("dump", "print every value OpenSCAD computes, at full precision", command_dump),
        ("volumes", "each feature's volume and their total, judged against OpenSCAD's fresh meshes", command_volumes),
        ("build", "build the solid, check it and write the STEP", command_build),
        ("verify", "check the STEP against OpenSCAD's meshes; pictures in the scratch folder", command_verify),
        ("all", "dump, build and verify in one go", command_all),
    ):
        command = commands.add_parser(name, help=help_text, parents=[common])
        command.add_argument("model_dir", metavar="model_folder")
        command.set_defaults(handler=handler)
    deliver_command = commands.add_parser("deliver", help="copy the STEP into the user's folder", parents=[common])
    deliver_command.add_argument("model_dir", metavar="model_folder")
    deliver_command.add_argument("folder", help="where the STEP goes (the user's folder)")
    deliver_command.add_argument(
        "--as", dest="as_name", metavar="file.step", help="another file name ending in .step (never overwrites)"
    )
    deliver_command.set_defaults(handler=command_deliver)
    selftest = commands.add_parser(
        "selftest", help="the bundled examples reproduce their recorded numbers", parents=[common]
    )
    selftest.add_argument("--quick", action="store_true", help="skip the meshes (seconds instead of minutes)")
    selftest.add_argument("--example", help="only this example")
    selftest.add_argument(
        "--record",
        action="store_true",
        help="write down the numbers of the examples' current build (maintainer, after a full PASS)",
    )
    selftest.set_defaults(handler=command_selftest)


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    configure_logging(arguments.verbose)
    handler: Callable[[argparse.Namespace], int] = arguments.handler
    try:
        return handler(arguments)
    except env.MissingTool as error:
        logger.error("%s", error)
        return EXIT_ENVIRONMENT
    except Exception as error:  # noqa: BLE001 - one place, one message, one exit code
        if arguments.verbose:
            traceback.print_exc()
        logger.error("%s", error)
        if not (type(error).__module__.startswith("scad2step.") and type(error).__name__.endswith("Error")):
            logger.error("(%s; rerun with -v for the traceback)", type(error).__name__)
        return EXIT_FAILED
