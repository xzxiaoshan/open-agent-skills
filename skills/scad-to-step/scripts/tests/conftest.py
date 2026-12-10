# -*- coding: utf-8 -*-
"""Makes the kernel importable for the tests (they also run with `python -m pytest` from anywhere),
keeps the skill folder as it was delivered (no bytecode is written for what the tests import), and
keeps the real scratch root clean: a test gets the scratch root under its own temporary folder."""

import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import pytest  # noqa: E402
from scad2step import env  # noqa: E402


@pytest.fixture(autouse=True)
def scratch_root_under_the_test_s_own_temporary_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that reaches a model's work folder must leave nothing in the real scratch root (the
    system's temporary folder): work_root() answers with a folder under the test's own tmp_path."""
    monkeypatch.setattr(env, "work_root", lambda: tmp_path / "scad-to-step")
