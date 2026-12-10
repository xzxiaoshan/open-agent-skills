# -*- coding: utf-8 -*-
"""Reference meshes (the pure parts of meshes.py): the plan of the renders, OpenSCAD's own
verdict in its log, and the HEIGHT table of `s2s meshes`."""

from __future__ import annotations

import logging
import struct
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from scad2step import cli, meshes, model  # noqa: E402

pytestmark = pytest.mark.unit

# a 10 mm cube as 12 triangles
CORNERS = np.array([(x, y, z) for z in (0.0, 10.0) for y in (0.0, 10.0) for x in (0.0, 10.0)])
BOX = np.array(
    [
        [CORNERS[a], CORNERS[b], CORNERS[c]]
        for a, b, c in (
            (0, 2, 3),
            (0, 3, 1),
            (4, 5, 7),
            (4, 7, 6),
            (0, 1, 5),
            (0, 5, 4),
            (2, 6, 7),
            (2, 7, 3),
            (0, 4, 6),
            (0, 6, 2),
            (1, 3, 7),
            (1, 7, 5),
        )
    ]
)
MANIFOLD_LOG = "Geometries in cache: 5\nTop level object is a 3D object (manifold)\nGenus: 3\n"


def fake_model(**settings: object) -> SimpleNamespace:
    """Stands in for a loaded model: its settings are read through setting(), as with a Model."""
    return SimpleNamespace(
        setting=lambda name, default: settings.get(name, default),
        module=SimpleNamespace(FN_VARIABLES=["$fn"], OWN_SEGMENTS=48),
    )


def mesh_at(*levels: tuple[float, int]) -> meshes.MeshInfo:
    """A mesh whose vertices sit at the given (height, how many) levels."""
    vertices = np.array([(float(index), 0.0, height) for height, count in levels for index in range(count)])
    return meshes.MeshInfo(meshes.OWN, Path("own.stl"), 48, 12, 100.0, 1, vertices)


def write_stl(path: Path, triangles: np.ndarray) -> None:
    with open(path, "wb") as stream:
        stream.write(b"box".ljust(80, b"\0") + struct.pack("<I", len(triangles)))
        for a, b, c in triangles:
            stream.write(struct.pack("<12fH", 0.0, 0.0, 1.0, *a, *b, *c, 0))


def test_mesh_plan_raises_every_resolution_variable_for_the_fine_mesh() -> None:
    assert meshes.mesh_plan(fake_model()) == {meshes.OWN: (48, []), meshes.HIGH: (1440, ["$fn=1440"])}


def test_mesh_plan_adds_a_tiny_mesh_only_for_declared_epsilon_constants() -> None:
    model = fake_model(HIGH_SEGMENTS=720, TINY_OVERRIDES={"_EPS": 1e-5})
    model.module.FN_VARIABLES = ["$fn", "$SMOOTH"]
    plan = meshes.mesh_plan(model)
    assert plan[meshes.HIGH] == (720, ["$fn=720", "$SMOOTH=720"])
    assert plan[meshes.TINY] == (720, ["$fn=720", "$SMOOTH=720", "_EPS=1e-05"])
    assert meshes.TINY not in meshes.mesh_plan(fake_model())


def test_heights_with_many_vertices_are_features_and_the_rest_is_sampling() -> None:
    major, minor = meshes.z_level_counts(mesh_at((0.0, 163), (0.6, 127), (1.1, 2), (4.7, 4), (6.0, 216)))
    assert major == [(0.0, 163), (0.6, 127), (6.0, 216)]
    assert minor == [(1.1, 2), (4.7, 4)]


def test_describe_names_the_mesh() -> None:
    assert (
        meshes.describe(mesh_at((0.0, 8)))
        == "own: 12 triangles, 48 segments per circle, volume 100.000000 mm3, genus 1"
    )


def test_a_mesh_is_read_together_with_openscad_s_own_verdict(tmp_path: Path) -> None:
    path = tmp_path / "own.stl"
    write_stl(path, BOX)
    mesh = meshes._read_mesh("own", path, 48, MANIFOLD_LOG)
    assert (mesh.tag, mesh.triangles, mesh.genus) == ("own", 12, 3)
    assert mesh.volume == pytest.approx(1000.0, abs=1e-9)
    assert len(mesh.vertices) == 8


def test_a_render_that_is_not_a_closed_solid_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "own.stl"
    write_stl(path, BOX)
    with pytest.raises(meshes.MeshError, match="not a manifold"):
        meshes._read_mesh("own", path, 48, "Top level object is a 3D object (non-manifold)")


def test_a_log_without_openscad_s_summary_is_a_warning_not_a_verdict(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Another OpenSCAD version may word its summary differently: the mesh is read as it is."""
    path = tmp_path / "own.stl"
    write_stl(path, BOX)
    with caplog.at_level(logging.WARNING, logger="scad2step.meshes"):
        mesh = meshes._read_mesh("own", path, 48, "nothing of the usual wording")
    assert (mesh.triangles, mesh.genus) == (12, None)
    assert "summary line was not found" in caplog.text


def test_an_empty_render_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "own.stl"
    write_stl(path, BOX[:0])
    with pytest.raises(meshes.MeshError, match="empty"):
        meshes._read_mesh("own", path, 48, MANIFOLD_LOG)


SCAD_WITH_TWO_RESOLUTIONS = """\
$fn = 96;                       // holes
$FN_OUTLINE = 240;              // outlines
/* commented out, whatever it sets:
$fn = $GHOST;
*/
module outline() {
    $fn = $FN_OUTLINE;          // line 7
    circle(r = 5);
}
module ghost() { $fn=$SMOOTH; circle(1); }   // line 10
// $fn = $COMMENT;
if (r <= $fn) echo($fn == $SMOOTH ? 1 : 0);
"""


def test_resolution_variables_the_model_does_not_list_are_named_with_their_line() -> None:
    assert meshes.unlisted_resolution_variables(SCAD_WITH_TWO_RESOLUTIONS, ["$fn"]) == [
        (7, "$FN_OUTLINE"),
        (10, "$SMOOTH"),
    ]
    assert meshes.unlisted_resolution_variables(SCAD_WITH_TWO_RESOLUTIONS, ["$fn", "$FN_OUTLINE", "$SMOOTH"]) == []


def test_a_default_fn_the_model_does_not_list_is_named_too() -> None:
    assert meshes.unlisted_resolution_variables("$fn = 48;\n", []) == [(1, "$fn")]


def test_meshes_warns_about_every_resolution_variable_the_model_does_not_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    source = tmp_path / "part.scad"
    source.write_text(SCAD_WITH_TWO_RESOLUTIONS, encoding="utf-8")
    folder = model.scaffold(tmp_path / "model", source, "part")  # its template lists $fn only
    monkeypatch.setattr(cli, "export_meshes", lambda model_: {meshes.OWN: mesh_at((0.0, 8))})
    with caplog.at_level(logging.WARNING, logger="scad2step"):
        assert cli.command_meshes(SimpleNamespace(model_dir=str(folder))) == cli.EXIT_OK
    assert [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING] == [
        "the .scad sets a resolution from $FN_OUTLINE (line 7) and FN_VARIABLES in model.py does not list it: the "
        "fine meshes keep the .scad's own value there. Add it to FN_VARIABLES, then run `meshes` again",
        "the .scad sets a resolution from $SMOOTH (line 10) and FN_VARIABLES in model.py does not list it: the "
        "fine meshes keep the .scad's own value there. Add it to FN_VARIABLES, then run `meshes` again",
    ]
