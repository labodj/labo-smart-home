# LSH FAQ

[Start here](./README.md#quick-start) · [Commands](./COMMANDS.md) ·
[Examples](./examples/README.md) · [All guides](./DOCS.md)

## What is LSH in one sentence?

LSH lets a wired controller run local automations and optionally share state and
commands over MQTT.

## Do I need every public repository?

The [guided launcher](./README.md#quick-start) builds a complete local automation with
`lsh-core`. It installs the required libraries for you. The controller handles buttons,
relays, indicators and timers even if you never install a Bridge.

- To use MQTT or Homie, [add an ESP32 Bridge](./GETTING_STARTED.md#add-a-bridge-later)
  and connect it to a broker.
- To coordinate multiple controllers, choose the Coordinator or LSH Logic in Node-RED.
- To implement a new protocol peer, consult
  [lsh-protocol](https://github.com/labodj/lsh-protocol). Its generated definitions
  already ship with the relevant components.

If you also want Home Assistant MQTT discovery, that sits outside LSH. Use
[`homie-home-assistant-discovery`](https://github.com/labodj/homie-home-assistant-discovery)
as a standalone daemon or embeddable Node.js core, or
[`node-red-contrib-homie-home-assistant-discovery`](https://github.com/labodj/node-red-contrib-homie-home-assistant-discovery)
when you want the same Homie-to-Home-Assistant mapping inside Node-RED.

## Why is LSH split across several repositories?

The Core owns wiring, IDs and local actions. The Bridge handles the serial link and
MQTT. A separate service can coordinate actions across controllers. Each part can be
tested and updated independently.

## Will I always need the launcher?

The launcher writes ordinary files. For an existing button and relay,
[change the target](./GETTING_STARTED.md#change-a-switch) and build the controller
directly in PlatformIO. A hand-maintained project can start from the
[Core](https://github.com/labodj/lsh-core/tree/main/examples/one-button) or
[Bridge](https://github.com/labodj/lsh-bridge/tree/main/examples/basic-homie-bridge)
example. With a launcher-managed deployment, use `setup` to refresh profiles after
changing controller lists or shared network settings.

## Do I need Node-RED?

No. Local automation runs on the Core. With a Bridge you can already read state and
publish MQTT commands. Add orchestration for distributed clicks, startup recovery or
central monitoring.

Use
[`labo-smart-home-coordinator`](https://github.com/labodj/labo-smart-home-coordinator)
when you want that runtime as a headless CLI process or embedded Node.js library. Use
[`node-red-contrib-lsh-logic`](https://github.com/labodj/node-red-contrib-lsh-logic)
when you want the same runtime inside Node-RED.

## Do I need Home Assistant?

No. If you use it, a discovery service can create entities from the Homie topics
published by your Bridge. Discovery works independently of the Coordinator.

## Can I adopt LSH incrementally?

1. [Build a local Core](./GETTING_STARTED.md#build-your-first-project) and try pressing
   a button. Stop here if local control covers your needs.
2. Add a Bridge when you want MQTT. Verify one controller before adding more.
3. Choose
   [one orchestration runtime](./GETTING_STARTED.md#choose-one-orchestration-runtime) if
   a button should control a different room.
4. For Home Assistant,
   [add discovery](./examples/README.md#see-your-lights-in-home-assistant) once the
   Bridge publishes Homie descriptions.

## What if I am not an embedded developer?

Run `python lsh-stack.pyz new my-home`. The wizard asks which pins you use and which
relay each button toggles. Check those assignments against the board. The Core generator
turns `lsh_devices.toml` into a C++ profile. Keep the generated `lsh_devices.lock.toml`
to preserve the assigned IDs as the project grows.

## What still works when Wi-Fi, MQTT, or Node-RED is down?

Controller-local behavior.

That is one of the main design goals of LSH. Physical inputs, relays, indicators, and
local fallback logic stay on the `lsh-core` side instead of depending on a server
round-trip for every action.

## What does "authoritative" mean in LSH?

It means "this component is the source of truth for this class of state".

In the public reference stack:

- `lsh-core` is authoritative for controller topology and actuator state
- retained MQTT snapshots are the last known authoritative state, not proof of current
  reachability
- bridge-local diagnostics are useful, but they are not the same thing as a live
  controller-backed state confirmation

If you are unsure how this plays out at runtime, read
[REFERENCE_STACK.md](./REFERENCE_STACK.md).

## Is LSH only for Controllino?

The current controller-side implementation is centered on Controllino, and the live
installation uses Controllino Maxi boards. That is the hardware path documented in the
most detail today.

The higher layers are less tied to that choice:

- `lsh-protocol` is role-oriented, not Controllino-specific
- `lsh-bridge` is an ESP32 bridge runtime
- `labo-smart-home-coordinator` and `node-red-contrib-lsh-logic` depend on the public
  MQTT/payload contract, not on Controllino itself

## Which ESP32 boards can I try?

Use [the PlatformIO ID and two UART pins](./STACK_CONFIG.md#choose-an-esp32) for a Wi-Fi
board supported by the Arduino platform. The wizard can search locally installed boards.
Check the wiring on the actual module.

## Should I start with JSON or MsgPack?

The local example already selects the serial codec. When adding a Bridge, start with
JSON over MQTT so you can read the messages. You can later select MsgPack for smaller
MQTT payloads. Both ends of each link must agree on that link's codec.

## Can I rename topics?

Yes, but do not do it on day one unless you need to.

The public examples and docs use this layout consistently:

- `LSH/<device>/conf`
- `LSH/<device>/state`
- `LSH/<device>/events`
- `LSH/<device>/bridge`
- `LSH/<device>/IN`
- `LSH/Node-RED/SRV`

Keeping that layout for the first bring-up removes a whole class of avoidable errors.

## Do I need to copy the public examples exactly?

Not forever, but close enough for the first bring-up.

The public examples exist to remove ambiguity. A common way to get a misleading result
is to change codec, topics, device names, and timing assumptions before the stock path
works once end to end.

The intended workflow is: make the example build, make one real device work, then
customize names, topology, and distributed logic in small steps.

## What is a practical way to evaluate LSH?

Follow the [quick start](./README.md#quick-start) with the default Bridge answer. You
can compile the Core and inspect the local actions with
`python lsh-stack.pyz explain panel` without connecting hardware. Substitute the
controller key you chose. Initial package downloads need internet access.

To try distributed logic without a broker, run the
[Coordinator demo](./README.md#try-it-without-hardware).

## Where should I look if something does not work?

Start with [TROUBLESHOOTING.md](./TROUBLESHOOTING.md).

It maps common symptoms to the most likely mismatches across controller, bridge, MQTT,
and Node-RED.

## Where do I find the exact settings and contract details?

Use [DOCS.md](./DOCS.md). It keeps the detailed links to the stack profile, repository
READMEs, bridge runtime docs, Node-RED examples, and protocol contract in one place.

## Has LSH been used in a real installation?

Yes. The public repositories come from a stack that has been used in a real installation
for years.

That does not mean every possible hardware combination is documented. It means the
architecture, timing assumptions, and cross-repo behaviors were shaped by real use, not
by a purely synthetic demo.
