#!/usr/bin/env python3
"""Create the localization project skeleton without overwriting files.

Usage: python Инструменты/init_structure.py --root .
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

SECTIONS = ("Текст", "Аудио", "Видео")
FILE_MAP_HEADERS = [
    "id", "source_path", "source_sha256", "output_path", "output_sha256",
    "status", "basis", "to_check", "run_date",
]
FINAL_HEADERS = {
    "Текст": ["key", "en", "ru", "status", "basis", "note"],
    "Аудио": ["ru_file", "ru_asr_raw", "ru_text", "en_bank_id", "en_text",
              "status", "basis", "to_check"],
    "Видео": ["cine_id", "ru_source", "ps3_target", "source_sha256",
              "output_sha256", "sync_checked", "status", "to_check", "note"],
}


def write_csv_if_missing(path: Path, headers: list[str]) -> bool:
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerow(headers)
    return True


def create(root: Path) -> list[Path]:
    created: list[Path] = []
    directories = [
        "Исходники/Оригинальная_игра", "Исходники/Донор_локализации",
        "Исходники/Дополнительные_источники", "Анализ", "build",
    ]
    for section in SECTIONS:
        directories += [f"Анализ/{section}/файлы"]
    for rel in directories:
        path = root / rel
        if not path.exists():
            path.mkdir(parents=True)
            created.append(path)

    for section in SECTIONS:
        base = root / "Анализ" / section
        log = base / "LOG.md"
        if not log.exists():
            log.write_text(f"# Журнал — {section}\n\n", encoding="utf-8")
            created.append(log)
        for rel, headers in (("FILE_MAP.csv", FILE_MAP_HEADERS),
                             ("FINAL.csv", FINAL_HEADERS[section])):
            path = base / rel
            if write_csv_if_missing(path, headers):
                created.append(path)

    sources = root / "Исходники" / "SOURCES.csv"
    if write_csv_if_missing(sources, ["source_id", "relative_path", "sha256",
                                      "size_bytes", "platform", "language", "notes"]):
        created.append(sources)
    return created


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    root = args.root.resolve()
    created = create(root)
    print(f"Project root: {root}")
    print(f"Created {len(created)} item(s); existing files were preserved.")
    for path in created:
        print(path.relative_to(root))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
