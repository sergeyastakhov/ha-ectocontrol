"""The quality scale file: statuses, exemptions and the declared tier."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "ectocontrol"
SCALE = COMPONENT / "quality_scale.yaml"
MANIFEST = COMPONENT / "manifest.json"

RULES: dict[str, Any] = yaml.safe_load(SCALE.read_text(encoding="utf-8"))["rules"]
MANIFEST_DATA: dict[str, Any] = json.loads(MANIFEST.read_text(encoding="utf-8"))
TIERS = ("bronze", "silver", "gold", "platinum")


def _status(value: Any) -> str:
    return value["status"] if isinstance(value, dict) else value


def test_the_manifest_declares_a_tier() -> None:
    """The Marketplace shows the tier, and hassfest reads it from here."""
    assert MANIFEST_DATA["quality_scale"] in TIERS


@pytest.mark.parametrize("rule", sorted(RULES))
def test_every_rule_has_a_known_status(rule: str) -> None:
    """A status outside the three known ones is a typo hassfest would reject."""
    assert _status(RULES[rule]) in {"todo", "done", "exempt"}, rule


@pytest.mark.parametrize(
    "rule",
    sorted(name for name, value in RULES.items() if _status(value) == "exempt"),
)
def test_every_exempt_rule_explains_itself(rule: str) -> None:
    """An exemption without a reason is a claim nobody can check."""
    value = RULES[rule]
    assert isinstance(value, dict), rule
    assert value.get("comment", "").strip(), rule
