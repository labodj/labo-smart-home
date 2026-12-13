# LSH Glossary

[Start here](./README.md#quick-start) · [Commands](./COMMANDS.md) ·
[Examples](./examples/README.md) · [All guides](./DOCS.md)

Some LSH terms carry specific meanings across the public repositories. This glossary
keeps those meanings in one place.

If you are new to the project, skim this once before diving into the individual
repositories. Most cross-repo confusion comes from a small set of words that are used
precisely. For the broader reading map, use [DOCS.md](./DOCS.md).

## Core Roles

In the starter, pressing `wall_button` changes the local relay `light`. The controller
reads the button and drives the output; the bridge reports the change over MQTT. A
coordinator becomes useful when the same button should affect another device.

- **Controller**: the device that handles the real field I/O. In the public reference
  stack this is `lsh-core` running on a Controllino or Arduino-class controller.
- **Bridge**: the adapter between the controller link and MQTT/Homie. In the public
  reference stack this is `lsh-bridge` on ESP32.
- **Orchestrator**: the higher-level automation peer that coordinates multiple devices
  over MQTT. In the public reference stack this is `labo-smart-home-coordinator`, either
  running directly or through `node-red-contrib-lsh-logic`.
- **Node-RED wrapper**: the visual flow integration around the standalone coordinator
  runtime. In the public stack this is `node-red-contrib-lsh-logic`.
- **Protocol source of truth**: the repository that owns command IDs, wire keys, and
  generated artifacts. In the public stack this is `lsh-protocol`.

## State and Synchronization

- **Authoritative**: the source of truth for a specific piece of data. In the public
  stack, controller topology and actuator state are authoritative on the controller
  side.
- **Topology**: the declared device identity plus the actuator and button layout exposed
  by `DEVICE_DETAILS`.
- **Runtime state**: the current actuator snapshot exposed by `ACTUATORS_STATE`.
- **Snapshot**: a complete payload used to rebuild current knowledge of topology or
  state.
- **Retained snapshot**: the last authoritative `conf` or `state` payload kept by the
  broker. Useful for startup recovery, but not proof of current reachability.
- **Cached topology**: a previously validated `DEVICE_DETAILS` snapshot stored by the
  bridge for reuse across reboots.
- **Runtime synchronized**: the bridge has both validated topology and fresh
  authoritative state for the current controller session.
- **Warm-up window**: the short startup phase where the orchestrator repairs missing
  snapshots and verifies reachability before normal watchdog behavior becomes
  authoritative again.

## Topic Families

- **Device topic**: a topic scoped to one device name such as `LSH/<device>/state` or
  `LSH/<device>/events`.
- **Service topic**: the bridge-scoped control topic used independently of one device
  command stream. In the public stack this is `LSH/Node-RED/SRV`.
- **Controller-backed traffic**: MQTT payloads that represent current controller
  knowledge or controller-originated runtime events.
- **Bridge-local traffic**: MQTT payloads emitted by the bridge about its own runtime,
  diagnostics, or bridge-scoped health.

## Public MQTT Profile

- **`conf`**: the published topology snapshot derived from `DEVICE_DETAILS`.
- **`state`**: the published authoritative actuator state snapshot derived from
  `ACTUATORS_STATE`.
- **`events`**: controller-backed runtime events such as `NETWORK_CLICK_*` payloads and
  device-level `PING` replies.
- **`bridge`**: bridge-local runtime events such as service-level ping replies and
  diagnostics.
- **`IN`**: the device command topic consumed by `lsh-bridge`.

## Behavioral Terms

- **Immediate peer**: the other endpoint on the current hop. The protocol is defined
  between immediate peers, not between product names.
- **Profile**: the concrete rules a stack applies on top of the base wire contract, such
  as topic layout, cache policy, and local command handling.
- **Reference stack**: the concrete public profile currently implemented by `lsh-core`,
  `lsh-bridge`, `labo-smart-home-coordinator`, `node-red-contrib-lsh-logic`, and
  `lsh-protocol`.
- **Embedding project**: the real deployment project that wraps one of the reusable
  public repos with board-specific PlatformIO settings, credentials, release policy, or
  integration glue.
- **Network click**: a distributed click flow where the controller emits a request, the
  orchestrator validates it, then the controller waits for ACK and final confirmation
  before the global action executes.
- **Fallback**: the controller-local behavior used when a network click cannot complete
  in time.

## `BOOT` and `PING`

- **`BOOT`**: a re-synchronization signal. It does not carry version metadata. By
  default it is role-local, not an end-to-end command that must cross every hop
  unchanged.
- **`PING`**: a liveness probe. By default it is hop-local, so its meaning depends on
  which peer and which topic or transport answered it.
- **Device-topic `PING`**: in the public stack, answered only when the bridge currently
  has a live and synchronized controller path.
- **Service-topic `PING`**: in the public stack, answered by the bridge on the `bridge`
  topic and reports bridge-local runtime health.
- **Bridge-local `BOOT`**: a service-topic resync trigger used by the public stack to
  ask the bridge for a fresh controller synchronization cycle without redefining `BOOT`
  as a mandatory end-to-end command.
