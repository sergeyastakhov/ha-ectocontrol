"""Operating-mode switches of an adapter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ectocontrol_modbus_library import EctocontrolError
from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.exceptions import HomeAssistantError
from modbus_connection import ModbusError

from .const import DOMAIN
from .coordinator import control_error
from .entity import EctocontrolEntity

if TYPE_CHECKING:
    from collections.abc import Callable

    from ectocontrol_modbus_library import AdapterSettings, OperatingModes
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from . import EctocontrolConfigEntry
    from .coordinator import EctocontrolCoordinator

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EctocontrolSwitchDescription(SwitchEntityDescription):
    """One bit of the operating-modes register."""

    value_fn: Callable[[AdapterSettings], bool]
    change_fn: Callable[[OperatingModes, bool], OperatingModes]


MODES: tuple[EctocontrolSwitchDescription, ...] = (
    EctocontrolSwitchDescription(
        key="heating_mode",
        translation_key="heating_mode",
        value_fn=lambda settings: settings.modes.heating,
        change_fn=lambda modes, on: type(modes)(
            heating=on,
            dhw=modes.dhw,
            second_circuit=modes.second_circuit,
        ),
    ),
    EctocontrolSwitchDescription(
        key="dhw_mode",
        translation_key="dhw_mode",
        value_fn=lambda settings: settings.modes.dhw,
        change_fn=lambda modes, on: type(modes)(
            heating=modes.heating,
            dhw=on,
            second_circuit=modes.second_circuit,
        ),
    ),
    EctocontrolSwitchDescription(
        key="second_circuit_mode",
        translation_key="second_circuit_mode",
        value_fn=lambda settings: settings.modes.second_circuit,
        change_fn=lambda modes, on: type(modes)(
            heating=modes.heating,
            dhw=modes.dhw,
            second_circuit=on,
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001
    entry: EctocontrolConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the three operating-mode switches."""
    coordinator = entry.runtime_data
    async_add_entities(EctocontrolModeSwitch(coordinator, description) for description in MODES)


class EctocontrolModeSwitch(EctocontrolEntity, SwitchEntity):
    """One operating mode stored in the settings register."""

    entity_description: EctocontrolSwitchDescription

    def __init__(
        self,
        coordinator: EctocontrolCoordinator,
        description: EctocontrolSwitchDescription,
    ) -> None:
        """Bind the switch to its description and coordinator."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """The last confirmed mode bit, or unknown."""
        snapshot = self.coordinator.data
        settings = snapshot.settings if snapshot is not None else None
        if settings is None:
            return None
        return self.entity_description.value_fn(settings)

    async def _async_set_mode(self, *, on: bool) -> None:
        """Read fresh settings, change one bit, write and refresh."""
        await self.coordinator.async_refresh_settings()
        snapshot = self.coordinator.data
        settings = snapshot.settings if snapshot is not None else None
        if settings is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="settings_unavailable",
            )
        modes = self.entity_description.change_fn(settings.modes, on)
        try:
            await self.coordinator.device.async_set_modes(modes)
        except (ModbusError, EctocontrolError) as err:
            raise control_error(err) from err
        await self.coordinator.async_refresh_settings()

    async def async_turn_on(self, **kwargs: object) -> None:  # noqa: ARG002
        """Enable one operating mode."""
        await self._async_set_mode(on=True)

    async def async_turn_off(self, **kwargs: object) -> None:  # noqa: ARG002
        """Disable one operating mode."""
        await self._async_set_mode(on=False)
