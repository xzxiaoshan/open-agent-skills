# -*- coding: utf-8 -*-
"""A conversion recipe, called a model: one folder holding

    source.scad         a copy of the user's .scad (never touched again)
    model.py            what the part is made of (features), plus a few settings
    dump_append.scad    echo lines that make OpenSCAD print every value the model reads
    model.json          the name, and where the original .scad came from with its finger print
    expected.json       (examples only) the numbers a rebuild must reproduce

The commands keep what they make in the scratch folder of the model (Model.work): the STEP, and
report.json once `s2s verify` has checked it.  `s2s new` scaffolds the folder; the agent fills in
the three parts; `s2s all` does the rest.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from . import env
from .features import Feature

SOURCE_FILE = "source.scad"
MODEL_FILE = "model.py"
DUMP_FILE = "dump_append.scad"
INFO_FILE = "model.json"
EXPECTED_FILE = "expected.json"
REPORT_FILE = "report.json"  # in the work folder: the verdict of the last `s2s verify`
PICTURE_MESH_FILE = "step_mesh.stl"  # in the work folder: the STEP tessellated, for the pictures and the depth maps
STEP_SUFFIXES = (".step", ".stp")  # what a delivered file is called
TEMPLATES = Path(__file__).resolve().parent / "templates"
REQUIRED = ("NAME", "FN_VARIABLES", "OWN_SEGMENTS", "crosscheck", "additive", "subtractive")
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DEFAULT_HIGH_SEGMENTS = 1440
DEFAULT_ALLOWED_SURFACES = ("Plane", "Cylinder", "Cone")
DEFAULT_ALLOWED_CURVES = ("Line", "Circle", "Parabola", "Ellipse", "Hyperbola")


class ModelError(RuntimeError):
    """The model folder is incomplete, or its model.py does not say what is needed."""


@dataclass(frozen=True)
class Model:
    """A loaded model folder."""

    directory: Path
    info: dict[str, Any]
    module: ModuleType

    @property
    def name(self) -> str:
        return str(self.module.NAME)

    @property
    def key(self) -> str:
        """Eight hex digits of the model folder's path: models that share a name (two copies of
        one .scad, two names that could not be made ASCII) keep scratch folders of their own."""
        return hashlib.sha256(os.path.normcase(str(self.directory)).encode("utf-8")).hexdigest()[:8]

    @property
    def source(self) -> Path:
        return self.directory / SOURCE_FILE

    @property
    def work(self) -> Path:
        """The scratch folder of this model (an ASCII path, the same from command to command)."""
        folder = env.work_root() / f"{self.name}-{self.key}"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def setting(self, name: str, default: Any) -> Any:
        return getattr(self.module, name, default)

    def features(self, values: dict[str, Any]) -> tuple[list[Feature], list[Feature]]:
        additive = list(self.module.additive(values))
        subtractive = list(self.module.subtractive(values))
        for feature in (*additive, *subtractive):
            if not isinstance(feature, Feature):
                raise ModelError(f"{self.name}: {feature!r} is not a feature (label, is_additive, curves, volume)")
        return additive, subtractive


def _load_module(directory: Path) -> ModuleType:
    """Import model.py as a normal module (it may import FreeCAD itself for custom solids)."""
    path = directory / MODEL_FILE
    if not path.is_file():
        raise ModelError(f"no {MODEL_FILE} in {directory}: start with `s2s new <folder> <file.scad>`")
    scripts = str(Path(__file__).resolve().parents[1])
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    spec = importlib.util.spec_from_file_location("s2s_model", path)
    if spec is None or spec.loader is None:
        raise ModelError(f"cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_model(directory: Path) -> Model:
    """Read model.json and import model.py, checking that everything needed is there."""
    directory = Path(directory).resolve()
    info_path = directory / INFO_FILE
    if not info_path.is_file():
        raise ModelError(f"no {INFO_FILE} in {directory}: this is not a model folder (see `s2s new`)")
    info = json.loads(info_path.read_text(encoding="utf-8"))
    module = _load_module(directory)
    missing = [name for name in REQUIRED if not hasattr(module, name)]
    if missing:
        raise ModelError(f"{directory / MODEL_FILE} lacks {', '.join(missing)}")
    name = str(module.NAME)
    if not NAME_PATTERN.match(name):
        raise ModelError(
            f"NAME {name!r} must be ASCII letters, digits, '-', '_' or '.' (it names the STEP product); "
            f"the file itself can get any name with `s2s deliver --as`"
        )
    return Model(directory, info, module)


def _ascii_name(stem: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-.")
    return cleaned if NAME_PATTERN.match(cleaned) else "part"


def scaffold(model_dir: Path, source: Path, name: str | None) -> Path:
    """Create a model folder for a .scad: a copy of the source, the templates, model.json."""
    source = Path(source).resolve()
    if not source.is_file():
        raise ModelError(f"not a file: {source}")
    if model_dir.exists() and any(model_dir.iterdir()):
        raise ModelError(f"{model_dir} already holds files: pick an empty folder (nothing is overwritten)")
    name = name or _ascii_name(source.stem)
    if not NAME_PATTERN.match(name):
        raise ModelError(f"name {name!r}: ASCII letters, digits, '-', '_' and '.' only")
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / SOURCE_FILE).write_bytes(source.read_bytes())
    (model_dir / MODEL_FILE).write_text(
        (TEMPLATES / "model_template.py").read_text(encoding="utf-8").replace("__NAME__", name),
        encoding="utf-8",
        newline="\n",
    )
    (model_dir / DUMP_FILE).write_text(
        (TEMPLATES / "dump_append_template.scad").read_text(encoding="utf-8"), encoding="utf-8", newline="\n"
    )
    info = {
        "name": name,
        "source": {"path": str(source), "sha256": env.sha256_of(source), "bytes": source.stat().st_size},
        "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    (model_dir / INFO_FILE).write_text(json.dumps(info, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return model_dir


def expected(model: Model) -> dict[str, Any] | None:
    """The numbers an example must reproduce, or None for a model that is not an example."""
    path = model.directory / EXPECTED_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
