# -*- coding: utf-8 -*-
"""Find what the scad-to-step scripts need on this computer.

    python scripts/find_freecad.py --python     path of FreeCAD's own Python (exit 2 when it is not found)
    python scripts/find_freecad.py --openscad   path of OpenSCAD's console program
    python scripts/find_freecad.py --check      preflight: run `s2s.py env` with FreeCAD's Python and show its output

Runs under any Python 3.9 or later; nothing here is specific to one machine.  When a tool is not
found, override the search with environment variables (see the prerequisites in SKILL.md):
FREECAD_PYTHON (FreeCAD's python.exe), FREECAD_BIN (the folder of FreeCAD's Python module),
OPENSCAD_EXE.

Exit code 0 when the answer was given, 2 when a tool is missing, 1 for an unknown option.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True  # the skill folder stays as it was delivered
sys.path.insert(0, str(Path(__file__).resolve().parent))

from scad2step import env  # noqa: E402

EXIT_OK, EXIT_FAILED, EXIT_MISSING = 0, 1, 2
OPTIONS = ("--python", "--openscad", "--check")


def main(arguments: list[str]) -> int:
    unknown = [argument for argument in arguments if argument not in (*OPTIONS, "--help", "-h")]
    if unknown:
        print("ERROR unknown option(s): " + ", ".join(unknown), file=sys.stderr)
        print(__doc__, end="")
        return EXIT_FAILED
    if not arguments or "--help" in arguments or "-h" in arguments:
        print(__doc__, end="")
        return EXIT_OK
    if "--python" in arguments:
        try:
            print(env.find_freecad_python())
        except env.MissingTool as error:
            print(f"ERROR {error}", file=sys.stderr)
            return EXIT_MISSING
        return EXIT_OK
    if "--openscad" in arguments:
        try:
            print(env.find_openscad())
        except env.MissingTool as error:
            print(f"ERROR {error}", file=sys.stderr)
            return EXIT_MISSING
        return EXIT_OK
    try:
        freecad_python = env.find_freecad_python()
        env.find_openscad()
    except env.MissingTool as error:
        print(f"ERROR {error}", file=sys.stderr)
        return EXIT_MISSING
    completed = env.run(
        [freecad_python, "-B", "-I", "-X", "utf8", str(Path(__file__).resolve().parent / "s2s.py"), "env"]
    )
    print(completed.output, end="")
    return completed.returncode


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # piped output is UTF-8 whatever the console's code page is
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
