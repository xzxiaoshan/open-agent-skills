# -*- coding: utf-8 -*-
"""Model folder scaffolding, loading, validation and settings."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from scad2step import env, model  # noqa: E402

pytestmark = pytest.mark.unit


def test_scaffold_creates_a_loadable_model_folder(tmp_path: Path) -> None:
    source = tmp_path / "sample_part.scad"
    source.write_text("cube([10, 10, 4]);\n", encoding="utf-8")
    folder = tmp_path / "work"
    created = model.scaffold(folder, source, None)
    assert created == folder
    loaded = model.load_model(folder)
    assert loaded.name == "sample_part"
    assert loaded.source == folder / model.SOURCE_FILE
    assert loaded.setting("HIGH_SEGMENTS", 999) == model.DEFAULT_HIGH_SEGMENTS
    assert loaded.setting("NO_SUCH_SETTING", 42) == 42
    assert model.expected(loaded) is None
    assert re.fullmatch(r"[0-9a-f]{8}", loaded.key)


def test_the_scratch_folder_belongs_to_one_model_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(env, "work_root", lambda: tmp_path / "scratch")
    source = tmp_path / "端盖.scad"
    source.write_text("cube(5);\n", encoding="utf-8")
    first = model.load_model(model.scaffold(tmp_path / "a", source, None))
    second = model.load_model(model.scaffold(tmp_path / "b", source, None))
    assert first.name == second.name == "part"  # two models may share a name ...
    assert first.work != second.work  # ... but never the folder their STEP is kept in
    assert first.work == tmp_path / "scratch" / f"part-{first.key}" and first.work.is_dir()
    assert first.work == model.load_model(tmp_path / "a").work  # and it is the same from command to command


def test_scaffold_sanitizes_non_ascii_stem_and_validates_explicit_name(tmp_path: Path) -> None:
    source = tmp_path / "端盖.scad"
    source.write_text("cube(5);\n", encoding="utf-8")
    folder = tmp_path / "m1"
    model.scaffold(folder, source, None)
    assert model.load_model(folder).name == "part"

    with pytest.raises(model.ModelError, match="ASCII"):
        model.scaffold(tmp_path / "m2", source, "中文名")


def test_scaffold_refuses_missing_source_and_non_empty_folder(tmp_path: Path) -> None:
    with pytest.raises(model.ModelError, match="not a file"):
        model.scaffold(tmp_path / "m", tmp_path / "missing.scad", None)

    source = tmp_path / "box.scad"
    source.write_text("cube(2);\n", encoding="utf-8")
    folder = tmp_path / "nonempty"
    folder.mkdir()
    (folder / "keep.txt").write_text("x", encoding="utf-8")
    with pytest.raises(model.ModelError, match="already holds files"):
        model.scaffold(folder, source, None)


def test_load_model_reports_missing_files_and_bad_module(tmp_path: Path) -> None:
    with pytest.raises(model.ModelError, match="no model.json"):
        model.load_model(tmp_path)

    (tmp_path / model.INFO_FILE).write_text("{}", encoding="utf-8")
    with pytest.raises(model.ModelError, match="no model.py"):
        model.load_model(tmp_path)

    (tmp_path / model.MODEL_FILE).write_text('NAME = "ok"\n', encoding="utf-8")
    with pytest.raises(model.ModelError, match="lacks"):
        model.load_model(tmp_path)

    (tmp_path / model.MODEL_FILE).write_text(
        'NAME = "bad name!"\nFN_VARIABLES = ["$fn"]\nOWN_SEGMENTS = 32\n'
        "def crosscheck(v): return {}\ndef additive(v): return []\ndef subtractive(v): return []\n",
        encoding="utf-8",
    )
    with pytest.raises(model.ModelError, match="ASCII"):
        model.load_model(tmp_path)


def test_features_rejects_non_feature_objects_and_reads_expected(tmp_path: Path) -> None:
    source = tmp_path / "box.scad"
    source.write_text("cube(2);\n", encoding="utf-8")
    folder = tmp_path / "m"
    model.scaffold(folder, source, "demo")
    (folder / model.MODEL_FILE).write_text(
        'NAME = "demo"\nFN_VARIABLES = ["$fn"]\nOWN_SEGMENTS = 32\n'
        'def crosscheck(v): return {}\ndef additive(v): return ["not a feature"]\ndef subtractive(v): return []\n',
        encoding="utf-8",
    )
    loaded = model.load_model(folder)
    with pytest.raises(model.ModelError, match="not a feature"):
        loaded.features({})

    (folder / model.EXPECTED_FILE).write_text(json.dumps({"faces": 6}), encoding="utf-8")
    assert model.expected(loaded) == {"faces": 6}
