# Stack configuration

[Change a switch](./GETTING_STARTED.md#change-a-switch) · [Commands](./COMMANDS.md) ·
[Worked examples](./examples/README.md)

**Only using a Core?** Edit `lsh_devices.toml`, keep `lsh_devices.lock.toml` and build
the controller in PlatformIO. A local project needs no stack file or broker.
[Add a Bridge](./GETTING_STARTED.md#add-a-bridge-later) when you need MQTT.

For an expanded installation, run `python lsh-stack.pyz check` after editing, `setup` to
regenerate and build, or `generate` to refresh files alone. Start with the two TOML
files the launcher created. Paths are relative to `lsh_stack.toml`. Use
[the stack schema](./schemas/lsh_stack.schema.json) in a TOML editor.

| To change…                                          | Edit                                                                                                                  |
| --------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| Relays, buttons, actions, timers or serial protocol | [Core wiring file](https://github.com/labodj/lsh-core/blob/main/docs/static-toml-config.md)                           |
| The controller file path                            | `[core]` in `lsh_stack.toml`. Use `devices = "core/lsh_devices.toml"` or `"lsh_devices.toml"` when expanded in place. |
| Board, UART pins and connected controllers          | `[bridge]`                                                                                                            |
| Network topics and payloads                         | `[mqtt]`                                                                                                              |
| Distributed actions                                 | `[[network_clicks]]`, `[coordinator]` and optionally `[node_red]`                                                     |
| Access to live devices for checks or OTA            | `[broker]`                                                                                                            |
| Local build options                                 | `platformio.local.ini` beside the relevant `platformio.ini`                                                           |

Start each TOML file with `schema_version = 3`. Add keys to the existing table. In TOML
a second header for the same table is an error.

## Choose which controllers connect

Run `bridge add kitchen` to connect one controller. The launcher writes
`selected_devices = ["kitchen"]` in `[bridge]`. All Cores remain buildable. Only
selected controllers contribute to Bridge capacity, MQTT names and network rules. Use
wiring keys here, even when public device names differ. Add `hall` later with
`bridge add hall`. Use `--dry-run` to preview. Edit multi-line lists by hand to preserve
comments.

Omit `bridge.selected_devices` to include all controllers, including future ones. An
empty list is invalid. The optional `core.selected_devices` filter limits the entire
project. Every bridged controller must be in that set.

Use the local key for every launcher command, including USB and OTA. For example, if
`[devices.quadro]` has `name = "cucina"`, use `explain quadro` and
`ota quadro --dry-run`. Both show the public Homie ID `cucina`. Preserve the ID lock and
use that same public ID when provisioning the ESP32.

## Choose an ESP32

In the wizard type a PlatformIO board ID, or try `?s3` to search boards in installed
platforms. The search is optional. You can paste an ID directly. In an existing project
edit the same three values under `[bridge]`.

```toml
[bridge]
board = "esp32dev"
rx_pin = 16
tx_pin = 17
```

These are the example board's Arduino pin numbers **on the ESP32**. Check your module's
pinout and [serial interface](./HARDWARE_OVERVIEW.md#controller-to-bridge-interface).
Other boards require both pins. Choose two distinct pins available on your module, with
TX capable of output. A successful build cannot check your PCB, flash, PSRAM or other
peripherals sharing those pins.

Use a Wi-Fi board supported by the selected Arduino platform. The starter pins
pioarduino 61.04.00. The Bridge picks an available high-performance UART. The standalone
[Bridge example](https://github.com/labodj/lsh-bridge/tree/main/examples/basic-homie-bridge)
also works without the launcher.

## Serial settings

All controllers using one Bridge firmware must agree on baud rate, codec, ping interval
and connection timeout. Configure those four in the Core TOML. The timeout must exceed
the ping interval and fit in 65535 ms.

Each end controls its own receiver and retries. For example, these optional values go in
the existing `[bridge]` table. Leave them out to use the firmware defaults.

```toml
max_rx_bytes_per_loop = 64
msgpack_frame_idle_timeout = "5ms"
bootstrap_request_interval = "500ms"
```

The receive budget defaults to the Bridge buffer or frame size. The idle limit is the
maximum gap inside an incomplete MsgPack frame. The first synchronization request is
immediate. The Bridge repeats it every 500 ms by default. Core retry timing is separate.
Both Bridge durations accept 1 to 2,147,483,647 ms with a unit. This leaves enough time
to detect expiration even when the 32-bit clock wraps between loop iterations.

## MQTT and Homie 5

The defaults are `codec = "json"`, `lsh_base_path = "LSH/"`,
`service_topic = "LSH/Node-RED/SRV"` and `homie_base_path = "homie/5/"`. The serial
codec comes from the Core. You can use MQTT MessagePack with `codec = "msgpack"`. Keep
the broker's payloads binary in that case.

Use one lowercase Homie domain made of letters, digits or hyphens, followed by `/5/`.
Provision the same root on each Bridge, for example `homie/`. Use concrete topics, give
service commands and external actors distinct paths, and keep the trailing slash on
bases only. Device names and suffixes count toward the topic buffer in UTF-8 bytes.

## Network clicks

[Connect two rooms](./examples/README.md#control-another-room) for a complete example.
On the Core button define a `long` or `super_long` action with `network = true` and the
fallback you want when the network is unavailable. In `lsh_stack.toml` use the same
local key, button and gesture. Write one rule per gesture. `type` must be `"long"` or
`"super_long"`. A dot in the key is allowed. The final dot separates the button name.

```toml
[[network_clicks]]
source = "hall.entrance"
type = "long"
actors = [{ device = "panel", actuators = ["light"] }]
other_actors = ["desk_lamp"]
```

Every LSH actor needs a local `device` key and `actuators`. Use a non-empty list of
unique relay names or locked IDs. `actuators = "all"` includes **every** relay on that
device, even those protected from the local `all_off` action. For external targets
alone, omit `actors`. Omit `other_actors` when all targets are on LSH. For an external
lamp your flow or adapter routes the boolean command and supplies its state. The default
Node-RED key is `global.other_devices.desk_lamp.state`. The generated guide lists your
actual keys. Choose simple IDs such as `living_room`. Use ASCII letters, digits and
underscores. Hyphens are also allowed after the first character. The names
`constructor`, `prototype` and `__proto__` are reserved.

## Coordinator and Node-RED

Use one coordinator for each group of controllers. Supply broker credentials in that
service or in the MQTT nodes.
[Choose a runtime](./GETTING_STARTED.md#choose-one-orchestration-runtime).

- In `[coordinator]` set `other_devices_prefix`, `other_actors_topic` or the timers
  `click_timeout`, `click_cleanup_interval`, `watchdog_interval`,
  `interrogate_threshold`, `ping_timeout` and `initial_state_timeout`. Use a positive
  integer with a unit such as `"250ms"`, `"2s"`, `"1m"` or `"1h"`. Write `"1500ms"` for
  1.5 seconds. Scheduled timers must fit 1 to 2,147,483,647 ms. Startup includes the
  BOOT delay of 500 ms, the initial state timeout and the ping timeout.
- In `[node_red]` choose `none`, `flow` or `global` for `expose_state_context`,
  `expose_config_context` and `export_topics`. Give active exports distinct keys in each
  context via `expose_state_key`, `expose_config_key` and `export_topics_key`. Use
  `flow` or `global` for `other_actors_context`. A prefix or context key can combine
  simple IDs with dots. Use siblings such as `lsh.state` and `lsh.config`. Writing `lsh`
  would replace both values. Keep exports clear of each configured external actor's
  branch, including its state and optional metadata.

## Generated files

Treat `generated/` as build output. `check --generated` verifies it without writing.
Regeneration lists created, updated and retired outputs and leaves unchanged files
alone.

- `README.generated.md` shows firmware paths and setup steps for your devices.
- `lsh-stack-config.json` uses `lsh-stack-config/v3`. Import it into an existing LSH
  Logic node, or pass it to the Coordinator with `--stack`. It includes `controllers`
  with their topics, shared `bridge` settings, `coordinator.systemConfig`,
  `coordinator.options` and `nodeRed.lshLogic` context settings. Clients derive
  subscriptions from the options and device names.
- `node-red-flow.json` is a complete disabled tab for new flows. Select the broker in
  both MQTT nodes before enabling it.
- PlatformIO reads the INI fragments and scripts directly. Configuring a broker also
  produces local OTA and verification helpers. Keep those files private.

## Bridge uploads

The first upload is by USB. Use `bridge upload panel --port PORT` with the actual port.
To remember it, add `usb_port = "COM4"` under `[bridge.devices.panel]` or use
`usb_port_template` in `[bridge]` with a `{device}` placeholder. For verification,
diagnostics and later OTA, install [uv](https://docs.astral.sh/uv/) and optionally
configure the launcher client.

```toml
[broker]
host = "broker.example.org"
port = 1883
username_env = "LSH_USER"
password_env = "LSH_PASSWORD"
timeout = "30s"
```

The optional OTA timeout must be a whole number of seconds. Use a hostname or IP address
and a separate port. Omit authentication fields for an anonymous test broker. Set the
named environment variables where you run the tools. A fixed `username` can replace
`username_env`. For TLS configure `tls_cacert` and, for client authentication,
`tls_certfile` and `tls_keyfile`. These paths are relative to the stack file. Regenerate
after edits.

Use `python lsh-stack.pyz ota panel --dry-run` to preview. A live upload restarts that
Bridge. See [upload and verification commands](./COMMANDS.md#check-live-devices).

## Existing Core projects

If you already maintain `platformio.ini`, keep one environment per device and build
type. Give it a literal `custom_lsh_device = kitchen`. It can inherit that key,
`custom_lsh_config` (default `lsh_devices.toml`) and `build_type` (default `release`)
from another section. Leave the build hook in place. Profiles covering only some
controllers remain available in PlatformIO. Omit `platformio.core_profiles` to use the
detected environments.

## Persistent overrides

Keep personal settings beside the relevant `platformio.ini` in `platformio.local.ini`.
The starter includes `platformio.local*.ini`. To change monitor speed for the Bridge,
for example, put `monitor_speed = 115200` under `[env]` in this file. Match the baud
rate of your firmware.

Back up this file alongside your project. Only `platformio.local.lsh.ini` belongs to
`dev local`. Keep custom `extra_scripts` on the base section that owns them so that the
generated environments can run both your scripts and the LSH hooks.

The launcher generates one Core environment per key and profile, such as `core_panel`,
and a shared Bridge image per profile, such as `bridge_release`. Set `core_project` or
`bridge_project` under `[platformio]` for custom paths. To replace the default profiles,
list the desired ones and their existing INI base sections. Each list replaces the
defaults for that component.

```toml
[[platformio.bridge_profiles]]
name = "workshop"
extends = "lsh_bridge_release"
default = true
ota = false

[bridge.devices.panel]
profiles = ["workshop"]
```

The first allowed profile is used for that Bridge by default. For Core profiles use
`[[platformio.core_profiles]]` with `name`, `extends` and `default`. For boards with
different wiring, omit the shared `board`, `rx_pin` and `tx_pin` and supply the board
and both serial pin defines in each base section.

For a custom pair, use base sections with the same prefix, for example
`[workshop_release]` and `[workshop_debug]`. Reference those names in `extends` on the
two profiles. `bridge build --debug` selects the matching debug section when the choice
is unique. For other names use `--profile NAME`. Set `ota = false` on a local debug
profile. Device-specific `profiles` lists still apply to targeted commands.

## Advanced compiler settings

Keep timing and features in the Core TOML. The largest connected Core determines the
shared Bridge capacity. To reserve extra room, use e.g. `CONFIG_MAX_ACTUATORS = "24U"`
in `[bridge.defines]`. Use `build_flags = ["-Wall"]` in `[bridge]` for extra flags.
Managed protocol, topic and capacity settings are checked separately. For custom Core
build hooks use `platformio.core_extra_script`. Choose alternate toolchains or scripts
in your PlatformIO base section.

## Local libraries

Keep projects and checkouts alongside each other or pass `--repositories-root` to
[dev local](./COMMANDS.md#work-with-local-libraries). The directory should contain the
requested `lsh-core`, `lsh-bridge` or `homie-esp8266` folders. A Core-only project needs
just `lsh-core`. The launcher writes `platformio.local.lsh.ini` in each selected
project. PlatformIO reads the links on subsequent builds, including IDE builds. Keep the
checkout available.

Run `dev status` to review the selection and `dev release` to use the versions in
`platformio.ini` again. Both switches build unless you pass `--no-build`. Projects with
hand-written library links, personal `lib_deps` overrides or a separate Core generator
selection should manage those settings explicitly. A generator selected through
`core.tool` or `LSH_CORE_TOOL` must belong to a versioned Core checkout matching the
project's pinned dependency. Keep the checkout's `library.json` beside `tools/`.

## Updating an installation

Keep the original launcher and
[back up the folder](./GETTING_STARTED.md#keep-the-project-usable) including
`.lsh-stack/templates.json`. Run `setup` once in the new folder with the saved launcher.
PlatformIO may clear its build cache when the path changes. If you want to update,
replace the launcher **on a copy**, read `templates diff` and only then run
`templates apply`. Only build files matching their recorded originals are eligible.
Backups go under `.lsh-stack/backups/`. Custom or unknown files stay in place for manual
review. Keep your TOML files, ID lock and local overrides. Run `setup` and
`check --generated` afterwards.
