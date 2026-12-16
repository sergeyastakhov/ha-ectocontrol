"""Translation keys must match between strings.json and every translation file."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from scripts.check_translations import compare, flatten, placeholders

ROOT = Path(__file__).resolve().parents[1]


def test_repository_translations_match() -> None:
    """The shipped translations carry the same keys as the source strings."""
    result = subprocess.run(
        [sys.executable, "scripts/check_translations.py"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "keys match" in result.stdout


def test_flatten_turns_a_tree_into_dotted_keys() -> None:
    """Nested sections become dotted paths."""
    tree = {"config": {"step": {"user": {"title": "T"}}, "error": {"x": "Y"}}}
    assert flatten(tree) == {
        "config.step.user.title": "T",
        "config.error.x": "Y",
    }


def test_compare_reports_missing_extra_and_placeholders() -> None:
    """Every kind of drift is named separately."""
    reference = {"a": "Hi {name}", "b": "B", "c": "C"}
    candidate = {"a": "Привет {name}", "b": "B2", "d": "D"}
    missing, extra, mismatched = compare(reference, candidate)
    assert missing == ["c"]
    assert extra == ["d"]
    assert mismatched == []
    assert compare({"a": "{x}"}, {"a": "{y}"})[2] == ["a"]


def test_placeholders_ignore_text_around_them() -> None:
    """Only the braces matter, not the surrounding words."""
    assert placeholders("Adapter {address} at {link}") == {"address", "link"}


def test_duplicate_adapter_abort_has_a_translation() -> None:
    """The duplicate-UID abort does not show a bare translation key."""
    strings = json.loads(
        (ROOT / "custom_components" / "ectocontrol" / "strings.json").read_text(encoding="utf-8")
    )
    assert strings["config"]["abort"]["already_configured"]
