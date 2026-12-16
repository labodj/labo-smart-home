<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/lsh-dark.webp">
    <img width="96" height="96" alt="" src="./assets/lsh.webp">
  </picture><br>
  Labo Smart Home
</h1>

<p align="center">
  <a href="https://github.com/labodj/labo-smart-home/releases/latest">
    <img alt="Latest Release" src="https://img.shields.io/github/v/release/labodj/labo-smart-home">
  </a>
  <a href="https://github.com/labodj/labo-smart-home/actions/workflows/ci.yml">
    <img alt="CI" src="https://github.com/labodj/labo-smart-home/actions/workflows/ci.yml/badge.svg">
  </a>
</p>

Labo Smart Home (LSH) is open-source software for wired home automation. Its **Core**
runs on a controller in your electrical panel, so **your wall switches work even when
the network is down**.

Use the guided setup to choose which light each button controls without writing code.
Change your mind later? Edit one line in a text file. Add an ESP32 Bridge when you want
to connect to Node-RED or Home Assistant.

**[Get started](#quick-start)** ·
[Change a switch](./GETTING_STARTED.md#change-a-switch) ·
[Add features](#add-optional-integrations)

## Quick Start

You can build the firmware (the program that runs on the controller) before buying any
hardware. This example uses a Controllino Maxi.

1. Install [Python 3.11 or newer](https://www.python.org/downloads/) to run the setup
   tool and [PlatformIO](https://platformio.org/install) to build the firmware. The
   PlatformIO extension for VS Code works too.
2. Save the setup tool
   [lsh-stack.pyz](https://github.com/labodj/labo-smart-home/releases/latest/download/lsh-stack.pyz)
   in an empty folder. Open a terminal there. In VS Code, open the folder and choose
   **Terminal → New Terminal**.
3. Start the guided setup. On Windows you can use `py` in place of `python`. On macOS
   and Linux you may need `python3`.

```bash
python lsh-stack.pyz new my-home
```

For this example, press Enter to keep the defaults and confirm creation. For a real
board, check the pins against your wiring. Use `:back` to change an answer or `:quit` to
cancel before creating files.

| Step                 | Example                             |
| -------------------- | ----------------------------------- |
| Controller           | `panel` on a Controllino Maxi       |
| Relay                | `light` on R0                       |
| Button               | `wall_button` on A0                 |
| Short press          | Toggle `light`                      |
| Add an ESP32 Bridge? | Leave at **no** for local operation |

At **Build the firmware now?** type `y` and press Enter. The first build downloads the
libraries. If you skipped compilation, run these commands from the folder where you
started.

```bash
cd my-home
python lsh-stack.pyz setup
python lsh-stack.pyz explain panel
```

Look for `my-home/.pio/build/core_panel/firmware.hex`. A build leaves the board
untouched. [Try the button on the controller](./GETTING_STARTED.md#test-the-core). You
can stop here. Keep `lsh_devices.toml` (your wiring and actions) and
`lsh_devices.lock.toml` (the IDs assigned to buttons and outputs) together.

**Coming back later?** Run `python lsh-stack.pyz` in the project folder to see its
status. Outside a project the same command opens the wizard in a terminal. See
[commands](./COMMANDS.md) and [maintenance](./GETTING_STARTED.md#change-a-switch).

### Prefer to skip the wizard?

For a ready-made local project, run `python lsh-stack.pyz new my-home --core`. Replace
`--core` with `--bridge` to include the optional ESP32 network adapter.

Already use PlatformIO? Open a copy of the
[Core example](https://github.com/labodj/lsh-core/tree/main/examples/one-button) or the
[Bridge example](https://github.com/labodj/lsh-bridge/tree/main/examples/basic-homie-bridge)
and select **Build**. Each project works independently of this setup tool.

## What do I need?

| Goal                          | Requirements                                                  |
| ----------------------------- | ------------------------------------------------------------- |
| Build firmware                | Python, PlatformIO Core and internet access for downloads     |
| Switch a relay locally        | Controllino Maxi, compatible power supply and wired button    |
| Connect a room to the network | ESP32 with Wi-Fi, compatible serial interface and MQTT broker |

The optional software demo needs Node.js LTS and npm.

Check [power, signal levels and wiring](./HARDWARE_OVERVIEW.md) before connecting the
boards. The [reference installation](./assets/photos/current-panel-overview.webp) uses
six controller and bridge pairs.

[![A Controllino Maxi and an ESP32 Bridge in the reference panel](./assets/photos/current-panel-preview.webp)](./assets/photos/current-panel-overview.webp)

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

The **Bridge** is an ESP32 that connects a controller to your network. It sends updates
to an MQTT broker, a service that passes messages between devices and apps. Homie 5
describes what each device can do.

<p align="center">
  <a href="https://homieiot.github.io/">
    <img width="147" height="45" alt="Works with MQTT Homie" src="https://homieiot.github.io/img/works-with-homie.svg">
  </a>
</p>

- **Connect a controller.** [Add a Bridge](./GETTING_STARTED.md#add-a-bridge-later) to
  the existing project. The Core already has a serial port ready for it.
- **Link rooms.** Choose
  [one coordinator](./GETTING_STARTED.md#choose-one-orchestration-runtime), either a
  standalone service or a Node-RED flow.
- **See lights in Home Assistant.**
  [Set up discovery](./examples/README.md#see-your-lights-in-home-assistant) to turn the
  device descriptions published by the bridge into entities.

<picture>
  <source media="(max-width: 640px)" srcset="./assets/how-it-works-mobile.webp">
  <img src="./assets/how-it-works.webp"
    alt="The Core switches a light locally. The optional Bridge adds MQTT.">
</picture>

## Find a guide or component

| I want to…                                  | Start here                                                                      |
| ------------------------------------------- | ------------------------------------------------------------------------------- |
| Decide whether LSH fits my project          | [FAQ](./FAQ.md) and [glossary](./GLOSSARY.md)                                   |
| Configure my first installation             | [Getting started](./GETTING_STARTED.md)                                         |
| Look up a build or update command           | [Command reference](./COMMANDS.md)                                              |
| Customize the TOML files                    | [Stack configuration](./STACK_CONFIG.md)                                        |
| Fix a missing state or failed build         | [Troubleshooting](./TROUBLESHOOTING.md)                                         |
| Understand the design and history           | [Reference stack](./REFERENCE_STACK.md)                                         |
| Find the firmware, protocol or integrations | [Public repositories](./DOCS.md#public-repositories)                            |
| Build my own controller or bridge           | [Serial specification and test vectors](https://github.com/labodj/lsh-protocol) |
| Test local changes to the setup tool        | [Build a launcher from source](./QUALITY_GATE.md#build-a-launcher-from-source)  |
| Contribute to the launcher                  | [Your first change](./GENERATOR_ARCHITECTURE.md#your-first-change)              |

Browse the [full documentation map](./DOCS.md).
