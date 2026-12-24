from __future__ import annotations

from pathlib import Path

import pytest

from mojoanalyzer import analyze_text
from mojoanalyzer.cli import main
from mojoanalyzer.profile import apply_profile, parse_profile

SRC = """def cold(n: Int) -> List[Int]:
    var xs = List[Int]()
    for i in range(n):
        xs.append(i * i)
    return xs^


def hot(n: Int) -> List[Int]:
    var ys = List[Int]()
    for i in range(n):
        ys.append(i * i)
    return ys^


def risky(n: Int) -> Float64:
    return 1.0 / Float64(n)
"""


def test_parse_formats() -> None:
    got = parse_profile(
        "# header\n   Excl.     Excl.  Name\n"
        '   1.234     61.50   hot, line 9 in "/src/a.mojo"\n'
        "    12.30%  [.] a.mojo:3\n  4.0 a.mojo:2\n 5.0% other.c:3\nnoise\n"
    )
    assert [(s.line, s.pct) for s in got] == [(9, 61.5), (3, 12.3), (2, 4.0)]


def test_ranks_measured_time_first() -> None:
    found = analyze_text(SRC, "/src/a.mojo", rule_ids=["MA106"])
    mapped = apply_profile(found, parse_profile("80.0 /build/src/a.mojo:10\n1.0 a.mojo:3\n"), ["/src/a.mojo"])
    assert mapped == 81.0
    assert [f.pct for f in found] == [1.0, 80.0]
    assert found[1].score > 10 * found[0].score


def test_ambiguous_file_is_not_guessed() -> None:
    found = analyze_text(SRC, "x/a.mojo", rule_ids=["MA106"])
    assert apply_profile(found, parse_profile("80.0 a.mojo:10\n"), ["x/a.mojo", "y/a.mojo"]) == 0.0
    assert all(f.pct == 0 for f in found)


@pytest.mark.parametrize("fmt", ["text", "llm"])
def test_cli_drops_cold_perf_keeps_correctness(tmp_path: Path, capsys: pytest.CaptureFixture[str], fmt: str) -> None:
    p = tmp_path / "a.mojo"
    p.write_text(SRC)
    (tmp_path / "prof.txt").write_text("90.0 a.mojo:10\n0.1 a.mojo:3\n")
    main([str(p), "--profile", str(tmp_path / "prof.txt"), "--format", fmt, "--min-confidence", "low"])
    out = capsys.readouterr().out
    assert "90.0%" in out and "MA201" in out
    assert "`xs`" not in out and " xs grows" not in out


def test_gprofng_inlined_source_line() -> None:
    got = parse_profile('0.004   1.77  0.004   1.77   f, line 67 in alternate source context "b.mojo"\n')
    assert [(s.path, s.line, s.pct) for s in got] == [("b.mojo", 67, 1.77)]
