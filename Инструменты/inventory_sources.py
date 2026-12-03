#!/usr/bin/env python3
"""Hash source files read-only and write a CSV manifest.

Usage: python Инструменты/inventory_sources.py --root . --source Донор_локализации
       python Инструменты/inventory_sources.py --root . --source Оригинальная_игра
"""
from __future__ import annotations

import argparse
import csv
import hashlib
from pathlib import Path

CHUNK = 4 * 1024 * 1024
EXCLUDED = {".git", "__pycache__", ".venv", "venv"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--source", choices=("Оригинальная_игра", "Донор_локализации",
                                               "Дополнительные_источники"), required=True)
    parser.add_argument("--platform", default="")
    parser.add_argument("--language", default="")
    parser.add_argument("--notes", default="")
    parser.add_argument("--manifest", type=Path, default=Path("Исходники/SOURCES.csv"))
    args = parser.parse_args()
    root = args.root.resolve()
    source = (root / "Исходники" / args.source).resolve()
    if root not in source.parents or not source.is_dir():
        parser.error(f"Source directory is missing or outside project: {source}")
    manifest = (root / args.manifest).resolve()
    if root not in manifest.parents:
        parser.error("Manifest must be inside the project root")

    files = sorted(p for p in source.rglob("*")
                   if p.is_file() and not any(part in EXCLUDED for part in p.parts))
    rows = []
    for index, path in enumerate(files, 1):
        rows.append((
            f"{args.source}-{index:06d}", path.relative_to(root).as_posix(),
            sha256(path), str(path.stat().st_size), args.platform, args.language,
            args.notes,
        ))
        if index % 100 == 0:
            print(f"Hashed {index}/{len(files)} files")

    # Replace this source's inventory while preserving all other source groups.
    other_rows = []
    if manifest.is_file():
        with manifest.open("r", newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            expected = {"source_id", "relative_path", "sha256", "size_bytes",
                        "platform", "language", "notes"}
            if reader.fieldnames and expected.issubset(reader.fieldnames):
                other_rows = [row for row in reader
                              if not (row.get("source_id", "").startswith(args.source + "-"))]
    manifest.parent.mkdir(parents=True, exist_ok=True)
    with manifest.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["source_id", "relative_path", "sha256", "size_bytes",
                         "platform", "language", "notes"])
        writer.writerows([[row.get(k, "") for k in (
            "source_id", "relative_path", "sha256", "size_bytes", "platform",
            "language", "notes")] for row in other_rows])
        writer.writerows(rows)
    print(f"Read-only inventory: {len(rows)} {args.source} file(s); preserved {len(other_rows)} other row(s) -> {manifest.relative_to(root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
