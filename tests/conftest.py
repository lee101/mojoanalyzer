from __future__ import annotations

import os
import shutil
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
EXAMPLES = Path(__file__).parent.parent / "examples"


def mojo_bin() -> str | None:
    sibling = Path(__file__).resolve().parents[2] / "mojo-toolchain/.venv/bin/mojo"
    cand = os.environ.get("MOJO") or shutil.which("mojo") or (str(sibling) if sibling.exists() else None)
    return cand if cand and Path(cand).exists() else None


def fixture_files() -> list[Path]:
    return sorted(FIXTURES.glob("MA*/*.mojo"))
