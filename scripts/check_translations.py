"""Check that strings.json and the translations carry the same keys.

`strings.json` is the source for Core, `translations/en.json` is what Home Assistant reads in a
custom integration, and `translations/ru.json` is the Russian UI. A key added to one file and
forgotten in another becomes an untranslated string at runtime, so CI checks all three.
"""

from __future__ import annotations

import json
import pathlib
import re
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "ectocontrol"
STRINGS = COMPONENT / "strings.json"
TRANSLATIONS = COMPONENT / "translations"
PLACEHOLDER = re.compile(r"{(\w+)}")


def flatten(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Turn a nested translation tree into dotted keys."""
    flat: dict[str, Any] = {}
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(flatten(value, path))
        else:
            flat[path] = value
    return flat


def placeholders(text: str) -> set[str]:
    """Return the placeholders a translated string uses."""
    return set(PLACEHOLDER.findall(text))


def compare(
    reference: dict[str, Any], candidate: dict[str, Any]
) -> tuple[list[str], list[str], list[str]]:
    """Return missing keys, extra keys and strings whose placeholders differ."""
    missing = sorted(set(reference) - set(candidate))
    extra = sorted(set(candidate) - set(reference))
    mismatched = sorted(
        key
        for key in set(reference) & set(candidate)
        if isinstance(reference[key], str)
        and isinstance(candidate[key], str)
        and placeholders(reference[key]) != placeholders(candidate[key])
    )
    return missing, extra, mismatched


def load(path: pathlib.Path) -> dict[str, Any]:
    """Load a JSON file and flatten it."""
    return flatten(json.loads(path.read_text(encoding="utf-8")))


def check() -> int:
    """Compare every translation file with the strings and report offenders."""
    if not STRINGS.is_file():
        print(f"missing {STRINGS}", file=sys.stderr)
        return 2
    reference = load(STRINGS)
    failed = False
    for language in ("en", "ru"):
        path = TRANSLATIONS / f"{language}.json"
        if not path.is_file():
            print(f"missing {path}", file=sys.stderr)
            failed = True
            continue
        missing, extra, mismatched = compare(reference, load(path))
        for key in missing:
            print(f"{language}: missing key {key}", file=sys.stderr)
        for key in extra:
            print(f"{language}: extra key {key}", file=sys.stderr)
        for key in mismatched:
            print(f"{language}: placeholders differ in {key}", file=sys.stderr)
        if missing or extra or mismatched:
            failed = True
        else:
            print(f"{language}: {len(reference)} keys match")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(check())
