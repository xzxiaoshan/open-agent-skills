# -*- coding: utf-8 -*-
"""Putting the STEP into the user's folder without stepping on anything of theirs.

The user keeps working while a conversion runs: the .scad may be edited, an older STEP may
have been renamed, a CAD program may hold the target open.  So nothing here overwrites, the
source's finger print is taken again right before the copy, the copy is created in a way that
cannot replace a file that appeared meanwhile, and only a STEP that passed the verification
against OpenSCAD's meshes is handed over at all.
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any

from . import env
from .model import REPORT_FILE, STEP_SUFFIXES, Model

logger = logging.getLogger(__name__)

# separators, a drive colon and the characters Windows forbids: a name without them is portable
FORBIDDEN_IN_FILE_NAME = '/\\:<>"|?*'
RESERVED_STEMS = frozenset(  # names Windows gives to devices, whatever the suffix
    {"CON", "PRN", "AUX", "NUL", *(f"{kind}{digit}" for kind in ("COM", "LPT") for digit in "123456789")}
)
# CAD programs that can hold the STEP itself open.  OpenSCAD is not among them: it cannot open a
# STEP, and with the .scad of the same name open in its window (the title carries the same stem)
# every delivery under that name would be refused.
CAD_PROCESS_PATTERN = "freecad|sldworks|fusion|inventor|solidedge|nx"
# Windows: titles of CAD windows that show the file's stem.  The stem and the list of processes
# travel in environment variables, never inside the command text, so no file name can alter the query.
CAD_WINDOW_QUERY = (
    "Get-Process | Where-Object { $_.ProcessName -match $env:S2S_CAD_PROCESSES -and "
    "$_.MainWindowTitle -like ('*' + [WildcardPattern]::Escape($env:S2S_STEM) + '*') } | "
    "Select-Object -ExpandProperty MainWindowTitle"
)
LEFT_ALONE = (
    "Deliver under another name with `--as`, or remove the old file yourself once the user agreed to replace it"
)


class DeliveryError(RuntimeError):
    """The STEP is not fit to deliver, or something in the user's folder or in the source changed;
    nothing was written."""


def delivery_path(folder: Path, name: str, file_name: str | None = None) -> Path:
    """Where the STEP goes: <folder>/<name>.step, or <folder>/<file_name> when another name is
    given.  Either way it must be a plain, portable file name ending in .step or .stp: nothing in
    it may lead out of the folder, and Windows must be able to create it."""
    file_name = f"{name}.step" if file_name is None else file_name
    if any(character in file_name for character in FORBIDDEN_IN_FILE_NAME):
        raise DeliveryError(
            f"{file_name!r} is not a plain file name: give the file's name only, without a folder "
            'or a drive (for example --as "bracket copy.step")'
        )
    if not file_name.lower().endswith(STEP_SUFFIXES):
        raise DeliveryError(
            f"{file_name!r} does not end in .step: a CAD program would not recognise the delivered file"
        )
    if Path(file_name).stem.upper() in RESERVED_STEMS:
        raise DeliveryError(f"{file_name!r} is a name Windows keeps for a device: choose another")
    return folder / file_name


def stale_source(model: Model) -> Path | None:
    """The file that was edited since `s2s new` copied it (None when all is as it was)."""
    original = Path(model.info["source"]["path"])
    if not original.is_absolute():  # an example: its own copy is the source
        original = model.directory / original
    recorded = str(model.info["source"]["sha256"])
    copies = [model.source] + ([original] if original.resolve() != model.source.resolve() else [])
    return next((path for path in copies if not path.is_file() or env.sha256_of(path) != recorded), None)


def cad_window_query(stem: str) -> tuple[list[str], dict[str, str]]:
    """The PowerShell call that lists CAD windows whose title contains `stem`, together with the
    environment variables it reads."""
    return ["powershell", "-NoProfile", "-Command", CAD_WINDOW_QUERY], {
        "S2S_CAD_PROCESSES": CAD_PROCESS_PATTERN,
        "S2S_STEM": stem,
    }


def cad_windows_holding(stem: str) -> list[str]:
    """Titles of CAD windows whose title contains `stem` (such a file is probably open).  Windows only."""
    if not env.ON_WINDOWS:
        return []
    command, extra_env = cad_window_query(stem)
    completed = env.run(command, extra_env=extra_env)
    if completed.returncode != 0:
        return []
    return [line for line in completed.output.splitlines() if line.strip()]


def why_unverified(model: Model) -> str | None:
    """Why the STEP in the work folder must not be delivered: it was never checked against
    OpenSCAD's meshes, it failed that check, it was checked for another model folder, or it was
    built again afterwards (None when it may be delivered)."""
    step, report_path = model.work / f"{model.name}.step", model.work / REPORT_FILE
    if not report_path.is_file():
        return "it was never checked against OpenSCAD's meshes"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if not report.get("passed"):
        return "it failed the verification against OpenSCAD's meshes (" + ", ".join(report.get("failed", [])) + ")"
    if report.get("model_folder", str(model.directory)) != str(model.directory):
        return "it was verified for another model folder"
    if report_path.stat().st_mtime < step.stat().st_mtime:
        return "it was built again after it was last verified"
    return None


def _refuse_unless_deliverable(model: Model, folder: Path, file_name: str | None) -> Path:
    """Every reason not to write anything, checked before the copy; returns where the STEP goes."""
    step = model.work / f"{model.name}.step"
    if not step.is_file():
        raise DeliveryError(f"no STEP built for {model.name}: run `s2s build` first")
    stale = stale_source(model)
    if stale is not None:
        raise DeliveryError(
            f"{stale} is not what was converted (its sha256 differs from the copy in the model "
            "folder): the .scad was changed or removed. Run `s2s all` on the new version, then deliver"
        )
    if not folder.is_dir():
        raise DeliveryError(f"not a folder: {folder}")
    target = delivery_path(folder, model.name, file_name)
    if target.exists():
        raise DeliveryError(f"{target} already exists and is left alone. {LEFT_ALONE}")
    holding = cad_windows_holding(target.stem)
    if holding:
        raise DeliveryError(
            f"a CAD program has a file called {target.stem} open ({holding[0].strip()}): deliver under "
            "another name with `--as`, so that nothing is written into an open document"
        )
    reason = why_unverified(model)
    if reason is not None:
        raise DeliveryError(
            f"the STEP for {model.name} is not delivered, {reason}: run `s2s all` and deliver only "
            "once it ends with VERDICT PASS"
        )
    return target


def _copy_exclusive(source: Path, target: Path) -> None:
    """Copy, creating the target: a file that appeared since the check above is left alone, and a
    copy that fails leaves nothing behind."""
    try:
        with open(source, "rb") as reading, open(target, "xb") as writing:
            shutil.copyfileobj(reading, writing)
    except FileExistsError as error:
        raise DeliveryError(f"{target} already exists and is left alone. {LEFT_ALONE}") from error
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def _describe_copy(step: Path, target: Path, model: Model) -> dict[str, Any]:
    """Read the copy back as one valid solid and describe it; a copy that does not is removed again."""
    from . import brep  # FreeCAD is loaded here: the checks before the copy do not need it

    try:
        digest = env.sha256_of(target)
        solids = brep.Part.read(str(target)).Solids
        if env.sha256_of(step) != digest or len(solids) != 1 or not solids[0].isValid():
            raise DeliveryError(f"the copied file {target} did not read back as one valid solid; it was removed again")
    except BaseException:
        target.unlink(missing_ok=True)  # nothing of a failed delivery stays in the user's folder
        raise
    box = solids[0].BoundBox
    summary = {
        "path": str(target),
        "sha256": digest,
        "bytes": target.stat().st_size,
        "faces": len(solids[0].Faces),
        "volume": solids[0].Volume,
        "size": [box.XLength, box.YLength, box.ZLength],
        "source": model.info["source"]["path"],
        "source_sha256": model.info["source"]["sha256"],
    }
    logger.info(
        "DELIVERED %s: %d bytes, one solid with %d faces, %.3f x %.3f x %.3f mm, %.6f mm3, sha256 %s",
        target,
        summary["bytes"],
        summary["faces"],
        *summary["size"],
        summary["volume"],
        digest[:16],
    )
    logger.info(
        "The source is untouched; the STEP is a snapshot of %s as it is now and will not follow later edits",
        model.info["source"]["path"],
    )
    return summary


def deliver(model: Model, folder: Path, file_name: str | None = None) -> dict[str, Any]:
    """Copy the built STEP to <folder>/<name>.step (or <folder>/<file_name>) and read it back."""
    step = model.work / f"{model.name}.step"
    target = _refuse_unless_deliverable(model, folder, file_name)
    _copy_exclusive(step, target)
    return _describe_copy(step, target, model)
