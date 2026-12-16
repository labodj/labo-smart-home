# Hardware Overview

[Start here](./README.md#quick-start) · [Commands](./COMMANDS.md) ·
[Examples](./examples/README.md) · [All guides](./DOCS.md)

For the [local example](./GETTING_STARTED.md#test-the-core), the Core runs on one
Controllino Maxi with a button and relay. It needs no ESP32, broker or server.

This page describes a larger installation with six controllers, each paired with an
ESP32 Bridge. Refer to the official hardware documentation and local electrical
regulations for wiring. Have a qualified professional review the installation.

## Installation Pattern

Each controller has one **ESP32 Bridge**. The **Controllino Maxi** reads inputs
and switches relays locally. The Bridge shares their state over Wi-Fi.

| Connection       | In this installation                                                            |
| ---------------- | ------------------------------------------------------------------------------- |
| Controller power | A 12 V or 24 V DC supply feeds the Controllino Maxi.                            |
| Bridge power     | A buck converter provides 5 V from the same supply to the ESP32 board.          |
| Serial data      | A logic level shifter connects the 5 V controller UART to the 3.3 V ESP32 UART. |
| Common ground    | The controller, converter, level shifter and ESP32 share a ground reference.    |

## Representative Hardware Stack

The first prototypes used jumper wires between the controller and the Bridge.
The installed units use connectors. Compare the
[early panel](./assets/photos/early-build-panel-progress.webp),
[cable bundle](./assets/photos/early-build-cable-bundle.webp) and
[controller close-up](./assets/photos/early-build-controllino-closeup.webp) with the
finished installation below.

## Current Panel Snapshot

The controller and Bridge share the same enclosure. Short external USB leads
allow access to the Bridge for firmware updates without opening the panel.
Select the photo for a closer look.

[![Controllino Maxi and ESP32 Bridge mounted in the panel](./assets/photos/current-panel-preview.webp)](./assets/photos/current-panel-overview.webp)

## Power Topology

The panel uses one DC supply and a separate regulated rail for the ESP32 board.
The board's supply voltage and its UART logic level are different. Confirm both
and check the UART pinout for your board variant before wiring.

## Controller-to-Bridge Interface

The ESP32 bridge is connected to the **front serial / TTL interface** of the
Controllino.

Because the controller and bridge sides do not operate at the same logic level, the UART
path is routed through a **3.3 V to 5 V logic level shifter**.

Practical notes:

- The level shifter sits between the Controllino TTL pins and the ESP32 UART pins.
- The bridge and controller share a common reference ground.
- Current hardware revisions use connector-based wiring rather than temporary jumper-pin
  style connections.

## Panel Serviceability

In the current build, the ESP32 boards live inside the panel, but firmware maintenance
is still practical.

- USB extension cables are routed out of the panel.
- This allows flashing or recovering the bridge firmware without reworking the internal
  wiring.
- The goal is to keep routine bridge maintenance possible even after the panel is closed
  and in regular use.

## Field I/O Model

The Controllino side drives and reads the field wiring.

- Loads can be switched at **12 V / 24 V / 115 V / 230 V**, within the limits documented
  by the official Controllino datasheet and the rest of the installation.
- Wall buttons are powered from the controller power supply, so they stay on the
  low-voltage side of the installation, typically **12 VDC or 24 VDC**.
- Indicator lights are also driven at the controller supply voltage.
- Standard button indicator LEDs do not present special integration issues in this
  setup.

This separation was an important design choice: user-facing button circuits stay at low
voltage, while the controller still manages higher-voltage loads where appropriate.

## Controller and Network Responsibilities

The physical design mirrors the software boundary.

- The **Controllino** remains responsible for the real inputs, relays, indicators, and
  local click behavior.
- The **ESP32 bridge** is responsible for serial transport, Wi-Fi connectivity, MQTT
  exposure, and Homie integration.
- The central **coordinator** manages distributed behavior across panels. It can run as
  a headless service through `labo-smart-home-coordinator` or inside Node-RED with
  `node-red-contrib-lsh-logic`, but it does not replace the controller-side local model.

This matters operationally: local device behavior should remain coherent even when
Wi-Fi, MQTT, or the central logic node are unavailable. The network augments the
installation; it does not define the basic electrical behavior of the panel.

## Why This Hardware Layout

This hardware layout came from practical constraints rather than an idealized bus
architecture.

- The house was renovated incrementally.
- The controllers were distributed across multiple electrical panels.
- A single wired field bus between all panels was not practical in this installation.
- A local Wi-Fi bridge in each panel was the most realistic path to connect the
  distributed controller fleet.

That decision pushed the software architecture toward:

- compact serial payloads between controller and bridge
- MQTT as the transport layer between bridges and the central coordinator
- Homie as the device model exposed by the bridge
- stronger validation and test coverage in the higher-level orchestration logic

For the software map and repository links, use [DOCS.md](./DOCS.md).
