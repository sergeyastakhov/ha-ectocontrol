"""The master: link choice, header check, address assignment and reconfiguration."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, patch

import pytest
from ectocontrol_modbus_library import AddressingUnavailableError, EctocontrolError
from homeassistant import config_entries, data_entry_flow
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PORT
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from modbus_connection import (
    ModbusConnectionError,
    ModbusError,
    ModbusExceptionError,
    ModbusTimeoutError,
)
from probatio import to_field_list
from tmodbus.exceptions import TModbusError

from custom_components.ectocontrol.const import (
    CONF_CONFIRM,
    CONF_CURRENT_ADDRESS,
    CONF_SEARCH_ADDRESS,
    CONF_TYPE,
    CONF_UID,
    CONF_UNIT_ID,
    DEFAULT_CURRENT_ADDRESS,
    DOMAIN,
    TYPE_SERIAL,
    TYPE_TCP,
)
from custom_components.ectocontrol.helpers import InvalidBroadcastAddressError

if TYPE_CHECKING:
    from pathlib import Path

    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.common import MockConfigEntry

UID = "C347B7"
FLOW = "custom_components.ectocontrol.config_flow"


async def _start(hass: HomeAssistant) -> dict[str, Any]:
    return await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )


async def _open_link(hass: HomeAssistant, step: str) -> dict[str, Any]:
    result = await _start(hass)
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"next_step_id": step},
    )


async def _open_reconfigure(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    step: str,
) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"next_step_id": step},
    )


def _timeout_for(target: int, header_factory: Any, changed: dict[str, bool]) -> Any:
    def read(hass: Any, data: Any, unit_id: int) -> Any:
        if unit_id == target and not changed["value"]:
            raise ModbusTimeoutError
        return header_factory(unit_id)

    return read


def _field_values(schema: Any) -> dict[str, Any]:
    """Return the values the frontend receives for a form."""
    fields = to_field_list(schema, custom_serializer=cv.custom_serializer)
    return {
        field["name"]: (field.get("description") or {}).get(
            "suggested_value",
            field.get("default"),
        )
        for field in fields
    }


async def test_first_step_is_a_menu(hass: HomeAssistant) -> None:
    """Both links are offered without a preselected option."""
    result = await _start(hass)

    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "user"
    assert result["menu_options"] == [TYPE_SERIAL, TYPE_TCP]


async def test_tcp_entry_is_created(hass: HomeAssistant, tcp_form: dict[str, Any]) -> None:
    """A responding TCP adapter creates an entry identified by its UID."""
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"ectoControl OpenTherm adapter {UID}"
    assert result["data"] == {CONF_TYPE: TYPE_TCP, **tcp_form, CONF_UID: UID}
    assert result["result"].unique_id == UID


async def test_serial_entry_is_created(hass: HomeAssistant) -> None:
    """A responding serial adapter creates an entry with the fixed line settings."""
    result = await _open_link(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_DEVICE: "/dev/ttyUSB0"},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_TYPE: TYPE_SERIAL,
        CONF_DEVICE: "/dev/ttyUSB0",
        CONF_UNIT_ID: 1,
        CONF_UID: UID,
    }


async def test_serial_form_offers_an_optional_search(hass: HomeAssistant) -> None:
    """The serial add form has an off-by-default broadcast search choice."""
    result = await _open_link(hass, TYPE_SERIAL)

    fields = _field_values(result["data_schema"])
    assert fields[CONF_SEARCH_ADDRESS] is False
    assert fields[CONF_UNIT_ID] == 1


async def test_tcp_form_has_no_broadcast_search(hass: HomeAssistant) -> None:
    """The TCP gateway form never offers the serial-only search."""
    result = await _open_link(hass, TYPE_TCP)

    fields = _field_values(result["data_schema"])
    assert CONF_SEARCH_ADDRESS not in fields


async def test_reconfigure_serial_form_has_no_broadcast_search(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
) -> None:
    """Reconfiguration does not offer the search."""
    mock_entry.add_to_hass(hass)

    result = await _open_reconfigure(hass, mock_entry, "reconfigure_serial")

    fields = _field_values(result["data_schema"])
    assert CONF_SEARCH_ADDRESS not in fields


async def test_serial_search_prefills_the_found_address(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    search_reader: AsyncMock,
) -> None:
    """A successful search shows the result, then the prefilled form."""
    search_reader.return_value = (5, header_factory(5))
    result = await _open_link(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_DEVICE: "/dev/ttyUSB0", CONF_SEARCH_ADDRESS: True},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "search_result"
    assert result["data_schema"] is None
    assert result["description_placeholders"] == {
        "model": "OpenTherm adapter",
        "uid": UID,
        "address": "5",
    }
    assert search_reader.await_count == 1
    assert not hass.config_entries.async_entries(DOMAIN)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], None)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "search_result"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == TYPE_SERIAL
    fields = _field_values(result["data_schema"])
    assert fields[CONF_UNIT_ID] == 5
    assert fields[CONF_SEARCH_ADDRESS] is False

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_DEVICE: "/dev/ttyUSB0", CONF_UNIT_ID: 7, CONF_SEARCH_ADDRESS: False},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_UNIT_ID] == 7
    header_reader.assert_awaited_once()
    assert header_reader.await_args.args[2] == 7


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (AddressingUnavailableError(), "broadcast_unavailable"),
        (TimeoutError(), "broadcast_no_answer"),
        (TModbusError("bad answer"), "broadcast_failed"),
        (ModbusError("bad answer"), "broadcast_failed"),
        (HomeAssistantError("link taken"), "connection_conflict"),
        (InvalidBroadcastAddressError(0), "broadcast_invalid_address"),
    ],
)
async def test_search_errors_keep_manual_input(
    hass: HomeAssistant,
    search_reader: AsyncMock,
    error: Exception,
    expected: str,
) -> None:
    """Every failed search returns to the serial form without creating an entry."""
    search_reader.side_effect = error
    result = await _open_link(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_DEVICE: "/dev/ttyUSB1", CONF_UNIT_ID: 7, CONF_SEARCH_ADDRESS: True},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == TYPE_SERIAL
    assert result["errors"] == {"base": expected}
    fields = _field_values(result["data_schema"])
    assert fields[CONF_UNIT_ID] == 7
    assert fields[CONF_SEARCH_ADDRESS] is False
    assert not hass.config_entries.async_entries(DOMAIN)
    search_reader.assert_awaited_once()


async def test_search_connection_error_names_the_port(
    hass: HomeAssistant,
    search_reader: AsyncMock,
    tmp_path: Path,
) -> None:
    """A link that cannot be opened reports the missing serial device."""
    missing = tmp_path / "missing-port"
    search_reader.side_effect = ModbusConnectionError()
    result = await _open_link(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_DEVICE: str(missing), CONF_SEARCH_ADDRESS: True},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "port_missing"}


async def test_search_unsupported_device_is_rejected(
    hass: HomeAssistant,
    search_reader: AsyncMock,
    header_factory: Any,
) -> None:
    """A broadcast answer from an unsupported adapter is not prefilled."""
    search_reader.return_value = (5, header_factory(5, device_type=0x11))
    result = await _open_link(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_DEVICE: "/dev/ttyUSB0", CONF_SEARCH_ADDRESS: True},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unsupported_version"}
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_address_255_is_accepted(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
) -> None:
    """The whole documented 1…255 range is accepted."""
    header_reader.side_effect = lambda hass, data, unit_id: header_factory(unit_id)
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 255},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_UNIT_ID] == 255


@pytest.mark.parametrize("unit_id", [0, 256])
async def test_address_outside_range_is_rejected(hass: HomeAssistant, unit_id: int) -> None:
    """The selector refuses 0 and 256 before any bus read."""
    result = await _open_link(hass, TYPE_TCP)

    with pytest.raises(data_entry_flow.InvalidData):
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: unit_id},
        )


async def test_missing_tcp_host_is_rejected(hass: HomeAssistant) -> None:
    """The host is required."""
    result = await _open_link(hass, TYPE_TCP)

    with pytest.raises(data_entry_flow.InvalidData):
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PORT: 502, CONF_UNIT_ID: 1},
        )


async def test_duplicate_uid_aborts(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    tcp_form: dict[str, Any],
) -> None:
    """A second entry for the same UID is refused."""
    mock_entry.add_to_hass(hass)
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_unsupported_header_types(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    tcp_form: dict[str, Any],
) -> None:
    """The first version and another device type have different errors."""
    for device_type, error in ((0x11, "unsupported_version"), (0x17, "unsupported_device")):
        header_reader.side_effect = lambda hass, data, unit_id, kind=device_type: header_factory(
            unit_id, device_type=kind
        )
        result = await _open_link(hass, TYPE_TCP)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": error}


async def test_target_timeout_opens_current_address_step(
    hass: HomeAssistant,
    header_reader: AsyncMock,
) -> None:
    """A silent target address is followed by the current-address form."""
    header_reader.side_effect = ModbusTimeoutError()
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "current_address"
    assert result["errors"] == {"base": "cannot_connect"}


async def test_current_address_transfer_creates_entry(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
) -> None:
    """Finding the adapter at 0xF0 allows moving it to the target address."""
    changed = {"value": False}
    target = 5

    async def change(hass: Any, data: Any, current: int, new: int, delay: float) -> None:
        changed["value"] = True

    header_reader.side_effect = _timeout_for(target, header_factory, changed)
    flow_change.side_effect = change
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: target},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CURRENT_ADDRESS: DEFAULT_CURRENT_ADDRESS},
    )
    assert result["step_id"] == "confirm_transfer"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: True},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_UNIT_ID] == target
    assert flow_change.await_args.args[2:5] == (DEFAULT_CURRENT_ADDRESS, target, 5.0)


async def test_transfer_requires_confirmation(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
) -> None:
    """Declining the confirmation aborts without writing."""
    changed = {"value": False}
    header_reader.side_effect = _timeout_for(5, header_factory, changed)
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CURRENT_ADDRESS: DEFAULT_CURRENT_ADDRESS},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: False},
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "address_not_confirmed"
    assert not flow_change.await_count


async def test_current_address_not_found(
    hass: HomeAssistant,
    header_reader: AsyncMock,
) -> None:
    """Both addresses silent: the current-address form reports the failure."""
    header_reader.side_effect = ModbusTimeoutError()
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CURRENT_ADDRESS: DEFAULT_CURRENT_ADDRESS},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "current_address"
    assert result["errors"] == {"base": "cannot_connect"}


async def test_current_address_unsupported_type(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
) -> None:
    """An unsupported adapter at the current address is reported on that step."""
    changed = {"value": False}

    def read(hass: Any, data: Any, unit_id: int) -> Any:
        if unit_id == 5 and not changed["value"]:
            raise ModbusTimeoutError
        if unit_id == DEFAULT_CURRENT_ADDRESS:
            return header_factory(unit_id, device_type=0x11)
        return header_factory(unit_id)

    header_reader.side_effect = read
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CURRENT_ADDRESS: DEFAULT_CURRENT_ADDRESS},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "current_address"
    assert result["errors"] == {"base": "unsupported_version"}


async def test_transfer_unavailable(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
) -> None:
    """A stack without the tmodbus client keeps the confirmation form open."""
    changed = {"value": False}
    header_reader.side_effect = _timeout_for(5, header_factory, changed)
    flow_change.side_effect = AddressingUnavailableError()
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CURRENT_ADDRESS: DEFAULT_CURRENT_ADDRESS},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: True},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm_transfer"
    assert result["errors"] == {"base": "addressing_unavailable"}


async def test_transfer_verify_mismatch(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
) -> None:
    """A different UID at the target address is not accepted after the write."""
    changed = {"value": False}

    async def change(hass: Any, data: Any, current: int, new: int, delay: float) -> None:
        changed["value"] = True

    def read(hass: Any, data: Any, unit_id: int) -> Any:
        if not changed["value"]:
            if unit_id == 5:
                raise ModbusTimeoutError
            return header_factory(unit_id)
        return header_factory(unit_id, uid=0xABCDEF)

    header_reader.side_effect = read
    flow_change.side_effect = change
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CURRENT_ADDRESS: DEFAULT_CURRENT_ADDRESS},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: True},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm_transfer"
    assert result["errors"] == {"base": "address_transfer_failed"}


async def test_transfer_target_timeout(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
) -> None:
    """The target may still be silent after the write; the form reports it."""
    changed = {"value": False}
    header_reader.side_effect = _timeout_for(5, header_factory, changed)
    flow_change.side_effect = lambda hass, data, current, new, delay: None
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CURRENT_ADDRESS: DEFAULT_CURRENT_ADDRESS},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: True},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm_transfer"
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ModbusConnectionError(), "cannot_open_link"),
        (ModbusExceptionError(0x04), "device_refused_read"),
        (ModbusTimeoutError(), "cannot_connect"),
        (HomeAssistantError("conflict"), "connection_conflict"),
    ],
)
async def test_link_errors_are_named(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    error: Exception,
    expected: str,
) -> None:
    """Different transport failures produce different form errors."""
    header_reader.side_effect = error
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 1},
    )

    assert result["type"] is FlowResultType.FORM
    if expected == "cannot_connect":
        assert result["step_id"] == "current_address"
        assert result["errors"] == {"base": expected}
    else:
        assert result["errors"] == {"base": expected}


@pytest.mark.parametrize(
    ("helper", "value", "expected"),
    [
        ("serial_port_exists", False, "port_missing"),
        ("yaml_hub_for", "hub", "port_used_by_yaml_hub"),
        ("same_device_under_another_path", "/dev/ttyUSB1", "port_held_elsewhere"),
    ],
)
async def test_serial_link_failures_are_named(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    helper: str,
    value: Any,
    expected: str,
) -> None:
    """A missing port, a YAML hub and another path are distinguished."""
    header_reader.side_effect = ModbusConnectionError()
    with patch(f"{FLOW}.{helper}", return_value=value):
        result = await _open_link(hass, TYPE_SERIAL)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_DEVICE: "/dev/ttyUSB0"},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}


async def test_reconfigure_menu(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """Reconfigure starts by offering both link types."""
    mock_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": mock_entry.entry_id,
        },
    )

    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "reconfigure"
    assert result["menu_options"] == ["reconfigure_serial", "reconfigure_tcp"]


async def test_reconfigure_direct_success(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
) -> None:
    """A different address with the same UID is accepted without a transfer."""
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 7},
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_entry.data[CONF_HOST] == "192.168.1.60"
    assert mock_entry.data[CONF_UNIT_ID] == 7
    assert mock_entry.unique_id == UID


async def test_reconfigure_target_different_device(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    mock_entry: MockConfigEntry,
) -> None:
    """Another UID at the new address is refused."""
    header_reader.side_effect = lambda hass, data, unit_id: header_factory(unit_id, uid=0xABCDEF)
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 7},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "different_device"}


async def test_reconfigure_target_unsupported(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    mock_entry: MockConfigEntry,
) -> None:
    """An unsupported type at the new address is refused."""
    header_reader.side_effect = lambda hass, data, unit_id: header_factory(
        unit_id, device_type=0x11
    )
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 7},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unsupported_version"}


async def test_reconfigure_transfer_success(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
    mock_entry: MockConfigEntry,
) -> None:
    """A silent target with the same UID at the old address moves after confirmation."""
    changed = {"value": False}
    header_reader.side_effect = _timeout_for(5, header_factory, changed)

    async def change(hass: Any, data: Any, current: int, new: int, delay: float) -> None:
        changed["value"] = True

    flow_change.side_effect = change
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    assert result["step_id"] == "reconfigure_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: True},
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_entry.data[CONF_UNIT_ID] == 5
    assert flow_change.await_args.args[2:5] == (1, 5, 5.0)


async def test_reconfigure_loaded_entry_transfer_success(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
    loaded_entry: MockConfigEntry,
) -> None:
    """A loaded entry is unloaded, transferred and reloaded on success."""
    changed = {"value": False}
    header_reader.side_effect = _timeout_for(5, header_factory, changed)

    async def change(hass: Any, data: Any, current: int, new: int, delay: float) -> None:
        changed["value"] = True

    flow_change.side_effect = change
    result = await _open_reconfigure(hass, loaded_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: True},
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert loaded_entry.data[CONF_UNIT_ID] == 5
    assert loaded_entry.state is ConfigEntryState.LOADED


async def test_reconfigure_transfer_declined(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
    mock_entry: MockConfigEntry,
) -> None:
    """Declining the transfer aborts without writing."""
    changed = {"value": False}
    header_reader.side_effect = _timeout_for(5, header_factory, changed)
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: False},
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_cancelled"
    assert not flow_change.await_count
    assert mock_entry.data[CONF_UNIT_ID] == 1


async def test_reconfigure_target_silent_without_current_uid(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    mock_entry: MockConfigEntry,
) -> None:
    """A silent target and another UID at the old address are refused."""
    header_reader.side_effect = ModbusTimeoutError()
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_reconfigure_target_silent_same_address(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    mock_entry: MockConfigEntry,
) -> None:
    """A silent target equal to the saved address is not a transfer."""
    header_reader.side_effect = ModbusTimeoutError()
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 1},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_reconfigure_target_link_error(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    mock_entry: MockConfigEntry,
) -> None:
    """A link that cannot open stays on the form with its reason."""
    header_reader.side_effect = ModbusConnectionError()
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_open_link"}


async def test_reconfigure_serial_direct_success(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
) -> None:
    """Serial reconfiguration works through the serial form."""
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_serial")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_DEVICE: "/dev/ttyUSB1", CONF_UNIT_ID: 1},
    )

    assert result["type"] is FlowResultType.ABORT
    assert mock_entry.data[CONF_TYPE] == TYPE_SERIAL
    assert mock_entry.data[CONF_DEVICE] == "/dev/ttyUSB1"


async def test_reconfigure_current_uid_mismatch(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    mock_entry: MockConfigEntry,
) -> None:
    """A silent target with another UID at the old address is refused."""
    changed = {"value": False}

    def read(hass: Any, data: Any, unit_id: int) -> Any:
        if unit_id == 5 and not changed["value"]:
            raise ModbusTimeoutError
        return header_factory(unit_id, uid=0xABCDEF)

    header_reader.side_effect = read
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "different_device"}


async def test_reconfigure_current_type_unsupported(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    mock_entry: MockConfigEntry,
) -> None:
    """An unsupported adapter at the old address is refused."""

    def read(hass: Any, data: Any, unit_id: int) -> Any:
        if unit_id == 5:
            raise ModbusTimeoutError
        return header_factory(unit_id, device_type=0x11)

    header_reader.side_effect = read
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unsupported_version"}


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (EctocontrolError("library error"), "address_change_failed"),
        (HomeAssistantError("conflict"), "connection_conflict"),
        (ModbusConnectionError(), "cannot_connect"),
        (ModbusTimeoutError(), "cannot_connect"),
    ],
)
async def test_transfer_errors_are_reported(  # noqa: PLR0913, PLR0917
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
    error: Exception,
    expected: str,
) -> None:
    """A write failure keeps the confirmation form with the matching error."""
    changed = {"value": False}
    header_reader.side_effect = _timeout_for(5, header_factory, changed)
    flow_change.side_effect = error
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CURRENT_ADDRESS: DEFAULT_CURRENT_ADDRESS},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: True},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}


async def test_transfer_target_type_unsupported(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
) -> None:
    """An unsupported type at the verified target is refused."""
    changed = {"value": False}

    async def change(hass: Any, data: Any, current: int, new: int, delay: float) -> None:
        changed["value"] = True

    def read(hass: Any, data: Any, unit_id: int) -> Any:
        if not changed["value"] and unit_id == 5:
            raise ModbusTimeoutError
        if changed["value"]:
            return header_factory(unit_id, device_type=0x11)
        return header_factory(unit_id)

    header_reader.side_effect = read
    flow_change.side_effect = change
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.50", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CURRENT_ADDRESS: DEFAULT_CURRENT_ADDRESS},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: True},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unsupported_version"}


async def test_reconfigure_transfer_failure_reloads_entry(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
    loaded_entry: MockConfigEntry,
) -> None:
    """A failed loaded-entry transfer reloads the old entry."""
    changed = {"value": False}
    header_reader.side_effect = _timeout_for(5, header_factory, changed)
    flow_change.side_effect = AddressingUnavailableError()
    result = await _open_reconfigure(hass, loaded_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: True},
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "addressing_unavailable"}
    assert loaded_entry.state is ConfigEntryState.LOADED


async def test_reconfigure_transfer_failure_without_loading_entry(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
    mock_entry: MockConfigEntry,
) -> None:
    """A failure on an unloaded entry does not try to reload it."""
    changed = {"value": False}
    header_reader.side_effect = _timeout_for(5, header_factory, changed)
    flow_change.side_effect = AddressingUnavailableError()
    mock_entry.add_to_hass(hass)
    result = await _open_reconfigure(hass, mock_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CONFIRM: True},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "addressing_unavailable"}
    assert mock_entry.state is ConfigEntryState.NOT_LOADED


async def test_reconfigure_unload_failure_keeps_form(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    flow_change: AsyncMock,
    loaded_entry: MockConfigEntry,
) -> None:
    """A failed unload does not start the address write."""
    changed = {"value": False}
    header_reader.side_effect = _timeout_for(5, header_factory, changed)
    result = await _open_reconfigure(hass, loaded_entry, "reconfigure_tcp")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "192.168.1.60", CONF_PORT: 502, CONF_UNIT_ID: 5},
    )
    with patch.object(
        hass.config_entries,
        "async_unload",
        new=AsyncMock(return_value=False),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_CONFIRM: True},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert not flow_change.await_count


async def test_stale_flow_is_aborted(
    hass: HomeAssistant,
    tcp_form: dict[str, Any],
) -> None:
    """A second add flow drops an unfinished flow for the same UID."""
    first = await _start(hass)
    first_id = first["flow_id"]
    first_flow = hass.config_entries.flow._progress[first_id]
    first_flow.context["unique_id"] = UID

    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert all(flow["flow_id"] != first_id for flow in hass.config_entries.flow.async_progress())


async def test_stale_flow_skips_other_user_flows(
    hass: HomeAssistant,
    tcp_form: dict[str, Any],
) -> None:
    """An unrelated unfinished user flow does not block a different adapter."""
    first = await _start(hass)
    first_id = first["flow_id"]

    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert any(flow["flow_id"] == first_id for flow in hass.config_entries.flow.async_progress())


async def test_stale_flow_skips_reconfigure_flows(
    hass: HomeAssistant,
    header_reader: AsyncMock,
    header_factory: Any,
    tcp_form: dict[str, Any],
    mock_entry: MockConfigEntry,
) -> None:
    """A reconfigure flow is not aborted by an add flow for another adapter."""
    mock_entry.add_to_hass(hass)
    reconfigure = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": mock_entry.entry_id,
        },
    )
    reconfigure_id = reconfigure["flow_id"]
    header_reader.side_effect = lambda hass, data, unit_id: header_factory(unit_id, uid=0xABCDEF)
    result = await _open_link(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], tcp_form)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert any(
        flow["flow_id"] == reconfigure_id for flow in hass.config_entries.flow.async_progress()
    )
