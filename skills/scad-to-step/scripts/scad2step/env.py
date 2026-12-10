# -*- coding: utf-8 -*-
"""Where OpenSCAD and FreeCAD are on this computer and how to run them (standard library only).

Both tools are looked for at run time; nothing here assumes one machine.  When they live where the search does not
look, point the kernel at them with environment variables:
    OPENSCAD_EXE     the OpenSCAD console program (openscad.com on Windows, openscad elsewhere)
    FREECAD_PYTHON   a Python that can `import FreeCAD` (FreeCAD's own python.exe on Windows)
    FREECAD_BIN      the directory holding FreeCAD's Python module, put on sys.path before the
                     import (on Windows that is FreeCAD's bin directory, on Linux a lib directory)

`scripts/find_freecad.py` prints what is found and checks it.  Verified on Windows 11 with
OpenSCAD 2026.11 and FreeCAD 26.3; the macOS and Linux candidates are untested guesses.
This module needs Python 3.9 or later (so does the finder); the rest of the kernel needs 3.10.
"""

from __future__ import annotations

import contextlib
import functools
import glob
import hashlib
import importlib
import importlib.util
import os
import shutil
import string
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple

OPENSCAD_EXE_ENV = "OPENSCAD_EXE"
FREECAD_PYTHON_ENV = "FREECAD_PYTHON"
FREECAD_BIN_ENV = "FREECAD_BIN"
OPENSCAD_GLOB = "OpenSCAD*/openscad.com"
FREECAD_GLOB = "FreeCAD*/bin/python.exe"
FREECAD_MODULE = ("FreeCAD.pyd", "FreeCAD.so", "FreeCAD.dylib")  # FreeCAD's Python module
MACOS_OPENSCAD = Path("/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD")
MACOS_FREECAD_PYTHON = Path("/Applications/FreeCAD.app/Contents/Resources/bin/python3")
LINUX_FREECAD_DIRS = (
    "/usr/lib/freecad/lib",
    "/usr/lib/freecad-python3/lib",
    "/usr/lib/freecad",
    "/usr/local/lib/freecad/lib",
)
PROGRAM_DIRS = ("Program Files", "Program Files (x86)", os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"))
ON_WINDOWS = sys.platform.startswith("win")


class MissingTool(RuntimeError):
    """A program the kernel needs is not installed, or not where the search looks for it."""


class Completed(NamedTuple):
    returncode: int
    output: str


LINUX_MODULE_FOLDER: Path | None = None  # where a Linux package keeps FreeCAD's module; set when it is found


def clear_cache() -> None:
    """Forget where the tools were found (the environment changed)."""
    global LINUX_MODULE_FOLDER
    find_openscad.cache_clear()
    find_freecad_python.cache_clear()
    LINUX_MODULE_FOLDER = None


def _python_name() -> str:
    return "python.exe" if ON_WINDOWS else "python3"


def _program_files(relative: str) -> list[Path]:
    """`relative` below every Program Files directory and on every drive's own Program Files
    (Windows only)."""
    if not ON_WINDOWS:
        return []
    roots = [Path(directory) for directory in PROGRAM_DIRS if directory and os.path.isabs(directory)]
    roots += [Path(f"{letter}:/Program Files") for letter in string.ascii_uppercase if Path(f"{letter}:/").is_dir()]
    found = [Path(match) for root in roots if root.is_dir() for match in glob.glob(str(root / relative))]
    return sorted(set(found), key=lambda path: path.stat().st_mtime, reverse=True)


def _existing(path: Path, what: str) -> Path:
    if not path.is_file():
        raise MissingTool(f"{what} is not a file: {path}")
    return path


@functools.cache
def find_openscad() -> Path:
    """The OpenSCAD console program: the environment, then the PATH, then the usual places."""
    override = os.environ.get(OPENSCAD_EXE_ENV)
    if override:
        return _existing(Path(override), f"OpenSCAD (from {OPENSCAD_EXE_ENV})")
    for name in ("openscad.com", "openscad"):  # on Windows the console build comes first
        found = shutil.which(name)
        if found:
            return Path(found)
    for candidate in [MACOS_OPENSCAD, *_program_files(OPENSCAD_GLOB)]:
        if candidate.is_file():
            return candidate
    raise MissingTool("OpenSCAD not found: install it, or set " + OPENSCAD_EXE_ENV + " to its program")


def _running_python_can_import_freecad() -> bool:
    try:
        return importlib.util.find_spec("FreeCAD") is not None
    except (ImportError, ValueError):  # a broken entry on sys.path
        return False


def _python_next_to_freecad() -> Path | None:
    """The Python that ships next to a freecadcmd / freecad executable found on the PATH."""
    found = shutil.which("freecadcmd") or shutil.which("freecad")
    return Path(found).resolve().parent / _python_name() if found else None


def _registered_installs() -> list[Path]:
    """Windows: FreeCAD's uninstall entries in the registry give its folder (tested with 26.3)."""
    if not ON_WINDOWS:
        return []
    try:
        import winreg
    except ImportError:
        return []
    found: list[Path] = []
    roots = (
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
        r"SOFTWARE\WOW64Node\Microsoft\Windows\CurrentVersion\Uninstall",
    )
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for root in roots:
            for view in (0, winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    key = winreg.OpenKey(hive, root, 0, winreg.KEY_READ | view)
                except OSError:
                    continue
                with key:
                    found += _registered_below(key)
    return found


def _registered_below(key: Any) -> list[Path]:
    import winreg

    found = []
    for index in range(winreg.QueryInfoKey(key)[0]):
        try:
            with winreg.OpenKey(key, winreg.EnumKey(key, index)) as entry:
                if "freecad" not in str(winreg.QueryValueEx(entry, "DisplayName")[0]).lower():
                    continue
                folder = _install_folder(entry)
        except OSError:
            continue
        if folder is not None:
            found += [folder / _python_name(), folder / "bin" / _python_name()]
    return found


def _install_folder(entry: Any) -> Path | None:
    import winreg

    try:
        return Path(winreg.QueryValueEx(entry, "InstallLocation")[0])
    except OSError:
        pass
    try:  # no InstallLocation: the icon is <folder>/bin/FreeCAD.exe
        return Path(winreg.QueryValueEx(entry, "DisplayIcon")[0]).parent.parent
    except OSError:
        return None


def _linux_pythons() -> list[Path]:
    """Linux packages keep FreeCAD's module in a lib folder and use the system python3.  The folder
    is remembered in LINUX_MODULE_FOLDER, because that is where sys.path has to point."""
    global LINUX_MODULE_FOLDER
    python3 = shutil.which("python3")
    if not python3:
        return []
    for folder in LINUX_FREECAD_DIRS:
        if _holds_freecad_module(Path(folder)):
            LINUX_MODULE_FOLDER = Path(folder)
            return [Path(python3)]
    return []


@functools.cache
def find_freecad_python() -> Path:
    """A Python that can import FreeCAD: the environment, the interpreter running this script if it can, FreeCAD's
    own next to a freecad on the PATH, its registry entry, then the usual places."""
    override = os.environ.get(FREECAD_PYTHON_ENV)
    if override:
        return _existing(Path(override), f"FreeCAD's Python (from {FREECAD_PYTHON_ENV})")
    candidates: list[Path] = []
    if os.environ.get(FREECAD_BIN_ENV):
        candidates.append(Path(os.environ[FREECAD_BIN_ENV]) / _python_name())
    if _running_python_can_import_freecad():
        return Path(sys.executable)
    beside = _python_next_to_freecad()
    candidates += ([beside] if beside else []) + _registered_installs() + _program_files(FREECAD_GLOB)
    candidates += [MACOS_FREECAD_PYTHON, *_linux_pythons()]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise MissingTool(
        "FreeCAD's Python not found: install FreeCAD, or set "
        + FREECAD_BIN_ENV
        + " to the folder holding its Python module (or "
        + FREECAD_PYTHON_ENV
        + " to its Python)"
    )


def _holds_freecad_module(folder: Path) -> bool:
    return any((folder / name).is_file() for name in FREECAD_MODULE)


def free_cad_bin(python_path: Path | None = None) -> Path:
    """The directory to put on sys.path before `import FreeCAD`.  A FREECAD_BIN that does not
    hold FreeCAD's module is an error, not silently ignored."""
    override = os.environ.get(FREECAD_BIN_ENV)
    if override:
        folder = Path(override)
        if not _holds_freecad_module(folder):
            raise MissingTool(
                f"{FREECAD_BIN_ENV} points to {folder}, which does not hold FreeCAD's Python module "
                "(FreeCAD.pyd or FreeCAD.so)"
            )
        return folder
    return LINUX_MODULE_FOLDER or (python_path or find_freecad_python()).parent


def import_freecad() -> ModuleType:
    """Import FreeCAD, hiding the banner it prints (it would land in every command's output).
    Being a normal module, this file is safe from FreeCAD's habit of cleaning `__main__`."""
    if "FreeCAD" in sys.modules:
        return sys.modules["FreeCAD"]
    bin_dir = str(free_cad_bin())
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    with silenced_stdout():
        try:
            importlib.import_module("FreeCAD")
        except ImportError as error:
            raise MissingTool(
                f"the Python running this script ({sys.executable}) cannot import FreeCAD ({error}). "
                "Run scripts/s2s, or the interpreter that scripts/find_freecad.py --python prints"
            ) from error
    return sys.modules["FreeCAD"]


@contextlib.contextmanager
def silenced_stdout() -> Iterator[None]:
    """Send what C libraries write to the stdout descriptor to nowhere while the block runs."""
    try:
        descriptor = sys.stdout.fileno()
    except (AttributeError, OSError, ValueError):  # no real stdout (an IDE's capture, say)
        yield
        return
    saved = os.dup(descriptor)
    try:
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), descriptor)
        yield
    finally:
        os.dup2(saved, descriptor)
        os.close(saved)


def run(command: Sequence[str | Path], cwd: Path | None = None, extra_env: dict[str, str] | None = None) -> Completed:
    """Run a console program and return its exit code together with everything it printed.
    `extra_env` adds to (or overrides) the environment the child inherits."""
    environment = {**os.environ, **extra_env} if extra_env else None
    completed = subprocess.run(
        [str(part) for part in command],
        cwd=None if cwd is None else str(cwd),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    return Completed(completed.returncode, completed.stdout.decode("utf-8", errors="replace"))


def work_root() -> Path:
    """The scratch folder every conversion works in.  The user's folder can be anywhere and be
    called anything: OpenSCAD only ever sees the copies in this folder, whose path should be
    plain ASCII (set TEMP or TMPDIR to such a folder if this one is not)."""
    root = Path(tempfile.gettempdir()) / "scad-to-step"
    root.mkdir(parents=True, exist_ok=True)
    return root


def sha256_of(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
