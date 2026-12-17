"""Constants of the ectoControl integration."""

from __future__ import annotations

from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "ectocontrol"
NAME: Final = "ectoControl"
MANUFACTURER: Final = "ectoControl"

CONF_TYPE: Final = "type"
CONF_UNIT_ID: Final = "unit_id"
CONF_UID: Final = "uid"
CONF_CURRENT_ADDRESS: Final = "current_address"
CONF_CONFIRM: Final = "confirm"
CONF_SEARCH_ADDRESS: Final = "search_address"

TYPE_SERIAL: Final = "serial"
TYPE_TCP: Final = "tcp"

DEFAULT_TCP_PORT: Final = 502
DEFAULT_UNIT_ID: Final = 1
DEFAULT_CURRENT_ADDRESS: Final = 0xF0
ADDRESS_MIN: Final = 1
ADDRESS_MAX: Final = 255

SERIAL_BAUDRATE: Final = 19200
SERIAL_BYTESIZE: Final = 8
SERIAL_PARITY: Final = "N"
SERIAL_STOPBITS: Final = 1

FIRST_VERSION_DEVICE_TYPE: Final = 0x11
OPEN_THERM_DEVICE_TYPE: Final = 0x14
MODEL_BY_DEVICE_TYPE: Final = {
    0x14: "OpenTherm adapter",
    0x15: "eBus adapter",
    0x16: "Navien adapter",
}
SUPPORTED_DEVICE_TYPES: Final = frozenset(MODEL_BY_DEVICE_TYPE)

SCAN_INTERVAL: Final = 5
SETTINGS_EVERY: Final = 12
MAX_CONSECUTIVE_FAILURES: Final = 3
ADDRESS_COMMIT_DELAY_SECONDS: Final = 5.0

PLATFORMS: Final[list[Platform]] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]
