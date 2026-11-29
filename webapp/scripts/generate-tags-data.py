#!/usr/bin/env python3
"""Régénère webapp/js/tags-data.js à partir de tags.txt (source unique).

À relancer manuellement après toute modification de tags.txt :
    python3 webapp/scripts/generate-tags-data.py
"""
from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
TAGS_FILE = ROOT / "tags.txt"
OUTPUT_FILE = ROOT / "webapp" / "js" / "tags-data.js"


def main() -> None:
    raw_text = TAGS_FILE.read_text(encoding="utf-8")
    escaped = raw_text.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")

    content = (
        "// Généré automatiquement à partir de tags.txt par\n"
        "// webapp/scripts/generate-tags-data.py — ne pas modifier à la main,\n"
        "// relancer le script après avoir modifié tags.txt.\n"
        "(function (global) {\n"
        "  const rawText = `" + escaped + "`;\n"
        "  global.PD = global.PD || {};\n"
        "  global.PD.tagsRawText = rawText;\n"
        "})(typeof window !== \"undefined\" ? window : globalThis);\n"
    )
    OUTPUT_FILE.write_text(content, encoding="utf-8")
    print(f"Écrit {OUTPUT_FILE} ({len(raw_text)} caractères source).")


if __name__ == "__main__":
    main()
