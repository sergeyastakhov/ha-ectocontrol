"""Measurements and diagnostic values of one adapter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfPressure,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolumeFlowRate,
)

from .entity import EctocontrolEntity

if TYPE_CHECKING:
    from collections.abc import Callable

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from . import EctocontrolConfigEntry
    from .coordinator import EctocontrolCoordinator, EctocontrolSnapshot

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EctocontrolSensorDescription(SensorEntityDescription):
    """One value read from the adapter or the boiler."""

    value_fn: Callable[[EctocontrolSnapshot], Any]


def _boiler(snapshot: EctocontrolSnapshot, name: str) -> Any:
    """A boiler value, unknown when the adapter says the boiler is not connected."""
    if snapshot.info.boiler_connected is not True:
        return None
    return getattr(snapshot.measurements, name)


def _adapter(snapshot: EctocontrolSnapshot, name: str) -> Any:
    """A value belonging to the adapter itself."""
    return getattr(snapshot.info, name)


def _boiler_values(snapshot: EctocontrolSnapshot, name: str) -> Any:
    """Read a boiler value."""
    return _boiler(snapshot, name)


MEASUREMENTS: tuple[EctocontrolSensorDescription, ...] = (
    EctocontrolSensorDescription(
        key="ch_temperature",
        translation_key="ch_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snapshot: _boiler_values(snapshot, "ch_temperature"),
    ),
    EctocontrolSensorDescription(
        key="dhw_temperature",
        translation_key="dhw_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snapshot: _boiler_values(snapshot, "dhw_temperature"),
    ),
    EctocontrolSensorDescription(
        key="pressure",
        translation_key="pressure",
        native_unit_of_measurement=UnitOfPressure.BAR,
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snapshot: _boiler_values(snapshot, "pressure"),
    ),
    EctocontrolSensorDescription(
        key="dhw_flow",
        translation_key="dhw_flow",
        native_unit_of_measurement=UnitOfVolumeFlowRate.LITERS_PER_MINUTE,
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snapshot: _boiler_values(snapshot, "dhw_flow"),
    ),
    EctocontrolSensorDescription(
        key="modulation",
        translation_key="modulation",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snapshot: _boiler_values(snapshot, "modulation"),
    ),
    EctocontrolSensorDescription(
        key="outdoor_temperature",
        translation_key="outdoor_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snapshot: _boiler_values(snapshot, "outdoor_temperature"),
    ),
)

DIAGNOSTICS: tuple[EctocontrolSensorDescription, ...] = (
    EctocontrolSensorDescription(
        key="error_code_main",
        translation_key="error_code_main",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda snapshot: _boiler_values(snapshot, "error_code_main"),
    ),
    EctocontrolSensorDescription(
        key="error_code_additional",
        translation_key="error_code_additional",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda snapshot: _boiler_values(snapshot, "error_code_additional"),
    ),
    EctocontrolSensorDescription(
        key="ch_min_setpoint",
        translation_key="ch_min_setpoint",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda snapshot: _adapter(snapshot, "ch_min_setpoint"),
    ),
    EctocontrolSensorDescription(
        key="ch_max_setpoint",
        translation_key="ch_max_setpoint",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda snapshot: _adapter(snapshot, "ch_max_setpoint"),
    ),
    EctocontrolSensorDescription(
        key="dhw_min_setpoint",
        translation_key="dhw_min_setpoint",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda snapshot: _adapter(snapshot, "dhw_min_setpoint"),
    ),
    EctocontrolSensorDescription(
        key="dhw_max_setpoint",
        translation_key="dhw_max_setpoint",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda snapshot: _adapter(snapshot, "dhw_max_setpoint"),
    ),
    EctocontrolSensorDescription(
        key="manufacturer_code",
        translation_key="manufacturer_code",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda snapshot: _boiler_values(snapshot, "manufacturer_code"),
    ),
    EctocontrolSensorDescription(
        key="model_code",
        translation_key="model_code",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda snapshot: _boiler_values(snapshot, "model_code"),
    ),
    EctocontrolSensorDescription(
        key="uptime_seconds",
        translation_key="uptime_seconds",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda snapshot: _adapter(snapshot, "uptime_seconds"),
    ),
    EctocontrolSensorDescription(
        key="reset_code",
        translation_key="reset_code",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda snapshot: _adapter(snapshot, "reset_code"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001
    entry: EctocontrolConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the sensors of one adapter."""
    coordinator = entry.runtime_data
    async_add_entities(
        EctocontrolSensor(coordinator, description) for description in (*MEASUREMENTS, *DIAGNOSTICS)
    )


class EctocontrolSensor(EctocontrolEntity, SensorEntity):
    """One measurement or diagnostic value of an adapter."""

    entity_description: EctocontrolSensorDescription

    def __init__(
        self,
        coordinator: EctocontrolCoordinator,
        description: EctocontrolSensorDescription,
    ) -> None:
        """Bind the sensor to a description and the coordinator snapshot."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        """The value from the last successful poll."""
        return self.entity_description.value_fn(self.coordinator.data)
