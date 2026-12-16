"""The manifest is the contract Home Assistant reads before any code runs."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "custom_components" / "ectocontrol" / "manifest.json"
DATA = json.loads(MANIFEST.read_text(encoding="utf-8"))

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
LIBRARY_PIN = re.compile(r"^ectocontrol-modbus-library==\d+\.\d+\.\d+$")


def test_domain_and_name() -> None:
    """The domain is the integration domain and matches the package directory."""
    assert DATA["domain"] == "ectocontrol"
    assert DATA["name"] == "ectoControl"
    assert MANIFEST.parent.name == DATA["domain"]


def test_modbus_is_a_declared_dependency() -> None:
    """The transport belongs to the core modbus integration, not to this one."""
    assert DATA["dependencies"] == ["modbus"]
    assert DATA["connectivity"] == ["modbus"]


def test_device_is_configured_through_the_ui() -> None:
    """No YAML configuration: the device is a config entry."""
    assert DATA["config_flow"] is True
    assert DATA["integration_type"] == "device"
    assert DATA["iot_class"] == "local_polling"


def test_library_pin_is_exact() -> None:
    """The protocol library is pinned to one published version."""
    requirements = DATA["requirements"]
    assert len(requirements) == 1
    assert LIBRARY_PIN.match(requirements[0]), requirements[0]


def test_loggers_cover_the_stack() -> None:
    """Logs of the library and of the transport backend are forwarded."""
    loggers = DATA["loggers"]
    assert "ectocontrol_modbus_library" in loggers
    assert "modbus_connection" in loggers
    assert "tmodbus" in loggers


def test_version_and_codeowners() -> None:
    """A release has a version, an owner and working links."""
    assert SEMVER.match(DATA["version"]), DATA["version"]
    assert DATA["codeowners"]
    assert DATA["documentation"].startswith("https://")
    assert DATA["issue_tracker"].startswith("https://")
