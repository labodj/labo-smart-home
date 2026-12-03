# Labo Smart Home

Labo Smart Home (LSH) lets wired wall buttons operate lights and relays even when Wi-Fi
goes down. You can also see their state and control them from automation software.

[![Inside the reference panel, with the Controllino Maxi and its ESP32 bridge](./assets/photos/current-panel-preview.jpg)](./assets/photos/current-panel-overview.jpg)

Press a wall button and the controller switches its relay locally. The ESP32 publishes
the new state to an MQTT broker, the service that passes messages between devices and
apps. In the starter, the button is `wall_button` and the relay is `light`.

- **Try it on your computer.** [Simulate a button press](#try-it-without-hardware) with
  Node.js. You can leave the boards unplugged.
- **Build your first controller and bridge.** [Create the starter](#quick-start), then
  [connect the boards and check the relay](./GETTING_STARTED.md#connect-one-controller-and-bridge).
- **Connect an existing installation.**
  [Run the coordinator in Node-RED or as a service](./GETTING_STARTED.md#choose-one-orchestration-runtime),
  or
  [show your Homie devices in Home Assistant](./DOCS.md#optional-external-homie-discovery).

## Try it without hardware

Install [Node.js LTS](https://nodejs.org/en/download) with npm. Download and unpack the
[project ZIP](https://github.com/labodj/labo-smart-home/archive/refs/heads/main.zip) or
use your existing checkout. Open a terminal in the folder containing `package.json` and
run:

```bash
npm ci
npm run demo
```

The demo feeds the published coordinator the same messages a bridge would send after a
local button press. It runs entirely on your computer. Look for:

```text
panel/light OFF
Simulated press of panel/wall_button
panel/light ON
```

## Quick Start

You need [Python 3.11 or newer](https://www.python.org/downloads/). The generator has no
runtime Python dependencies and does not require `uv`. Firmware compilation also needs
[PlatformIO Core](https://docs.platformio.org/en/latest/core/installation/).

Download the latest single-file launcher using only Python, create an installation and
build every selected controller and the bridge profiles assigned to them:

```bash
python -c "from urllib.request import urlretrieve; urlretrieve('https://github.com/labodj/labo-smart-home/releases/latest/download/lsh-stack.pyz', 'lsh-stack.pyz')"
python lsh-stack.pyz new my-lsh-installation
cd my-lsh-installation
python lsh-stack.pyz status
python lsh-stack.pyz setup
```

Use `python3` on systems where Python 3 is installed under that name, or `py` on
Windows. `setup` stops with a concrete error if PlatformIO is unavailable or any
firmware fails to build; it does not need connected hardware. Git is not used by
`lsh-stack` itself, but remains necessary for any PlatformIO dependency deliberately
declared with a Git URL.

On success the default starter produces `core/.pio/build/core_panel/firmware.hex` and
`bridge/.pio/build/bridge_littlefs/firmware.bin`. Use the copy of the launcher in the
installation directory for future commands. To configure a physical device, follow
[Connect one controller and bridge](./GETTING_STARTED.md#connect-one-controller-and-bridge).

Edit `core/lsh_devices.toml` for pins, buttons and relays. Edit `lsh_stack.toml` for
bridge profiles, MQTT settings and actions shared across devices. The launcher writes
the deployment files under `generated/`.

## What LSH Is

LSH is a reference stack for wired home automation. A Controllino controller keeps local
inputs and outputs usable without the network. An ESP32 bridge publishes state and
accepts commands over MQTT/Homie. A coordinator adds behavior that needs system-wide
context, while a shared protocol package keeps compact payloads aligned across the
components.

The launcher installs the controller and bridge libraries through PlatformIO. For
automations across devices, choose Node-RED for visual flows or the standalone
coordinator for a Node.js service.

You can adopt the stack in two ways. The recommended first route is the stack
configurator: edit one controller TOML file, edit one stack TOML file, then generate the
PlatformIO fragments and orchestration settings. The manual route is still available for
existing projects, but then you keep controller, bridge, MQTT, coordinator and Node-RED
values aligned yourself.

LSH is not a packaged plug-and-play smart-home product or the simplest path for a few
Wi-Fi bulbs. It fits projects whose maintainers are comfortable with electrical
planning, firmware builds, MQTT services, and gradual integration.

## When LSH Fits

- Your wired controls need to keep working when Wi-Fi or the MQTT broker is unavailable.
- You prefer small components with clear boundaries over a single all-in-one automation
  box.
- You want command IDs, compact keys, and payload shapes defined in one place.
- You already use, or can reasonably adopt, tools such as PlatformIO, MQTT, Homie,
  Node.js, or Node-RED.
- You are looking for a reference implementation shaped by real panels, timing
  constraints, and maintenance work.

## Current Installation

The reference installation pairs six Controllino Maxi PLCs with six ESP32 bridges.
[See the panel at full resolution](./assets/photos/current-panel-overview.jpg), or
explore the original [wiring](./assets/photos/early-build-cable-bundle.jpg) and
[controller installation](./assets/photos/early-build-controllino-closeup.jpg).

For details on power, UART, level shifting, and panel serviceability, read
[HARDWARE_OVERVIEW.md](./HARDWARE_OVERVIEW.md).

## Public Repositories

The [documentation map](./DOCS.md#public-repositories) lists the controller, bridge,
coordinator and optional integrations. For a first installation the launcher selects the
firmware libraries for you.

## Runtime Shape

```text
+------------------+     +------------------+     +-------------+     +-----------------------------+
| lsh-core         |<--->| lsh-bridge       |<--->| MQTT broker |<--->| coordinator / Node-RED node |
| Controllino side |     | ESP32 bridge     |     | transport   |     | orchestration               |
+------------------+     +------------------+     +-------------+     +-----------------------------+
```

Practical boundary summary:

- `lsh-core` implements wired I/O, device topology, local click handling and compact
  payload encoding.
- `lsh-bridge` handles the serial handshake, MQTT transport, Homie exposure, cached
  snapshot replay and bridge-side synchronization.
- `labo-smart-home-coordinator` maintains registry state, watchdog logic, startup
  recovery, and distributed click orchestration.
- `node-red-contrib-lsh-logic` runs the coordinator inside Node-RED.
- `lsh-protocol` keeps command IDs, compact keys, compatibility metadata, and generated
  artifacts in sync across the components.

Home Assistant is not part of the LSH runtime path. If you want Home Assistant MQTT
discovery, attach a generic Homie discovery daemon or Node-RED discovery node to the
Homie topics published by `lsh-bridge`.

For the exact MQTT topics, bootstrap rules, `PING`, `BOOT`, and network-click semantics,
read [REFERENCE_STACK.md](./REFERENCE_STACK.md).

## Start Reading

- To contribute to the launcher, follow
  [Your first change](./GENERATOR_ARCHITECTURE.md#your-first-change).
- Use [DOCS.md](./DOCS.md) as the public documentation map.
- Follow [GETTING_STARTED.md](./GETTING_STARTED.md) for a first end-to-end lab setup.
- Use [STACK_CONFIG.md](./STACK_CONFIG.md) when you want one TOML file to generate
  bridge, coordinator and Node-RED configuration from a controller profile.
- Keep [TROUBLESHOOTING.md](./TROUBLESHOOTING.md) nearby once real MQTT traffic and
  hardware are involved.

If you are evaluating LSH for adoption, keep the public examples close to the stock
configuration for the first successful run. Avoid changing topics, codecs, device names,
and hardware assumptions all at once. Get a clean controller-to-bridge-to-coordinator
chain working first, then customize one layer at a time.

## Technical Direction

A few design choices have stayed consistent through the years:

- wired controllers first, network second
- local logic must keep working when Wi-Fi or the broker misbehaves
- shared protocol contracts avoid copy-pasted constants
- resource usage matters on both AVR and ESP32 targets
- topology is treated as static between controller boots

Since `lsh-core` v3.0.0, controller topology is configured from TOML and compiled into
optimized static profiles. New adopters typically edit `lsh_devices.toml`; a device
profile no longer needs hand-written C++ topology code or hand-maintained actuator ID
lookup tables.

The public stack composer adds the deployment layer on top of that controller profile.
`lsh_stack.toml` keeps MQTT codec choices, Node-RED context exports and distributed
network-click actor targets outside the firmware TOML, while still generating the
bridge/coordinator contract and exact Node-RED node settings. It also emits PlatformIO
fragments for per-device controller environments and stack-wide bridge firmware
profiles. Bridges assigned the same profile share one binary, with device-specific
uploads available as IDE targets.

The [stack configuration reference](./STACK_CONFIG.md) covers per-device bridge
profiles, Node-RED import, USB and OTA, template updates and switching between registry
and local libraries. For a small controller-only project run
`python lsh-stack.pyz new-core my-lsh-core` and build `core_panel` in the new directory.

## Public History

LSH did not begin as a clean public multi-repo design. Early versions were much more
monolithic, and a lot of automation logic lived in large Node-RED flows. Over time, the
project was split into reusable pieces: controller runtime, ESP32 bridge runtime,
protocol source of truth, standalone coordinator and a thin Node-RED wrapper.

The repositories were published after years of real-world use, refactoring and cleanup.
This repository remains the reference-stack entry point, not a runtime peer like
`lsh-core` or `lsh-bridge`. Its active software surface is intentionally small: the
`lsh-stack` composer and the quality gates around the public documentation and examples.
Component release history still lives in the runtime repositories listed above.
