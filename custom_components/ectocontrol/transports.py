"""The ways to reach an adapter, with the values their forms start from."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PORT
from modbus_connection import ModbusSerialParams, ModbusTcpParams

from .const import (
    DEFAULT_TCP_PORT,
    SERIAL_BAUDRATE,
    TYPE_SERIAL,
    TYPE_TCP,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(frozen=True, slots=True)
class Transport:
    """One way to reach an adapter."""

    key: str
    defaults: Mapping[str, Any]

    def create_params(self, data: Mapping[str, Any]) -> ModbusTcpParams | ModbusSerialParams:
        """Build the parameters the ``modbus`` component shares connections by."""
        if self.key == TYPE_SERIAL:
            return ModbusSerialParams(
                device=str(data[CONF_DEVICE]),
                baudrate=SERIAL_BAUDRATE,
                bytesize=8,
                parity="N",
                stopbits=1,
                framer="rtu",
            )
        return ModbusTcpParams(host=str(data[CONF_HOST]), port=int(data[CONF_PORT]))


TRANSPORTS: Final[Mapping[str, Transport]] = MappingProxyType(
    {
        TYPE_SERIAL: Transport(key=TYPE_SERIAL, defaults=MappingProxyType({})),
        TYPE_TCP: Transport(
            key=TYPE_TCP,
            defaults=MappingProxyType({CONF_PORT: DEFAULT_TCP_PORT}),
        ),
    }
)

__all__ = ["TRANSPORTS", "Transport"]
