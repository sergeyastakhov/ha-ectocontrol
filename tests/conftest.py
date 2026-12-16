"""Shared fixtures for the ectoControl tests."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, patch

import pytest
from ectocontrol_modbus_library import DeviceHeader
from homeassistant.const import CONF_HOST, CONF_PORT
from modbus_connection import ModbusTimeoutError
from modbus_connection.mock import MockModbusConnection, MockModbusUnit
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ectocontrol.const import (
    CONF_TYPE,
    CONF_UID,
    CONF_UNIT_ID,
    DOMAIN,
    TYPE_TCP,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from homeassistant.core import HomeAssistant

UID = "C347B7"
SETUP_UNIT = "custom_components.ectocontrol.async_get_unit"
FLOW_HEADER = "custom_components.ectocontrol.config_flow.async_read_header_at"
FLOW_CHANGE = "custom_components.ectocontrol.config_flow.async_change_address_at"
FLOW_SEARCH = "custom_components.ectocontrol.config_flow.async_find_adapter_at"


def seed_unit(
    unit: MockModbusUnit,
    *,
    device_type: int = 0x14,
    uid: int = 0xC347B7,
    connected: bool = True,
) -> None:
    """Seed one adapter with its header, state registers and valid statuses."""
    unit.holding.update(
        {
            0x0000: (uid >> 16) & 0xFF,
            0x0001: uid & 0xFFFF,
            0x0002: 1,
            0x0003: (device_type << 8),
            0x0010: 0x0800 if connected else 0x0000,
            0x0011: 0x0203,
            0x0012: 0,
            0x0013: 3600,
            0x0014: 30,
            0x0015: 80,
            0x0016: 40,
            0x0017: 60,
            0x0018: 452,
            0x0019: 505,
            0x001A: 18,
            0x001B: 35,
            0x001C: 37,
            0x001D: 0x0003,
            0x001E: 0,
            0x001F: 0,
            0x0020: 0x00FE,
            0x0021: 1234,
            0x0022: 5678,
            0x0023: 0,
            0x0030: 0,
            0x0031: 600,
            0x0032: 600,
            0x0033: 30,
            0x0034: 80,
            0x0035: 40,
            0x0036: 60,
            0x0037: 55,
            0x0038: 100,
            0x0039: 7,
            0x0040: [0] * 20,
            0x0060: [0] * 10,
        }
    )


def make_header(unit_id: int = 1, *, device_type: int = 0x14, uid: int = 0xC347B7) -> DeviceHeader:
    """Build a header like the one the adapter reports."""
    return DeviceHeader(uid=uid, bus_address=unit_id, device_type=device_type, channel_count=0)


@pytest.fixture
def seed() -> object:
    """Return the register seeding helper."""
    return seed_unit


@pytest.fixture
def header_factory() -> object:
    """Return the header factory used by config flow tests."""
    return make_header


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let the harness load this custom component in every test."""


@pytest.fixture
def mock_unit() -> MockModbusUnit:
    """A unit whose registers hold a running OpenTherm adapter."""
    unit = MockModbusConnection().for_unit(1)
    seed_unit(unit)
    return unit


@pytest.fixture(autouse=True)
def patched_unit(mock_unit: MockModbusUnit) -> Generator[MockModbusUnit]:
    """Hand the integration a unit with seeded registers."""
    with patch(SETUP_UNIT, return_value=mock_unit):
        yield mock_unit


@pytest.fixture
def header_reader() -> Generator[AsyncMock]:
    """Answer config-flow header reads; tests can replace the side effect."""
    with patch(FLOW_HEADER, new_callable=AsyncMock) as read:
        read.side_effect = lambda hass, data, unit_id: make_header(unit_id)
        yield read


@pytest.fixture
def search_reader() -> Generator[AsyncMock]:
    """Answer the optional broadcast search; tests supply the result."""
    with patch(FLOW_SEARCH, new_callable=AsyncMock) as search:
        yield search


@pytest.fixture
def header_reader_autouse(
    header_reader: AsyncMock,
) -> AsyncMock:
    """Keep the flow header read patched in config flow tests."""
    return header_reader


@pytest.fixture(autouse=True)
def flow_reader(header_reader_autouse: AsyncMock) -> AsyncMock:
    """Make the default header read available to every test."""
    return header_reader_autouse


@pytest.fixture(autouse=True)
def flow_change() -> Generator[AsyncMock]:
    """Make address changes a no-op unless a test overrides them."""
    with patch(FLOW_CHANGE, new_callable=AsyncMock) as change:
        yield change


@pytest.fixture
def tcp_form() -> dict[str, Any]:
    """What the user submits on the network form."""
    return {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 1}


@pytest.fixture
def entry_data(tcp_form: dict[str, Any]) -> dict[str, Any]:
    """Data of an entry for the OpenTherm adapter."""
    return {CONF_TYPE: TYPE_TCP, **tcp_form, CONF_UID: UID}


@pytest.fixture
def mock_entry(entry_data: dict[str, Any]) -> MockConfigEntry:
    """A config entry describing that adapter."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"ectoControl OpenTherm adapter {UID}",
        data=entry_data,
        unique_id=UID,
    )


@pytest.fixture
async def loaded_entry(hass: HomeAssistant, mock_entry: MockConfigEntry) -> MockConfigEntry:
    """Add the entry and set it up, as Home Assistant does on start."""
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    return mock_entry


def fail_requests(unit: MockModbusUnit) -> None:
    """Make the mock adapter stop answering."""
    unit.fail_requests(ModbusTimeoutError())
