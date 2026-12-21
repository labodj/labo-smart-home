# LSH Troubleshooting

[Start here](./README.md#quick-start) · [Commands](./COMMANDS.md) ·
[Examples](./examples/README.md) · [All guides](./DOCS.md)

For a local switch start at the controller, even if the project includes a Bridge. See
[changing a switch](./GETTING_STARTED.md#change-a-switch).

## First 60-Second Triage

Start with `python3 lsh-stack.pyz status` (Windows `py -3 lsh-stack.pyz status`) in the
installation folder. Address the reported problem first. When a Core has lost automatic
wire IDs, restore the indicated ID lock from backup. After `generate` inspect the
project again before choosing which firmware to build. Run the local launcher without
arguments for a single step with confirmation.

Use `python lsh-stack.pyz core list` and `python lsh-stack.pyz explain panel`. Replace
`panel` with your controller key. Compare the pins and actions with your wiring. Keep
keys and the ID lock stable. To fix a switch while MQTT settings are incomplete, run
`python lsh-stack.pyz core build panel` or build that profile in PlatformIO. A
standalone Core has no Bridge files.

If `doctor` reports a missing PlatformIO section, find the profile's `extends` value in
`lsh_stack.toml` and check the matching section in the project's `platformio.ini` or
`platformio.local.ini`. After moving a project, restore any personal INI files from your
backup. Regenerate damaged files under `generated/` with
`python lsh-stack.pyz generate`, then run `python lsh-stack.pyz check --generated`.

If a controller appears under `core list` but is missing from `bridge list`, check
[the selection](./STACK_CONFIG.md#choose-which-controllers-connect).
`python lsh-stack.pyz check --generated` compares expected files with the current ones.
A stale firmware warning uses file dates. Build again before a separate upload.

For a provisioned bridge with [MQTT configured](./STACK_CONFIG.md#bridge-uploads) and uv
installed, run `python lsh-stack.pyz bridge verify panel`. Replace `panel` with your
device key. The probe waits up to 60 seconds for a fresh service reply and matching
published states. After correcting the issue, repeat the same command.

| Probe result            | What to check next                                                                                    |
| ----------------------- | ----------------------------------------------------------------------------------------------------- |
| No fresh reply          | Broker address, credentials, Device ID and MQTT codec. A retained `ready` message alone can be stale. |
| Controller disconnected | Controller power, UART interface and baud rate.                                                       |
| Still synchronizing     | Watch for a fresh `conf` followed by `state`.                                                         |
| Mirror mismatch         | Compare `conf` actuator order, packed state, Homie `$state` and each actuator state.                  |

For a manual check, start with the symptom.

- no MQTT at all: inspect bridge connectivity and Homie setup first
- `bridge` traffic but no `conf/state/events`: inspect the controller serial path first
- retained `conf/state` but the device still feels offline: inspect live reachability,
  not retained data
- click request appears but no action happens: inspect the coordinator config and the
  click handshake
- commands reach `IN` but actuators do not move: inspect codec, payload shape, and
  bridge diagnostics

## Setup cannot find a newly released firmware library

If `setup` reports `UnknownPackageError`, check the library name and requested version
against the [PlatformIO Registry](https://registry.platformio.org/). A cached package
list can be out of date. When the requested version is already published, retry from the
installation directory with a fresh cache. On Linux or macOS, use a temporary directory.

```bash
PLATFORMIO_CACHE_DIR="$(mktemp -d)" python3 lsh-stack.pyz setup
```

On Windows, open a new PowerShell window in the installation directory. Close it after
the retry to return to the usual cache.

```powershell
$env:PLATFORMIO_CACHE_DIR = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
py -3 lsh-stack.pyz setup
```

This retry may download packages again. It keeps your project settings and existing
PlatformIO cache.

## Bridge build stops at `Path(FRAMEWORK_DIR)`

If the ESP32 build reports `NoneType` at this line after switching between PlatformIO
and pioarduino platforms, let other builds finish. Run the same `setup` or
`platformio run` command again. PlatformIO can then reinstall the framework selected by
the project. Leave your TOML files and ID lock in place.

## My build uses a different library than expected

Run `python lsh-stack.pyz dev status` from the project and check the dependency list in
the PlatformIO build. A local checkout must stay available at its selected path. To use
the version in the project's INI again, use
[dev release](./COMMANDS.md#work-with-local-libraries). Review `platformio.local.ini` if
you already manage `lib_deps` there. When a generator rejects an option, match its
version to the launcher or select the matching source with `dev local core`.

## Healthy First-Lab Baseline

With the default device `panel`, watch `homie/5/panel/$state` and `LSH/panel/#` in an
MQTT client with read access. For a live service reply on `LSH/panel/bridge`, read the
two fields together:

| Observation                              | Next check                                                                                                                        |
| ---------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| `controller_connected=false`             | Check controller power, UART pins, level shifting, baud and the serial codec.                                                     |
| Connected, `runtime_synchronized=false`  | Watch for a fresh `conf` followed by `state`; compare the bridge capacities with the announced topology.                          |
| Both true, a network click has no effect | Follow REQUEST on `events`, ACK on `IN` and CONFIRM on `events`. Check the button ID, click type and correlation ID on all three. |

For a passive diagnostic session use `python lsh-stack.pyz bridge diagnose panel` from
the installation root. It listens for 30 seconds and needs `uv`, a bridge package
containing the diagnostic tool, and broker settings in `[broker]`. You can also use an
MQTT client with the steps below.

In a healthy first bring-up, you should be able to observe all of these:

- `LSH/<device>/conf` appears with a valid topology snapshot
- `LSH/<device>/state` appears with a valid actuator snapshot
- `LSH/<device>/bridge` carries bridge-local runtime traffic and diagnostics
- `LSH/<device>/events` carries controller-backed runtime traffic
- the coordinator, or the Node-RED wrapper's Configuration output, exports the topic set
  it wants to subscribe to

If one of those layers is missing, the symptom usually already tells you where to look
first.

## Send a service ping

Subscribe to `LSH/panel/bridge` **before** sending the ping. In another MQTT client,
publish `{"p":5}` to `LSH/Node-RED/SRV` with QoS 1 and retain off for the default JSON
starter. This checks all listening bridges. Each replies on its own topic. Replace
`panel` and the topic roots if you changed them.

With Mosquitto clients these are two separate terminals. Replace `localhost` with your
broker and use its usual authentication and TLS settings in both terminals.

```bash
mosquitto_sub -h localhost -t 'LSH/panel/bridge' -q 1 -R -W 30 -v
```

```bash
mosquitto_pub -h localhost -t 'LSH/Node-RED/SRV' -q 1 -m '{"p":5}'
```

A synchronized bridge replies with a message like this:

```json
{
  "event": "service_ping_reply",
  "controller_connected": true,
  "runtime_synchronized": true,
  "bootstrap_phase": "synced"
}
```

For a stack configured with MQTT MsgPack, send the binary bytes `81 a1 70 05` on the
same topic. On a POSIX shell use the command below and view the reply in a client with
MsgPack decoding.

```bash
python -c "import sys; sys.stdout.buffer.write(bytes.fromhex('81 a1 70 05'))" | mosquitto_pub -h localhost -t 'LSH/Node-RED/SRV' -q 1 -s
```

If the subscription times out, check broker, topic, permissions and MQTT codec first. A
reply with `controller_connected=false` confirms the bridge answered and points the next
check to the UART. A reply with `runtime_synchronized=false` calls for a fresh topology
and state. Retained `conf` and `state` alone cannot answer this check.

## Where to Observe the Stack

- `lsh-core`: controller serial behavior, compile-time flags, configured device topology
- `lsh-bridge`: MQTT `bridge` topic, runtime diagnostics, bridge compile-time settings
- `labo-smart-home-coordinator`: CLI/library diagnostics, startup recovery behavior, and
  config alignment
- `node-red-contrib-lsh-logic`: Node-RED debug outputs, status, and inline config
  alignment
- MQTT broker: retained `conf` and `state`, live `events`, inbound `IN` commands, and
  service-topic traffic

## Fast Diagnosis Map

### I see no MQTT traffic from the device at all

Look at the bridge first.

Most likely causes:

- the ESP32 bridge is not connected to Wi-Fi or MQTT yet
- Homie setup is incomplete
- the bridge firmware/config was not flashed as expected
- the bridge is not reaching the controller or broker at runtime

Start with:

- `lsh-bridge` example `platformio.ini`
- Homie configuration state
- MQTT broker credentials and host settings in the embedding project

### I get `LSH/<device>/bridge` replies, but no `conf`, `state`, or `events`

The bridge is alive, but the controller path is not healthy or not synchronized.

Most likely causes:

- serial baud mismatch
- serial codec mismatch
- UART pin mismatch
- missing 3.3 V / 5 V level shifting on the serial path
- controller not booting or not reaching its configured runtime

Check first:

- `CONFIG_COM_SERIAL_BAUD` in `lsh-core`
- `CONFIG_ARDCOM_SERIAL_BAUD` in `lsh-bridge`
- `CONFIG_MSG_PACK` in `lsh-core`
- `CONFIG_MSG_PACK_ARDUINO` in `lsh-bridge`
- bridge UART pin settings
- the controller's public name and the bridge's compiled `CONFIG_MAX_NAME_LENGTH`. The
  log `Device name is too long for this bridge build.` means the bridge rejected the
  topology.
  [Match the bridge capacities to the controller](https://github.com/labodj/lsh-bridge/blob/main/docs/compile-time-configuration.md#first-bring-up-baseline)
  and rebuild the bridge.

This is the classic "bridge is reachable, controller is not" case.

### A service-topic `PING` works, but a device-topic `PING` does not

Treat that as a precise clue.

It means the bridge can answer bridge-local health probes, but it does not currently
trust the downstream controller path enough to answer a controller-backed device probe.

Look for:

- controller link loss
- incomplete bootstrap
- stale or missing controller state synchronization

### `conf` appears, but `state` never appears

The bridge probably accepted controller details but never completed the follow-up state
phase.

Look for:

- controller-side startup issues after configuration
- topology or capacity mismatch between controller and bridge
- a bridge runtime that is stuck waiting for `ACTUATORS_STATE`

Check:

- bridge capacities: `CONFIG_MAX_ACTUATORS`, `CONFIG_MAX_BUTTONS`,
  `CONFIG_MAX_NAME_LENGTH`
- whether the controller example/profile you started from actually matches the device
  you flashed

### I can see retained `conf` and `state`, but the device still behaves offline

That can be completely normal.

Retained snapshots are the last known authoritative state. They are not proof that the
controller is reachable right now.

Use live signals to decide reachability:

- a current `ready` transition on the Homie side
- live `events`
- live `state`
- a successful controller-backed device `PING`

### The coordinator starts and immediately requests startup `BOOT`

This is expected only when at least one configured device is still missing an
authoritative `conf + state` snapshot.

If it keeps happening unexpectedly, check:

- device names in the coordinator config JSON
- `lshBasePath`, `homieBasePath`, and `serviceTopic`
- whether the broker still retains the expected `conf` and `state` snapshots
- whether the coordinator or Node-RED wrapper is subscribing to the same topic layout
  the bridge publishes

### Network click requests appear, but the distributed action never fires

Look at the handshake, not just the first request.

The happy path is:

1. `NETWORK_CLICK_REQUEST` on `events`
2. `NETWORK_CLICK_ACK` on `IN`
3. `NETWORK_CLICK_CONFIRM` on `events`
4. Only then does the coordinator execute the distributed action

Most likely causes:

- the coordinator config does not describe the button/actuator mapping correctly
- the coordinator never emits the ACK
- the ACK is emitted on the wrong topic
- click timeout expires before the handshake completes

Check:

- device names
- button IDs
- target actuator IDs
- `serviceTopic` and base topic settings
- coordinator logs, or Node-RED debug outputs, for command emission

### Commands are published to `IN`, but the actuator does not change

Look for one of these:

- wrong device topic
- wrong payload codec for that hop
- malformed command payload
- bridge command rejection or queue overflow

The bridge can emit diagnostics on `LSH/<device>/bridge`, including:

- `mqtt_queue_overflow`
- `mqtt_command_rejected`
- `homie_command_rejected`
- `actuator_command_storm_dropped`

If those appear, the bridge is telling you the command path is the problem, not the UI
layer.

### MQTT payloads look like unreadable binary

That usually means MQTT MsgPack is enabled and the tool reading the topic expects text.

Check:

- `CONFIG_MSG_PACK_MQTT` in `lsh-bridge`
- `protocol` in the coordinator or Node-RED node
- upstream Node-RED `mqtt-in` payload type

For the first bring-up, prefer readable MQTT payloads unless compact MQTT payloads are a
deliberate requirement.

### Home Assistant entities are missing or oddly named

Look at the external Homie-to-Home-Assistant discovery layer, not the low-level serial
link.

Check:

- the generic Homie discovery package or Node-RED discovery node configuration
- discovery overrides in that external tool
- whether Homie topics are present and stable

## First-Lab Mistakes That Cost Time

- changing topic names before the stock examples work
- changing both codec and topic layout at the same time
- assuming retained snapshots prove current liveness
- debugging the coordinator or Node-RED wrapper before verifying the controller/bridge
  serial link
- enabling richer network-click behavior before the base `conf + state` path is healthy

## When to Stop Customizing and Compare with the Public Examples

If you have already changed more than one of these, stop and compare against the bundled
examples:

- topic base or service topic
- serial codec
- UART pin map
- coordinator config device names
- controller environment/profile

A quick path back to a known-good baseline is usually:

1. controller example from `lsh-core`
2. bridge example from `lsh-bridge`
3. coordinator config from `labo-smart-home-coordinator`, or example flow and inline
   config from `node-red-contrib-lsh-logic`

For the runtime model behind these checks, read
[REFERENCE_STACK.md](./REFERENCE_STACK.md). For repository-specific docs and examples,
use [DOCS.md](./DOCS.md).
