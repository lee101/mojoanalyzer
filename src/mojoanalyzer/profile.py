"""Rank findings by measured time.

Reads line-level output of perf, gprofng or any `<percent> <file.mojo>:<line>` text."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from dataclasses import dataclass

from .core import Finding

PLAIN = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*%?\s.*?([^\s\"':]+\.(?:mojo|🔥)):(\d+)\b")
GPROFNG = re.compile(
    r"^\s*\d+(?:\.\d+)?\s+(\d+(?:\.\d+)?)\s.*\bline (\d+) in (?:alternate source context )?\"([^\"]+\.(?:mojo|🔥))\""
)
WINDOW = 3


@dataclass(frozen=True, slots=True)
class Sample:
    path: str
    line: int
    pct: float


def parse_profile(text: str) -> list[Sample]:
    out: list[Sample] = []
    for ln in text.splitlines():
        if m := GPROFNG.match(ln):
            out.append(Sample(m[3], int(m[2]), float(m[1])))
        elif m := PLAIN.match(ln):
            out.append(Sample(m[2], int(m[3]), float(m[1])))
    return out


def _match(sample: str, path: str) -> int:
    """Shared trailing path components; 0 when the file names differ or a longer sample path disagrees."""
    a, b = os.path.normpath(sample).split(os.sep), os.path.normpath(path).split(os.sep)
    n = 0
    while n < min(len(a), len(b)) and a[-1 - n] == b[-1 - n]:
        n += 1
    return n


def apply_profile(found: Iterable[Finding], samples: Iterable[Sample], paths: Iterable[str]) -> float:
    """Set `pct` on each finding from samples within WINDOW lines; return the percent of time mapped to `paths`."""
    known = list(paths)
    by_file: dict[str, dict[int, float]] = {}
    mapped = 0.0
    for s in samples:
        scored = sorted(((_match(s.path, p), p) for p in known), reverse=True)
        if not scored or scored[0][0] == 0 or (len(scored) > 1 and scored[1][0] == scored[0][0]):
            continue
        at = by_file.setdefault(scored[0][1], {})
        at[s.line] = at.get(s.line, 0.0) + s.pct
        mapped += s.pct
    for f in found:
        at = by_file.get(f.path, {})
        f.pct = round(sum(v for ln, v in at.items() if abs(ln - f.line) <= WINDOW), 3)
    return mapped
