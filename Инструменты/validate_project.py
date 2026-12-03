#!/usr/bin/env python3
"""Check required project files and the Git working tree.

Usage: python Инструменты/validate_project.py --root .
"""
from __future__ import annotations

import argparse
import csv
import subprocess
from pathlib import Path

REQUIRED = [
    "README.md", "PLAN_AND_CHECKLIST.md", ".gitignore",
    "Исходники/SOURCES.csv",
]
SECTIONS = ("Текст", "Аудио", "Видео")
STATUS = {"confirmed", "candidate", "rejected", "not_found"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    root = args.root.resolve()
    errors: list[str] = []
    for rel in REQUIRED:
        if not (root / rel).is_file():
            errors.append(f"Missing required file: {rel}")
    for section in SECTIONS:
        base = root / "Анализ" / section
        for rel in ("LOG.md", "FILE_MAP.csv", "FINAL.csv", "файлы"):
            if not (base / rel).exists():
                errors.append(f"Missing {section}/{rel}")
        for rel in ("FILE_MAP.csv", "FINAL.csv"):
            path = base / rel
            if path.is_file():
                try:
                    with path.open(encoding="utf-8-sig", newline="") as f:
                        reader = csv.DictReader(f)
                        if not reader.fieldnames:
                            errors.append(f"Missing CSV header: {path.relative_to(root)}")
                            continue
                        if rel == "FINAL.csv":
                            required = {"status", "to_check"}
                            if not required.issubset(reader.fieldnames):
                                errors.append(f"FINAL.csv needs status/to_check columns: {path.relative_to(root)}")
                            elif "to_check" in reader.fieldnames:
                                for row_no, row in enumerate(reader, 2):
                                    if row.get("status") == "candidate" and not row.get("to_check", "").strip():
                                        errors.append(f"Candidate without to_check at {path.relative_to(root)}:{row_no}")
                                    if row.get("status") and row.get("status") not in STATUS:
                                        errors.append(f"Unknown status at {path.relative_to(root)}:{row_no}: {row.get('status')}")
                except (OSError, StopIteration, csv.Error) as exc:
                    errors.append(f"Invalid CSV {path.relative_to(root)}: {exc}")

    git = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, check=False)
    if git.returncode:
        errors.append("Git repository is not initialized in this project")
    else:
        top = Path(git.stdout.strip()).resolve()
        if top != root:
            errors.append(f"Git root is {top}, expected separate project root {root}")
        status = subprocess.run(["git", "-C", str(root), "status", "--short"],
                                capture_output=True, text=True, check=False)
        print("Git status:")
        print(status.stdout.rstrip() or "(clean)")

    if errors:
        print("Validation failed:")
        for error in errors:
            print(f"- {error}")
        return 1
    print("Project structure and Git root look valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
