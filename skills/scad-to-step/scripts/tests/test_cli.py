# -*- coding: utf-8 -*-
"""The command line's pure logic: the dump's checks, the recording of examples, the preflight."""

from __future__ import annotations

import logging
import math
import re
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest
from scad2step import cli, env, features, model, outlines  # noqa: E402

pytestmark = pytest.mark.unit

SCRIPTS = Path(__file__).resolve().parents[1]
DUMP = 'ECHO: "P edge_chamfer 0 600000 0 0"\nECHO: "D chamfer 0 500000 0 0"\n'


@pytest.fixture(autouse=True)
def tools_are_looked_up_again() -> None:
    env.clear_cache()
    yield
    env.clear_cache()


def write_dump_model(tmp_path: Path, expected_chamfer: float) -> model.Model:
    """A model folder whose crosscheck() expects `chamfer` to be the given value."""
    source = tmp_path / "part.scad"
    source.write_text("cube([1, 1, 1]);\n", encoding="utf-8")
    folder = model.scaffold(tmp_path / "model", source, "part")
    (folder / model.MODEL_FILE).write_text(
        'NAME = "part"\nFN_VARIABLES = ["$fn"]\nOWN_SEGMENTS = 32\n'
        "def crosscheck(values):\n"
        f'    return {{"chamfer": abs(values["chamfer"] - {expected_chamfer!r})}}\n'
        "def additive(values):\n    return []\ndef subtractive(values):\n    return []\n",
        encoding="utf-8",
    )
    return model.load_model(folder)


def test_logging_is_configured_once() -> None:
    cli.configure_logging(False)
    handlers = list(cli.logger.handlers)
    cli.configure_logging(True)
    assert cli.logger.handlers == handlers
    assert cli.logger.level == logging.DEBUG


def test_undefined_values_in_the_dump_are_recognised() -> None:
    assert cli.UNDEFINED_LINE.findall('ECHO: "P x undef"\nECHO: "D y undef"\nECHO: "P z 1 0 0 0"\n') == ["x", "y"]


def test_dump_values_are_checked_and_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(env, "work_root", lambda: tmp_path / "scratch")
    model_ = write_dump_model(tmp_path, expected_chamfer=0.5)
    target = tmp_path / "dump.echo"
    target.write_text(DUMP, encoding="utf-8")
    assert cli._checked_values(model_, target) == {"edge_chamfer": 0.6, "chamfer": 0.5}
    assert (model_.work / "values.json").is_file()


def test_a_dump_that_disagrees_with_the_copied_formulas_stops_the_conversion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(env, "work_root", lambda: tmp_path / "scratch")
    model_ = write_dump_model(tmp_path, expected_chamfer=0.4)
    target = tmp_path / "dump.echo"
    target.write_text(DUMP, encoding="utf-8")
    with pytest.raises(cli.DumpError, match="largest gap 0.1 in chamfer"):
        cli._checked_values(model_, target)


def test_a_dump_without_values_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(env, "work_root", lambda: tmp_path / "scratch")
    model_ = write_dump_model(tmp_path, expected_chamfer=0.5)
    target = tmp_path / "dump.echo"
    target.write_text('ECHO: "板体 60 x 40"\n', encoding="utf-8")
    with pytest.raises(cli.DumpError, match="no values"):
        cli._checked_values(model_, target)


def test_a_crosscheck_that_needs_a_value_the_dump_does_not_print_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(env, "work_root", lambda: tmp_path / "scratch")
    model_ = write_dump_model(tmp_path, expected_chamfer=0.5)
    (model_.directory / model.MODEL_FILE).write_text(  # a crosscheck that reads what no echo line prints
        'NAME = "part"\nFN_VARIABLES = ["$fn"]\nOWN_SEGMENTS = 32\n'
        'def crosscheck(values):\n    return {"gap": abs(values["missing_value"] - 1.0)}\n'
        "def additive(values):\n    return []\ndef subtractive(values):\n    return []\n",
        encoding="utf-8",
    )
    target = tmp_path / "dump.echo"
    target.write_text(DUMP, encoding="utf-8")
    with pytest.raises(cli.DumpError, match="missing_value"):
        cli._checked_values(model.load_model(model_.directory), target)


def test_recorded_numbers_are_compared_exactly_but_for_the_volume() -> None:
    expected = {
        "faces": 52,
        "edges": 115,
        "genus": 3,
        "volume": 10310.072562587164,
        "curve_kinds": {},
        "surface_kinds": {},
    }
    same = dict(expected, volume=expected["volume"] + 1e-12)
    assert cli._compare_expected(same, expected) == []
    other = dict(expected, faces=53, volume=expected["volume"] + 1.0)
    assert cli._compare_expected(other, expected) == [
        "faces: 53 instead of 52",
        f"volume {other['volume']!r} instead of {expected['volume']!r}",
    ]


def test_pillow_is_reported_or_named_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.importlib, "import_module", lambda name: SimpleNamespace(__version__="9.9.9"))
    assert cli.pillow_version() == "9.9.9"

    def missing(name: str) -> None:
        raise ImportError(f"No module named {name!r}")

    monkeypatch.setattr(cli.importlib, "import_module", missing)
    with pytest.raises(env.MissingTool, match="Pillow"):
        cli.pillow_version()


def test_env_names_a_missing_tool_and_exits_with_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(env.OPENSCAD_EXE_ENV, str(tmp_path / "nowhere" / "openscad.com"))
    assert cli.main(["env"]) == cli.EXIT_ENVIRONMENT


def test_selftest_refuses_what_it_cannot_do_before_touching_the_examples(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR, logger="scad2step"):
        assert cli.main(["selftest", "--record", "--quick"]) == cli.EXIT_FAILED
        assert cli.main(["selftest", "--example", "no_such_example"]) == cli.EXIT_FAILED
    assert "rerun with -v" not in caplog.text  # a wrong option is not an internal error


def test_a_mistyped_command_line_prints_its_usage_and_exits_with_2(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        cli.main(["bulid", "somewhere"])
    assert stopped.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def write_box_stl(path: Path) -> None:
    """A 10 x 10 x 2 box as the 12 outward-facing triangles of a binary STL (volume 200 mm3)."""
    corners = {(a, b, c): (10.0 * a, 10.0 * b, 2.0 * c) for a in (0, 1) for b in (0, 1) for c in (0, 1)}
    faces = [
        ((0, 0, 0), (0, 1, 0), (1, 1, 0)),
        ((0, 0, 0), (1, 1, 0), (1, 0, 0)),  # bottom
        ((0, 0, 1), (1, 0, 1), (1, 1, 1)),
        ((0, 0, 1), (1, 1, 1), (0, 1, 1)),  # top
        ((0, 0, 0), (1, 0, 0), (1, 0, 1)),
        ((0, 0, 0), (1, 0, 1), (0, 0, 1)),  # y = 0
        ((0, 1, 0), (0, 1, 1), (1, 1, 1)),
        ((0, 1, 0), (1, 1, 1), (1, 1, 0)),  # y = 10
        ((0, 0, 0), (0, 0, 1), (0, 1, 1)),
        ((0, 0, 0), (0, 1, 1), (0, 1, 0)),  # x = 0
        ((1, 0, 0), (1, 1, 0), (1, 1, 1)),
        ((1, 0, 0), (1, 1, 1), (1, 0, 1)),  # x = 10
    ]
    with open(path, "wb") as stream:
        stream.write(b"box".ljust(80, b"\0") + struct.pack("<I", len(faces)))
        for face in faces:
            stream.write(struct.pack("<12fH", 0.0, 0.0, 0.0, *(v for corner in face for v in corners[corner]), 0))


def test_the_volume_check_lists_every_feature_and_compares_with_the_last_meshes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """`s2s volumes`: each feature on a line, their total, and the meshes still in the work folder."""
    monkeypatch.setattr(env, "work_root", lambda: tmp_path / "scratch")
    source = tmp_path / "part.scad"
    source.write_text("cube([10, 10, 2]);\n", encoding="utf-8")
    loaded = model.load_model(model.scaffold(tmp_path / "model", source, "part"))
    write_box_stl(loaded.work / "hi.stl")
    plate = features.Prism(
        lambda inset: outlines.polygon([(-5.0, -5.0), (5.0, -5.0), (5.0, 5.0), (-5.0, 5.0)]), 0.0, 2.0, label="plate"
    )
    bore = features.Cylinder((0.0, 0.0), 1.0, 0.0, 2.0, label="bore")  # the box of the mesh has no bore
    with caplog.at_level(logging.INFO, logger="scad2step"):
        cli._log_volumes(loaded, [plate], [bore])
    total = 200.0 - 2.0 * math.pi
    assert re.search(r"VOLUME \+ plate\s+200\.000000 mm3", caplog.text)
    assert re.search(r"VOLUME - bore\s+6\.283185 mm3", caplog.text)
    assert f"TOTAL   the features add up to {total:.6f} mm3" in caplog.text
    assert f"MESH    hi   OpenSCAD 200.000000 mm3, difference {200.0 - total:+.6f} mm3" in caplog.text
    assert "MESH    own" not in caplog.text  # only meshes that were rendered are compared
