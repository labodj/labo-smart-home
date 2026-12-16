# Getting Started With LSH

[Start here](./README.md#quick-start) · [Commands](./COMMANDS.md) ·
[Examples](./examples/README.md) · [All guides](./DOCS.md)

A wall button and a relay can work locally on the controller. The ESP32 bridge makes
their state visible over MQTT. A coordinator is useful when a button should also control
something on another device.

## Build your first project

Follow the [Quick Start](./README.md#quick-start) with Python 3.11+ and PlatformIO Core.
Downloads need an internet connection. You can complete this part at your desk with the
boards unplugged. The rest of this guide assumes you are inside `my-home/` with its
local `lsh-stack.pyz`. On Windows, substitute `py` for `python` if needed. On macOS and
Linux use `python3` if necessary. From a source checkout you can
[build the same launcher](./QUALITY_GATE.md#build-a-launcher-from-source). For a project
you already have, go directly to [changing a switch](#change-a-switch).

### Choose the guided answers

1. Confirm the Controllino Maxi. Name your first controller `panel`, or choose a name
   like `kitchen`. You can add other controllers before choosing pins.
2. Enter relay `light` on `R0` and button `wall_button` on `A0`. Select the relay to
   toggle on a short press. Use your actual wiring for a physical installation.
3. Review the mapping. Type `:back` to revise or `:quit` to cancel.
4. Press Enter to stay local. To add a Bridge to every controller, type `y`. With
   several controllers, enter their names or the displayed numbers separated by commas,
   for example `1,3`. Only these need a Homie ID. Choose the
   [board and UART pins](./STACK_CONFIG.md#choose-an-esp32) for the Bridge. The optional
   broker settings are for verification and updates. Provision each ESP32 separately.
5. Confirm creation and accept the build, or run `python lsh-stack.pyz setup` later.

### Check the build

`setup` installs dependencies, generates headers, locks the assigned IDs and compiles
every selected controller. It never uploads. With the default key `panel`, look for the
following paths.

| Project                          | Wiring                  | Controller firmware                       |
| -------------------------------- | ----------------------- | ----------------------------------------- |
| Local Core or Bridge added later | `lsh_devices.toml`      | `.pio/build/core_panel/firmware.hex`      |
| Bridge selected at creation      | `core/lsh_devices.toml` | `core/.pio/build/core_panel/firmware.hex` |

If you chose a Bridge, also look for `bridge/.pio/build/bridge_release/firmware.bin` and
`generated/README.generated.md`. Correct the first PlatformIO error and rerun `setup` if
a build fails.

## Match the example to your wiring

Open the wiring file listed above. The relay `light` uses `R0` and `wall_button` uses
`A0` in the example. If your wiring differs, change the corresponding `pin`. Inspect the
result with `python lsh-stack.pyz explain panel`. Replace `panel` with a key from
`python lsh-stack.pyz core list`.

## Change a switch

1. **Find the button.** Open `lsh_devices.toml` and search for the button name or its
   pin, for example `pin = "A0"`. Look under `[devices.panel.buttons.wall_button]`.
2. **Choose the smallest change.** Keep the controller and button names and the ID lock.
   For
   [groups, scenes and timers](https://github.com/labodj/lsh-core/blob/main/docs/cookbook.md)
   review the other actions on the same button first.

   | What changed?                                    | Edit in the button table                                                             |
   | ------------------------------------------------ | ------------------------------------------------------------------------------------ |
   | The same button should operate a different relay | Replace `short = "light"` with `short = "desk"` if `desk` exists on this controller. |
   | Two buttons should swap lights                   | Exchange their `short` values. Leave their pins and long presses alone.              |
   | The input moved to a spare pin                   | Change `pin = "A0"` to the new input, for example `"A2"`, only if unused.            |

   To keep only a long press on the original button, use `short = false`. Each
   configured button needs at least one active action.

3. **Build the same Core.** Open the folder containing its `platformio.ini` in
   PlatformIO. Select the matching environment, for example `core_panel`, and choose
   **Build**. The pre-build script refreshes the headers. You can also run
   `python lsh-stack.pyz core build panel` from the installation folder. A local
   reassignment works without changing Bridge firmware, Node-RED or broker settings.

[Try the complete two-relay example](https://github.com/labodj/lsh-core/tree/main/examples/one-button)
if you want to practice on a copy. To add a relay or a controller, follow
[one room](./examples/README.md#one-room) or
[two rooms](./examples/README.md#two-rooms). After changing controller lists, capacity
or network actions, run `setup` and check the generated instructions for other affected
components.

### Keep the project usable

Back up the project folder including the wiring, `lsh_devices.lock.toml`,
`platformio.ini`, source files, local overrides, the hidden `.lsh-stack/` folder and any
launcher. In expanded installations keep `lsh_stack.toml` too. The lock keeps the public
IDs stable. Never paste IDs from another installation. To keep a backup small, omit
`.pio/` and `.build_cache/` from each project if you can download the dependencies
again. Keep `generated/` to build the same environments directly in PlatformIO.

When returning to an older installation, work on a copy. Build it once with its existing
tools. Keep hand-written C++ projects with their original settings. Open the
[existing wiring file](https://github.com/labodj/lsh-core/blob/main/docs/static-toml-config.md#reopen-a-project)
and edit it directly. Running `new` is only for starting a project. Before a template
upgrade review `python lsh-stack.pyz templates diff`. Keep custom build settings in
`platformio.local.ini` beside the relevant `platformio.ini`.

Already using the
[independent Core example](https://github.com/labodj/lsh-core/tree/main/examples/one-button)?
Build it once, copy the launcher beside `lsh_devices.toml`, and run
`python lsh-stack.pyz core list`. You should see `kitchen_release`, the same name as in
PlatformIO. You can now preview `python lsh-stack.pyz bridge add --dry-run`. The
launcher leaves the Core project files in your hands.
[How existing profiles are matched](./STACK_CONFIG.md#existing-core-projects).

## Test the Core

Check [hardware and wiring](./HARDWARE_OVERVIEW.md) and identify one controller with
`platformio device list`. Replace `PORT` with its actual USB port and `panel` with its
key. Preview first. The second command writes the firmware.

```bash
python lsh-stack.pyz core --dry-run upload panel --port PORT
python lsh-stack.pyz core upload panel --port PORT
```

With the example wiring, a short press toggles the relay. Test again with the Bridge
disconnected. This is a complete installation. The configured Bridge serial port remains
in use even without the ESP32.

## Add a Bridge later

After a successful local setup, run the following in the same folder.

```bash
python lsh-stack.pyz bridge add --dry-run
python lsh-stack.pyz bridge add
python lsh-stack.pyz setup
```

The preview checks compatibility and file conflicts. The second command adds the Bridge
project and `lsh_stack.toml` alongside the existing Core. Before `setup` check the
[board and pins](./STACK_CONFIG.md#choose-an-esp32). Keep the original TOML and ID lock
in place. Resolve any reported conflict before retrying. Repeating `bridge add` on an
expanded project leaves it unchanged.

**Connecting only one controller?** Start with `bridge add kitchen --dry-run`, then
`bridge add kitchen` and `setup`. Other Core projects remain local. Use
`bridge add hall` when the next ESP32 is ready. To review or reduce the selection, edit
[the Bridge list](./STACK_CONFIG.md#choose-which-controllers-connect).

The controller key identifies its wiring and locked IDs. If a local name such as
`piano_1` needs a Homie ID, set `name = "piano-1"` under `[devices.piano_1]` and keep
the key. Use 1–32 lowercase letters, digits or hyphens. The guided setup asks for this
ID only if needed. Rebuild before connecting the Bridge because the name travels over
the serial link.

## Connect one controller and bridge

1. [Test the Core](#test-the-core) first. Check the
   [UART levels](./HARDWARE_OVERVIEW.md#controller-to-bridge-interface) before
   connecting the Controllino and ESP32.
2. Identify the ESP32's own port. To flash just this Bridge, run
   `python lsh-stack.pyz bridge upload panel --port PORT` with its port and key.
3. On first boot, connect to the bridge's `LaboSmartHome-<hardware ID>` Wi-Fi network
   and open `http://192.168.123.1/`. Enter the installation Wi-Fi and MQTT broker
   settings. Set **Device ID** to the controller's public name, `panel` in the starter.
   Save and reconnect your computer to its usual Wi-Fi.
   [Homie configuration portal](https://github.com/labodj/homie-esp8266/blob/develop/docs/advanced-usage/ui-bundle.md).
4. Subscribe to the topics below. With the starter, press `wall_button` once. The
   controller toggles relay `light` locally. With only that relay configured, a decoded
   state payload with `s: [1]` shows it on and `s: [0]` shows it off. The Homie root is
   `homie/` and the composer's `mqtt.homie_base_path` is `homie/5/`.

| What to observe                        | Expected evidence                                                                                                  |
| -------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `homie/5/panel/$state`                 | A fresh `ready` transition indicates that the bridge has completed Homie startup.                                  |
| `LSH/panel/bridge`                     | A live service ping reply reports `controller_connected=true` and `runtime_synchronized=true`.                     |
| `LSH/panel/conf` and `LSH/panel/state` | The announced topology and packed state agree. Retained snapshots can be read even when the controller is offline. |

With the built-in broker configuration and uv, run
`python lsh-stack.pyz bridge verify panel`. Look for an online bridge, connected
controller, synchronization and matching Homie states. This sends a service ping without
switching a relay.

For a manual check, follow
[Send a service ping](./TROUBLESHOOTING.md#send-a-service-ping). If only the bridge is
reachable, check the UART path, baud and serial codec at both ends. With MQTT MsgPack,
configure your viewer to decode binary payloads. See
[the one-minute triage](./TROUBLESHOOTING.md#first-60-second-triage). Once USB
provisioning and the live checks pass, use
[Bridge Uploads](./STACK_CONFIG.md#bridge-uploads) for subsequent OTA updates.

## Choose one orchestration runtime

Only distributed actions need this step. For Home Assistant, choose a
[Discovery integration](./examples/README.md#see-your-lights-in-home-assistant)
independently. To see the distributed action first, try
[the offline demo](./README.md#try-it-without-hardware).

- **Headless service.** Use the
  [Coordinator](https://github.com/labodj/labo-smart-home-coordinator) with the command
  in `generated/README.generated.md`. The `--stack generated/lsh-stack-config.json`
  option includes topic and timing settings.
- **Node-RED.** Install `node-red-contrib-lsh-logic`. For a new flow, import
  `generated/node-red-flow.json`, select your broker in both MQTT nodes and review the
  disabled tab before enabling it. For an existing LSH Logic node, import
  `generated/lsh-stack-config.json` inside its editor and review the preview. Deploy
  once. A Debug node on the Configuration output can show the subscriptions.

## Other starting points

Use `new my-home --core` or `new my-home --bridge` for an editable example without
questions. To work entirely in PlatformIO, start with the
[controller example](https://github.com/labodj/lsh-core/tree/main/examples/multi-device-project)
and
[bridge example](https://github.com/labodj/lsh-bridge/tree/main/examples/basic-homie-bridge).
The [reference profile](./REFERENCE_STACK.md) explains topics, recovery and network
clicks. The [stack reference](./STACK_CONFIG.md) covers daily operations, override
files, advanced firmware profiles and local libraries.
