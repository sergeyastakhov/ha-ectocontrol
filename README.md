# ha-ectocontrol

Home Assistant integration for ectoControl devices. The first device family is the boiler adapter of
the second hardware revision (OpenTherm, eBus and Navien interfaces); the instance available for
verification is the OpenTherm adapter in a DIN-rail enclosure, article `ec01057`.

The repository is being prepared. The protocol contract is developed in
[`ectocontrol-modbus-library`](https://github.com/sergeyastakhov/ectocontrol-modbus-library); the
device facts and the live verification programme live there in
[`docs/boiler-adapter/`](https://github.com/sergeyastakhov/ectocontrol-modbus-library/tree/main/docs/boiler-adapter).

## Current scope

The first change covers the config flow, telemetry, diagnostics and changing the bus address.
Setpoints, operating modes and commands will follow in a separate change after the write behaviour of
the adapter has been verified on real hardware. The adapter does not regulate the boiler by itself:
in the ectoControl system that is done by the heating programme, and a standalone Home Assistant
integration would need its own control logic.

## Bus address

The adapter address (`1…32`) can be changed from the setup/reconfigure flow. The protocol uses
functions `0x46` and `0x47`, which are not part of the public `ModbusUnit` contract used by the
built-in `modbus` integration; the integration therefore relies on the tmodbus client hidden behind
`TmodbusUnit._client`. Address change is sent to the current address only, is confirmed by reading
the header at the new address, and is never broadcast. If that private client is unavailable in a
future Home Assistant release, address change is reported as unavailable while telemetry keeps
working. A new adapter is recognised at its factory address `0xF0` before it is moved.

## Brand

The brand images in `custom_components/ectocontrol/brand/` are derived from the manufacturer logo at
<https://ecto-control.ru/image/catalog/ecto-logo.png>.

## License

MIT.
