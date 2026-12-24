#!/usr/bin/env bash
# Compile a package with mypyc in a throwaway copy and run its tests against the compiled modules.
# usage: compiled_tests.sh ROOT PACKAGE_DIR TESTS [DEP...]
set -euo pipefail
root=$(realpath "$1") pkg=$2 tests=$3
shift 3
name=$(basename "$pkg")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$root"
cp -r "$pkg" "$work/$name"
mkdir -p "$work/$(dirname "$tests")"
cp -r "$tests" "$work/$tests"
[ -d examples ] && cp -r examples "$work/"
cp README.md "$work/"
sed '/^pythonpath/d' pyproject.toml > "$work/pyproject.toml"
cd "$work"
cat > setup.py <<'P'
import sys
from pathlib import Path

from mypyc.build import mypycify
from setuptools import setup

name = sys.argv.pop()
skip = {"__main__.py", "cli.py", "server.py", "profile.py", "report.py"} if name == "mojoanalyzer" else {"__main__.py"}
files = [str(p) for p in sorted(Path(name).rglob("*.py")) if p.name not in skip]
if name == "mojoanalyzer":
    files.remove("mojoanalyzer/__init__.py")
setup(name=name, packages=[], ext_modules=mypycify(["--strict", *files], opt_level="1", multi_file=True))
P
deps=(--with mypy --with setuptools --with pytest)
for d in "$@"; do deps+=(--with "$d"); done
run=(uv run --no-project --python 3.12 "${deps[@]}")
nice "${run[@]}" python setup.py build_ext --inplace -j 8 "$name" > build.log 2>&1 || { tail -30 build.log; exit 1; }
echo "$(find "$name" -name '*.so' | wc -l) compiled modules"
PYTHONPATH=. "${run[@]}" python -m pytest -q -m 'not compile' "$tests"
