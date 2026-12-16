"""Helpers shared by the config flow, setup and diagnostics."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from ectocontrol_modbus_library import (
    DeviceHeader,
    async_change_address,
    async_read_broadcast_address,
    async_read_header,
)
from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PORT

from .const import (
    ADDRESS_MAX,
    ADDRESS_MIN,
    CONF_TYPE,
    MODEL_BY_DEVICE_TYPE,
    TYPE_SERIAL,
)
from .transports import TRANSPORTS

if TYPE_CHECKING:
    from collections.abc import Mapping

    from homeassistant.core import HomeAssistant
    from modbus_connection import ModbusSerialParams, ModbusTcpParams

CONNECTIONS_STORE = "modbus_connections"
YAML_HUBS_STORE = "modbus"


class InvalidBroadcastAddressError(Exception):
    """The broadcast response did not contain a device address."""

    def __init__(self, address: int) -> None:
        """Remember the unusable address."""
        self.address = address
        super().__init__(f"broadcast address {address} is outside the device range")


def create_modbus_params(data: Mapping[str, Any]) -> ModbusTcpParams | ModbusSerialParams:
    """Build the link parameters the ``modbus`` integration shares by."""
    return TRANSPORTS[data[CONF_TYPE]].create_params(data)


def create_link_label(data: Mapping[str, Any]) -> str:
    """What went wrong with, in the words the user typed."""
    if data[CONF_TYPE] == TYPE_SERIAL:
        return str(data[CONF_DEVICE])
    return f"{data[CONF_HOST]}:{data[CONF_PORT]}"


def create_title(header: DeviceHeader) -> str:
    """Name the entry after the adapter model and its UID."""
    model = MODEL_BY_DEVICE_TYPE.get(header.device_type, "adapter")
    return f"ectoControl {model} {header.uid_hex}"


async def async_read_header_at(
    hass: HomeAssistant,
    data: Mapping[str, Any],
    unit_id: int,
) -> DeviceHeader:
    """Read the header on a temporary unit and release the hold."""
    async with async_get_temporary_unit(
        hass,
        create_modbus_params(data),
        unit_id,
    ) as unit:
        return await async_read_header(unit)


async def async_change_address_at(
    hass: HomeAssistant,
    data: Mapping[str, Any],
    current_address: int,
    new_address: int,
    commit_delay: float,
) -> None:
    """Change the adapter address on a temporary unit of the existing link."""
    async with async_get_temporary_unit(
        hass,
        create_modbus_params(data),
        current_address,
    ) as unit:
        await async_change_address(unit, new_address, commit_delay=commit_delay)


async def async_find_adapter_at(
    hass: HomeAssistant,
    data: Mapping[str, Any],
    unit_id: int,
) -> tuple[int, DeviceHeader]:
    """Find an adapter by broadcast, then verify its header on the same link."""
    params = create_modbus_params(data)
    async with async_get_temporary_unit(hass, params, unit_id) as search_unit:
        address = await async_read_broadcast_address(search_unit)
        if not ADDRESS_MIN <= address <= ADDRESS_MAX:
            raise InvalidBroadcastAddressError(address)
        async with async_get_temporary_unit(hass, params, address) as target_unit:
            header = await async_read_header(target_unit)
    return address, header


def serial_port_exists(data: Mapping[str, Any]) -> bool:
    """Whether the serial device the user picked is present."""
    if data[CONF_TYPE] != TYPE_SERIAL:
        return True
    return Path(str(data[CONF_DEVICE])).exists()


def present_serial_ports() -> list[str]:
    """Serial devices worth naming when a port will not open."""
    patterns = ("serial/by-id/*", "ttyUSB*", "ttyACM*", "ttyAMA*")
    found: set[str] = set()
    for pattern in patterns:
        found.update(
            f"/dev/{path.name}" if "by-id" not in pattern else str(path)
            for path in Path("/dev").glob(pattern)
        )
    return sorted(found)


_ENDPOINT_LENGTH: Final = 2


def _serial_endpoint(entry: object) -> str | None:
    """The serial device named by a connection key, if it is one."""
    if not isinstance(entry, tuple) or len(entry) != _ENDPOINT_LENGTH:
        return None
    kind, name = entry
    return str(name) if kind == TYPE_SERIAL else None


def held_serial_links(hass: HomeAssistant) -> list[str]:
    """Serial devices the modbus component already has a connection for."""
    connections = hass.data.get(CONNECTIONS_STORE) or {}
    found = (port for port in map(_serial_endpoint, connections) if port is not None)
    return sorted(found)


def same_device_under_another_path(hass: HomeAssistant, data: Mapping[str, Any]) -> str | None:
    """A path the modbus component holds for the same device as the submitted one."""
    if data[CONF_TYPE] != TYPE_SERIAL:
        return None
    wanted = Path(str(data[CONF_DEVICE]))
    try:
        wanted_device = wanted.resolve()
    except OSError:
        return None
    for held in held_serial_links(hass):
        if held == str(data[CONF_DEVICE]):
            continue
        try:
            if Path(held).resolve() == wanted_device:
                return held
        except OSError:
            continue
    return None


def yaml_hubs_using(hass: HomeAssistant) -> list[tuple[str, str]]:
    """Serial ports a ``modbus:`` setup in configuration.yaml holds."""
    hubs = hass.data.get(YAML_HUBS_STORE) or {}
    return sorted(
        (str(name), port)
        for name, hub in hubs.items()
        if (port := _serial_endpoint(getattr(hub, "endpoint", None))) is not None
    )


def yaml_hub_for(hass: HomeAssistant, data: Mapping[str, Any]) -> str | None:
    """The hub name that already holds this device, under any of its names."""
    if data[CONF_TYPE] != TYPE_SERIAL:
        return None
    device = Path(str(data[CONF_DEVICE]))
    try:
        wanted = device.resolve()
    except OSError:
        wanted = device
    for name, port in yaml_hubs_using(hass):
        if port == str(data[CONF_DEVICE]):
            return name
        try:
            if Path(port).resolve() == wanted:
                return name
        except OSError:
            continue
    return None
