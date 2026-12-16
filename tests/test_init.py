"""Setup, unload and coordinator availability."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
from ectocontrol_modbus_library import UnsupportedDeviceError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError
from modbus_connection import ModbusTimeoutError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ectocontrol import async_migrate_entry, async_setup_entry, async_unload_entry
from custom_components.ectocontrol.const import DOMAIN, MAX_CONSECUTIVE_FAILURES

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusUnit

COORDINATOR_LOGGER = "custom_components.ectocontrol.coordinator"


async def _load(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _records(caplog: pytest.LogCaptureFixture, level: int, text: str) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == COORDINATOR_LOGGER
        and record.levelno == level
        and text in record.getMessage()
    ]


async def test_setup_reads_state(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """A responding adapter loads and its coordinator holds the decoded readings."""
    await _load(hass, mock_entry)

    assert mock_entry.state is ConfigEntryState.LOADED
    coordinator = mock_entry.runtime_data
    assert coordinator.uid == "C347B7"
    assert coordinator.data.measurements.ch_temperature == 45.2
    assert coordinator.data.measurements.dhw_temperature == 50.5
    assert coordinator.data.info.boiler_connected is True


async def test_a_silent_adapter_retries_later(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """An adapter that is off when Home Assistant starts is retried later."""
    mock_unit.fail_requests(ModbusTimeoutError())
    mock_entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_entry.state is ConfigEntryState.SETUP_RETRY


async def test_a_link_conflict_is_an_entry_error(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
) -> None:
    """Link settings that clash with another entry need a user fix."""
    mock_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.ectocontrol.async_get_unit",
            side_effect=HomeAssistantError("conflict"),
        ),
        pytest.raises(ConfigEntryError) as error,
    ):
        await async_setup_entry(hass, mock_entry)
    assert error.value.translation_key == "connection_conflict"


async def test_unload_and_reload(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Unloading stops polling; loading again resumes it."""
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert loaded_entry.state is ConfigEntryState.NOT_LOADED

    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert loaded_entry.state is ConfigEntryState.LOADED


async def test_unload_failure_is_reported(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """A failed platform unload is returned without shutting the coordinator down."""
    with patch.object(
        hass.config_entries,
        "async_unload_platforms",
        return_value=False,
    ):
        assert await async_unload_entry(hass, loaded_entry) is False


async def test_migration_logs_and_succeeds(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """The first schema version has nothing to convert."""
    assert await async_migrate_entry(hass, loaded_entry) is True


@pytest.mark.parametrize(
    ("device_type", "key"),
    [(0x11, "unsupported_version"), (0x17, "unsupported_device")],
)
async def test_unsupported_header_is_an_entry_error(  # noqa: PLR0913, PLR0917
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
    seed: Any,
    device_type: int,
    key: str,
) -> None:
    """A first-version or foreign device does not start."""
    seed(mock_unit, device_type=device_type)

    with pytest.raises(ConfigEntryError) as error:
        await async_setup_entry(hass, mock_entry)
    assert error.value.translation_key == key


async def test_uid_mismatch_is_an_entry_error(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
) -> None:
    """A different UID at the saved address is refused."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=mock_entry.title,
        data=mock_entry.data,
        unique_id="OTHER",
    )
    with pytest.raises(ConfigEntryError) as error:
        await async_setup_entry(hass, entry)
    assert error.value.translation_key == "different_device"


async def test_boiler_adapter_rejection_is_an_entry_error(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
) -> None:
    """The library's own refusal is also reported as an unsupported device."""
    with (
        patch(
            "custom_components.ectocontrol.BoilerAdapter",
            side_effect=UnsupportedDeviceError(0x14),
        ),
        pytest.raises(ConfigEntryError) as error,
    ):
        await async_setup_entry(hass, mock_entry)
    assert error.value.translation_key == "unsupported_device"


async def test_three_failed_polls_make_it_unavailable(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """One lost frame is tolerated; a run of them is an outage."""
    coordinator = loaded_entry.runtime_data
    mock_unit.fail_requests(ModbusTimeoutError())

    for _ in range(MAX_CONSECUTIVE_FAILURES - 1):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    assert coordinator.last_update_success is True

    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.last_update_success is False

    mock_unit.fail_requests(None)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.last_update_success is True


async def test_the_outage_is_logged_once(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One warning when the adapter goes, one info when it comes back."""
    coordinator = loaded_entry.runtime_data
    caplog.clear()
    mock_unit.fail_requests(ModbusTimeoutError())

    with caplog.at_level(logging.DEBUG):
        for _ in range(MAX_CONSECUTIVE_FAILURES):
            await coordinator.async_refresh()
    warnings = _records(caplog, logging.WARNING, "marking unavailable")
    assert len(warnings) == 1

    caplog.clear()
    mock_unit.fail_requests(None)
    with caplog.at_level(logging.DEBUG):
        await coordinator.async_refresh()
    infos = _records(caplog, logging.INFO, "answering again")
    assert len(infos) == 1
