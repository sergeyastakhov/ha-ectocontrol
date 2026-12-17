"""Entity composition, values, units, categories and boiler availability."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from homeassistant.const import (
    CONF_HOST,
    CONF_PORT,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ectocontrol import binary_sensor as binary_platform
from custom_components.ectocontrol import button as button_platform
from custom_components.ectocontrol import number as number_platform
from custom_components.ectocontrol import select as select_platform
from custom_components.ectocontrol import sensor as sensor_platform
from custom_components.ectocontrol import switch as switch_platform
from custom_components.ectocontrol.const import (
    CONF_TYPE,
    CONF_UID,
    CONF_UNIT_ID,
    DOMAIN,
    TYPE_TCP,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusUnit

UID = "C347B7"
SETUP_UNIT = "custom_components.ectocontrol.async_get_unit"


def _entity_id(hass: HomeAssistant, domain: str, key: str) -> str:
    found = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{UID}_{key}")
    assert found is not None, key
    return found


def _state(hass: HomeAssistant, domain: str, key: str) -> Any:
    state = hass.states.get(_entity_id(hass, domain, key))
    assert state is not None, key
    return state


def _registry_key(entry: er.RegistryEntry) -> str:
    return entry.unique_id.removeprefix(f"{UID}_")


async def test_measurement_values_and_units(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The six measurements show decoded values with their units and classes."""
    expected = {
        "ch_temperature": ("45.2", "°C", "temperature"),
        "dhw_temperature": ("50.5", "°C", "temperature"),
        "pressure": ("1.8", "bar", "pressure"),
        "dhw_flow": ("3.5", "L/min", "volume_flow_rate"),
        "modulation": ("37", "%", None),
        "outdoor_temperature": ("-2", "°C", "temperature"),
    }
    for key, (value, unit, device_class) in expected.items():
        state = _state(hass, "sensor", key)
        assert state.state == value, key
        assert state.attributes["unit_of_measurement"] == unit, key
        assert state.attributes.get("device_class") == device_class, key
        assert state.attributes["state_class"] == "measurement", key


async def test_boiler_and_adapter_binary_sensors(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Flame, heating, DHW, connection and fault show the decoded state."""
    assert _state(hass, "binary_sensor", "flame").state == STATE_ON
    assert _state(hass, "binary_sensor", "heating").state == STATE_ON
    assert _state(hass, "binary_sensor", "dhw").state == STATE_OFF
    assert _state(hass, "binary_sensor", "boiler_connected").state == STATE_ON
    assert _state(hass, "binary_sensor", "boiler_fault").state == STATE_OFF
    assert (
        _state(hass, "binary_sensor", "boiler_connected").attributes["device_class"]
        == "connectivity"
    )
    assert _state(hass, "binary_sensor", "heating").attributes["device_class"] == "heat"


async def test_diagnostic_sensors_and_defaults(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Diagnostic values exist, are disabled by default and keep their translated names."""
    registry = er.async_get(hass)
    entries = [
        entry
        for entry in registry.entities.get_entries_for_config_entry_id(loaded_entry.entry_id)
        if entry.domain == "sensor"
    ]
    disabled = {_registry_key(entry) for entry in entries if entry.disabled_by is not None}
    assert disabled == {
        "ch_min_setpoint",
        "ch_max_setpoint",
        "dhw_min_setpoint",
        "dhw_max_setpoint",
        "manufacturer_code",
        "model_code",
        "uptime_seconds",
        "reset_code",
    }
    for key in ("error_code_main", "error_code_additional"):
        assert registry.async_get(_entity_id(hass, "sensor", key)).disabled_by is None
    assert hass.states.get(_entity_id(hass, "sensor", "ch_min_setpoint")) is None
    assert _state(hass, "sensor", "error_code_main").state == "0"
    assert _state(hass, "sensor", "error_code_additional").state == "0"
    for key, name in (
        ("ch_temperature", "Flow temperature"),
        ("modulation", "Modulation"),
        ("reset_code", "Last reset code"),
    ):
        assert registry.async_get(_entity_id(hass, "sensor", key)).original_name == name


async def test_disabled_diagnostic_sensor_can_be_enabled(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
) -> None:
    """A disabled diagnostic value becomes a readable state after enabling it."""
    registry = er.async_get(hass)
    entity_id = _entity_id(hass, "sensor", "ch_min_setpoint")
    registry.async_update_entity(entity_id, disabled_by=None)
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(entity_id).state == "30"


async def test_device_identity_and_versions(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """The device is identified by UID, carries versions and uses the model name."""
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, UID),
        loaded_entry.entry_id,
    )
    assert device is not None
    assert device.model == "OpenTherm adapter"
    assert device.model_id == "0x14"
    assert device.manufacturer == "ectoControl"
    assert device.serial_number == UID
    assert device.sw_version == "3"
    assert device.hw_version == "2"
    assert device.name == f"ectoControl OpenTherm adapter {UID}"


async def test_missing_versions_are_omitted(
    hass: HomeAssistant,
    mock_unit: MockModbusUnit,
) -> None:
    """An invalid version register leaves the device without version fields."""
    mock_unit.holding[0x0041] = 1
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=f"ectoControl OpenTherm adapter {UID}",
        data={
            CONF_TYPE: TYPE_TCP,
            CONF_HOST: "192.168.1.50",
            CONF_PORT: 502,
            CONF_UNIT_ID: 1,
            CONF_UID: UID,
        },
        unique_id=UID,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, UID),
        entry.entry_id,
    )
    assert device is not None
    assert device.sw_version is None
    assert device.hw_version is None


async def test_open_therm_error_flags(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """All six OpenTherm flags are created and reflect the flag register."""
    keys = (
        "error_flag_maintenance_required",
        "error_flag_boiler_locked",
        "error_flag_low_water_pressure",
        "error_flag_ignition_failure",
        "error_flag_low_air_pressure",
        "error_flag_overheat",
    )
    for key in keys:
        assert _state(hass, "binary_sensor", key).state == STATE_OFF


async def test_boiler_fault_follows_error_flag(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, mock_unit: MockModbusUnit
) -> None:
    """A set OpenTherm flag turns the fault binary sensor on."""
    mock_unit.holding[0x0023] = 0x02
    await loaded_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert _state(hass, "binary_sensor", "boiler_fault").state == STATE_ON
    assert _state(hass, "binary_sensor", "error_flag_boiler_locked").state == STATE_ON
    assert _state(hass, "binary_sensor", "error_flag_overheat").state == STATE_OFF


async def test_boiler_fault_follows_error_code(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """A non-zero error code turns the fault sensor on without any flag."""
    mock_unit.holding[0x001E] = 1
    await loaded_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert _state(hass, "binary_sensor", "boiler_fault").state == STATE_ON
    assert _state(hass, "binary_sensor", "error_flag_boiler_locked").state == STATE_OFF


async def test_missing_open_therm_flags_are_unknown(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """An invalid flag register leaves the fault and all six flags unknown."""
    mock_unit.holding[0x0053] = 1
    await loaded_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert _state(hass, "binary_sensor", "boiler_fault").state == STATE_UNKNOWN
    for key in (
        "error_flag_maintenance_required",
        "error_flag_boiler_locked",
        "error_flag_low_water_pressure",
        "error_flag_ignition_failure",
        "error_flag_low_air_pressure",
        "error_flag_overheat",
    ):
        assert _state(hass, "binary_sensor", key).state == STATE_UNKNOWN


async def test_partial_error_codes_are_unknown(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """One known zero code and one unknown code do not prove the boiler healthy."""
    mock_unit.holding[0x004E] = 1
    await loaded_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert _state(hass, "binary_sensor", "boiler_fault").state == STATE_UNKNOWN


async def test_no_boiler_keeps_adapter_available(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    mock_unit: MockModbusUnit,
) -> None:
    """Without a boiler, adapter values stay available and boiler values are unknown."""
    mock_unit.holding[0x0010] = 0
    await loaded_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert _state(hass, "sensor", "ch_temperature").state == STATE_UNKNOWN
    assert _state(hass, "sensor", "error_code_main").state == STATE_UNKNOWN
    assert _state(hass, "binary_sensor", "flame").state == STATE_UNKNOWN
    assert _state(hass, "binary_sensor", "boiler_fault").state == STATE_UNKNOWN
    assert _state(hass, "binary_sensor", "boiler_connected").state == STATE_OFF
    assert _state(hass, "sensor", "ch_temperature").state != STATE_UNAVAILABLE


@pytest.mark.parametrize(
    ("device_type", "model"),
    [(0x15, "eBus adapter"), (0x16, "Navien adapter")],
)
async def test_other_interfaces_have_no_open_therm_flags(
    hass: HomeAssistant,
    mock_unit: MockModbusUnit,
    seed: Any,
    device_type: int,
    model: str,
) -> None:
    """EBus and Navien do not get OpenTherm-only flag sensors."""
    seed(mock_unit, device_type=device_type)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=f"ectoControl {model} {UID}",
        data={
            CONF_TYPE: TYPE_TCP,
            CONF_HOST: "192.168.1.50",
            CONF_PORT: 502,
            CONF_UNIT_ID: 1,
            CONF_UID: UID,
        },
        unique_id=UID,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    flags = [
        item
        for item in registry.entities.get_entries_for_config_entry_id(entry.entry_id)
        if item.domain == "binary_sensor" and item.unique_id.startswith(f"{UID}_error_flag_")
    ]
    assert flags == []
    assert hass.states.get(_entity_id(hass, "binary_sensor", "boiler_fault")) is not None


async def test_parallel_updates_is_zero() -> None:
    """The coordinator serialises reads and writes."""
    assert sensor_platform.PARALLEL_UPDATES == 0
    assert binary_platform.PARALLEL_UPDATES == 0
    assert number_platform.PARALLEL_UPDATES == 0
    assert select_platform.PARALLEL_UPDATES == 0
    assert switch_platform.PARALLEL_UPDATES == 0
    assert button_platform.PARALLEL_UPDATES == 0


async def test_entity_snapshot(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    snapshot: Any,
) -> None:
    """The entity states are stable enough to snapshot."""
    states = {
        state.entity_id: state.state
        for state in sorted(hass.states.async_all(), key=lambda item: item.entity_id)
        if state.entity_id.startswith(("sensor.", "binary_sensor."))
    }
    assert states == snapshot
