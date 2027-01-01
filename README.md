<h1 align="center">
  <img width="96" height="96" alt=""
    src="./assets/lsh.svg"><br>
  Labo Smart Home
</h1>

<p align="center">
  <a href="https://github.com/labodj/labo-smart-home/releases/latest"><img
    alt="Latest Release" src="https://img.shields.io/github/v/release/labodj/labo-smart-home"></a>
  <a href="https://github.com/labodj/labo-smart-home/actions/workflows/ci.yml"><img
    alt="CI" src="https://github.com/labodj/labo-smart-home/actions/workflows/ci.yml/badge.svg"></a>
</p>

**Wired home automation that works offline.**

Labo Smart Home (LSH) is open-source software for wired buttons, relays and indicators.
The **Core** runs the local rules in your electrical panel. Pressing a button still
switches its light when the network is down.

| Where are you starting? | First step                                                                                                        |
| ----------------------- | ----------------------------------------------------------------------------------------------------------------- |
| New installation        | [Set up a Controllino Maxi](#quick-start) or [choose another board](./GETTING_STARTED.md#other-starting-points)   |
| Existing installation   | [Change a button, group or timer](./GETTING_STARTED.md#change-a-switch) in the saved project                      |
| Just one component      | [Build firmware independently](#prefer-to-skip-the-wizard) or [choose an integration](#add-optional-integrations) |

**Core → Bridge → Node-RED** is the guided path. Stop at the first light, add MQTT when
you need it, or use the
[protocol and test vectors](https://github.com/labodj/lsh-protocol) to implement your
own device.

## Quick Start

You can build the firmware (the program that runs on the controller) before buying any
hardware. This example uses a Controllino Maxi.

1. Install [Python 3.11 or newer](https://www.python.org/downloads/) to run the setup
   tool and [PlatformIO](https://platformio.org/install) to build the firmware. The
   PlatformIO extension for VS Code works too.
   [Check your setup on Windows, macOS or Linux](./GETTING_STARTED.md#check-your-tools).
2. Save the setup tool
   [lsh-stack.pyz](https://github.com/labodj/labo-smart-home/releases/latest/download/lsh-stack.pyz)
   in an empty folder. For an immutable release you can
   [verify the launcher](./QUALITY_GATE.md#verify-a-download) before running it. Open a
   terminal there. In VS Code, open the folder and choose **Terminal → New Terminal**.
3. Start the guided setup with the command for your computer.

| System               | Command                             |
| -------------------- | ----------------------------------- |
| Linux or macOS       | `python3 lsh-stack.pyz new my-home` |
| Windows (PowerShell) | `py -3 lsh-stack.pyz new my-home`   |

For this example, press Enter to keep the defaults and confirm creation. For a real
board, check the pins against your wiring. Use `:back` to change an answer or `:quit` to
cancel before creating files.

| Step                 | Example                                                                             |
| -------------------- | ----------------------------------------------------------------------------------- |
| Controller           | `panel` on a Controllino Maxi                                                       |
| Relay                | `light` on R0                                                                       |
| Button               | `wall_button` on A0                                                                 |
| Short press          | Toggle `light`                                                                      |
| Add an ESP32 Bridge? | Leave at **no** for local operation. ESP32-S3 is the suggested board if you opt in. |

Confirm creation. Type `y` to compile now or press Enter to defer the build. If you
defer, you can still install the Core generator and prepare files. The last two lines
show how to enter the project and run its own launcher. Keep that copy. The terminal
prints the final wiring for each controller. After a manual change use `explain panel`
with your local key to see the current action.

Look for `my-home/.pio/build/core_panel/firmware.hex`. A build leaves the board
untouched. [Try the button on the controller](./GETTING_STARTED.md#test-the-core). You
can stop here. Keep `lsh_devices.toml` (your wiring and actions) and
`lsh_devices.lock.toml` (the IDs assigned to buttons and outputs) together.

**Coming back later?** Run `python3 lsh-stack.pyz` (Windows `py -3 lsh-stack.pyz`) in
the project folder. Review the recommended command and its targets before confirming. If
everything is current, the launcher exits without a prompt. Outside a project it starts
the wizard in a terminal. See [commands](./COMMANDS.md) and
[maintenance](./GETTING_STARTED.md#change-a-switch).

### Prefer to skip the wizard?

For a ready-made local example, append `--core` to the command above. Use `--bridge` to
include the ESP32 network adapter. For local development, `--annotated` includes
commented configuration options in the editable files.

Already use PlatformIO?
[Pick a standalone project](./GETTING_STARTED.md#other-starting-points) for Controllino
Maxi, Arduino Mega 2560, Uno, Nano or ESP32. Open the extracted folder and select
**Build**. Each project has its own `platformio.ini`.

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
  <a href="https://homieiot.github.io/"><img
    width="147" height="45" alt="Works with MQTT Homie" src="https://homieiot.github.io/img/works-with-homie.svg"></a>
</p>

- **Connect a controller.** [Add a Bridge](./GETTING_STARTED.md#add-a-bridge-later) to
  the existing project. The Core already has a serial port ready for it.
- **Link rooms in Node-RED.**
  [Import the first flow](./GETTING_STARTED.md#choose-one-orchestration-runtime) or
  update an existing LSH Logic node.
  [Try a long press across rooms](./examples/README.md#control-another-room).
- **Use npm directly.** The
  [Coordinator](https://www.npmjs.com/package/labo-smart-home-coordinator) offers the
  same routing as a service or library. Choose one coordinator for each installation.
- **See devices in Home Assistant.**
  [Discovery in Node-RED](./examples/README.md#see-your-lights-in-home-assistant) and
  the
  [Discovery npm package](https://www.npmjs.com/package/homie-home-assistant-discovery)
  also work with other Homie devices.
- **Build a Homie device.** Use the
  [Homie firmware library](https://github.com/labodj/homie-esp8266) independently of the
  LSH controller and Bridge.

<picture>
  <source media="(max-width: 640px)" srcset="./assets/how-it-works-mobile.svg">
  <img src="./assets/how-it-works.svg"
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
