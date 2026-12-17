"""External-connection selector of an adapter."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ectocontrol_modbus_library import EctocontrolError, ExternalConnection
from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from modbus_connection import ModbusError

from .coordinator import control_error
from .entity import EctocontrolEntity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from . import EctocontrolConfigEntry
    from .coordinator import EctocontrolCoordinator

PARALLEL_UPDATES = 0

EXTERNAL_CONNECTION = SelectEntityDescription(
    key="external_connection",
    translation_key="external_connection",
    options=["adapter_to_boiler", "boiler_to_external"],
    entity_category=EntityCategory.CONFIG,
)

_OPTION_BY_MODE = {
    ExternalConnection.ADAPTER_TO_BOILER: "adapter_to_boiler",
    ExternalConnection.BOILER_TO_EXTERNAL: "boiler_to_external",
}
_MODE_BY_OPTION = {
    "adapter_to_boiler": ExternalConnection.ADAPTER_TO_BOILER,
    "boiler_to_external": ExternalConnection.BOILER_TO_EXTERNAL,
}


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001
    entry: EctocontrolConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the external-connection selector."""
    coordinator = entry.runtime_data
    async_add_entities([EctocontrolExternalConnection(coordinator)])


class EctocontrolExternalConnection(EctocontrolEntity, SelectEntity):
    """Where the adapter sits in the heating circuit."""

    entity_description = EXTERNAL_CONNECTION

    def __init__(self, coordinator: EctocontrolCoordinator) -> None:
        """Bind the selector to the coordinator."""
        super().__init__(coordinator, EXTERNAL_CONNECTION.key)

    @property
    def current_option(self) -> str | None:
        """The last confirmed connection mode, or unknown."""
        snapshot = self.coordinator.data
        settings = snapshot.settings if snapshot is not None else None
        if settings is None or settings.external_connection is None:
            return None
        return _OPTION_BY_MODE[settings.external_connection]

    async def async_select_option(self, option: str) -> None:
        """Write the selected connection mode and refresh the settings."""
        try:
            await self.coordinator.device.async_set_external_connection(_MODE_BY_OPTION[option])
        except (ModbusError, EctocontrolError) as err:
            raise control_error(err) from err
        await self.coordinator.async_refresh_settings()
