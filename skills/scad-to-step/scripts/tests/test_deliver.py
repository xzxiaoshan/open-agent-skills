# -*- coding: utf-8 -*-
"""Delivering without stepping on anything of the user's: the target's name, the source's
finger print, and the query for an open CAD window (the checks are pure Python)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from scad2step import deliver, env, model  # noqa: E402

pytestmark = pytest.mark.unit

SCRIPTS = Path(__file__).resolve().parents[1]


def test_delivery_path_defaults_to_the_model_s_name(tmp_path: Path) -> None:
    assert deliver.delivery_path(tmp_path, "bracket") == tmp_path / "bracket.step"


def test_delivery_path_accepts_another_step_name(tmp_path: Path) -> None:
    assert deliver.delivery_path(tmp_path, "bracket", "零件 step 2.STP") == tmp_path / "零件 step 2.STP"


@pytest.mark.parametrize(
    "file_name",
    ["", "零件", "part.txt", "../part.step", "sub/part.step", "..\\part.step", "C:part.step", "a:b.step", "p?rt.step"],
)
def test_delivery_path_refuses_what_is_not_a_plain_step_file_name(tmp_path: Path, file_name: str) -> None:
    with pytest.raises(deliver.DeliveryError):
        deliver.delivery_path(tmp_path, "bracket", file_name)


@pytest.mark.parametrize("file_name", ["NUL.step", "con.stp", "COM1.step", "lpt9.step"])
def test_delivery_path_refuses_the_names_windows_keeps_for_devices(tmp_path: Path, file_name: str) -> None:
    with pytest.raises(deliver.DeliveryError, match="device"):
        deliver.delivery_path(tmp_path, "bracket", file_name)


def verified_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[model.Model, Path, Path]:
    """A model whose work folder holds a STEP and the report of a verification that passed."""
    monkeypatch.setattr(env, "work_root", lambda: tmp_path / "scratch")
    source = tmp_path / "part.scad"
    source.write_text("cube([1, 1, 1]);\n", encoding="utf-8")
    loaded = model.load_model(model.scaffold(tmp_path / "model", source, "part"))
    step = loaded.work / "part.step"
    step.write_bytes(b"ISO-10303-21;\n")
    report = loaded.work / model.REPORT_FILE
    report.write_text(
        json.dumps({"passed": True, "failed": [], "model_folder": str(loaded.directory)}), encoding="utf-8"
    )
    return loaded, step, report


def test_only_a_step_that_passed_the_verification_may_be_delivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loaded, step, report = verified_model(tmp_path, monkeypatch)
    assert deliver.why_unverified(loaded) is None
    saved = report.read_bytes()
    report.unlink()
    assert deliver.why_unverified(loaded) == "it was never checked against OpenSCAD's meshes"
    report.write_text(json.dumps({"passed": False, "failed": ["levels", "volume"]}), encoding="utf-8")
    assert deliver.why_unverified(loaded) == "it failed the verification against OpenSCAD's meshes (levels, volume)"
    report.write_text(json.dumps({"passed": True, "model_folder": str(tmp_path / "elsewhere")}), encoding="utf-8")
    assert deliver.why_unverified(loaded) == "it was verified for another model folder"
    report.write_bytes(saved)
    later = step.stat().st_mtime + 10.0
    os.utime(step, (later, later))
    assert deliver.why_unverified(loaded) == "it was built again after it was last verified"


def test_the_copy_never_replaces_a_file(tmp_path: Path) -> None:
    source = tmp_path / "built.step"
    source.write_bytes(b"the built STEP")
    target = tmp_path / "part.step"
    target.write_bytes(b"someone else's file")
    with pytest.raises(deliver.DeliveryError, match="already exists"):
        deliver._copy_exclusive(source, target)
    assert target.read_bytes() == b"someone else's file"
    deliver._copy_exclusive(source, tmp_path / "copy.step")
    assert (tmp_path / "copy.step").read_bytes() == b"the built STEP"


def test_stale_source_names_the_copy_that_was_edited_or_removed(tmp_path: Path) -> None:
    source = tmp_path / "part.scad"
    source.write_text("cube([1, 1, 1]);\n", encoding="utf-8")
    loaded = model.load_model(model.scaffold(tmp_path / "model", source, "part"))
    assert deliver.stale_source(loaded) is None
    source.write_text("cube([2, 2, 2]);\n", encoding="utf-8")
    assert deliver.stale_source(loaded) == source
    source.unlink()
    assert deliver.stale_source(loaded) == source


def test_an_example_s_own_copy_is_its_source(tmp_path: Path) -> None:
    copy = tmp_path / "bracket"
    shutil.copytree(SCRIPTS / "examples" / "bracket", copy)
    loaded = model.load_model(copy)
    assert deliver.stale_source(loaded) is None
    (copy / model.SOURCE_FILE).write_text("// edited meanwhile\n", encoding="utf-8")
    assert deliver.stale_source(loaded) == copy / model.SOURCE_FILE


def test_no_file_name_can_change_the_query_for_an_open_cad_window() -> None:
    """The stem travels in an environment variable, never inside the PowerShell command text."""
    command, extra_env = deliver.cad_window_query("it's [x]; calc")
    assert command == ["powershell", "-NoProfile", "-Command", deliver.CAD_WINDOW_QUERY]
    assert extra_env == {"S2S_CAD_PROCESSES": deliver.CAD_PROCESS_PATTERN, "S2S_STEM": "it's [x]; calc"}
    assert "$env:S2S_STEM" in deliver.CAD_WINDOW_QUERY


@pytest.mark.skipif(not env.ON_WINDOWS, reason="PowerShell is only asked on Windows")
def test_the_cad_window_query_runs_for_a_file_name_full_of_quotes_and_wildcards() -> None:
    command, extra_env = deliver.cad_window_query("it's [x]; calc")
    completed = env.run(command, extra_env=extra_env)
    assert completed.returncode == 0, completed.output  # 0: the name was data to PowerShell, not syntax
    assert deliver.cad_windows_holding("it's [x]; calc") == []


def test_openscad_windows_are_not_mistaken_for_the_step_being_open() -> None:
    """OpenSCAD cannot open a STEP, but its window is titled after the .scad, which carries the
    STEP's own stem: counting it would refuse the usual delivery under the .scad's name."""
    assert "openscad" not in deliver.CAD_PROCESS_PATTERN.split("|")
    assert "freecad" in deliver.CAD_PROCESS_PATTERN.split("|")
