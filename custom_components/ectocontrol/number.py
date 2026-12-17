"""Numeric settings of an adapter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ectocontrol_modbus_library import (
    SETTING_SPECS,
    EctocontrolError,
    ValueOutOfRangeError,
)
from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory
from modbus_connection import ModbusError

from .coordinator import control_error
from .entity import EctocontrolEntity

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from ectocontrol_modbus_library import AdapterSettings, BoilerAdapter
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from . import EctocontrolConfigEntry
    from .coordinator import EctocontrolCoordinator

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EctocontrolNumberDescription(NumberEntityDescription):
    """One numeric setting and how to read and write it."""

    field: str
    value_fn: Callable[[AdapterSettings], float | int]
    setter: Callable[[BoilerAdapter, float | int], Awaitable[None]]


async def _set_ch_setpoint(device: BoilerAdapter, value: float) -> None:
    await device.async_set_ch_setpoint(float(value))


async def _set_ch_failsafe(device: BoilerAdapter, value: float) -> None:
    await device.async_set_ch_failsafe_setpoint(float(value))


async def _set_ch_min(device: BoilerAdapter, value: float) -> None:
    await device.async_set_ch_min_setpoint(int(value))


async def _set_ch_max(device: BoilerAdapter, value: float) -> None:
    await device.async_set_ch_max_setpoint(int(value))


async def _set_dhw_min(device: BoilerAdapter, value: float) -> None:
    await device.async_set_dhw_min_setpoint(int(value))


async def _set_dhw_max(device: BoilerAdapter, value: float) -> None:
    await device.async_set_dhw_max_setpoint(int(value))


async def _set_dhw_setpoint(device: BoilerAdapter, value: float) -> None:
    await device.async_set_dhw_setpoint(int(value))


async def _set_max_modulation(device: BoilerAdapter, value: float) -> None:
    await device.async_set_max_modulation(int(value))


def _number(
    field: str,
    *,
    value_fn: Callable[[AdapterSettings], float | int],
    setter: Callable[[BoilerAdapter, float], Awaitable[None]],
    device_class: NumberDeviceClass | None = None,
    category: EntityCategory | None = None,
) -> EctocontrolNumberDescription:
    """Build a description from the library's public setting bounds."""
    spec = SETTING_SPECS[field]
    return EctocontrolNumberDescription(
        key=field,
        translation_key=field,
        field=field,
        value_fn=value_fn,
        setter=setter,
        native_min_value=spec.minimum,
        native_max_value=spec.maximum,
        native_step=spec.step,
        native_unit_of_measurement=spec.unit,
        device_class=device_class,
        entity_category=category,
        mode=NumberMode.BOX,
    )


NUMBERS: tuple[EctocontrolNumberDescription, ...] = (
    _number(
        "ch_setpoint",
        value_fn=lambda settings: settings.ch_setpoint,
        setter=_set_ch_setpoint,
        device_class=NumberDeviceClass.TEMPERATURE,
    ),
    _number(
        "ch_failsafe_setpoint",
        value_fn=lambda settings: settings.ch_failsafe_setpoint,
        setter=_set_ch_failsafe,
        device_class=NumberDeviceClass.TEMPERATURE,
        category=EntityCategory.CONFIG,
    ),
    _number(
        "ch_min_setpoint",
        value_fn=lambda settings: settings.ch_min_setpoint,
        setter=_set_ch_min,
        device_class=NumberDeviceClass.TEMPERATURE,
        category=EntityCategory.CONFIG,
    ),
    _number(
        "ch_max_setpoint",
        value_fn=lambda settings: settings.ch_max_setpoint,
        setter=_set_ch_max,
        device_class=NumberDeviceClass.TEMPERATURE,
        category=EntityCategory.CONFIG,
    ),
    _number(
        "dhw_min_setpoint",
        value_fn=lambda settings: settings.dhw_min_setpoint,
        setter=_set_dhw_min,
        device_class=NumberDeviceClass.TEMPERATURE,
        category=EntityCategory.CONFIG,
    ),
    _number(
        "dhw_max_setpoint",
        value_fn=lambda settings: settings.dhw_max_setpoint,
        setter=_set_dhw_max,
        device_class=NumberDeviceClass.TEMPERATURE,
        category=EntityCategory.CONFIG,
    ),
    _number(
        "dhw_setpoint",
        value_fn=lambda settings: settings.dhw_setpoint,
        setter=_set_dhw_setpoint,
        device_class=NumberDeviceClass.TEMPERATURE,
    ),
    _number(
        "max_modulation",
        value_fn=lambda settings: settings.max_modulation,
        setter=_set_max_modulation,
        category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001
    entry: EctocontrolConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the numeric settings of one adapter."""
    coordinator = entry.runtime_data
    async_add_entities(EctocontrolNumber(coordinator, description) for description in NUMBERS)


class EctocontrolNumber(EctocontrolEntity, NumberEntity):
    """One writable numeric setting of the adapter."""

    entity_description: EctocontrolNumberDescription

    def __init__(
        self,
        coordinator: EctocontrolCoordinator,
        description: EctocontrolNumberDescription,
    ) -> None:
        """Bind the setting to its description and coordinator."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | None:
        """The last confirmed setting value, or unknown before it is read."""
        snapshot = self.coordinator.data
        settings = snapshot.settings if snapshot is not None else None
        if settings is None:
            return None
        return float(self.entity_description.value_fn(settings))

    async def async_set_native_value(self, value: float) -> None:
        """Write the value and publish the confirmed settings read-back."""
        description = self.entity_description
        spec = SETTING_SPECS[description.field]
        try:
            normalized = spec.coerce(value)
        except ValueError as err:
            raise control_error(
                ValueOutOfRangeError(description.field, value, spec.minimum, spec.maximum)
            ) from err
        try:
            await description.setter(self.coordinator.device, normalized)
        except (ModbusError, EctocontrolError) as err:
            raise control_error(err) from err
        await self.coordinator.async_refresh_settings()
