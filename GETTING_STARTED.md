# Getting Started With LSH

A wall button and a relay can work locally on the controller. The ESP32 bridge makes
their state visible over MQTT. A coordinator is useful when a button should also control
something on another device.

## Build your first project

Follow the [Quick Start](./README.md#quick-start) with Python 3.11+ and PlatformIO Core.
Downloads need an internet connection. You can complete this part at your desk with the
boards unplugged. The rest of this guide assumes you are inside `my-lsh-installation/`
with its local `lsh-stack.pyz`. On Windows, substitute `py` for `python` if needed. From
a source checkout you can use the absolute path to `lsh-stack.py` instead; an installed
package provides the `lsh-stack` command.

After `new`, `status` lists the two source TOMLs and may say that generated files are
incomplete. Its next action is `setup`. Setup installs the core generator, generates and
validates the installation, then builds the selected controllers and each bridge profile
assigned to them. With the default device `panel`, look for:

| Artifact                                  | Location                                         |
| ----------------------------------------- | ------------------------------------------------ |
| Controller firmware                       | `core/.pio/build/core_panel/firmware.hex`        |
| Bridge firmware                           | `bridge/.pio/build/bridge_littlefs/firmware.bin` |
| Deployment instructions for these devices | `generated/README.generated.md`                  |

Find the requested `labodj/lsh-core` version in your project’s `core/platformio.ini`.
PlatformIO can also use the installation managed by VS Code. If a build fails, correct
the first reported error and rerun `python lsh-stack.pyz setup`.

## Match the example to your wiring

Edit `core/lsh_devices.toml` for pins, names and local button actions. Edit
`lsh_stack.toml` for MQTT settings, bridge profiles and cross-device actions. For
example, in the default starter, change the existing relay's pin from `R0` to `R1`
**only if the relay on your bench is wired to R1**. Its name stays `light`, so the
button still targets it:

```toml
[devices.panel.actuators.light]
id = 1
pin = "R1"

[devices.panel.buttons.wall_button]
id = 1
pin = "A0"
short = "light"
```

The normal starter already has these tables. If you used `new --interactive`, it created
the named controllers with empty I/O lists. Add the tables under your own device name. A
broker entered in the wizard configures the **OTA updater**. Provision the ESP32's own
Wi-Fi and MQTT connection when setting up the physical bridge.

Run `python lsh-stack.pyz setup` again after editing. Use
`python lsh-stack.pyz explain panel` for the generated device summary and
`core/lsh_devices.toml` for its pin assignments. Keep hand edits outside `generated/`.

## Connect one controller and bridge

1. Check the board, pin assignments and UART levels against the
   [hardware overview](./HARDWARE_OVERVIEW.md#controller-to-bridge-interface). The
   reference pair uses a Controllino Maxi and an ESP32 DevKit.
2. From the installation root, run `platformio device list` before and after connecting
   one board. Replace `PORT` below with its port (for example `COM3` on Windows). Run
   only the matching command. Repeat for the other board. Use your device key in place
   of `panel` if you renamed it. Each upload should finish with `SUCCESS`.

   ```bash
   python lsh-stack.pyz core upload panel --port PORT
   python lsh-stack.pyz bridge upload panel --port PORT
   ```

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

To get a fresh reply, follow
[Send a service ping](./TROUBLESHOOTING.md#send-a-service-ping). If only the bridge is
reachable, check the UART path, baud and serial codec at both ends. With MQTT MsgPack,
configure your viewer to decode binary payloads. See
[the one-minute triage](./TROUBLESHOOTING.md#first-60-second-triage). Once USB
provisioning and the live checks pass, use
[Bridge Uploads](./STACK_CONFIG.md#bridge-uploads) for subsequent OTA updates.

## Choose one orchestration runtime

- **Headless service.** Use the coordinator command from `generated/README.generated.md`
  with `generated/system-config.json` and your broker settings. Verify the configured
  device appears in the coordinator's diagnostics.
  [Coordinator guide](https://github.com/labodj/labo-smart-home-coordinator)
- **Node-RED.** Install `node-red-contrib-lsh-logic` and import
  `generated/node-red-flow.json`. Select your broker in both MQTT nodes, review the
  initially disabled tab, enable it and deploy. Use a Debug node on the Configuration
  output to inspect the subscriptions. Follow `generated/node-red-setup.md`. Run one
  coordinator for this set of devices.

## Other starting points

For a controller on its own, use `new-core`. For hand-maintained projects, use the
[controller example](https://github.com/labodj/lsh-core/tree/main/examples/multi-device-project)
and
[bridge example](https://github.com/labodj/lsh-bridge/tree/main/examples/basic-homie-bridge).
The [reference profile](./REFERENCE_STACK.md) explains topics, recovery and network
clicks. The [stack reference](./STACK_CONFIG.md) covers daily operations, override
files, advanced firmware profiles and migration of existing installations.
