"""Build uploadable ZIP archives for the two benchmark repositories.

Usage (from the repository root):

    python benchmarks/build_benchmark_zips.py

The archives land in ``benchmarks/dist/`` and can be uploaded through the
IntentLock UI or used by the automated tests.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

BENCHMARKS = ("incomplete", "corrected")
HERE = Path(__file__).resolve().parent
DIST = HERE / "dist"
SKIP_DIRS = {"__pycache__", ".pytest_cache"}
SKIP_SUFFIXES = {".pyc"}


def build(name: str) -> Path:
    source = HERE / name
    if not source.is_dir():
        raise SystemExit(f"Missing benchmark directory: {source}")
    DIST.mkdir(parents=True, exist_ok=True)
    target = DIST / f"{name}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_dir() or any(part in SKIP_DIRS for part in path.parts):
                continue
            if path.suffix in SKIP_SUFFIXES:
                continue
            archive.write(path, path.relative_to(source).as_posix())
    return target


def main() -> None:
    for name in BENCHMARKS:
        target = build(name)
        print(f"{target.relative_to(HERE.parent)} ({target.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
