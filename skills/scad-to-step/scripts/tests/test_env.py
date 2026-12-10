# -*- coding: utf-8 -*-
"""Finding and running the tools, the scratch folder, file finger prints."""

from __future__ import annotations

import hashlib
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from scad2step import env  # noqa: E402

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def fresh_search() -> Iterator[None]:
    """Where the tools are is cached; every test starts (and ends) without a cached answer."""
    env.clear_cache()
    yield
    env.clear_cache()


def test_work_root_is_a_dedicated_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()  # conftest redirects work_root for every test; this one is about the real function
    monkeypatch.setattr(env.tempfile, "gettempdir", lambda: str(tmp_path))
    root = env.work_root()
    assert root == tmp_path / "scad-to-step"
    assert root.is_dir()
    assert env.work_root() == root  # the same folder from call to call


def test_tools_are_found() -> None:
    try:
        openscad, freecad = env.find_openscad(), env.find_freecad_python()
    except env.MissingTool as error:
        pytest.skip(str(error))
    assert openscad.is_file()
    assert freecad.is_file()


def test_environment_variables_override_the_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = tmp_path / "openscad.com"
    fake.write_bytes(b"")
    monkeypatch.setenv(env.OPENSCAD_EXE_ENV, str(fake))
    assert env.find_openscad() == fake
    monkeypatch.delenv(env.FREECAD_BIN_ENV, raising=False)
    fake_bin = tmp_path / "FreeCAD" / "bin"
    assert env.free_cad_bin(fake_bin / "python.exe") == fake_bin


def test_freecad_bin_is_honoured_only_when_it_holds_the_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module_folder = tmp_path / "lib"
    module_folder.mkdir()
    (module_folder / env.FREECAD_MODULE[0]).write_bytes(b"")
    interpreter = module_folder / env._python_name()
    interpreter.write_bytes(b"")
    monkeypatch.delenv(env.FREECAD_PYTHON_ENV, raising=False)
    monkeypatch.setenv(env.FREECAD_BIN_ENV, str(module_folder))
    assert env.free_cad_bin(tmp_path / "any" / "python.exe") == module_folder
    assert env.find_freecad_python() == interpreter


def test_a_wrong_freecad_bin_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty = tmp_path / "not_freecad"
    empty.mkdir()
    monkeypatch.setenv(env.FREECAD_BIN_ENV, str(empty))
    with pytest.raises(env.MissingTool, match="FREECAD_BIN"):
        env.free_cad_bin(tmp_path / "FreeCAD" / "bin" / "python.exe")


def test_a_missing_tool_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(env.OPENSCAD_EXE_ENV, str(tmp_path / "nowhere" / "openscad.com"))
    with pytest.raises(env.MissingTool, match="OpenSCAD"):
        env.find_openscad()


def test_run_captures_output() -> None:
    completed = env.run([sys.executable, "-c", "print('hello')"])
    assert completed.returncode == 0
    assert "hello" in completed.output


def test_run_reports_a_failure() -> None:
    completed = env.run([sys.executable, "-c", "raise SystemExit(3)"])
    assert completed.returncode == 3


def test_run_passes_an_extra_variable_and_keeps_the_rest_of_the_environment() -> None:
    script = (
        "import os, sys; print(os.environ.get('S2S_TEST_VALUE', 'unset'), bool(os.environ.get('PATH'))); "
        "sys.stdout.flush()"
    )
    completed = env.run([sys.executable, "-c", script], extra_env={"S2S_TEST_VALUE": "set"})
    assert completed.output.split() == ["set", "True"]


def test_sha256_of_a_file(tmp_path: Path) -> None:
    path = tmp_path / "part.step"
    path.write_bytes(b"ISO-10303-21;\n")
    digest = env.sha256_of(path)
    assert digest == hashlib.sha256(b"ISO-10303-21;\n").hexdigest()
    assert len(digest) == 64
