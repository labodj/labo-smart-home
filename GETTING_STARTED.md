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
local `lsh-stack.pyz`. In shell examples replace `python` with the Python command that
works on your computer. From a source checkout you can
[build the same launcher](./QUALITY_GATE.md#build-a-launcher-from-source). For a project
you already have, go directly to [changing a switch](#change-a-switch).

### Check your tools

Download the
[launcher](https://github.com/labodj/labo-smart-home/releases/latest/download/lsh-stack.pyz)
into a new folder. Open a terminal in that folder. Pick one row and keep using the same
Python command throughout the guide.

| Computer | Where to type                                                        | Check for 3.11 or newer | Start the wizard                    |
| -------- | -------------------------------------------------------------------- | ----------------------- | ----------------------------------- |
| Windows  | Open the folder in File Explorer and choose **Open in Terminal**     | `py -3 --version`       | `py -3 lsh-stack.pyz new my-home`   |
| macOS    | Open Terminal in the folder, or use the VS Code terminal             | `python3 --version`     | `python3 lsh-stack.pyz new my-home` |
| Linux    | Open the folder in your file manager and choose **Open in Terminal** | `python3 --version`     | `python3 lsh-stack.pyz new my-home` |

If Python is missing or too old, install [Python](https://www.python.org/downloads/) or
use your Linux distribution's packages. Reopen the terminal and check again. For
[PlatformIO](https://platformio.org/install), the VS Code extension is enough. Wait for
installation to finish, open the project folder and choose **Terminal → New Terminal**.
The launcher looks for `platformio` or `pio`, the standard PlatformIO IDE installation
under `.platformio/penv` and finally the Python module. If a build reports an old
Python, check the interpreter used by PlatformIO as well.

### Choose the guided answers

1. Confirm the Controllino Maxi. Name your first controller `panel`, or choose a name
   like `kitchen`. You can add other controllers before choosing pins.
2. Enter relay `light` on `R0` and button `wall_button` on `A0`. Select the relay to
   toggle on a short press. Use your actual wiring for a physical installation.
3. Review the mapping. Type `:back` to revise or `:quit` to cancel.
4. Press Enter to stay local. To add a Bridge to every controller, type `y`. With
   several controllers, enter their names or the displayed numbers separated by commas,
   for example `1,3`. Only these need a Homie ID. Choose the
   [board and UART pins](./STACK_CONFIG.md#choose-an-esp32) for the Bridge. The
   suggested board is an ESP32-S3. The optional broker settings are for verification and
   updates. Provision each ESP32 separately.
5. Choose whether to include commented development options. Confirm creation. Build now
   or defer compilation. You can still prepare the files if PlatformIO can install the
   Core generator. Without it, the terminal shows the declared wiring. When it is
   installed, the generator resolves the actions. Check the final mapping against your
   wiring before any USB upload.
6. To resume, copy the folder and launcher commands printed at the end. The launcher
   proposes one local step for this project. Press Enter to decline. Use `commands` to
   see more choices. Edit the saved files to change an existing project.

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

[Download the two-relay Maxi project](https://github.com/labodj/lsh-core/releases/latest/download/lsh-core-maxi.zip)
to practice in a separate folder. Build once to create the ID lock. Change the button's
target from `ceiling` to `desk` and build again. To add a relay or a controller, follow
[one room](./examples/README.md#one-room) or
[two rooms](./examples/README.md#two-rooms).

### Change a group, timer or action

Work in the wiring file. Find the existing table first. Edit a key in place instead of
pasting a second copy of the table. The examples below assume the names in the
[Core cookbook](https://github.com/labodj/lsh-core/blob/main/docs/cookbook.md).

| Goal                              | Smallest edit                                                                                                                                         |
| --------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| Change a group everywhere         | Under `[devices.kitchen.groups]` edit `main_lights = ["ceiling", "worktop"]` once.                                                                    |
| Add a long press to a button      | Beside its `short` add `long = { after = "900ms", action = "off", targets = "main_lights" }`.                                                         |
| Change an existing threshold      | Edit just `after`. Remove it to inherit `long_click` from `[devices.kitchen.timing]`, then `[timing]`, then the 400 ms default.                       |
| Add a second hold action          | Use `super_long = { action = "all_off" }` for unprotected outputs. Keep the second threshold above the first. Its default is 1 s.                     |
| Change a scene                    | Edit the lists in `[devices.kitchen.scenes.cooking]`. Steps run in order, off, on, then toggle.                                                       |
| Change an indicator               | Use `when = { any = "main_lights" }`. The indicator follows changes to the group.                                                                     |
| Limit how long a relay stays on   | Set `auto_off = "45m"` for a light or `pulse = "300ms"` for a momentary output in its actuator table.                                                 |
| Change mutually exclusive outputs | Review the [interlock recipe](https://github.com/labodj/lsh-core/blob/main/docs/cookbook.md#motor-direction-interlock) and edit its `actuators` list. |

**Before uploading**, check the effects of the whole press. With only `short`, the
action fires on press after debounce. Adding a hold moves the short action to release.
Once a hold fires, the short action is skipped. A single continuous press can run
**both** `long` and `super_long`.

Use `python lsh-stack.pyz explain kitchen` to review the mapping and
`python lsh-stack.pyz status` to see which outputs changed. For local actions build only
the affected Core. Changing shared defaults can affect several controllers. For
[cross-room actions](./examples/README.md#control-another-room), update the coordinator
when its rules change. A change to the serial link or Bridge capacity can require new
firmware. Run `generate` before using updated integration files. If you're unsure after
adding a controller, run `setup`.

After a Core build, `status` compares the wiring and IDs of each controller with its own
HEX file. This works even after `generate` or a direct PlatformIO build. Changing only a
comment leaves the comparison unchanged. The two hashes live in the disposable
`.pio/build/` directory. Without them, the launcher can only use file dates and the
checks on generated headers. Rebuild after changing custom source code or your
toolchain.

### Keep the project usable

1. **Save the whole project folder**, including hidden files. Keep the original
   `lsh-stack.pyz`, `lsh_devices.toml` and `lsh_devices.lock.toml` together with
   `platformio.ini`, `src/`, `include/`, build scripts and custom profiles. Keep
   `lsh_stack.toml`, `core/`, `bridge/` and all `generated/` directories when present.
   Save `bridge/platformio.local.ini` with the board and both UART pins. Protect any
   local credentials. A light backup can omit `.pio/` and `.build_cache/` if the package
   downloads will still be available. See
   [copying one project](./STACK_CONFIG.md#generated-files) to work with just a Core or
   Bridge.
2. **Preserve the version information.** The hidden `.lsh-stack/` folder holds template
   metadata. After a successful setup, `build.txt` there records the launcher, Python,
   PlatformIO and available package versions. The note does not contain the tools
   themselves.
3. **Reopen a copy with the original tools.** Start with `python lsh-stack.pyz status`
   or build the saved environment directly in PlatformIO. A missing ID lock can change
   which device a command reaches. Restore it from the same backup before rebuilding.
   After moving or restoring a project, PlatformIO can clear its build cache. Run
   `python lsh-stack.pyz setup` once in the new folder to rebuild every binary before
   making individual changes. Check the board, keys and public IDs before uploading any
   firmware.
4. **Update only when you choose.** In a separate copy, compare
   `python lsh-stack.pyz templates diff` with the new launcher before using
   `templates apply`. Keep personal settings in `platformio.local.ini`. Use the
   [original wiring file](https://github.com/labodj/lsh-core/blob/main/docs/static-toml-config.md#reopen-a-project)
   for routine edits. Normal builds preserve comments. Skip automatic formatting if you
   want to keep your notes.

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

These commands and topics use the launcher's `panel`. With a standalone project, upload
from PlatformIO and replace `panel` in the topics with the controller's public `name`
(for example `kitchen` for the Maxi). Check the
[Bridge serial settings](https://github.com/labodj/lsh-bridge#first-build) first. The
button, relay and packed state below describe the single-relay launcher example.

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

### First Node-RED flow

1. Use [Node.js 24 for Node-RED](https://nodered.org/docs/faq/node-versions). In
   **Manage palette → Install** add `node-red-contrib-lsh-logic`.
2. For a **new flow**, use **Import** and select `generated/node-red-flow.json`. The tab
   starts disabled. Choose the broker in both MQTT nodes and check the
   [routing example](./examples/README.md#control-another-room) before enabling the tab
   and deploying. A Debug node on the Configuration output can show subscriptions.
3. To **update an existing LSH Logic node**, open that node, choose **Import Stack
   Config** and select `generated/lsh-stack-config.json`. Review the preview and choose
   **Apply import → Done → Deploy**. Leave the existing wiring in place.

### Standalone coordinator

If you use npm directly, follow the
[Coordinator](https://github.com/labodj/labo-smart-home-coordinator) command in
`generated/README.generated.md`. The `--stack generated/lsh-stack-config.json` option
includes topic and timing settings. Use a single coordinator for the same devices to
avoid duplicate replies.

## Other starting points

Use `new my-home --core` or `new my-home --bridge` for an editable Maxi example without
questions. To work entirely in PlatformIO, download the project for your board.

| Board                     | Project                                                                                                    | What to try                                           |
| ------------------------- | ---------------------------------------------------------------------------------------------------------- | ----------------------------------------------------- |
| Controllino Maxi          | [lsh-core-maxi.zip](https://github.com/labodj/lsh-core/releases/latest/download/lsh-core-maxi.zip)         | A0 toggles R0. Change the target to R1.               |
| Arduino Mega 2560         | [lsh-core-mega2560.zip](https://github.com/labodj/lsh-core/releases/latest/download/lsh-core-mega2560.zip) | Pin 2 toggles pin 4. Inspect the scene and interlock. |
| Arduino Uno               | [lsh-core-uno.zip](https://github.com/labodj/lsh-core/releases/latest/download/lsh-core-uno.zip)           | Pin 2 toggles pin 4. Pin 13 mirrors it.               |
| Arduino Nano (ATmega328P) | [lsh-core-nano.zip](https://github.com/labodj/lsh-core/releases/latest/download/lsh-core-nano.zip)         | Same local example with the Nano board profile.       |
| ESP32 Dev Module          | [lsh-bridge-esp32.zip](https://github.com/labodj/lsh-bridge/releases/latest/download/lsh-bridge-esp32.zip) | Build the network adapter for the Maxi example.       |

Extract the ZIP. Open the folder with `platformio.ini` and select **Build** or run
`platformio run` there. No checkout or launcher is needed. The first build downloads the
dependencies.

The ESP32 example expects a name up to seven characters and MessagePack at 250000 baud.
For the three generic AVR projects, allow enough room for the name, use JSON at 115200
baud and review the UART pins before connecting boards. See
[Bridge settings](https://github.com/labodj/lsh-bridge#first-build) and
[hardware notes](./HARDWARE_OVERVIEW.md).

The [reference profile](./REFERENCE_STACK.md) explains topics, recovery and network
clicks. The [stack reference](./STACK_CONFIG.md) covers overrides, firmware profiles and
local libraries.
