# -*- coding: utf-8 -*-
"""scad-to-step kernel: rebuilds an OpenSCAD model as an exact B-rep and proves it against
the meshes OpenSCAD itself renders.  Start with `main()` (scripts/s2s.py)."""

from __future__ import annotations

import sys
import traceback

from . import env

__all__ = ["env", "main"]
EXIT_ENVIRONMENT = 2  # what cli.py returns as well when the environment lacks something


def main(argv: list[str] | None = None) -> int:
    """Run one command line (see cli.py).  cli is imported here only, so that `import scad2step`
    stays cheap for the pure modules and their tests."""
    verbose = "-v" in (sys.argv[1:] if argv is None else argv)
    try:
        from . import cli
    except ImportError as error:  # numpy missing from the interpreter running the script
        if verbose:
            traceback.print_exc()
        print(
            f"ERROR the kernel needs a library this Python lacks ({error}). Run it with the interpreter "
            "that scripts/find_freecad.py --python prints (rerun with -v for the traceback)",
            file=sys.stderr,
        )
        return EXIT_ENVIRONMENT
    return cli.main(argv)
