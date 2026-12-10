# -*- coding: utf-8 -*-
"""Values as OpenSCAD prints them: chunked digits, the dump parser, the dump source."""

from __future__ import annotations

from pathlib import Path

import pytest
from scad2step import scad_values  # noqa: E402

pytestmark = pytest.mark.unit

SAMPLE = [
    'ECHO: "端盖 64 x 44 ，总高 9"',
    'ECHO: "P plate_length 64 0 0 0"',
    'ECHO: "P pocket_depth 1 199999 999999 999941"',
    'ECHO: "D k_W 9 579268 31276 377849 -9 609763 155537 789803"',
    'ECHO: "P rim chamfered"',
    'ECHO: "D boss_end_ll -11 0 0 0 -6 500000 0 0"',
    "WARNING: something OpenSCAD wants to say, no quotes: temp.echo line 3",
    "CGAL cache size in bytes: 40702000",
    "",
]


@pytest.mark.parametrize(
    "chunks, expected",
    [
        (["64", "0", "0", "0"], 64.0),
        (["2", "49999", "999999", "999825"], 2.05),
        (["0", "400000", "0", "0"], 0.4),
        (["-6", "500000", "0", "0"], -5.5),
        (["-9", "609763", "155537", "789803"], -8.39023684446221),
        (["116", "565051", "177077", "990025"], 116.56505117707799),
    ],
)
def test_join_digits(chunks: list[str], expected: float) -> None:
    assert scad_values.join_digits(chunks) == expected


def test_join_digits_is_the_inverse_of_open_scad_s_six_digit_problem() -> None:
    # echo alone would print 116.565 (six significant digits); the chunks carry the whole double
    whole = 116.56505117707799
    assert scad_values.join_digits(["116", "565051", "177077", "990025"]) == whole
    assert float(f"{whole:.6g}") != whole


def test_join_digits_rejects_undef() -> None:
    with pytest.raises(ValueError, match="undef"):
        scad_values.join_digits(["undef", "undef", "undef", "undef"])


def test_parse_dump(tmp_path: Path) -> None:
    path = tmp_path / "dump.echo"
    path.write_text("\r\n".join(SAMPLE) + "\r\n", encoding="utf-8")
    values = scad_values.parse_dump(path)
    assert values == {
        "plate_length": 64.0,
        "pocket_depth": 1.2,
        "k_W": [9.579268031276378, -8.39023684446221],
        "rim": "chamfered",
        "boss_end_ll": [-11.0, -5.5],
    }


def test_parse_dump_keeps_string_options(tmp_path: Path) -> None:
    path = tmp_path / "dump.echo"
    path.write_text('ECHO: "P rim plain"\nECHO: "P mode single"\n', encoding="utf-8")
    assert scad_values.parse_dump(path) == {"rim": "plain", "mode": "single"}


def test_complaints_splits_errors_and_warnings_and_deduplicates() -> None:
    text = "\n".join(
        [
            "WARNING: unknown variable x",
            "ERROR: Assertion 'a > 0' failed",
            "TRACE: called by module 'check_parameters' in file source.scad, line 120",
            "ERROR: unknown variable TRACE_DEPTH",  # a message may name anything, even a trace
            "WARNING: unknown variable x",
            "ERROR: Assertion 'a > 0' failed",
        ]
    )
    errors, warnings = scad_values.complaints(text, "WARNING: second warning")
    assert errors == ["Assertion 'a > 0' failed", "unknown variable TRACE_DEPTH"]
    assert warnings == ["unknown variable x", "second warning"]


def test_dump_helpers_print_full_precision() -> None:
    assert "function _s2s_sp(x)" in scad_values.DUMP_HELPERS
    assert "function _s2s_vx(v)" in scad_values.DUMP_HELPERS


def test_write_dump_source_concatenates_in_order(tmp_path: Path) -> None:
    target = tmp_path / "dump.scad"
    scad_values.write_dump_source(target, "cube(1);", "function helper() = 1;", 'echo("D x 1 0 0 0");')
    assert target.read_text(encoding="utf-8").splitlines() == [
        "cube(1);",
        "function helper() = 1;",
        'echo("D x 1 0 0 0");',
    ]


def test_write_dump_source_keeps_bytes_that_are_not_utf8(tmp_path: Path) -> None:
    """A .scad saved in another encoding reaches OpenSCAD as it is: the comment's bytes survive."""
    target = tmp_path / "dump.scad"
    saved = "// \xc8\xfd\xb8\xc7 (a comment saved as GBK)\n".encode("latin-1")  # bytes OpenSCAD also reads
    scad_values.write_dump_source(
        target, saved.decode("utf-8", errors="surrogateescape"), "function helper() = 1;", 'echo("D x 1 0 0 0");'
    )
    assert target.read_bytes() == saved + b'function helper() = 1;\necho("D x 1 0 0 0");\n'
