# Labo Smart Home

**Your wired home automation keeps working, even when the network doesn't.**

Physical buttons, local control and open integrations. Build your own home automation
system with Arduino-compatible controllers and ESP32 bridges.

**[Try the demo](#try-it-without-hardware) · [Build your first system](#quick-start) ·
[Command reference](./COMMANDS.md)**

[![Inside the reference panel, with the Controllino Maxi and its ESP32 bridge](./assets/photos/current-panel-preview.jpg)](./assets/photos/current-panel-overview.jpg)

![Local buttons drive relays through the controller. An ESP32 connects it to MQTT for optional room automation and Home Assistant.](./assets/how-it-works.svg)

## What can I build?

Press a wall button and a wired controller switches a light. That path works without
Wi-Fi, a server or an app. Add an ESP32 to see the light on your phone, or make a long
press turn off lights in another room.

The bridge sends updates through an MQTT broker, a service that passes messages between
devices and apps. You can try the basic idea before choosing any hardware.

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

Use Python 3.11+ and
[PlatformIO Core](https://docs.platformio.org/en/latest/core/installation/). No boards
or MQTT broker are needed to compile. The launcher installs the firmware libraries for
you.

Download
[lsh-stack.pyz](https://github.com/labodj/labo-smart-home/releases/latest/download/lsh-stack.pyz)
into an empty folder. Check `python lsh-stack.pyz new --help` for `--guided`. If the
release predates this guide, build the matching launcher from the unpacked project ZIP
instead. Run this in the folder containing `src/`.

```bash
python -m zipapp src -m lsh_stack_config.cli:entrypoint -o lsh-stack.pyz
```

From the folder with the launcher, start the guided setup.

```bash
python lsh-stack.pyz new my-home --guided
```

For a desk exercise, accept `panel` and try the example below. For real boards, use your
own pin assignments. Type `:back` to change an answer or `:quit` to cancel before
creation.

```text
[3/6] panel — relay name: light
Pin (R0 to R9): R0
Add another relay? [y/N]: n
[4/6] panel — button name: wall_button
Pin (A0 to A9): A0
Short press toggles which relay? 1. light (R0)
Select [1]: 1
```

Skip network setup for now. Review the mapping, confirm creation and choose **yes** to
build. Downloads may take a few minutes. The launcher never flashes a board during
setup.

```bash
cd my-home
python lsh-stack.pyz status
```

If you skipped compilation, run `python lsh-stack.pyz setup` here. Expect a controller
`firmware.hex` and a bridge `firmware.bin`. Open `generated/README.generated.md` for
their exact paths.

- Edit `core/lsh_devices.toml` for physical pins and local actions.
- Edit `lsh_stack.toml` for shared settings and actions across rooms.
- Run `setup` after changes. Keep your edits outside `generated/`.

Ready for hardware?
[Connect and check one pair](./GETTING_STARTED.md#connect-one-controller-and-bridge).
Returning later? Run `python lsh-stack.pyz commands` for examples using your device
names.

## What do I need?

| Goal                          | Requirements                                                     |
| ----------------------------- | ---------------------------------------------------------------- |
| Simulate a press              | Node.js LTS and npm                                              |
| Build firmware                | Python, PlatformIO Core and internet access for downloads        |
| Switch a relay locally        | Controllino Maxi, compatible power supply and wired button       |
| Connect a room to the network | ESP32 DevKit, compatible serial interface, Wi-Fi and MQTT broker |

Check [power, signal levels and wiring](./HARDWARE_OVERVIEW.md) before connecting the
boards. The [reference installation](./assets/photos/current-panel-overview.jpg) uses
six controller and bridge pairs.

## Try a real automation

Start with [one button and one light](./examples/README.md#one-button-one-light). Add a
second switch in the same room, then a second controller. Give the entrance button two
jobs. A tap toggles the hallway light. A long press reaches
[another room](./examples/README.md#control-another-room).

## Add optional integrations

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
