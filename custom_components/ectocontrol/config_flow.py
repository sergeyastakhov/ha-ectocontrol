"""The master: link choice, header check, address assignment and reconfiguration."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import probatio
from ectocontrol_modbus_library import (
    AddressingUnavailableError,
    DeviceHeader,
    EctocontrolError,
)
from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PORT
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SerialPortSelector,
    TextSelector,
)
from modbus_connection import ModbusConnectionError, ModbusError, ModbusExceptionError
from probatio import Schema
from tmodbus.exceptions import TModbusError

from .const import (
    ADDRESS_COMMIT_DELAY_SECONDS,
    ADDRESS_MAX,
    ADDRESS_MIN,
    CONF_CONFIRM,
    CONF_CURRENT_ADDRESS,
    CONF_SEARCH_ADDRESS,
    CONF_TYPE,
    CONF_UID,
    CONF_UNIT_ID,
    DEFAULT_CURRENT_ADDRESS,
    DEFAULT_TCP_PORT,
    DEFAULT_UNIT_ID,
    DOMAIN,
    FIRST_VERSION_DEVICE_TYPE,
    MODEL_BY_DEVICE_TYPE,
    SERIAL_BAUDRATE,
    SUPPORTED_DEVICE_TYPES,
    TYPE_SERIAL,
    TYPE_TCP,
)
from .helpers import (
    InvalidBroadcastAddressError,
    async_change_address_at,
    async_find_adapter_at,
    async_read_header_at,
    create_link_label,
    create_title,
    held_serial_links,
    present_serial_ports,
    same_device_under_another_path,
    serial_port_exists,
    yaml_hub_for,
    yaml_hubs_using,
)
from .transports import TRANSPORTS, Transport

if TYPE_CHECKING:
    from collections.abc import Mapping

_LOGGER = logging.getLogger(__name__)

RECONFIGURE_SERIAL = "reconfigure_serial"
RECONFIGURE_TCP = "reconfigure_tcp"
LINK_STEP_IDS = {TYPE_SERIAL: RECONFIGURE_SERIAL, TYPE_TCP: RECONFIGURE_TCP}


class _FlowError(Exception):
    """A transfer step that must return to the form with a message."""

    def __init__(self, key: str, placeholders: Mapping[str, str] | None = None) -> None:
        """Remember the translation key and what failed."""
        super().__init__(key)
        self.key = key
        self.placeholders = dict(placeholders or {})


@dataclass
class _SearchResult:
    """What a successful broadcast search found."""

    transport: Transport
    user_input: dict[str, Any]
    header: DeviceHeader
    address: int


def _number(minimum: int, maximum: int) -> probatio.All[int]:
    """A boxed number field with hard bounds, handed back as an int."""
    return probatio.All(
        NumberSelector(NumberSelectorConfig(mode=NumberSelectorMode.BOX, min=minimum, max=maximum)),
        probatio.Coerce(int),
    )


def _link_schema(transport: Transport, *, add: bool = True) -> Schema:
    """The form that collects the link to the adapter."""
    fields: dict[Any, Any] = {}
    if transport.key == TYPE_SERIAL:
        fields[probatio.Required(CONF_DEVICE)] = SerialPortSelector()
    else:
        fields[probatio.Required(CONF_HOST)] = TextSelector()
        fields[probatio.Required(CONF_PORT, default=DEFAULT_TCP_PORT)] = _number(1, 65535)
    fields[probatio.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID)] = _number(
        ADDRESS_MIN, ADDRESS_MAX
    )
    if transport.key == TYPE_SERIAL and add:
        fields[probatio.Optional(CONF_SEARCH_ADDRESS, default=False)] = BooleanSelector()
    return Schema(fields)


def _serial_schema() -> Schema:
    """The serial link schema, exposed for the form audit."""
    return _link_schema(TRANSPORTS[TYPE_SERIAL])


def _tcp_schema() -> Schema:
    """The TCP link schema, exposed for the form audit."""
    return _link_schema(TRANSPORTS[TYPE_TCP])


def _current_address_schema() -> Schema:
    """The form that asks for the address the adapter still has."""
    return Schema(
        {
            probatio.Required(
                CONF_CURRENT_ADDRESS,
                default=DEFAULT_CURRENT_ADDRESS,
            ): _number(ADDRESS_MIN, ADDRESS_MAX)
        }
    )


CONFIRM_SCHEMA = Schema({probatio.Required(CONF_CONFIRM): BooleanSelector()})


class EctocontrolConfigFlow(ConfigFlow, domain=DOMAIN):
    """Collect the link, read the header, then assign the address if needed."""

    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        """Start with nothing read yet."""
        self._target_data: dict[str, Any] | None = None
        self._current_data: dict[str, Any] | None = None
        self._current_header: DeviceHeader | None = None
        self._current_error: str | None = None
        self._current_placeholders: dict[str, str] = {}
        self._form_errors: dict[str, str] = {}
        self._form_placeholders: dict[str, str] = {}
        self._search_result: _SearchResult | None = None

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,  # noqa: ARG002
    ) -> ConfigFlowResult:
        """Ask how the adapter is reached; neither option is preselected."""
        return self.async_show_menu(step_id="user", menu_options=[TYPE_SERIAL, TYPE_TCP])

    async def async_step_serial(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Collect the serial link of a new adapter."""
        return await self._async_step_link(TRANSPORTS[TYPE_SERIAL], user_input, reconfigure=False)

    async def async_step_tcp(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Collect the network link of a new adapter."""
        return await self._async_step_link(TRANSPORTS[TYPE_TCP], user_input, reconfigure=False)

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,  # noqa: ARG002
    ) -> ConfigFlowResult:
        """Ask which kind of link an existing entry should use."""
        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=[RECONFIGURE_SERIAL, RECONFIGURE_TCP],
        )

    async def async_step_reconfigure_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect the serial link of an existing entry."""
        return await self._async_step_link(TRANSPORTS[TYPE_SERIAL], user_input, reconfigure=True)

    async def async_step_reconfigure_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect the network link of an existing entry."""
        return await self._async_step_link(TRANSPORTS[TYPE_TCP], user_input, reconfigure=True)

    async def _async_step_link(
        self,
        transport: Transport,
        user_input: dict[str, Any] | None,
        *,
        reconfigure: bool,
    ) -> ConfigFlowResult:
        """Show or validate one link form."""
        entry = self._get_reconfigure_entry() if reconfigure else None
        self._form_errors = {}
        self._form_placeholders = {}
        if user_input is not None:
            data = self._build_data(transport, user_input)
            if (
                not reconfigure
                and transport.key == TYPE_SERIAL
                and bool(user_input.get(CONF_SEARCH_ADDRESS))
            ):
                return await self._async_search_link(transport, user_input, data)
            if reconfigure:
                assert entry is not None  # noqa: S101 - reconfigure has an entry
                result = await self._async_submit_reconfigure(entry, data)
            else:
                result = await self._async_submit_add(data)
            if result is not None:
                return result
        return self._show_link_form(transport, user_input, reconfigure=reconfigure)

    def _build_data(self, transport: Transport, user_input: Mapping[str, Any]) -> dict[str, Any]:
        """Normalise the submitted link fields into entry data."""
        data: dict[str, Any] = {
            CONF_TYPE: transport.key,
            CONF_UNIT_ID: int(user_input[CONF_UNIT_ID]),
        }
        if transport.key == TYPE_SERIAL:
            data[CONF_DEVICE] = str(user_input[CONF_DEVICE])
        else:
            data[CONF_HOST] = str(user_input[CONF_HOST])
            data[CONF_PORT] = int(user_input[CONF_PORT])
        return data

    def _show_link_form(
        self,
        transport: Transport,
        user_input: Mapping[str, Any] | None,
        *,
        reconfigure: bool,
    ) -> ConfigFlowResult:
        """Show the link form, keeping submitted values after an error."""
        step_id = LINK_STEP_IDS[transport.key] if reconfigure else transport.key
        if reconfigure:
            schema = _link_schema(transport, add=False)
        else:
            schema = _serial_schema() if transport.key == TYPE_SERIAL else _tcp_schema()
        suggested = user_input
        if reconfigure and suggested is None:
            suggested = self._get_reconfigure_entry().data
        if suggested is not None:
            schema = self.add_suggested_values_to_schema(schema, suggested)
        descriptions = dict(self._form_placeholders)
        if transport.key == TYPE_SERIAL:
            descriptions["line"] = f"{SERIAL_BAUDRATE} 8N1"
        return self.async_show_form(
            step_id=step_id,
            data_schema=schema,
            errors=self._form_errors or None,
            description_placeholders=descriptions or None,
        )

    async def _async_search_link(
        self,
        transport: Transport,
        user_input: Mapping[str, Any],
        data: Mapping[str, Any],
    ) -> ConfigFlowResult:
        """Find the adapter by broadcast, then show the link form again."""
        search_input = {**user_input, CONF_SEARCH_ADDRESS: False}
        error_key: str | None = None
        placeholders: dict[str, str] = {}
        self._search_result = None
        try:
            found = await async_find_adapter_at(
                self.hass,
                data,
                int(data[CONF_UNIT_ID]),
            )
        except (
            InvalidBroadcastAddressError,
            AddressingUnavailableError,
            ModbusConnectionError,
            TimeoutError,
            ModbusError,
            TModbusError,
            HomeAssistantError,
        ) as err:
            error_key, placeholders = self._search_error(data, err)
        else:
            address, header = found
            type_error = self._header_error(header)
            if type_error is not None:
                error_key = type_error
            else:
                search_input[CONF_UNIT_ID] = address
                self._search_result = _SearchResult(
                    transport=transport,
                    user_input=search_input,
                    header=header,
                    address=address,
                )
        if error_key is not None:
            self._form_errors = {"base": error_key}
            if placeholders:
                self._form_placeholders = placeholders
            return self._show_link_form(transport, search_input, reconfigure=False)
        return self._show_search_result()

    def _show_search_result(self) -> ConfigFlowResult:
        """Show the adapter found by the broadcast search."""
        result = self._search_result
        assert result is not None  # noqa: S101 - set after a successful search
        model = MODEL_BY_DEVICE_TYPE.get(result.header.device_type, "adapter")
        return self.async_show_form(
            step_id="search_result",
            data_schema=None,
            description_placeholders={
                "model": model,
                "uid": result.header.uid_hex,
                "address": str(result.address),
            },
        )

    async def async_step_search_result(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Show the found adapter, then continue to the normal link form."""
        result = self._search_result
        assert result is not None  # noqa: S101 - set by a successful search
        if user_input is None:
            return self._show_search_result()
        self._search_result = None
        return self._show_link_form(result.transport, result.user_input, reconfigure=False)

    def _search_error(
        self,
        data: Mapping[str, Any],
        err: Exception,
    ) -> tuple[str, dict[str, str]]:
        """Translate a broadcast search failure into a form error."""
        link = {"link": create_link_label(data)}
        if isinstance(err, InvalidBroadcastAddressError):
            return "broadcast_invalid_address", {}
        if isinstance(err, AddressingUnavailableError):
            return "broadcast_unavailable", link
        if isinstance(err, ModbusConnectionError):
            error, extra = self._link_error(data)
            return error, {**link, **extra}
        if isinstance(err, TimeoutError):
            return "broadcast_no_answer", link
        if isinstance(err, (ModbusError, TModbusError)):
            return "broadcast_failed", link
        if isinstance(err, HomeAssistantError):
            return "connection_conflict", link
        message = f"unexpected search error: {err!r}"  # pragma: no cover
        raise TypeError(message)  # pragma: no cover

    async def _async_submit_add(self, data: Mapping[str, Any]) -> ConfigFlowResult | None:
        """Validate a new adapter, or start the current-address fallback."""
        header, error, placeholders = await self._read_header(data, int(data[CONF_UNIT_ID]))
        if header is None:
            if error == "cannot_connect":
                self._target_data = dict(data)
                self._current_error = error
                self._current_placeholders = placeholders
                return await self.async_step_current_address()
            self._form_errors = {"base": error or "cannot_connect"}
            self._form_placeholders = placeholders
            return None
        type_error = self._header_error(header)
        if type_error is not None:
            self._form_errors = {"base": type_error}
            return None
        await self._claim_uid(header.uid_hex)
        return self._create_entry(data, header)

    async def _async_submit_reconfigure(  # noqa: PLR0911
        self,
        entry: ConfigEntry,
        data: Mapping[str, Any],
    ) -> ConfigFlowResult | None:
        """Validate a new link for an existing entry, or offer a transfer."""
        header, error, placeholders = await self._read_header(data, int(data[CONF_UNIT_ID]))
        if header is not None:
            type_error = self._header_error(header)
            if type_error is not None:
                self._form_errors = {"base": type_error}
                return None
            if header.uid_hex != str(entry.unique_id):
                self._form_errors = {"base": "different_device"}
                self._form_placeholders = placeholders
                return None
            return self.async_update_reload_and_abort(
                entry,
                data={**data, CONF_UID: header.uid_hex},
                title=create_title(header),
            )
        if error != "cannot_connect":
            self._form_errors = {"base": error or "cannot_connect"}
            self._form_placeholders = placeholders
            return None
        target_address = int(data[CONF_UNIT_ID])
        current_address = int(entry.data[CONF_UNIT_ID])
        if target_address == current_address:
            self._form_errors = {"base": "cannot_connect"}
            self._form_placeholders = placeholders
            return None
        current_header, _, current_placeholders = await self._read_header(
            entry.data, current_address
        )
        if current_header is None:
            self._form_errors = {"base": "cannot_connect"}
            self._form_placeholders = placeholders
            return None
        if current_header.uid_hex != str(entry.unique_id):
            self._form_errors = {"base": "different_device"}
            self._form_placeholders = current_placeholders
            return None
        type_error = self._header_error(current_header)
        if type_error is not None:
            self._form_errors = {"base": type_error}
            self._form_placeholders = current_placeholders
            return None
        self._target_data = dict(data)
        self._current_data = dict(entry.data)
        self._current_header = current_header
        self._current_error = None
        self._current_placeholders = {}
        return await self.async_step_reconfigure_confirm()

    async def async_step_current_address(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the address the adapter still has, then offer a transfer."""
        target = self._target_data or {}
        target_address = str(target.get(CONF_UNIT_ID, ""))
        target_placeholders = {
            "link": create_link_label(target),
            "target_address": target_address,
        }
        if user_input is None:
            errors = {"base": self._current_error} if self._current_error is not None else None
            return self.async_show_form(
                step_id="current_address",
                data_schema=_current_address_schema(),
                errors=errors,
                description_placeholders={
                    **target_placeholders,
                    **self._current_placeholders,
                },
            )
        data = {**target, CONF_UNIT_ID: int(user_input[CONF_CURRENT_ADDRESS])}
        header, error, placeholders = await self._read_header(data, int(data[CONF_UNIT_ID]))
        if header is None:
            return self.async_show_form(
                step_id="current_address",
                data_schema=self.add_suggested_values_to_schema(
                    _current_address_schema(), user_input
                ),
                errors={"base": error or "cannot_connect"},
                description_placeholders={**target_placeholders, **placeholders},
            )
        type_error = self._header_error(header)
        if type_error is not None:
            return self.async_show_form(
                step_id="current_address",
                data_schema=self.add_suggested_values_to_schema(
                    _current_address_schema(), user_input
                ),
                errors={"base": type_error},
                description_placeholders=target_placeholders,
            )
        await self._claim_uid(header.uid_hex)
        self._current_data = data
        self._current_header = header
        self._current_error = None
        self._current_placeholders = {}
        return await self.async_step_confirm_transfer()

    async def async_step_confirm_transfer(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask before moving a new adapter from its current address."""
        if user_input is None:
            return self._show_confirm_form(
                "confirm_transfer",
                self._current_data,
                self._target_data,
                self._current_header,
                errors=None,
                placeholders=None,
            )
        if not user_input.get(CONF_CONFIRM):
            return self.async_abort(reason="address_not_confirmed")
        current_data = self._current_data
        target_data = self._target_data
        header = self._current_header
        assert current_data is not None  # noqa: S101 - set by current_address
        assert target_data is not None  # noqa: S101 - set before the transfer
        assert header is not None  # noqa: S101 - read by current_address
        try:
            verified = await self._async_transfer(current_data, target_data, header.uid_hex)
        except _FlowError as err:
            return self._show_confirm_form(
                "confirm_transfer",
                current_data,
                target_data,
                header,
                errors={"base": err.key},
                placeholders=err.placeholders,
            )
        return self._create_entry(target_data, verified)

    async def async_step_reconfigure_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask before moving an existing adapter to its new address."""
        entry = self._get_reconfigure_entry()
        current_data = self._current_data or dict(entry.data)
        target_data = self._target_data
        header = self._current_header
        if user_input is None:
            return self._show_confirm_form(
                "reconfigure_confirm",
                current_data,
                target_data,
                header,
                errors=None,
                placeholders=None,
            )
        if not user_input.get(CONF_CONFIRM):
            return self.async_abort(reason="reconfigure_cancelled")
        assert target_data is not None  # noqa: S101 - set before the transfer
        assert header is not None  # noqa: S101 - read from the current link
        unloaded = False
        if entry.state is ConfigEntryState.LOADED:
            if not await self.hass.config_entries.async_unload(entry.entry_id):
                return self._show_confirm_form(
                    "reconfigure_confirm",
                    current_data,
                    target_data,
                    header,
                    errors={"base": "cannot_connect"},
                    placeholders=None,
                )
            unloaded = True
        try:
            verified = await self._async_transfer(
                current_data,
                target_data,
                str(entry.unique_id),
            )
        except _FlowError as err:
            if unloaded:
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
            return self._show_confirm_form(
                "reconfigure_confirm",
                current_data,
                target_data,
                header,
                errors={"base": err.key},
                placeholders=err.placeholders,
            )
        return self.async_update_reload_and_abort(
            entry,
            data={**target_data, CONF_UID: verified.uid_hex},
            title=create_title(verified),
        )

    async def _async_transfer(
        self,
        current_data: Mapping[str, Any],
        target_data: Mapping[str, Any],
        expected_uid: str,
    ) -> DeviceHeader:
        """Write the new address through the current link and verify it."""
        current_address = int(current_data[CONF_UNIT_ID])
        target_address = int(target_data[CONF_UNIT_ID])
        try:
            await async_change_address_at(
                self.hass,
                current_data,
                current_address,
                target_address,
                ADDRESS_COMMIT_DELAY_SECONDS,
            )
        except AddressingUnavailableError as err:
            raise _FlowError("addressing_unavailable") from err
        except EctocontrolError as err:
            raise _FlowError("address_change_failed") from err
        except HomeAssistantError as err:
            raise _FlowError(
                "connection_conflict",
                {"link": create_link_label(current_data)},
            ) from err
        except ModbusError as err:
            raise _FlowError(
                "cannot_connect",
                {"link": create_link_label(current_data), "address": str(current_address)},
            ) from err
        header, error, placeholders = await self._read_header(target_data, target_address)
        if header is None:
            raise _FlowError(error or "address_transfer_failed", placeholders)
        type_error = self._header_error(header)
        if type_error is not None:
            raise _FlowError(type_error)
        if header.uid_hex != expected_uid:
            raise _FlowError("address_transfer_failed", placeholders)
        return header

    def _create_entry(
        self,
        data: Mapping[str, Any],
        header: DeviceHeader,
    ) -> ConfigFlowResult:
        """Create the entry for a verified adapter."""
        return self.async_create_entry(
            title=create_title(header),
            data={**data, CONF_UID: header.uid_hex},
        )

    def _show_confirm_form(  # noqa: PLR0913
        self,
        step_id: str,
        current_data: Mapping[str, Any] | None,
        target_data: Mapping[str, Any] | None,
        header: DeviceHeader | None,
        *,
        errors: dict[str, str] | None,
        placeholders: Mapping[str, str] | None,
    ) -> ConfigFlowResult:
        """Show the transfer confirmation with the adapter and both addresses."""
        model = (
            MODEL_BY_DEVICE_TYPE.get(header.device_type, "adapter")
            if header is not None
            else "adapter"
        )
        descriptions = {
            "model": model,
            "uid": header.uid_hex if header is not None else "",
            "current_address": str(current_data.get(CONF_UNIT_ID, ""))
            if current_data is not None
            else "",
            "target_address": str(target_data.get(CONF_UNIT_ID, ""))
            if target_data is not None
            else "",
            **(placeholders or {}),
        }
        return self.async_show_form(
            step_id=step_id,
            data_schema=CONFIRM_SCHEMA,
            errors=errors,
            description_placeholders=descriptions,
        )

    async def _read_header(
        self,
        data: Mapping[str, Any],
        unit_id: int,
    ) -> tuple[DeviceHeader | None, str | None, dict[str, str]]:
        """Read a header and explain a failure in the form's language."""
        placeholders = {
            "link": create_link_label(data),
            "address": str(unit_id),
        }
        try:
            header = await async_read_header_at(self.hass, data, unit_id)
        except ModbusConnectionError as err:
            _LOGGER.debug("cannot open the link %s: %s", create_link_label(data), err)
            _LOGGER.debug(
                "serial links the modbus component holds: %s",
                ", ".join(held_serial_links(self.hass)) or "none",
            )
            _LOGGER.debug(
                "serial ports used by a YAML modbus setup: %s",
                ", ".join(f"{port} ({name})" for name, port in yaml_hubs_using(self.hass))
                or "none",
            )
            error, extra = self._link_error(data)
            return None, error, {**placeholders, **extra}
        except ModbusExceptionError as err:
            _LOGGER.debug("the device at %s refused the read: %s", create_link_label(data), err)
            return None, "device_refused_read", placeholders
        except ModbusError as err:
            _LOGGER.debug("no answer from %s: %s", create_link_label(data), err)
            return None, "cannot_connect", placeholders
        except HomeAssistantError as err:
            _LOGGER.debug("the link %s is taken: %s", create_link_label(data), err)
            return None, "connection_conflict", placeholders
        return header, None, placeholders

    def _link_error(self, data: Mapping[str, Any]) -> tuple[str, dict[str, str]]:
        """Name what occupies the port when the link could not be opened."""
        hub = yaml_hub_for(self.hass, data)
        if hub is not None:
            return "port_used_by_yaml_hub", {"hub": hub}
        held = same_device_under_another_path(self.hass, data)
        if held is not None:
            _LOGGER.debug("the same device is already open as %s", held)
            return "port_held_elsewhere", {"held": held}
        if not serial_port_exists(data):
            _LOGGER.debug("serial ports present: %s", ", ".join(present_serial_ports()) or "none")
            return "port_missing", {}
        return "cannot_open_link", {}

    @staticmethod
    def _header_error(header: DeviceHeader) -> str | None:
        """The form error for an unsupported header, or ``None``."""
        if header.device_type in SUPPORTED_DEVICE_TYPES:
            return None
        if header.device_type == FIRST_VERSION_DEVICE_TYPE:
            return "unsupported_version"
        return "unsupported_device"

    async def _claim_uid(self, uid: str) -> None:
        """Reserve the UID and reject a second entry for the same adapter."""
        self._abort_stale_flows(uid)
        await self.async_set_unique_id(uid)
        self._abort_if_unique_id_configured()

    def _abort_stale_flows(self, unique_id: str) -> None:
        """Drop unfinished flows for the same device left in the manager."""
        for progress in self.hass.config_entries.flow.async_progress_by_handler(
            self.handler, include_uninitialized=True
        ):
            if progress["flow_id"] == self.flow_id:
                continue
            if progress["context"].get("source") != SOURCE_USER:
                continue
            if progress["context"].get("unique_id") == unique_id:
                self.hass.config_entries.flow.async_abort(progress["flow_id"])
