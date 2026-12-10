# -*- coding: utf-8 -*-
"""The tally behind `s2s volumes`: every mesh against the features' total, and what a gap means."""

from __future__ import annotations

import logging
import math
from pathlib import Path

import numpy as np
import pytest
from scad2step import cli, meshes, model, tally, volumes  # noqa: E402

pytestmark = pytest.mark.unit

OWN, HIGH, TINY = meshes.OWN, meshes.HIGH, meshes.TINY
FINE, COARSE = 1440, 96
# the bundled cover example as `s2s volumes` sees it: its default render keeps 0.30 mm3 of late chamfers
COVER, COVER_HI, COVER_TINY = 19469.986895, 19470.288755, 19469.986606


def test_the_volume_limit_is_the_chords_in_both_senses_plus_the_declared_artefacts() -> None:
    chords = 1.05 * volumes.mesh_volume_share(FINE) * 1000.0
    assert tally.volume_limit(1000.0, FINE) == pytest.approx(0.02 + 2e-6 * 1000.0 + chords)
    assert tally.volume_limit(1000.0, FINE, 0.5) == pytest.approx(0.02 + 2e-6 * 1000.0 + chords + 0.5)
    assert tally.volume_limit(1000.0, COARSE) > tally.volume_limit(1000.0, FINE)  # fewer polygons, wider chords


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.173833, 0.18),
        (0.24292, 0.25),
        (2.7, 2.7),
        (2.71, 2.8),
        (0.0123, 0.013),
        (0.18, 0.18),
        (0.0, 0.0),
        (-1.0, 0.0),
    ],
)
def test_rounding_up_keeps_two_significant_digits(value: float, expected: float) -> None:
    assert tally.round_up(value) == pytest.approx(expected)


def test_the_tally_passes_when_the_fine_meshes_meet_the_features() -> None:
    renders = {OWN: 90.4, HIGH: 90.001, TINY: 89.9995}
    report = tally.compare(90.0, renders, {OWN: COARSE, HIGH: FINE, TINY: FINE}, {})
    assert report["passed"] and report["failed"] == [] and report["hints"] == []
    assert report["meshes"][OWN] == {  # a coarse mesh is reported, never judged
        "openscad": 90.4,
        "difference": pytest.approx(0.4),
        "limit": pytest.approx(tally.volume_limit(90.0, COARSE)),
        "judged": False,
        "passed": True,
    }
    assert report["meshes"][TINY]["judged"] is True


def test_a_gap_only_the_default_render_shows_is_declared_as_artefact() -> None:
    renders = {OWN: COVER_HI + 0.3, HIGH: COVER_HI, TINY: COVER_TINY}
    report = tally.compare(COVER, renders, {OWN: COARSE, HIGH: FINE, TINY: FINE}, {})
    assert not report["passed"] and report["failed"] == [HIGH]
    assert report["meshes"][TINY]["passed"]
    assert report["hints"] == [
        "The tiny mesh lies -0.000289 mm3 from the features and hi +0.301860 mm3: OpenSCAD's default render moves "
        'that much volume through its epsilon tricks. Declare ARTEFACT_MM3 = {"hi": 0.18} in model.py (the gap '
        "beyond the limit, rounded up), then run `s2s all`."
    ]


def test_a_declared_artefact_covers_the_gap() -> None:
    renders, fine = {HIGH: COVER_HI, TINY: COVER_TINY}, {HIGH: FINE, TINY: FINE}
    assert tally.compare(COVER, renders, fine, {"hi": 0.18})["passed"]
    too_little = tally.compare(COVER, renders, fine, {"hi": 0.1})
    assert too_little["failed"] == [HIGH] and '{"hi": 0.179}' in too_little["hints"][0]  # on top of the 0.1


def test_a_gap_the_tiny_mesh_shows_too_means_the_scad_was_misread() -> None:
    report = tally.compare(90.0, {OWN: 93.0, HIGH: 93.0, TINY: 93.001}, {OWN: COARSE, HIGH: FINE, TINY: FINE}, {})
    assert report["failed"] == [HIGH, TINY]
    assert len(report["hints"]) == 1 and "misreads the .scad" in report["hints"][0]
    assert "ARTEFACT_MM3" not in report["hints"][0]


def test_without_a_tiny_mesh_the_two_causes_cannot_be_told_apart() -> None:
    report = tally.compare(90.0, {OWN: 93.0, HIGH: 93.0}, {OWN: COARSE, HIGH: FINE}, {})
    assert report["failed"] == [HIGH]
    assert len(report["hints"]) == 1 and "TINY_OVERRIDES" in report["hints"][0]


def test_a_mesh_line_ends_with_its_limit_and_the_last_line_is_the_verdict(caplog: pytest.LogCaptureFixture) -> None:
    passing = tally.compare(90.0, {OWN: 90.4, HIGH: 90.001}, {OWN: COARSE, HIGH: FINE}, {})
    assert tally.tail(passing["meshes"][OWN]) == " (reported only: a coarse mesh's chords move a volume by themselves)"
    assert tally.tail(passing["meshes"][HIGH]) == f" (limit {tally.volume_limit(90.0, FINE):.6f})"
    with caplog.at_level(logging.INFO, logger="scad2step"):
        tally.log_verdict(passing)
        tally.log_verdict(tally.compare(90.0, {HIGH: 93.0}, {HIGH: FINE}, {}))
    assert [(record.levelno, record.getMessage()) for record in caplog.records] == [
        (logging.INFO, "TALLY   PASS"),
        (logging.WARNING, "HINT " + tally.UNDECIDED),
        (logging.INFO, "TALLY   FAIL: hi"),
    ]


# ---------------------------------------------------------------- through the command line --
MODEL_PY = """\
from scad2step import features as ft
from scad2step import outlines as ol

NAME = "part"
FN_VARIABLES = ["$fn"]
OWN_SEGMENTS = 32
{extra}


def crosscheck(values):
    return {{}}


def additive(values):
    return [ft.Prism(lambda inset: ol.circle((0.0, 0.0), 1.0 - inset), 0.0, 1.0, label="pin")]


def subtractive(values):
    return []
"""


def write_model(tmp_path: Path, extra: str = "") -> Path:
    source = tmp_path / "part.scad"
    source.write_text("cylinder(h = 1, r = 1);\n", encoding="utf-8")
    folder = model.scaffold(tmp_path / "model", source, "part")
    (folder / model.MODEL_FILE).write_text(MODEL_PY.format(extra=extra), encoding="utf-8")
    return folder


def open_scad_renders(monkeypatch: pytest.MonkeyPatch, **volumes_by_tag: float) -> None:
    """The dump succeeds and OpenSCAD's meshes have the volumes stated; nothing is run."""
    monkeypatch.setattr(cli, "dump_values", lambda model_: {"x": 1.0})
    monkeypatch.setattr(
        cli,
        "export_meshes",
        lambda model_: {
            tag: meshes.MeshInfo(tag, Path(f"{tag}.stl"), FINE, 12, volume, 0, np.zeros((0, 3)))
            for tag, volume in volumes_by_tag.items()
        },
    )


def test_volumes_lists_the_features_and_passes_when_the_fine_meshes_meet_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    open_scad_renders(monkeypatch, own=math.pi + 0.01, hi=math.pi, tiny=math.pi)
    with caplog.at_level(logging.INFO, logger="scad2step"):
        assert cli.main(["volumes", str(write_model(tmp_path))]) == cli.EXIT_OK
    limit = f"(limit {tally.volume_limit(math.pi, FINE):.6f})"
    assert [record.getMessage() for record in caplog.records] == [
        f"VOLUME {'+':<1} {'pin':<32} {math.pi:14.6f} mm3",
        f"TOTAL   the features add up to {math.pi:.6f} mm3",
        f"MESH    own  OpenSCAD {math.pi + 0.01:.6f} mm3, difference +0.010000 mm3 "
        "(reported only: a coarse mesh's chords move a volume by themselves)",
        f"MESH    hi   OpenSCAD {math.pi:.6f} mm3, difference +0.000000 mm3 {limit}",
        f"MESH    tiny OpenSCAD {math.pi:.6f} mm3, difference +0.000000 mm3 {limit}",
        "TALLY   PASS",
    ]


def test_volumes_fails_and_names_what_to_declare_when_only_the_default_render_is_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_scad_renders(monkeypatch, hi=math.pi + 0.25, tiny=math.pi)
    assert cli.main(["volumes", str(write_model(tmp_path))]) == cli.EXIT_FAILED


def test_volumes_honours_the_artefacts_the_model_declares(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    open_scad_renders(monkeypatch, hi=math.pi + 0.25, tiny=math.pi)
    folder = write_model(tmp_path)
    assert cli.main(["volumes", str(folder)]) == cli.EXIT_FAILED
    (folder / model.MODEL_FILE).write_text(MODEL_PY.format(extra='ARTEFACT_MM3 = {"hi": 0.3}'), encoding="utf-8")
    assert cli.main(["volumes", str(folder)]) == cli.EXIT_OK
