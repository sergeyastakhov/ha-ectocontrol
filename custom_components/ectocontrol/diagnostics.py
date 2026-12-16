"""Diagnostics of one adapter: what the entry says and what the device answers."""

from __future__ import annotations

from enum import IntEnum
from typing import TYPE_CHECKING, Any

from ectocontrol_modbus_library import __version__ as library_version
from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_DEVICE
from homeassistant.loader import async_get_integration
from modbus_connection import ModbusError

from .const import CONF_UID, DOMAIN, MODEL_BY_DEVICE_TYPE

if TYPE_CHECKING:
    from ectocontrol_modbus_library import AdapterSettings, BoilerAdapter
    from homeassistant.core import HomeAssistant

    from . import EctocontrolConfigEntry
    from .coordinator import EctocontrolCoordinator

TO_REDACT = {CONF_DEVICE, CONF_UID}

STATE_START = 0x0010
STATE_COUNT = 20
SETTINGS_START = 0x0030
SETTINGS_COUNT = 10
STATUS_START = 0x0040
STATUS_COUNT = 48


def _plain(value: Any) -> Any:
    """Make enum values JSON-friendly and keep None."""
    if isinstance(value, IntEnum):
        return int(value)
    return value


def _registers(start: int, values: list[int]) -> dict[str, int]:
    """Map register addresses to their raw values."""
    return {f"0x{start + index:04X}": value for index, value in enumerate(values)}


def _redacted_title(entry: EctocontrolConfigEntry) -> str:
    """The entry title with the serial port path and the UID hidden."""
    title = entry.title
    port = entry.data.get(CONF_DEVICE)
    if port:
        title = title.replace(str(port), "**REDACTED**")
    uid = entry.data.get(CONF_UID) or entry.unique_id
    if uid:
        title = title.replace(str(uid), "**REDACTED**")
    return title


def _state_values(coordinator: EctocontrolCoordinator) -> dict[str, Any] | None:
    """The decoded values the entities show."""
    snapshot = coordinator.data
    info = snapshot.info
    measurements = snapshot.measurements
    boiler_connected = info.boiler_connected is True

    def boiler(name: str) -> Any:
        return _plain(getattr(measurements, name)) if boiler_connected else None

    return {
        "interface": _plain(info.interface),
        "boiler_connected": info.boiler_connected,
        "reset_code": info.reset_code,
        "hardware_version": info.hardware_version,
        "software_version": info.software_version,
        "uptime_seconds": info.uptime_seconds,
        "ch_min_setpoint": info.ch_min_setpoint,
        "ch_max_setpoint": info.ch_max_setpoint,
        "dhw_min_setpoint": info.dhw_min_setpoint,
        "dhw_max_setpoint": info.dhw_max_setpoint,
        "ch_temperature": boiler("ch_temperature"),
        "dhw_temperature": boiler("dhw_temperature"),
        "pressure": boiler("pressure"),
        "dhw_flow": boiler("dhw_flow"),
        "modulation": boiler("modulation"),
        "flame": boiler("flame"),
        "heating": boiler("heating"),
        "dhw": boiler("dhw"),
        "outdoor_temperature": boiler("outdoor_temperature"),
        "error_code_main": boiler("error_code_main"),
        "error_code_additional": boiler("error_code_additional"),
        "manufacturer_code": boiler("manufacturer_code"),
        "model_code": boiler("model_code"),
        "error_flags": boiler("error_flags"),
    }


def _settings_values(settings: AdapterSettings) -> dict[str, Any]:
    """Every decoded setting, with its read-back status."""
    modes = settings.modes
    return {
        "external_connection": _plain(settings.external_connection),
        "ch_setpoint": settings.ch_setpoint,
        "ch_failsafe_setpoint": settings.ch_failsafe_setpoint,
        "ch_min_setpoint": settings.ch_min_setpoint,
        "ch_max_setpoint": settings.ch_max_setpoint,
        "dhw_min_setpoint": settings.dhw_min_setpoint,
        "dhw_max_setpoint": settings.dhw_max_setpoint,
        "dhw_setpoint": settings.dhw_setpoint,
        "max_modulation": settings.max_modulation,
        "modes": {
            "heating": modes.heating,
            "dhw": modes.dhw,
            "second_circuit": modes.second_circuit,
        },
        "statuses": {str(key): value for key, value in settings.statuses.items()},
    }


async def _async_diagnostics(
    hass: HomeAssistant,
    entry: EctocontrolConfigEntry,
) -> dict[str, Any]:
    """Build the diagnostics dictionary for one entry."""
    coordinator = entry.runtime_data
    device: BoilerAdapter = coordinator.device
    integration = await async_get_integration(hass, DOMAIN)
    info = coordinator.data.info if coordinator.data is not None else None
    diagnostics: dict[str, Any] = {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "entry_title": _redacted_title(entry),
        "uid": "**REDACTED**",
        "model": MODEL_BY_DEVICE_TYPE.get(coordinator.header.device_type, "adapter"),
        "device_type": f"0x{coordinator.header.device_type:02X}",
        "versions": {
            "integration": integration.version,
            "library": library_version,
            "hardware": None if info is None else info.hardware_version,
            "software": None if info is None else info.software_version,
        },
        "last_error": coordinator.last_error,
    }
    state = _state_values(coordinator)
    if state is not None:
        diagnostics["state"] = state
    raw: dict[str, Any] = {}
    raw_error: str | None = None
    for name, start, count in (
        ("state", STATE_START, STATE_COUNT),
        ("settings", SETTINGS_START, SETTINGS_COUNT),
        ("statuses", STATUS_START, STATUS_COUNT),
    ):
        try:
            raw[name] = _registers(start, await device.async_read_raw(start, count))
        except ModbusError as err:
            if raw_error is None:
                raw_error = f"{type(err).__name__}: {err}"
    if raw:
        diagnostics["raw"] = raw
    if raw_error is not None:
        diagnostics["raw_error"] = raw_error
    try:
        settings = await device.async_read_settings()
    except ModbusError as err:
        diagnostics["settings_error"] = f"{type(err).__name__}: {err}"
    else:
        diagnostics["settings"] = _settings_values(settings)
    return {key: value for key, value in diagnostics.items() if value is not None}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: EctocontrolConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    return await _async_diagnostics(hass, entry)


async def async_get_device_diagnostics(
    hass: HomeAssistant,
    entry: EctocontrolConfigEntry,
    device: object,  # noqa: ARG001
) -> dict[str, Any]:
    """Return the same diagnostics when requested from the device page."""
    return await _async_diagnostics(hass, entry)
