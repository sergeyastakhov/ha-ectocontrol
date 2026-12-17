"""Poll the adapter and decide when it counts as unavailable."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from ectocontrol_modbus_library import (
    CommandFailedError,
    CommandTimeoutError,
    EctocontrolError,
    ValueOutOfRangeError,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from modbus_connection import ModbusError

from .const import DOMAIN, MAX_CONSECUTIVE_FAILURES, SCAN_INTERVAL, SETTINGS_EVERY

if TYPE_CHECKING:
    from ectocontrol_modbus_library import (
        AdapterInfo,
        AdapterSettings,
        BoilerAdapter,
        BoilerMeasurements,
        DeviceHeader,
    )
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


def control_error(err: Exception) -> HomeAssistantError:
    """Translate a failed setting write or command into a user-facing error."""
    if isinstance(err, CommandFailedError):
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="command_failed",
            translation_placeholders={"code": str(err.code)},
        )
    if isinstance(err, CommandTimeoutError):
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="command_timeout",
        )
    if isinstance(err, ValueOutOfRangeError):
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="value_out_of_range",
        )
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="write_failed",
    )


@dataclass(frozen=True, slots=True)
class EctocontrolSnapshot:
    """The readings of one successful poll."""

    info: AdapterInfo
    measurements: BoilerMeasurements
    device_type: int
    settings: AdapterSettings | None


class EctocontrolCoordinator(DataUpdateCoordinator[EctocontrolSnapshot]):
    """Read the adapter state every five seconds."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device: BoilerAdapter,
        header: DeviceHeader,
    ) -> None:
        """Set up the coordinator for one adapter."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=timedelta(seconds=SCAN_INTERVAL),
        )
        self.device = device
        self.header = header
        self.uid = header.uid_hex
        self.last_error: str | None = None
        self._failures = 0
        self._unavailable_logged = False
        self._saw_state = False
        self._polls = 0
        self._settings: AdapterSettings | None = None

    async def _async_update_data(self) -> EctocontrolSnapshot:
        """Read the adapter info and boiler measurements."""
        try:
            info, measurements = await self.device.async_read_state()
        except (ModbusError, EctocontrolError) as err:
            self.last_error = f"{type(err).__name__}: {err}"
            self._failures += 1
            if self._failures < MAX_CONSECUTIVE_FAILURES and self._saw_state:
                _LOGGER.debug(
                    "%s: poll %s failed, retrying: %s",
                    self.name,
                    self._failures,
                    err,
                )
                return self.data
            self._log_unavailable()
            message = f"cannot read {self.name}"
            raise UpdateFailed(message) from err
        if self._failures:
            self._failures = 0
            if self._unavailable_logged:
                _LOGGER.info("%s: adapter is answering again", self.name)
                self._unavailable_logged = False
        self._saw_state = True
        self._polls += 1
        if self._polls % SETTINGS_EVERY == 1:
            settings = await self._async_read_settings()
            if settings is not None:
                self._settings = settings
        return EctocontrolSnapshot(
            info,
            measurements,
            self.header.device_type,
            self._settings,
        )

    async def _async_read_settings(self) -> AdapterSettings | None:
        """Read settings without turning their failure into an outage."""
        try:
            return await self.device.async_read_settings()
        except (ModbusError, EctocontrolError) as err:
            self.last_error = f"{type(err).__name__}: {err}"
            _LOGGER.debug("%s: could not read settings: %s", self.name, err)
            return None

    async def async_refresh_settings(self) -> None:
        """Refresh settings after a write and publish a new snapshot."""
        settings = await self._async_read_settings()
        if settings is None:
            return
        self._settings = settings
        self.async_set_updated_data(
            EctocontrolSnapshot(
                self.data.info,
                self.data.measurements,
                self.data.device_type,
                settings,
            )
        )

    def _log_unavailable(self) -> None:
        """Say the adapter is gone once, not on every failed poll."""
        if not self._unavailable_logged:
            _LOGGER.warning(
                "%s: no answer after %s polls, marking unavailable",
                self.name,
                self._failures,
            )
            self._unavailable_logged = True
