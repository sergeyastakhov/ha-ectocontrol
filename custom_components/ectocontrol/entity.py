"""Common base for every entity of an adapter."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, MODEL_BY_DEVICE_TYPE
from .coordinator import EctocontrolCoordinator


class EctocontrolEntity(CoordinatorEntity[EctocontrolCoordinator]):
    """An entity of one adapter, named after the device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: EctocontrolCoordinator, key: str) -> None:
        """Attach the entity to the adapter device."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        uid = coordinator.uid
        info = coordinator.data.info if coordinator.data is not None else None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, uid)},
            manufacturer=MANUFACTURER,
            model=MODEL_BY_DEVICE_TYPE.get(coordinator.header.device_type, "adapter"),
            model_id=f"0x{coordinator.header.device_type:02X}",
            name=entry.title,
            serial_number=uid,
            hw_version=(
                str(info.hardware_version)
                if info is not None and info.hardware_version is not None
                else None
            ),
            sw_version=(
                str(info.software_version)
                if info is not None and info.software_version is not None
                else None
            ),
        )
        self._attr_unique_id = f"{uid}_{key}"
