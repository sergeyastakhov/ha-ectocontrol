"""Manual service commands of an adapter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ectocontrol_modbus_library import EctocontrolError
from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from modbus_connection import ModbusError

from .coordinator import control_error
from .entity import EctocontrolEntity

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from ectocontrol_modbus_library import BoilerAdapter
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from . import EctocontrolConfigEntry
    from .coordinator import EctocontrolCoordinator

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EctocontrolButtonDescription(ButtonEntityDescription):
    """One manual command."""

    press_fn: Callable[[BoilerAdapter], Awaitable[object]]


async def _reset_boiler_errors(device: BoilerAdapter) -> object:
    return await device.async_reset_boiler_errors()


async def _reboot_adapter(device: BoilerAdapter) -> object:
    return await device.async_reboot()


BUTTONS: tuple[EctocontrolButtonDescription, ...] = (
    EctocontrolButtonDescription(
        key="reset_boiler_errors",
        translation_key="reset_boiler_errors",
        entity_category=EntityCategory.CONFIG,
        press_fn=_reset_boiler_errors,
    ),
    EctocontrolButtonDescription(
        key="reboot_adapter",
        translation_key="reboot_adapter",
        entity_category=EntityCategory.CONFIG,
        press_fn=_reboot_adapter,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001
    entry: EctocontrolConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the manual service buttons."""
    coordinator = entry.runtime_data
    async_add_entities(EctocontrolButton(coordinator, description) for description in BUTTONS)


class EctocontrolButton(EctocontrolEntity, ButtonEntity):
    """One manual command button."""

    entity_description: EctocontrolButtonDescription

    def __init__(
        self,
        coordinator: EctocontrolCoordinator,
        description: EctocontrolButtonDescription,
    ) -> None:
        """Bind the button to its description and coordinator."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        """Run the command only when the user presses the button."""
        try:
            await self.entity_description.press_fn(self.coordinator.device)
        except (ModbusError, EctocontrolError) as err:
            raise control_error(err) from err
        await self.coordinator.async_request_refresh()
