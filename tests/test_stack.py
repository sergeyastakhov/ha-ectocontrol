"""The declared Home Assistant, harness and library versions match the tested stack."""

from __future__ import annotations

import json
import re
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HACS = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
REQUIREMENTS = (ROOT / "requirements_test.txt").read_text(encoding="utf-8")
MANIFEST = json.loads(
    (ROOT / "custom_components" / "ectocontrol" / "manifest.json").read_text(encoding="utf-8")
)


def _pinned(name: str) -> str:
    """The exact version of one requirement, or a failure naming what is missing."""
    for line in REQUIREMENTS.splitlines():
        entry = line.strip()
        if entry.startswith(f"{name}=="):
            return entry.split("==", 1)[1]
    message = f"{name} is not pinned in requirements_test.txt"
    raise AssertionError(message)


def test_the_declared_home_assistant_version_is_the_tested_one() -> None:
    """hacs.json promises the version the harness runs."""
    assert HACS["homeassistant"] == version("homeassistant")


def test_the_default_branch_is_not_offered_as_a_version() -> None:
    """A pre-release-only repository must not fall back to a commit as an update."""
    assert HACS["hide_default_branch"] is True


def test_the_harness_pin_is_the_installed_version() -> None:
    """A pin that differs from the installed harness means CI and a laptop test two stacks."""
    assert _pinned("pytest-homeassistant-custom-component") == version(
        "pytest-homeassistant-custom-component"
    )


def test_the_library_pin_matches_the_manifest() -> None:
    """The runtime dependency is pinned to the same exact version in both places."""
    manifest_pin = MANIFEST["requirements"][0]
    match = re.fullmatch(r"ectocontrol-modbus-library==(\d+\.\d+\.\d+)", manifest_pin)
    assert match is not None, manifest_pin
    assert _pinned("ectocontrol-modbus-library") == match.group(1)


def test_the_habluetooth_pin_is_the_installed_version() -> None:
    """The harness needs the recover_adapter attribute from its pinned Bluetooth stack."""
    assert _pinned("habluetooth") == version("habluetooth")
