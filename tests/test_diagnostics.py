"""Diagnostics: decoded data, raw registers and redaction."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from homeassistant.const import CONF_DEVICE
from modbus_connection import ModbusTimeoutError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ectocontrol.const import (
    CONF_TYPE,
    CONF_UID,
    CONF_UNIT_ID,
    DOMAIN,
    TYPE_SERIAL,
)
from custom_components.ectocontrol.diagnostics import (
    async_get_config_entry_diagnostics,
    async_get_device_diagnostics,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusUnit

UID = "C347B7"


async def test_diagnostics_has_decoded_and_raw_data(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """A responding adapter yields state, settings, raw registers and versions."""
    diagnostics: dict[str, Any] = await async_get_config_entry_diagnostics(hass, loaded_entry)

    assert diagnostics["model"] == "OpenTherm adapter"
    assert diagnostics["device_type"] == "0x14"
    assert diagnostics["uid"] == "**REDACTED**"
    assert diagnostics["versions"]["integration"] == "0.3.0"
    assert diagnostics["versions"]["library"] == "0.3.0"
    assert diagnostics["versions"]["hardware"] == 2
    assert diagnostics["versions"]["software"] == 3
    assert diagnostics["state"]["ch_temperature"] == 45.2
    assert diagnostics["state"]["pressure"] == 1.8
    assert diagnostics["state"]["boiler_connected"] is True
    assert diagnostics["settings"]["ch_setpoint"] == 60.0
    assert diagnostics["settings"]["modes"] == {
        "heating": True,
        "dhw": True,
        "second_circuit": True,
    }
    assert diagnostics["raw"]["state"]["0x0018"] == 452
    assert diagnostics["raw"]["settings"]["0x0031"] == 600
    assert diagnostics["raw"]["statuses"]["0x0040"] == 0
    assert "0x0000" not in diagnostics["raw"]["state"]
    assert UID not in json.dumps(diagnostics)


async def test_diagnostics_redacts_serial_path(
    hass: HomeAssistant,
    mock_unit: MockModbusUnit,
) -> None:
    """The serial port path and the UID are hidden everywhere."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=f"ectoControl OpenTherm adapter {UID}",
        data={
            CONF_TYPE: TYPE_SERIAL,
            CONF_DEVICE: "/dev/ttyUSB0",
            CONF_UNIT_ID: 1,
            CONF_UID: UID,
        },
        unique_id=UID,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    assert diagnostics["entry"][CONF_DEVICE] == "**REDACTED**"
    assert diagnostics["entry"][CONF_UID] == "**REDACTED**"
    assert "/dev/ttyUSB0" not in json.dumps(diagnostics)
    assert UID not in json.dumps(diagnostics)
    assert diagnostics["entry_title"] == "ectoControl OpenTherm adapter **REDACTED**"


async def test_diagnostics_survives_a_silent_adapter(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """A silent adapter still produces a file with the last error and no raw data."""
    coordinator = loaded_entry.runtime_data
    mock_unit.fail_requests(ModbusTimeoutError())
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    diagnostics = await async_get_config_entry_diagnostics(hass, loaded_entry)

    assert diagnostics["last_error"] is not None
    assert "raw" not in diagnostics
    assert "raw_error" in diagnostics
    assert "settings_error" in diagnostics
    assert diagnostics["state"]["ch_temperature"] == 45.2
    assert diagnostics["entry"][CONF_UID] == "**REDACTED**"


async def test_device_diagnostics_has_the_same_data(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """The device page returns the same file as the entry."""
    entry_diagnostics = await async_get_config_entry_diagnostics(hass, loaded_entry)
    device_diagnostics = await async_get_device_diagnostics(hass, loaded_entry, object())

    assert device_diagnostics == entry_diagnostics
