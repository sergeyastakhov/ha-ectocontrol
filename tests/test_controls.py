"""Control entities of an adapter: numbers, select, switches and buttons."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, patch

import pytest
from ectocontrol_modbus_library import (
    BoilerAdapter,
    CommandFailedError,
    CommandTimeoutError,
    EctocontrolError,
    ValueOutOfRangeError,
)
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNKNOWN
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from modbus_connection import ModbusError, ModbusTimeoutError

from custom_components.ectocontrol import number as number_platform
from custom_components.ectocontrol.const import DOMAIN
from custom_components.ectocontrol.coordinator import EctocontrolSnapshot, control_error

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusUnit
    from pytest_homeassistant_custom_component.common import MockConfigEntry

UID = "C347B7"


def _entity_id(hass: HomeAssistant, domain: str, key: str) -> str:
    found = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{UID}_{key}")
    assert found is not None, key
    return found


def _state(hass: HomeAssistant, domain: str, key: str) -> Any:
    state = hass.states.get(_entity_id(hass, domain, key))
    assert state is not None, key
    return state


async def test_number_entities_show_settings_and_limits(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """Numbers expose the library limits and the values read from the adapter."""
    expected = {
        "ch_setpoint": (60.0, "°C"),
        "ch_failsafe_setpoint": (60.0, "°C"),
        "ch_min_setpoint": (30, "°C"),
        "ch_max_setpoint": (80, "°C"),
        "dhw_min_setpoint": (40, "°C"),
        "dhw_max_setpoint": (60, "°C"),
        "dhw_setpoint": (55, "°C"),
        "max_modulation": (100, "%"),
    }
    registry = er.async_get(hass)
    for key, (value, unit) in expected.items():
        state = _state(hass, "number", key)
        assert float(state.state) == value, key
        assert state.attributes["unit_of_measurement"] == unit, key
        assert registry.async_get(state.entity_id).entity_category in (None, "config"), key
    assert float(_state(hass, "number", "ch_setpoint").attributes["min"]) == 0.0
    assert float(_state(hass, "number", "ch_setpoint").attributes["max"]) == 100.0
    assert float(_state(hass, "number", "ch_setpoint").attributes["step"]) == 0.1


@pytest.mark.parametrize(
    ("key", "value", "register", "stored"),
    [
        ("ch_setpoint", 45.0, 0x0031, 450),
        ("ch_failsafe_setpoint", 55.5, 0x0032, 555),
        ("ch_min_setpoint", 25, 0x0033, 25),
        ("ch_max_setpoint", 75, 0x0034, 75),
        ("dhw_min_setpoint", 35, 0x0035, 35),
        ("dhw_max_setpoint", 65, 0x0036, 65),
        ("dhw_setpoint", 50, 0x0037, 50),
        ("max_modulation", 80, 0x0038, 80),
    ],
)
async def test_number_writes_update_the_device_and_state(  # noqa: PLR0913, PLR0917
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
    key: str,
    value: float,
    register: int,
    stored: int,
) -> None:
    """Each number writes its register and shows the read-back value."""
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": _entity_id(hass, "number", key), "value": value},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert mock_unit.holding[register] == stored
    assert float(_state(hass, "number", key).state) == value


async def test_external_connection_select_round_trip(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """The select writes the connection mode and shows the read-back option."""
    assert _state(hass, "select", "external_connection").state == "adapter_to_boiler"

    await hass.services.async_call(
        "select",
        "select_option",
        {
            "entity_id": _entity_id(hass, "select", "external_connection"),
            "option": "boiler_to_external",
        },
        blocking=True,
    )
    await hass.async_block_till_done()

    assert mock_unit.holding[0x0030] == 1
    assert _state(hass, "select", "external_connection").state == "boiler_to_external"


async def test_mode_switches_change_only_their_bit(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """Switches show the modes from settings and preserve the other bits."""
    for key in ("heating_mode", "dhw_mode", "second_circuit_mode"):
        assert _state(hass, "switch", key).state == STATE_ON

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": _entity_id(hass, "switch", "heating_mode")},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert mock_unit.holding[0x0039] == 6
    assert _state(hass, "switch", "heating_mode").state == STATE_OFF
    assert _state(hass, "switch", "dhw_mode").state == STATE_ON
    assert _state(hass, "switch", "second_circuit_mode").state == STATE_ON


async def test_switches_preserve_other_modes(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """Changing one mode from a known combination keeps the other two bits."""
    mock_unit.holding[0x0039] = 5
    await loaded_entry.runtime_data.async_refresh_settings()
    await hass.async_block_till_done()

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": _entity_id(hass, "switch", "second_circuit_mode")},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert mock_unit.holding[0x0039] == 1
    assert _state(hass, "switch", "second_circuit_mode").state == STATE_OFF


async def test_mode_switch_turns_on_dhw(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """Enabling DHW while heating is on writes all three mode bits."""
    mock_unit.holding[0x0039] = 5
    await loaded_entry.runtime_data.async_refresh_settings()
    await hass.async_block_till_done()
    assert _state(hass, "switch", "dhw_mode").state == STATE_OFF

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": _entity_id(hass, "switch", "dhw_mode")},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert mock_unit.holding[0x0039] == 7
    assert _state(hass, "switch", "dhw_mode").state == STATE_ON


@pytest.mark.parametrize(
    ("key", "method"),
    [
        ("reset_boiler_errors", "async_reset_boiler_errors"),
        ("reboot_adapter", "async_reboot"),
    ],
)
async def test_command_buttons_run_only_on_press(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    key: str,
    method: str,
) -> None:
    """A button invokes its library command only when pressed."""
    with patch.object(BoilerAdapter, method, new_callable=AsyncMock) as command:
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": _entity_id(hass, "button", key)},
            blocking=True,
        )
        await hass.async_block_till_done()

    command.assert_awaited_once()


async def test_button_command_failure_is_translated(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """A failed command reaches the user as a translated HomeAssistantError."""
    with (
        patch.object(
            BoilerAdapter,
            "async_reset_boiler_errors",
            new_callable=AsyncMock,
            side_effect=CommandFailedError(3),
        ),
        pytest.raises(HomeAssistantError) as caught,
    ):
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": _entity_id(hass, "button", "reset_boiler_errors")},
            blocking=True,
        )

    assert caught.value.translation_key == "command_failed"


async def test_switch_failure_is_translated(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """A failed mode write is translated instead of becoming an unhandled error."""
    with (
        patch.object(
            loaded_entry.runtime_data.device,
            "async_set_modes",
            new_callable=AsyncMock,
            side_effect=ModbusError("write failed"),
        ),
        pytest.raises(HomeAssistantError) as caught,
    ):
        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": _entity_id(hass, "switch", "heating_mode")},
            blocking=True,
        )

    assert caught.value.translation_key == "write_failed"


async def test_number_write_failure_is_translated(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """A failed number write is translated."""
    with (
        patch.object(
            loaded_entry.runtime_data.device,
            "async_set_ch_setpoint",
            new_callable=AsyncMock,
            side_effect=ModbusTimeoutError(),
        ),
        pytest.raises(HomeAssistantError) as caught,
    ):
        await hass.services.async_call(
            "number",
            "set_value",
            {
                "entity_id": _entity_id(hass, "number", "ch_setpoint"),
                "value": 45.0,
            },
            blocking=True,
        )

    assert caught.value.translation_key == "write_failed"


async def test_number_rejects_value_outside_library_bounds(
    loaded_entry: MockConfigEntry,
) -> None:
    """The entity translates a library bounds error even when called directly."""
    description = next(
        description for description in number_platform.NUMBERS if description.key == "ch_setpoint"
    )
    entity = number_platform.EctocontrolNumber(loaded_entry.runtime_data, description)

    with pytest.raises(HomeAssistantError) as caught:
        await entity.async_set_native_value(100.1)

    assert caught.value.translation_key == "value_out_of_range"


async def test_select_write_failure_is_translated(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """A failed connection-mode write is translated."""
    with (
        patch.object(
            loaded_entry.runtime_data.device,
            "async_set_external_connection",
            new_callable=AsyncMock,
            side_effect=ModbusError("write failed"),
        ),
        pytest.raises(HomeAssistantError) as caught,
    ):
        await hass.services.async_call(
            "select",
            "select_option",
            {
                "entity_id": _entity_id(hass, "select", "external_connection"),
                "option": "boiler_to_external",
            },
            blocking=True,
        )

    assert caught.value.translation_key == "write_failed"


def test_control_errors_are_translated() -> None:
    """Library errors map to stable translation keys."""
    assert control_error(CommandFailedError(3)).translation_key == "command_failed"
    assert control_error(CommandTimeoutError()).translation_key == "command_timeout"
    assert control_error(ValueOutOfRangeError("x", 1, 0, 0)).translation_key == (
        "value_out_of_range"
    )
    assert control_error(EctocontrolError()).translation_key == "write_failed"
    assert control_error(ModbusError()).translation_key == "write_failed"


async def test_controls_are_unknown_without_settings(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """Without settings the controls stay available but show unknown state."""
    coordinator = loaded_entry.runtime_data
    snapshot = coordinator.data
    coordinator.async_set_updated_data(
        EctocontrolSnapshot(
            snapshot.info,
            snapshot.measurements,
            snapshot.device_type,
            None,
        )
    )
    await hass.async_block_till_done()

    assert _state(hass, "number", "ch_setpoint").state == STATE_UNKNOWN
    assert _state(hass, "select", "external_connection").state == STATE_UNKNOWN
    assert _state(hass, "switch", "heating_mode").state == STATE_UNKNOWN


async def test_switch_requires_settings(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """A mode write cannot preserve other bits without current settings."""
    coordinator = loaded_entry.runtime_data
    snapshot = coordinator.data
    coordinator.async_set_updated_data(
        EctocontrolSnapshot(
            snapshot.info,
            snapshot.measurements,
            snapshot.device_type,
            None,
        )
    )
    await hass.async_block_till_done()

    with (
        patch.object(
            coordinator,
            "async_refresh_settings",
            new_callable=AsyncMock,
        ),
        pytest.raises(HomeAssistantError) as caught,
    ):
        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": _entity_id(hass, "switch", "heating_mode")},
            blocking=True,
        )

    assert caught.value.translation_key == "settings_unavailable"


async def test_control_entity_snapshot(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    snapshot: Any,
) -> None:
    """Control entity states are stable enough to snapshot."""
    states = {
        state.entity_id: state.state
        for state in sorted(hass.states.async_all(), key=lambda item: item.entity_id)
        if state.entity_id.startswith(("number.", "select.", "switch.", "button."))
    }
    assert states == snapshot


async def test_initial_snapshot_contains_settings(
    loaded_entry: MockConfigEntry,
) -> None:
    """The first coordinator refresh reads settings as well as state."""
    settings = loaded_entry.runtime_data.data.settings
    assert settings is not None
    assert settings.ch_setpoint == 60.0
    assert settings.modes.heating is True


async def test_settings_read_failure_keeps_previous_settings(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """A failed settings read keeps the last settings and leaves state available."""
    coordinator = loaded_entry.runtime_data
    previous = coordinator.data.settings
    assert previous is not None
    with patch.object(
        coordinator.device,
        "async_read_settings",
        new_callable=AsyncMock,
        side_effect=ModbusTimeoutError(),
    ):
        await coordinator.async_refresh_settings()
    await hass.async_block_till_done()

    assert coordinator.data.settings is previous
    assert _state(hass, "sensor", "ch_temperature").state == "45.2"


async def test_settings_are_reread_after_twelve_polls(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """Settings are read at the first poll and then once every twelve polls."""
    coordinator = loaded_entry.runtime_data
    with patch.object(
        coordinator.device,
        "async_read_settings",
        wraps=coordinator.device.async_read_settings,
    ) as read_settings:
        for _ in range(11):
            await coordinator.async_refresh()
        assert read_settings.await_count == 0

        await coordinator.async_refresh()
        assert read_settings.await_count == 1
    await hass.async_block_till_done()
