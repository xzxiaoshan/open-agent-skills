# -*- coding: utf-8 -*-
"""End to end, through FreeCAD's own Python and OpenSCAD:

  - the renderer works under FreeCAD's numpy (the unit tests run under another Python, and
    numpy 2 dropped methods that numpy 1 still has);
  - the bundled examples rebuild with their recorded numbers.
Needs OpenSCAD and FreeCAD; takes about a minute.  Do not run it while `s2s all` or a full
`s2s selftest` is running: they share the examples' scratch folders."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from scad2step import env  # noqa: E402

pytestmark = pytest.mark.integration

# a 10 x 8 x 4 box with outward-facing triangles, rendered and compared with itself
RENDER_SMOKE = """
import sys
sys.path.insert(0, sys.argv[1])
import numpy as np
from scad2step import render
corners = np.array([[x, y, z] for x in (0.0, 10.0) for y in (0.0, 8.0) for z in (0.0, 4.0)])
triangles = np.array([[corners[a], corners[b], corners[c]] for a, b, c in
                      ((0, 1, 3), (0, 3, 2), (4, 7, 5), (4, 6, 7), (0, 4, 5), (0, 5, 1),
                       (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 7, 3), (1, 5, 7))])
report = render.compare(triangles, triangles)
print("RENDER-SMOKE", np.__version__, report["passed"], len(report["views"]))
"""


def _freecad_python() -> str:
    try:
        return str(env.find_freecad_python())
    except env.MissingTool as error:
        pytest.skip(str(error))


def test_renderer_runs_under_freecads_numpy() -> None:
    completed = env.run([_freecad_python(), "-B", "-I", "-X", "utf8", "-c", RENDER_SMOKE, str(SCRIPTS)])
    lines = [line for line in completed.output.splitlines() if "RENDER-SMOKE" in line]
    assert lines, completed.output[-3000:]
    version, passed, views = lines[0].split()[1:]
    assert (passed, views) == ("True", "5")


def test_examples_rebuild_with_their_recorded_numbers() -> None:
    completed = env.run(
        [_freecad_python(), "-B", "-I", "-X", "utf8", str(SCRIPTS / "s2s.py"), "selftest", "--quick"], cwd=str(SCRIPTS)
    )
    assert completed.returncode == 0, completed.output[-3000:]
    assert "SELFTEST-OK" in completed.output


@pytest.mark.slow
def test_bracket_passes_the_verification_against_openscad() -> None:
    """The checks themselves against OpenSCAD's meshes: about 3 minutes (deselect with -m 'not slow')."""
    completed = env.run(
        [
            _freecad_python(),
            "-B",
            "-I",
            "-X",
            "utf8",
            str(SCRIPTS / "s2s.py"),
            "verify",
            str(SCRIPTS / "examples" / "bracket"),
        ],
        cwd=str(SCRIPTS),
    )
    assert completed.returncode == 0, completed.output[-3000:]
    assert "VERDICT PASS" in completed.output
