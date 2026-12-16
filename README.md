<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/lsh-dark.webp">
  <img align="right" width="100" height="100" alt="" src="./assets/lsh.webp">
</picture>

# Labo Smart Home

**One button, one light, even when the network is down.**

Build a local controller, keep the wiring in a small text file and add only the
connections you need. The examples use off-the-shelf boards. LSH is an open project you
can adapt to your own hardware.

**[Start with the wizard](#quick-start)** ·
[Change a switch](./GETTING_STARTED.md#change-a-switch) ·
[Try the demo](#try-it-without-hardware) · [All guides](./DOCS.md)

Already use PlatformIO? Copy the
[Core example](https://github.com/labodj/lsh-core/tree/main/examples/one-button) or the
[Bridge example](https://github.com/labodj/lsh-bridge/tree/main/examples/basic-homie-bridge)
and select **Build**. Each is a complete project. Implementing your own device? Use the
[serial specification and test vectors](https://github.com/labodj/lsh-protocol).

[![Inside the reference panel, with the Controllino Maxi and its ESP32 bridge](./assets/photos/current-panel-preview.webp)](./assets/photos/current-panel-overview.webp)

![Local buttons drive relays through the controller. An ESP32 connects it to MQTT for optional room automation and Home Assistant.](./assets/how-it-works.webp)

## What can I build?

Press a wall button and a wired controller switches a light. That path works without
Wi-Fi, a server or an app. Add an ESP32 to see the light on your phone, or make a long
press turn off lights in another room.

The bridge sends updates through an MQTT broker, a service that passes messages between
devices and apps. You can try the basic idea before choosing any hardware.

## Quick Start

You can build at your desk with no board connected. The guided project uses a
Controllino Maxi. The first build downloads the firmware libraries.

1. Install [Python 3.11 or newer](https://www.python.org/downloads/) and
   [PlatformIO](https://platformio.org/install). The launcher also looks for PlatformIO
   installed by the VS Code extension.
2. Save
   [lsh-stack.pyz](https://github.com/labodj/labo-smart-home/releases/latest/download/lsh-stack.pyz)
   in an empty folder. Open a terminal there. In VS Code, open the folder and choose
   **Terminal → New Terminal**.
3. Start the guided setup. On Windows you can use `py` in place of `python`. On macOS
   and Linux you may need `python3`.

```bash
python lsh-stack.pyz new my-home
```

Prefer a ready-made example? Use `new my-home --core` to skip the questions, or
`new my-home --bridge` for a Core with an ESP32. If you are working from source,
[build a matching launcher and select your local libraries](./QUALITY_GATE.md#build-a-launcher-from-source).

For a desk exercise, press Enter to accept the defaults. For a real board, check the
pins against your wiring. Use `:back` to change an answer or `:quit` to cancel before
creating files.

| Step                 | Example                             |
| -------------------- | ----------------------------------- |
| Controller           | `panel` on a Controllino Maxi       |
| Relay                | `light` on R0                       |
| Button               | `wall_button` on A0                 |
| Short press          | Toggle `light`                      |
| Add an ESP32 Bridge? | Leave at **no** for local operation |

Confirm creation. Choose **yes** to compile, or build later from the project folder.

```bash
cd my-home
python lsh-stack.pyz setup
python lsh-stack.pyz explain panel
```

Look for `.pio/build/core_panel/firmware.hex`. A build leaves the board untouched.
[Try the button on the controller](./GETTING_STARTED.md#test-the-core). You can stop
here. Save `lsh_devices.toml` and `lsh_devices.lock.toml` with the project. The Bridge
serial port stays available.

**Coming back later?** Run `python lsh-stack.pyz` in the project folder to see its
status. Outside a project the same command opens the wizard in a terminal. See
[commands](./COMMANDS.md) and [maintenance](./GETTING_STARTED.md#change-a-switch).

## What do I need?

| Goal                          | Requirements                                                         |
| ----------------------------- | -------------------------------------------------------------------- |
| Build firmware                | Python, PlatformIO Core and internet access for downloads            |
| Switch a relay locally        | Controllino Maxi, compatible power supply and wired button           |
| Connect a room to the network | ESP32 with Wi-Fi, compatible serial interface, Wi-Fi and MQTT broker |

The optional software demo needs Node.js LTS and npm.

Check [power, signal levels and wiring](./HARDWARE_OVERVIEW.md) before connecting the
boards. The [reference installation](./assets/photos/current-panel-overview.webp) uses
six controller and bridge pairs.

## Try a real automation

Start with [one button and one light](./examples/README.md#one-button-one-light). Add a
second switch in the same room, then a second controller. Give the entrance button two
jobs. A tap toggles the hallway light. A long press reaches
[another room](./examples/README.md#control-another-room).

## Try it without hardware

For an optional simulation of the network integration, use Node.js LTS and npm. In this
repository run `npm ci` and `npm run demo`. The real Coordinator processes simulated
Bridge messages locally without a broker. Expect `panel/light OFF`, a simulated press
and `panel/light ON`. The Core build itself needs no Node.js.

From a [Coordinator checkout](https://github.com/labodj/labo-smart-home-coordinator)
with dependencies installed, run `npm run build` and `node dist/cli.js --demo`. A
simulated hall button turns on a kitchen light with no MQTT connection.

## Add optional integrations

- **Connect a controller.** Add a [Bridge](./GETTING_STARTED.md#add-a-bridge-later) for
  MQTT and Homie 5. You can use those directly without a coordination service.

- **Link rooms.** Choose
  [one coordinator](./GETTING_STARTED.md#choose-one-orchestration-runtime), either a
  standalone service or a Node-RED flow.
- **See lights in Home Assistant.**
  [Set up discovery](./examples/README.md#see-your-lights-in-home-assistant) to turn the
  device descriptions published by the bridge into entities.

## Find a guide or component

[![Latest release](https://img.shields.io/github/v/release/labodj/labo-smart-home)](https://github.com/labodj/labo-smart-home/releases/latest)
[![CI](https://github.com/labodj/labo-smart-home/actions/workflows/ci.yml/badge.svg)](https://github.com/labodj/labo-smart-home/actions/workflows/ci.yml)

| I want to…                                  | Start here                                                         |
| ------------------------------------------- | ------------------------------------------------------------------ |
| Decide whether LSH fits my project          | [FAQ](./FAQ.md) and [glossary](./GLOSSARY.md)                      |
| Configure my first installation             | [Getting started](./GETTING_STARTED.md)                            |
| Look up a build or update command           | [Command reference](./COMMANDS.md)                                 |
| Customize the TOML files                    | [Stack configuration](./STACK_CONFIG.md)                           |
| Fix a missing state or failed build         | [Troubleshooting](./TROUBLESHOOTING.md)                            |
| Understand the design and history           | [Reference stack](./REFERENCE_STACK.md)                            |
| Find the firmware, protocol or integrations | [Public repositories](./DOCS.md#public-repositories)               |
| Contribute to the launcher                  | [Your first change](./GENERATOR_ARCHITECTURE.md#your-first-change) |

Browse the [full documentation map](./DOCS.md).
