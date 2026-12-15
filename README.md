# ha-ectocontrol

Home Assistant integration for ectoControl devices. The first device family is the boiler adapter of
the second hardware revision (OpenTherm, eBus and Navien interfaces); the instance available for
verification is the OpenTherm adapter in a DIN-rail enclosure, article `ec01057`.

![OpenTherm DIN adapter, article ec01057](https://raw.githubusercontent.com/sergeyastakhov/ectocontrol-modbus-library/main/docs/boiler-adapter/images/adapter-opentherm-din-1.jpg)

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

The adapter address (`1…255`) can be changed from the setup/reconfigure flow. The protocol uses
functions `0x46` and `0x47`, which are not part of the public `ModbusUnit` contract used by the
built-in `modbus` integration; the integration therefore relies on the tmodbus client hidden behind
`TmodbusUnit._client`. Address change is sent to the current address only, is confirmed by reading
the header at the new address after a pause of at least five seconds without polling, and is never
broadcast. The pause is needed because the address is written to non-volatile memory with a delay:
after 0.3 s and a power cycle the tested adapter returned to its old address, after 5 s it kept the
new one. If that private client is unavailable in a future Home Assistant release, address change is
reported as unavailable while telemetry keeps working. The documented factory address is `0xF0`;
the tested unit was already at `1`, so the current-address field is editable. Live tests accepted
addresses `32`, `33`, `64`, `128`, `240`, `247`, `248` and `255`; `0` is broadcast and remains
rejected. Addresses `248…255` are reserved by Modbus but work directly on the adapter; TCP gateways
were not tested with them.

## Brand

The brand images in `custom_components/ectocontrol/brand/` are derived from the manufacturer logo at
<https://ecto-control.ru/image/catalog/ecto-logo.png>.

## License

MIT.
