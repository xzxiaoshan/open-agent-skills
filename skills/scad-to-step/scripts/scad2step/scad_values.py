# -*- coding: utf-8 -*-
"""The model's values exactly as OpenSCAD evaluated them.

`echo` prints numbers with six significant digits, which is not enough to rebuild a part
from.  The dump therefore prints every number as four chunks of its decimal expansion, and
join_digits() puts them back together into the very double OpenSCAD held.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from fractions import Fraction
from pathlib import Path

Value = float | list[float] | str

CHUNK_LINE = re.compile(r'^ECHO: "([PD]) (\w+) (.*)"\s*$')

DUMP_HELPERS = """
// ==== appended by scad-to-step: print values at full precision ====
// OpenSCAD prints numbers with only 6 significant digits, so every number is emitted as
// 4 chunks of its decimal expansion:  floor(x) a1 a2 a3  with
//   x = floor(x) + a1e-6 + a2e-12 + a3e-18   (18 decimals: more than a double holds).
// The names start with _s2s_ so that they cannot clash with the model's own.
function _s2s_r6(x, n) = n <= 0 ? x : _s2s_r6((x - floor(x)) * 1e6, n - 1);
function _s2s_sp(x) = str(floor(x), " ", floor(_s2s_r6(x, 1)), " ", floor(_s2s_r6(x, 2)), " ",
                         floor(_s2s_r6(x, 3)));
function _s2s_vx(v) = str(_s2s_sp(v[0]), " ", _s2s_sp(v[1]));
"""


def join_digits(chunks: Sequence[str]) -> float:
    """Undo the chunked printout: a0 a1 a2 a3 -> a0 + a1e-6 + a2e-12 + a3e-18.
    Exact decimal arithmetic, then one final rounding to the nearest double."""
    for chunk in chunks:
        if not re.fullmatch(r"-?\d+", chunk):
            raise ValueError(
                f"OpenSCAD printed {chunk!r} instead of a number: the value is undefined in the .scad "
                "(a misspelt name, or a formula that cannot be evaluated)"
            )
    total = Fraction(int(chunks[0]))
    total += sum(Fraction(int(chunk), 10 ** (6 * k)) for k, chunk in enumerate(chunks[1:], start=1))
    return float(total)


COMPLAINT = re.compile(r"^(ERROR|WARNING): (.*)$")


def complaints(*texts: str) -> tuple[list[str], list[str]]:
    """(errors, warnings) OpenSCAD wrote, taken from its console output and from an .echo file:
    a script never sees the console, but OpenSCAD puts its messages into the file as well."""
    errors, warnings = [], []
    for text in texts:
        for line in text.splitlines():
            match = COMPLAINT.match(line.strip())
            if match:
                (errors if match.group(1) == "ERROR" else warnings).append(match.group(2).strip())
    return list(dict.fromkeys(errors)), list(dict.fromkeys(warnings))


def parse_dump(path: Path) -> dict[str, Value]:
    """Read dump.echo into {name: number | [x, y] | option}.  Lines that do not carry a
    chunked value (the model's own echoes, OpenSCAD's warnings) are passed over."""
    values: dict[str, Value] = {}
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        match = CHUNK_LINE.match(line)
        if not match:
            continue
        text = match.group(3)
        if re.fullmatch(r"[A-Za-z_]\w*", text):  # a word: the value of an option, such as "chamfered"
            values[match.group(2)] = text
            continue
        numbers = text.split()
        scalars = [join_digits(numbers[k : k + 4]) for k in range(0, len(numbers), 4)]
        values[match.group(2)] = scalars[0] if len(scalars) == 1 else scalars
    return values


def write_dump_source(target: Path, *parts: str) -> Path:
    """Write the .scad OpenSCAD is run on for the dump: the model, then the helpers, then the
    model file's echo lines.  Bytes of the model that are not UTF-8 are written back as they came."""
    text = "\n".join(part.strip("\n") for part in parts) + "\n"
    target.write_text(text, encoding="utf-8", errors="surrogateescape", newline="\n")
    return target
