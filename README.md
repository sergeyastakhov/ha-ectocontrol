[English](README.md) | [Русский](README.ru.md)

# ectoControl boiler adapter

Home Assistant integration for the ectoControl boiler adapter of the second hardware revision.
The adapter is a Modbus RTU device reached over a serial port or through a Modbus TCP gateway.
This release covers setup, telemetry, diagnostics, changing the bus address, and controlling the
adapter's settable parameters and manual service commands. It never opens the serial port or a
socket itself: the connection belongs to Home Assistant's own
[Modbus](https://www.home-assistant.io/integrations/modbus/) integration, so several adapters on one
line share a connection.

The protocol and register map live in
[`ectocontrol-modbus-library`](https://github.com/sergeyastakhov/ectocontrol-modbus-library). Device
facts and the live-verification programme are in
[`docs/boiler-adapter/`](https://github.com/sergeyastakhov/ectocontrol-modbus-library/tree/main/docs/boiler-adapter)
of that repository.

![OpenTherm DIN adapter, article ec01057](https://raw.githubusercontent.com/sergeyastakhov/ectocontrol-modbus-library/main/docs/boiler-adapter/images/adapter-opentherm-din-1.jpg)

## Supported adapters

| Device type | Interface | Support |
|---|---|---|
| `0x14` | OpenTherm (for example the DIN-rail `ec01057`) | Implemented and verified for the adapter header, address change and no-boiler state; control writes still need a live boiler check |
| `0x15` | eBus | Documented; live boiler behaviour has not been verified |
| `0x16` | Navien | Documented; live boiler behaviour has not been verified |
| `0x11` | First hardware revision | Refused |

The integration does not implement a climate or regulation loop. It exposes the adapter's writable
settings and manual commands; the adapter itself does not regulate the boiler.

## Installation

Install the repository through the
[Marketplace](https://www.home-assistant.io/integrations/marketplace): add
`https://github.com/sergeyastakhov/ha-ectocontrol`, install **ectoControl**, and restart Home
Assistant. The integration requires Home Assistant 2026.10.4 or newer and the built-in `modbus`
integration; the protocol library is installed automatically.

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ectocontrol)

## Setup

The setup is entirely through the UI; there is no YAML configuration.

1. Choose **Serial port** or **Modbus TCP gateway** in the setup menu.
2. For a serial port, choose the port; the line settings are fixed at 19200 8N1. For a gateway,
   enter its host and port (502 by default).
3. Enter the bus address (`1…255`, default `1`). The integration reads the adapter header before
   creating the entry and refuses the first hardware version or any other device type.

   For a serial port the form also offers an optional **Search for the adapter address** choice.
   It broadcasts `0x46` and works only when one adapter is on the bus; the form warns about that
   and never enables the search automatically. A successful search first shows an **Adapter found**
   step with the model, UID and found address; after confirmation the same form opens with the
   found address filled in and still editable. The search is not offered for a Modbus TCP gateway,
   RTU over TCP, or a non-tmodbus backend, and it is not offered during reconfiguration.

If the adapter does not answer at the chosen address, the flow offers to find it at its current
address. The documented factory address is 240 (`0xF0`); the tested unit was already at `1`, so the
current-address field is editable. After an explicit confirmation the integration writes `0x47` to
that current address and verifies the new address by reading the header and comparing the UID. The
write is never broadcast. The optional broadcast search described above is the only address search
and runs only when selected.

Changing the address is a privileged operation: it uses the tmodbus client hidden behind
`TmodbusUnit._client`. If that client is unavailable in another Home Assistant version, address
change is reported as unavailable while reading continues to work. Other clients cannot be mixed on
one port; the form reports the conflict, a YAML `modbus:` hub on the same port, a port already open
under another path, or a missing serial device separately.

## Address change details

The new address must be `1…255`. `0` is the broadcast address and is not accepted as a device
address. The adapter stores the new address in EEPROM with a delay: after 0.3 s and a power cycle the
tested adapter returned to its old address, while after 5 s it kept the new one. The integration
stops polling the entry, waits at least five seconds without bus traffic, then verifies the header at
the new address and compares the UID. If the new address cannot be verified, the entry is not
changed and the form explains that the adapter may already have moved.

Live checks accepted addresses `32`, `33`, `64`, `128`, `240`, `247`, `248` and `255`. Addresses
`248…255` are reserved by Modbus but work directly on the adapter; TCP gateways were not tested with
them.

## Entities

The coordinator polls every five seconds and exposes:

- measurements: flow temperature, DHW temperature, water pressure, DHW flow, modulation and outdoor
  temperature;
- boiler state: flame, heating, DHW, boiler connection, boiler fault, and — only for OpenTherm — six
  OpenTherm error flags;
- diagnostics: main and additional error codes, CH/DHW setpoint limits, boiler manufacturer and model
  codes, adapter uptime and last reset code.
- controls: CH and DHW setpoint, CH failsafe setpoint, CH/DHW limits, maximum modulation, the
  external-connection selector, heating/DHW/second-circuit mode switches, and manual buttons for
  boiler error reset and adapter reboot.

Error codes are enabled by default. Limits, manufacturer/model codes, uptime and reset code are
diagnostic entities disabled by default. Every entity is attached to one device identified by the
adapter UID; changing the address does not change entity identities or history.

Without a boiler, or when the adapter reports that the boiler link is down, boiler measurements and
boiler binary sensors show **unknown** while the adapter remains available. A zero with a valid
status is shown as zero.

## Controls

Numeric controls take their ranges, steps and units from the protocol library. Mode switches show
the bits of the operating-modes register; a change reads the current settings first and preserves
the other mode bits. External-connection options are **Adapter to boiler** and **Boiler to external
device**.

The two service buttons run only when pressed. **Reset boiler errors** uses command `3`, which
restarts the boiler; **Reboot adapter** uses command `2` and the adapter is briefly silent
afterwards. Neither command is scheduled automatically.

## Data updates and availability

The coordinator reads the adapter info and boiler measurements every five seconds. Settings are read
on the first poll and then once per minute. A failed settings read does not change the state
readings or make the entry unavailable; the last successful settings stay in use until the next
successful read. After a setting write the integration reads the settings again, so the entity shows
the value confirmed by the adapter. A mode switch reads the current settings before changing its bit.

One or two failed state polls keep the last values available. After three failed polls the entities
become `unavailable`, and they return without reloading the entry when the adapter answers again. A
missing boiler is not an adapter outage.

## Diagnostics

The diagnostics download is available from the config entry and from the device page. It includes
the entry data with the serial path and UID redacted, the adapter model and versions, the last
exchange error, raw register blocks (`0x0010…0x0023`, `0x0030…0x0039`, `0x0040…0x006F`) and the
decoded values. The raw header registers are not included. A silent adapter still produces a file
with the link, versions, the last error and an explicit raw-read error.

## Known limitations

- There are no `climate` or `water_heater` entities and no schedules, automatic error reset or
  automatic adapter reboot. The adapter does not control the boiler by itself; a regulation
  algorithm is out of scope.
- CH/DHW limit registers `0x0033…0x0036` are not supported by every boiler. The effects of written
  values and service commands on a real boiler still need a live check.
- Many boiler parameters are read without a boiler in the verification setup; real boiler
  readings, fault flags and their behaviour remain unverified until a boiler or an OpenTherm emulator
  is available.
- A gateway that does not forward the extended Modbus functions `0x46`/`0x47` may refuse address
  operations.
- Broadcast address search is available only for a serial tmodbus RTU link; the TCP gateway form
  does not offer it and falls back to manual address entry.
- The library's OpenTherm-specific error flags are not created for eBus and Navien.
- Translation keys can appear as bare text in the UI after an update until the browser cache is
  hard-reloaded. The keys and their placeholders are stable, but a hard page reload is required; a
  Home Assistant restart alone is not enough.

## Troubleshooting

- **The port is reported as used by the YAML `modbus` hub.** The legacy YAML hub opens the port with
  its own client and cannot share it. Remove that hub or use another port.
- **The port is already open under another path.** `/dev/serial0` and `/dev/ttyAMA0` can be the same
  device; the form names the path that holds it.
- **The adapter is not answering.** Check the address, the wiring and the bus settings. A silent
  target offers the current-address form; do not enter `0` as the current address.
- **Address change is unavailable.** The Home Assistant stack has no usable `TmodbusUnit._client`.
  Reading still works; use a supported Home Assistant version or change the address with a separate
  tool.
- **`tmodbus` logs `Received data with no pending requests` after an address change.** The adapter
  replies to `0x47` from the new address, while the write is sent to the old address and no reply
  is awaited. `tmodbus` discards that frame and logs a warning; the change is still verified by the
  following header read, so the warning is expected and harmless.
- **A bare translation key is shown.** Hard-reload the browser page. See the known limitations above.

## Removing the integration

Remove the **ectoControl** config entry. The integration stops polling and releases its unit; the
shared Modbus connection stays open while another config entry or the `modbus` integration needs it.
No files, entities or stored state outside the config entry are created by this integration.

## Documentation

- [Live-check checklist](docs/live-check.md)
- [Release notes](docs/releases/)
- [Protocol library](https://github.com/sergeyastakhov/ectocontrol-modbus-library.git)

## License

MIT — see [LICENSE](LICENSE).
