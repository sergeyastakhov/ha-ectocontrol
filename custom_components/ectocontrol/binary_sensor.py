"""Boiler state and error flags of one adapter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from ectocontrol_modbus_library import ErrorFlag
from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
from homeassistant.const import EntityCategory

from .const import OPEN_THERM_DEVICE_TYPE
from .entity import EctocontrolEntity

if TYPE_CHECKING:
    from collections.abc import Callable

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from . import EctocontrolConfigEntry
    from .coordinator import EctocontrolCoordinator, EctocontrolSnapshot

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EctocontrolBinarySensorDescription(BinarySensorEntityDescription):
    """One boolean value of the adapter or the boiler."""

    value_fn: Callable[[EctocontrolSnapshot], bool | None]


def _boiler_flag(snapshot: EctocontrolSnapshot, name: str) -> bool | None:
    """A boiler status bit, unknown without a boiler connection."""
    if snapshot.info.boiler_connected is not True:
        return None
    return cast("bool | None", getattr(snapshot.measurements, name))


def _error_flag(snapshot: EctocontrolSnapshot, bit: ErrorFlag) -> bool | None:
    """One OpenTherm error flag."""
    if snapshot.info.boiler_connected is not True:
        return None
    flags = snapshot.measurements.error_flags
    if flags is None:
        return None
    return bool(flags & bit)


def _boiler_fault(snapshot: EctocontrolSnapshot) -> bool | None:
    """Whether any known boiler fault source reports a fault."""
    if snapshot.info.boiler_connected is not True:
        return None
    measurements = snapshot.measurements
    codes = (measurements.error_code_main, measurements.error_code_additional)
    if any(code is not None and code != 0 for code in codes):
        return True
    flags: ErrorFlag | None = None
    if snapshot.device_type == OPEN_THERM_DEVICE_TYPE:
        flags = measurements.error_flags
        if flags is not None and flags != 0:
            return True
    if snapshot.device_type == OPEN_THERM_DEVICE_TYPE and flags is None:
        return None
    if any(code is None for code in codes):
        return None
    return False


CONNECTED = EctocontrolBinarySensorDescription(
    key="boiler_connected",
    translation_key="boiler_connected",
    device_class=BinarySensorDeviceClass.CONNECTIVITY,
    entity_category=EntityCategory.DIAGNOSTIC,
    value_fn=lambda snapshot: snapshot.info.boiler_connected,
)

FAULT = EctocontrolBinarySensorDescription(
    key="boiler_fault",
    translation_key="boiler_fault",
    device_class=BinarySensorDeviceClass.PROBLEM,
    value_fn=_boiler_fault,
)

BOILER_STATE: tuple[EctocontrolBinarySensorDescription, ...] = (
    EctocontrolBinarySensorDescription(
        key="flame",
        translation_key="flame",
        value_fn=lambda snapshot: _boiler_flag(snapshot, "flame"),
    ),
    EctocontrolBinarySensorDescription(
        key="heating",
        translation_key="heating",
        device_class=BinarySensorDeviceClass.HEAT,
        value_fn=lambda snapshot: _boiler_flag(snapshot, "heating"),
    ),
    EctocontrolBinarySensorDescription(
        key="dhw",
        translation_key="dhw",
        device_class=BinarySensorDeviceClass.HEAT,
        value_fn=lambda snapshot: _boiler_flag(snapshot, "dhw"),
    ),
)

ERROR_FLAGS: tuple[tuple[str, ErrorFlag], ...] = (
    ("error_flag_maintenance_required", ErrorFlag.MAINTENANCE_REQUIRED),
    ("error_flag_boiler_locked", ErrorFlag.BOILER_LOCKED),
    ("error_flag_low_water_pressure", ErrorFlag.LOW_WATER_PRESSURE),
    ("error_flag_ignition_failure", ErrorFlag.IGNITION_FAILURE),
    ("error_flag_low_air_pressure", ErrorFlag.LOW_AIR_PRESSURE),
    ("error_flag_overheat", ErrorFlag.OVERHEAT),
)


def _flag_description(key: str, bit: ErrorFlag) -> EctocontrolBinarySensorDescription:
    """Build the description of one OpenTherm flag."""

    def read(snapshot: EctocontrolSnapshot, *, flag: ErrorFlag = bit) -> bool | None:
        return _error_flag(snapshot, flag)

    return EctocontrolBinarySensorDescription(
        key=key,
        translation_key=key,
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=read,
    )


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001
    entry: EctocontrolConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the binary sensors of one adapter."""
    coordinator = entry.runtime_data
    descriptions: list[EctocontrolBinarySensorDescription] = [CONNECTED, FAULT, *BOILER_STATE]
    if coordinator.header.device_type == OPEN_THERM_DEVICE_TYPE:
        descriptions.extend(_flag_description(key, bit) for key, bit in ERROR_FLAGS)
    async_add_entities(
        EctocontrolBinarySensor(coordinator, description) for description in descriptions
    )


class EctocontrolBinarySensor(EctocontrolEntity, BinarySensorEntity):
    """One boolean state of an adapter or its boiler."""

    entity_description: EctocontrolBinarySensorDescription

    def __init__(
        self,
        coordinator: EctocontrolCoordinator,
        description: EctocontrolBinarySensorDescription,
    ) -> None:
        """Bind the sensor to a description and the coordinator snapshot."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """The state from the last successful poll."""
        return self.entity_description.value_fn(self.coordinator.data)
