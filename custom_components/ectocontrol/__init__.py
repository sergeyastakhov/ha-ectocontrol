"""The ectoControl integration."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ectocontrol_modbus_library import (
    BoilerAdapter,
    UnsupportedDeviceError,
    async_read_header,
)
from homeassistant.components.modbus import async_get_unit
from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from modbus_connection import ModbusError

from .const import (
    CONF_UID,
    CONF_UNIT_ID,
    DOMAIN,
    FIRST_VERSION_DEVICE_TYPE,
    PLATFORMS,
    SUPPORTED_DEVICE_TYPES,
)
from .coordinator import EctocontrolCoordinator
from .helpers import create_link_label, create_modbus_params

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.typing import ConfigType

_LOGGER = logging.getLogger(__name__)

type EctocontrolConfigEntry = ConfigEntry[EctocontrolCoordinator]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:  # noqa: ARG001
    """The integration is configured through the UI only."""
    return True


async def async_setup_entry(hass: HomeAssistant, entry: EctocontrolConfigEntry) -> bool:
    """Set up one adapter from a config entry."""
    address = int(entry.data[CONF_UNIT_ID])
    try:
        unit = async_get_unit(
            hass,
            entry,
            create_modbus_params(entry.data),
            address,
        )
    except HomeAssistantError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="connection_conflict",
            translation_placeholders={"link": create_link_label(entry.data)},
        ) from err
    try:
        header = await async_read_header(unit)
    except ModbusError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={
                "link": create_link_label(entry.data),
                "address": str(address),
            },
        ) from err
    if header.device_type not in SUPPORTED_DEVICE_TYPES:
        key = (
            "unsupported_version"
            if header.device_type == FIRST_VERSION_DEVICE_TYPE
            else "unsupported_device"
        )
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key=key,
        )
    expected_uid = str(entry.unique_id or entry.data.get(CONF_UID, ""))
    if header.uid_hex != expected_uid:
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="different_device",
            translation_placeholders={
                "address": str(address),
                "found_uid": header.uid_hex,
                "expected_uid": expected_uid,
            },
        )
    try:
        device = BoilerAdapter(unit, header)
    except UnsupportedDeviceError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="unsupported_device",
        ) from err
    coordinator = EctocontrolCoordinator(hass, entry, device, header)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EctocontrolConfigEntry) -> bool:
    """Stop polling and unload the platforms; the shared connection stays with modbus."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_shutdown()
    return True


async def async_migrate_entry(
    hass: HomeAssistant,  # noqa: ARG001
    entry: EctocontrolConfigEntry,
) -> bool:
    """Migrate an entry; the first release has one schema version."""
    _LOGGER.debug(
        "migrating %s from version %s.%s",
        entry.entry_id,
        entry.version,
        entry.minor_version,
    )
    return True
