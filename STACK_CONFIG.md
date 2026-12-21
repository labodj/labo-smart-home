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
| ESP32 board and UART pins                           | `[hardware]` in `bridge/platformio.local.ini`                                                                         |
| Connected controllers and shared Bridge options     | `[bridge]` in `lsh_stack.toml`                                                                                        |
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

The wizard suggests an ESP32-S3. Press Enter to accept it, type another PlatformIO board
ID or try `?s3` to search installed platforms. For an existing installation edit
`bridge/platformio.local.ini` beside the Bridge's `platformio.ini`. Use an unquoted
board ID and two distinct decimal pin numbers.

```ini
[hardware]
board = esp32-s3-devkitc1-n16r2
rx_pin = 16
tx_pin = 17
```

Rebuild the Bridge directly in PlatformIO. Both release and debug read these values on
each build. These are Arduino pin numbers **on the ESP32**. Check your module's pinout
and [serial interface](./HARDWARE_OVERVIEW.md#controller-to-bridge-interface). Other
boards require both pins. Choose two distinct pins available on your module, with TX
capable of output. A successful build cannot check your PCB, flash, PSRAM or other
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
Both duration fields above accept 1 to 2,147,483,647 ms with a unit. This leaves enough
time to detect expiration even when the 32-bit clock wraps between loop iterations.

Use `[bridge.defines]` for numeric firmware overrides in milliseconds. For example,
`CONFIG_STATE_RECONCILE_INTERVAL_MS = 60000` checks for a fresh state after a minute
without a valid state report. See the
[Bridge build options](https://github.com/labodj/lsh-bridge/blob/main/docs/compile-time-configuration.md)
for the timers supported by your installed library. The starter stops the build if you
request independent reply, UART or MQTT retry timers and the selected Bridge does not
implement them. Check `dev status` and the library version reported during the build.
Run `generate` after changing shared settings, then rebuild the affected firmware.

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

Each PlatformIO project keeps its profiles next to its own sources. `check --generated`
verifies the files without writing. Regeneration lists created, updated and retired
outputs and leaves unchanged files alone.

| Directory in a new stack              | Generated files                                                            |
| ------------------------------------- | -------------------------------------------------------------------------- |
| `core/generated/`                     | `platformio-core.ini` and `platformio-core-targets.py`                     |
| `bridge/generated/`                   | `platformio-bridge.ini` and, with a broker, `platformio-bridge-targets.py` |
| `generated/` at the installation root | The guide, deployment JSON, Node-RED flow and optional broker tools below  |

If you started with just a Core, its files stay at the root when you add a Bridge.
Projects with their own controller environments keep those bindings.

- `README.generated.md` shows firmware paths and setup steps for your devices.
- `lsh-stack-config.json` uses `lsh-stack-config/v3`. Import it into an existing LSH
  Logic node, or pass it to the Coordinator with `--stack`. It includes `controllers`
  with their topics, shared `bridge` settings, `coordinator.systemConfig`,
  `coordinator.options` and `nodeRed.lshLogic` context settings. Clients derive
  subscriptions from the options and device names.
- `node-red-flow.json` is a complete disabled tab for new flows. Select the broker in
  both MQTT nodes before enabling it.
- Configuring a broker adds `bridge-ota.json`, `bridge-ota.py` and `bridge-verify.py`.
  Keep those files private. The IDE needs a complete stack and PlatformIO running Python
  3.11 or later to check the broker, public device IDs, serial settings, capacity and
  complete profile assignments. After editing those settings, run `generate` and reopen
  the project to refresh the OTA actions. A detached project can still build and upload
  over USB.

To work on one component, copy its whole PlatformIO directory including its `generated/`
directory, scripts, local INI files and the Core ID lock where applicable. For a copy
using published libraries leave out only `platformio.local.lsh.ini` among the INI files.
To use local checkouts, restore their links and run `dev status` in the complete project
first. Build the copied project directly with PlatformIO. It retains the last shared
settings. If the serial link, firmware limits or network topics change, update the
complete stack before copying again. Back up the entire installation to retain the
deployment and OTA tools.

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

The launcher and IDE copy each built image into a temporary directory. They check both
the original and the copy before each send. Changes to the image or deployment during an
update stop the batch. Read the summary before retrying. Check any device whose upload
finished without verification and select only the remaining targets. The IDE's
`lsh_ota_all` covers the active profile. The launcher's `ota --all` groups the selected
devices by profile and builds each group separately.

## Existing Core projects

If you already maintain `platformio.ini`, keep one environment per device and build
type. Give it a literal `custom_lsh_device = kitchen`. It can inherit that key,
`custom_lsh_config` (default `lsh_devices.toml`) and `build_type` (default `release`)
from another section. Leave the build hook in place. Profiles covering only some
controllers remain available in PlatformIO. Omit `platformio.core_profiles` to use the
detected environments.

## Persistent overrides

Keep personal settings beside the relevant `platformio.ini` in `platformio.local.ini`.
The starter includes `platformio.local*.ini` after its generated profiles. Use
`new my-home --annotated` or opt in during creation for commented examples. The examples
leave effective settings unchanged. Normal generation preserves your notes. To change
monitor speed for the Bridge, for example, put `monitor_speed = 115200` under `[env]` in
this file. Match the baud rate of your firmware.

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
different wiring, define separate PlatformIO base sections with their own board and UART
pin flags. Keep the common compiler options and define each pin exactly once.

For a custom pair, use base sections with the same prefix, for example
`[workshop_release]` and `[workshop_debug]`. Reference those names in `extends` on the
two profiles. `bridge build --debug` selects the matching debug section when the choice
is unique. For other names use `--profile NAME`. Set `ota = false` on a local debug
profile. Device-specific `profiles` lists still apply to targeted commands.

## Advanced compiler settings

Keep timing and features in the Core TOML. The largest connected Core determines the
shared Bridge capacity. To reserve extra room, use e.g. `CONFIG_MAX_ACTUATORS = "24U"`
in `[bridge.defines]`. Use `build_flags = ["-Wall"]` in `[bridge]` for extra flags. For
extra compiler options that only affect local builds, append to `[local]` in the
relevant `platformio.local.ini`. Keep just one `flags` list. For example

```ini
[local]
flags =
    -Wconversion
    -fstack-usage
```

The launcher checks the static flags inherited by each generated environment, including
local INI files and `PLATFORMIO_BUILD_FLAGS`. Remove duplicate definitions and `-U`
overrides of shared settings. Keep the serial contract in `lsh_devices.toml`, topics and
Bridge limits in `lsh_stack.toml`, and UART pins in `[hardware]`. Custom scripts can
change flags after the static check. Review their compiler commands before uploading.
For custom Core build hooks use `platformio.core_extra_script`. Choose alternate
toolchains or scripts in your PlatformIO base section.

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
