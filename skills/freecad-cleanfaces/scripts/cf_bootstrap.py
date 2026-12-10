# -*- coding: utf-8 -*-
"""Locate FreeCAD without a hard-coded path; shared by the entry scripts and find_freecad.py.

Only the standard library is used and nothing here imports FreeCAD, so an entry
script can call add_freecad_to_path() before its own ``import FreeCAD``.

FreeCAD is looked for in this order:
* FREECAD_BIN, an environment variable naming the directory that holds the FreeCAD module,
* the running interpreter, when it can already import FreeCAD,
* a freecad executable on PATH, then the directory of the running interpreter,
* the usual installation places of the platform: the Windows registry and the
  standard folders of every fixed drive, /Applications, or the library folders of
  Linux distribution packages.

Verified on Windows with FreeCAD 26.3.  The macOS and Linux locations follow the
FreeCAD wiki and the distribution packages and have not been tested.
"""
from __future__ import annotations

import glob
import importlib.util
import os
import re
import shutil
import sys
from typing import Any

try:
    import winreg  # Windows only
except ImportError:  # every other platform
    winreg = None  # type: ignore[assignment]

ENV_VAR = "FREECAD_BIN"
MODULE = "FreeCAD"
MODULE_SUFFIXES = (".pyd", ".so", ".dylib")
EXECUTABLES = ("freecadcmd", "freecad", "FreeCAD", "freecadcmd-daily", "freecad-daily")
PYTHON_NAMES = ("python.exe", "python3", "python")
REGISTRY_FIELDS = ("DisplayName", "InstallLocation", "DisplayIcon", "UninstallString")
DRIVE_FIXED = 3  # GetDriveTypeW: a hard disk, as opposed to a removable or network drive
UNINSTALL_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
ROOT_SUBDIRS = ("bin", "lib", "Contents/Resources/lib")  # where an installation root keeps the module
# where Linux distribution packages keep FreeCAD.so, used by the system python3
LINUX_MODULE_DIRS = (
    "/usr/lib/freecad-python3/lib",
    "/usr/lib/freecad/lib",
    "/usr/lib64/freecad/lib",
    "/usr/local/lib/freecad-python3/lib",
)
HINT = (
    "\n把环境变量 FREECAD_BIN 设为含 FreeCAD 模块（FreeCAD.pyd、FreeCAD.so 或 FreeCAD.dylib）的目录："
    "Windows 安装版是安装目录下的 bin，Debian 和 Ubuntu 的软件包是 /usr/lib/freecad-python3/lib。"
    "\n也可以直接用 FreeCAD 自带的 Python 运行本脚本；python find_freecad.py 会报告它找到的位置。"
)


class BootstrapError(RuntimeError):
    """FreeCAD cannot be found or loaded; str(exc) is the message for the user."""


def shown(path: str) -> str:
    """Path with forward slashes: the same string works in bash, in PowerShell and in Python."""
    return path.replace(os.sep, "/")


def utf8_streams() -> None:
    """Make piped output UTF-8, with or without -X utf8.

    A plain `python` on a Chinese or Japanese Windows encodes piped output with
    the locale (GBK), which reads as garbage in UTF-8 terminals and tools.  A real
    console is left alone: it expects the locale encoding.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None and not stream.isatty():
            reconfigure(encoding="utf-8")


def _canonical(path: str) -> str:
    """Absolute path with an upper-case drive letter, so that two sources naming one directory agree."""
    drive, rest = os.path.splitdrive(os.path.abspath(path))
    return drive.upper() + rest


def has_freecad(directory: str) -> bool:
    """True when `directory` holds the FreeCAD extension module."""
    return any(os.path.isfile(os.path.join(directory, MODULE + suffix)) for suffix in MODULE_SUFFIXES)


def _unique(items: list[str]) -> list[str]:
    """Drop empty and repeated entries, keeping the order (paths compare case-insensitively on Windows)."""
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and os.path.normcase(item) not in seen:
            seen.add(os.path.normcase(item))
            out.append(item)
    return out


def _version_numbers(root: str) -> tuple[int, ...]:
    """The numbers in the name of an installation root, so that 26.3 sorts above 1.0."""
    return tuple(int(number) for number in re.findall(r"\d+", os.path.basename(root))[:4])


def _newest_first(roots: list[str]) -> list[str]:
    return sorted(_unique(roots), key=_version_numbers, reverse=True)


def _read(entry: Any, field: str) -> str:
    try:
        return str(winreg.QueryValueEx(entry, field)[0])
    except OSError:
        return ""


def _root_of(values: dict[str, str]) -> list[str]:
    """Installation root named by one uninstall entry, whichever field the installer filled in."""
    location = values["InstallLocation"].strip('" ')
    if os.path.isdir(location):
        return [location]
    for field in ("DisplayIcon", "UninstallString"):
        folder = os.path.dirname(values[field].split(",")[0].strip().strip('"'))
        if os.path.basename(folder).lower() == "bin":
            folder = os.path.dirname(folder)
        if folder:
            return [folder]
    return []


def _registered_roots(key: Any) -> list[str]:
    """Installation roots of the FreeCAD entries below one Uninstall key."""
    roots: list[str] = []
    index = 0
    while True:
        try:
            name = winreg.EnumKey(key, index)  # raises OSError at the end of the list
        except OSError:
            return roots
        index += 1
        try:
            with winreg.OpenKey(key, name) as entry:
                values = {field: _read(entry, field) for field in REGISTRY_FIELDS}
        except OSError:  # an entry that cannot be opened is skipped, the others are still read
            continue
        if "freecad" in (name + " " + values["DisplayName"]).lower():
            roots.extend(_root_of(values))


def _windows_registry_roots() -> list[str]:
    """Installation roots registered by the FreeCAD installer, whatever drive it chose."""
    if winreg is None:
        return []
    views = (
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
        (winreg.HKEY_CURRENT_USER, 0),
    )
    roots: list[str] = []
    for hive, view in views:
        try:
            with winreg.OpenKey(hive, UNINSTALL_KEY, 0, winreg.KEY_READ | view) as key:
                roots.extend(_registered_roots(key))
        except OSError:
            continue
    return roots


def _fixed_drives() -> list[str]:
    """Root folders of the fixed drives; removable drives are skipped because an empty one can be slow to answer."""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        mask = kernel32.GetLogicalDrives()
        drives = ["%c:%s" % (chr(ord("A") + bit), os.sep) for bit in range(26) if mask >> bit & 1]
        return [drive for drive in drives if kernel32.GetDriveTypeW(drive) == DRIVE_FIXED]
    except (AttributeError, OSError, ValueError):
        return []


def _windows_roots() -> list[str]:
    """Installation roots on Windows: the registered ones, then the usual folders on every fixed drive."""
    roots = _windows_registry_roots()
    folders = [os.environ.get(name, "") for name in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)")]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        folders.append(os.path.join(local, "Programs"))
    for folder in filter(None, folders):
        roots.extend(glob.glob(os.path.join(folder, "FreeCAD*")))
    for drive in _fixed_drives():
        for pattern in ("Program Files/FreeCAD*", "FreeCAD*"):
            roots.extend(glob.glob(os.path.join(drive, pattern)))
    return _newest_first(roots)


def _macos_roots() -> list[str]:
    """The FreeCAD application bundles in the usual folders."""
    folders = [
        "/Applications",
        os.path.expanduser("~/Applications"),
        "/opt/homebrew/Caskroom/freecad",
        "/usr/local/Caskroom/freecad",
    ]
    roots: list[str] = []
    for folder in folders:
        for pattern in ("FreeCAD*.app", "*/FreeCAD*.app"):
            roots.extend(glob.glob(os.path.join(folder, pattern)))
    return _unique(roots)


def _install_roots() -> list[str]:
    if sys.platform == "win32":
        return _windows_roots()
    if sys.platform == "darwin":
        return _macos_roots()
    return []


def _module_directories(root: str) -> list[str]:
    return [os.path.join(root, part) for part in ROOT_SUBDIRS if has_freecad(os.path.join(root, part))]


def module_directories_from_installations() -> list[str]:
    """Directories holding the FreeCAD module in the usual installation places of this platform."""
    found = [directory for root in _install_roots() for directory in _module_directories(root)]
    return _unique(found + [directory for directory in LINUX_MODULE_DIRS if has_freecad(directory)])


def _importable() -> bool:
    """True when the running interpreter already knows where the FreeCAD module is."""
    try:
        return importlib.util.find_spec(MODULE) is not None
    except (ImportError, ValueError):
        return False


def _next_to(executable: str) -> list[str]:
    """Module directories around an executable: its own folder and the lib folder of its installation."""
    folder = os.path.dirname(os.path.realpath(executable))
    return [folder, os.path.join(os.path.dirname(folder), "lib")]


def freecad_dirs(ignore_running: bool = False) -> list[str]:
    """sys.path entries that make ``import FreeCAD`` work; [] when the running interpreter already can.

    Raises BootstrapError when FreeCAD is not found or FREECAD_BIN points elsewhere than the module.
    """
    override = os.environ.get(ENV_VAR)
    if override:
        directory = _canonical(override)
        if has_freecad(directory):
            return [directory]
        raise BootstrapError("%s 指向的目录里没有 FreeCAD 模块：%s%s" % (ENV_VAR, shown(directory), HINT))
    if not ignore_running and _importable():
        return []
    candidates: list[str] = []
    for name in EXECUTABLES:
        executable = shutil.which(name)
        if executable:
            candidates.extend(_next_to(executable))
    candidates.extend(_next_to(sys.executable))
    found = [directory for directory in _unique(candidates) if has_freecad(directory)]
    found = found or module_directories_from_installations()
    if not found:
        raise BootstrapError("找不到 FreeCAD。" + HINT)
    return [_canonical(found[0])]


def add_freecad_to_path() -> None:
    """Make ``import FreeCAD`` work in the running interpreter."""
    for directory in freecad_dirs():
        if directory not in sys.path:
            sys.path.insert(0, directory)


def module_directory() -> str:
    """Directory holding the FreeCAD module that the tools will use."""
    if not os.environ.get(ENV_VAR) and _importable():
        origin = importlib.util.find_spec(MODULE).origin  # type: ignore[union-attr]
        return _canonical(os.path.dirname(os.path.abspath(origin)))
    return freecad_dirs()[0]


def _python_next_to(directory: str) -> str:
    """The Python bundled with a FreeCAD next to its module directory; '' when there is none."""
    for place in (directory, os.path.join(os.path.dirname(directory), "bin")):
        for name in PYTHON_NAMES:
            if os.path.isfile(os.path.join(place, name)):
                return os.path.join(place, name)
    return ""


def _is_bundled_python() -> bool:
    """True when the running interpreter is a Python that ships with a FreeCAD.

    Decided by where the module lies, not by whether it can be imported: a path
    entry added to sys.path would make every interpreter look like the right one.
    """
    return any(has_freecad(directory) for directory in _next_to(sys.executable))


def python_executable() -> str:
    """Interpreter to run the tools with.

    The Python bundled with the located FreeCAD when it has one (Windows, macOS);
    otherwise the running interpreter when it is such a bundled Python; and failing
    that python3 of the system, which is what Linux distribution packages build for.
    """
    bundled = _python_next_to(module_directory())
    if bundled:
        return bundled
    if _is_bundled_python():
        return sys.executable
    return shutil.which("python3") or shutil.which("python") or "python3"


def _interpreter_hint() -> str:
    try:
        return "它多半不是 FreeCAD 自带的 Python。请改用：%s" % shown(python_executable())
    except BootstrapError as exc:
        return str(exc)


def failure(exc: Exception) -> int:
    """Print a start-up problem and the way out; returns the exit code of the entry script."""
    utf8_streams()
    if isinstance(exc, BootstrapError):
        sys.stderr.write("\n%s\n" % exc)
    else:
        sys.stderr.write("\n这个 Python 加载不了 FreeCAD：%s\n%s\n" % (exc, _interpreter_hint()))
    return 1
