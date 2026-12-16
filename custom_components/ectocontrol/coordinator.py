"""Poll the adapter and decide when it counts as unavailable."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from ectocontrol_modbus_library import EctocontrolError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from modbus_connection import ModbusError

from .const import MAX_CONSECUTIVE_FAILURES, SCAN_INTERVAL

if TYPE_CHECKING:
    from ectocontrol_modbus_library import (
        AdapterInfo,
        BoilerAdapter,
        BoilerMeasurements,
        DeviceHeader,
    )
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EctocontrolSnapshot:
    """The readings of one successful poll."""

    info: AdapterInfo
    measurements: BoilerMeasurements
    device_type: int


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
        return EctocontrolSnapshot(info, measurements, self.header.device_type)

    def _log_unavailable(self) -> None:
        """Say the adapter is gone once, not on every failed poll."""
        if not self._unavailable_logged:
            _LOGGER.warning(
                "%s: no answer after %s polls, marking unavailable",
                self.name,
                self._failures,
            )
            self._unavailable_logged = True
