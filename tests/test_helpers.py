"""Helpers shared by the flow, setup and diagnostics."""

from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, patch

import pytest
from ectocontrol_modbus_library import DeviceHeader
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PORT

from custom_components.ectocontrol.const import CONF_TYPE, CONF_UNIT_ID, TYPE_SERIAL, TYPE_TCP
from custom_components.ectocontrol.helpers import (
    CONNECTIONS_STORE,
    YAML_HUBS_STORE,
    InvalidBroadcastAddressError,
    async_change_address_at,
    async_find_adapter_at,
    async_read_header_at,
    create_link_label,
    create_modbus_params,
    create_title,
    held_serial_links,
    present_serial_ports,
    same_device_under_another_path,
    serial_port_exists,
    yaml_hub_for,
    yaml_hubs_using,
)

if TYPE_CHECKING:
    from pathlib import Path

    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusUnit

UID = "C347B7"
TCP = {CONF_TYPE: TYPE_TCP, CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 1}
SERIAL = {CONF_TYPE: TYPE_SERIAL, CONF_DEVICE: "/dev/ttyUSB0", CONF_UNIT_ID: 1}


@asynccontextmanager
async def _temporary_unit(unit: Any, *args: Any, **kwargs: Any) -> Any:
    """Yield the mock unit for a helper's temporary hold."""
    yield unit


async def test_read_header_helper_uses_a_temporary_unit(
    hass: HomeAssistant,
    mock_unit: MockModbusUnit,
) -> None:
    """The header helper reads the seeded header and releases the hold."""
    with patch(
        "custom_components.ectocontrol.helpers.async_get_temporary_unit",
        lambda *args, **kwargs: _temporary_unit(mock_unit),
    ):
        header = await async_read_header_at(hass, TCP, 1)

    assert header.uid_hex == UID
    assert header.device_type == 0x14


async def test_change_address_helper_calls_the_library(
    hass: HomeAssistant,
    mock_unit: MockModbusUnit,
) -> None:
    """The address helper writes through a temporary unit of the current link."""
    with (
        patch(
            "custom_components.ectocontrol.helpers.async_get_temporary_unit",
            lambda *args, **kwargs: _temporary_unit(mock_unit),
        ),
        patch(
            "custom_components.ectocontrol.helpers.async_change_address",
            new_callable=AsyncMock,
        ) as change,
    ):
        await async_change_address_at(hass, TCP, 1, 5, 0.0)

    change.assert_awaited_once_with(mock_unit, 5, commit_delay=0.0)


async def test_find_adapter_helper_keeps_the_connection_for_the_header(
    hass: HomeAssistant,
) -> None:
    """The header is read while the search hold is still active."""
    events: list[tuple[str, int]] = []
    header = DeviceHeader(uid=0xC347B7, bus_address=5, device_type=0x14, channel_count=0)

    @asynccontextmanager
    async def temporary(_hass: Any, _params: Any, unit_id: int) -> Any:
        events.append(("enter", unit_id))
        try:
            yield SimpleNamespace(unit_id=unit_id)
        finally:
            events.append(("exit", unit_id))

    async def broadcast(unit: Any) -> int:
        events.append(("broadcast", unit.unit_id))
        return 5

    async def read_header(unit: Any) -> DeviceHeader:
        events.append(("header", unit.unit_id))
        return header

    with (
        patch(
            "custom_components.ectocontrol.helpers.async_get_temporary_unit",
            temporary,
        ),
        patch(
            "custom_components.ectocontrol.helpers.async_read_broadcast_address",
            broadcast,
        ),
        patch(
            "custom_components.ectocontrol.helpers.async_read_header",
            read_header,
        ),
    ):
        address, found = await async_find_adapter_at(hass, SERIAL, 9)

    assert address == 5
    assert found is header
    assert events == [
        ("enter", 9),
        ("broadcast", 9),
        ("enter", 5),
        ("header", 5),
        ("exit", 5),
        ("exit", 9),
    ]


async def test_find_adapter_helper_rejects_an_invalid_address(
    hass: HomeAssistant,
) -> None:
    """Address 0 is not accepted and no header is read for it."""
    entered: list[int] = []

    @asynccontextmanager
    async def temporary(_hass: Any, _params: Any, unit_id: int) -> Any:
        entered.append(unit_id)
        yield SimpleNamespace(unit_id=unit_id)

    async def broadcast(_unit: Any) -> int:
        return 0

    with (
        patch(
            "custom_components.ectocontrol.helpers.async_get_temporary_unit",
            temporary,
        ),
        patch(
            "custom_components.ectocontrol.helpers.async_read_broadcast_address",
            broadcast,
        ),
        patch(
            "custom_components.ectocontrol.helpers.async_read_header",
            new_callable=AsyncMock,
        ) as read_header,
        pytest.raises(InvalidBroadcastAddressError) as caught,
    ):
        await async_find_adapter_at(hass, SERIAL, 9)

    assert caught.value.address == 0
    assert entered == [9]
    read_header.assert_not_awaited()


def test_params_are_built_from_the_selected_transport() -> None:
    """The helper builds the exact serial and TCP parameters."""
    serial = create_modbus_params(SERIAL)
    tcp = create_modbus_params(TCP)

    assert serial.device == "/dev/ttyUSB0"
    assert serial.baudrate == 19200
    assert serial.bytesize == 8
    assert serial.parity == "N"
    assert serial.stopbits == 1
    assert tcp.host == "192.168.1.50"
    assert tcp.port == 502


def test_link_label_and_title() -> None:
    """Labels name the submitted link; the title uses the adapter identity."""
    assert create_link_label(SERIAL) == "/dev/ttyUSB0"
    assert create_link_label(TCP) == "192.168.1.50:502"
    header = DeviceHeader(uid=0xC347B7, bus_address=1, device_type=0x14, channel_count=0)
    assert create_title(header) == f"ectoControl OpenTherm adapter {UID}"


def test_serial_port_existence(tmp_path: Path) -> None:
    """A missing path and a TCP link are handled without touching the bus."""
    port = tmp_path / "port"
    port.write_text("", encoding="utf-8")
    assert serial_port_exists({**SERIAL, CONF_DEVICE: str(port)}) is True
    assert serial_port_exists({**SERIAL, CONF_DEVICE: str(tmp_path / "missing")}) is False
    assert serial_port_exists(TCP) is True
    assert isinstance(present_serial_ports(), list)


def test_held_links_ignore_other_endpoints(hass: HomeAssistant) -> None:
    """Only serial entries of the shared connection registry are named."""
    hass.data[CONNECTIONS_STORE] = {
        (TYPE_SERIAL, "/dev/ttyUSB0"): object(),
        (TYPE_TCP, "192.168.1.50:502"): object(),
        ("broken",): object(),
    }
    assert held_serial_links(hass) == ["/dev/ttyUSB0"]


def test_yaml_hubs_are_listed(hass: HomeAssistant) -> None:
    """A YAML hub contributes its serial port and name."""
    hass.data[YAML_HUBS_STORE] = {
        "hub": SimpleNamespace(endpoint=(TYPE_SERIAL, "/dev/ttyUSB0")),
        "tcp": SimpleNamespace(endpoint=(TYPE_TCP, "gateway")),
    }
    assert yaml_hubs_using(hass) == [("hub", "/dev/ttyUSB0")]
    assert yaml_hub_for(hass, SERIAL) == "hub"
    assert yaml_hub_for(hass, TCP) is None


def test_same_device_is_ignored_for_tcp(hass: HomeAssistant) -> None:
    """A TCP link has no serial path to compare."""
    assert same_device_under_another_path(hass, TCP) is None
