# -*- coding: utf-8 -*-
"""Command line of scad-to-step:  s2s.py <command> ...

Run it with FreeCAD's own Python (scripts/s2s finds it):
    "<FreeCAD>/bin/python.exe" -B -I -X utf8 s2s.py <command>

This file imports nothing but the kernel package: importing FreeCAD cleans the globals of
__main__, so everything else lives inside the package.
"""

import os
import sys

sys.dont_write_bytecode = True  # the skill folder stays as it was delivered
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scad2step  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(scad2step.main(sys.argv[1:]))
