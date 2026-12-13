# Build up from one light

[Quick start](../README.md#quick-start) · [Commands](../COMMANDS.md) ·
[Troubleshooting](../TROUBLESHOOTING.md)

For exercises 1–3 you can compile with the boards unplugged. Use the launcher from
[Getting started](../GETTING_STARTED.md). All pin labels are examples. For physical
tests,
[check the wiring and install each build over USB](../GETTING_STARTED.md#connect-one-controller-and-bridge)
before trying the buttons. Rebuilding alone leaves the running system unchanged.

## One button, one light

With Python and PlatformIO installed, start a sample project.

```bash
python lsh-stack.pyz new my-home --guided
```

Accept `panel`. Add one relay `light` on `R0` and one button `wall_button` on `A0`.
Select `light`, skip MQTT, confirm and build. Open `my-home/core/lsh_devices.toml` and
find `short = "light"`.

```bash
cd my-home
python lsh-stack.pyz explain panel
```

Expect one controller and one local relay. A tap changes the relay even without Wi-Fi.
If the device is unknown, check `python lsh-stack.pyz core list`. Next,
[add another light](#one-room).

## One room

In the same project append these tables to `core/lsh_devices.toml`.

```toml
[devices.panel.actuators.desk]
pin = "R1"

[devices.panel.buttons.reading]
pin = "A1"
short = "desk"
```

Run `python lsh-stack.pyz setup`. Both switches now have independent targets. If the
generator reports a conflict, check the pin labels and confirm that you appended the
tables only once. Next, [add a second controller](#two-rooms).

## Two rooms

Keep the first room. Append the second controller to the same file.

```toml
[devices.hall]
name = "hall"

[devices.hall.actuators.lamp]
pin = "R0"

[devices.hall.buttons.entrance]
pin = "A0"
short = "lamp"
```

```bash
python lsh-stack.pyz setup
python lsh-stack.pyz core list
python lsh-stack.pyz bridge list
```

Expect `panel` and `hall` in both lists. Two ESP32s can share one firmware binary. Give
each its own matching Device ID during provisioning. If one disappears, check for
duplicate IDs. Next, [link the rooms](#control-another-room).

## Control another room

Use two provisioned pairs on the same MQTT broker. Under
`[devices.hall.buttons.entrance]` in the controller file, immediately below `short`, add
this line.

```toml
long = { network = true, fallback = "do_nothing" }
```

Append this rule to `lsh_stack.toml`, following the
[network click example](./lsh_stack.network-clicks.toml).

```toml
[[network_clicks]]
source = "hall.entrance"
type = "long"
actors = [{ device = "panel", actuators = ["light"] }]
```

Run `python lsh-stack.pyz setup` and install the updated controller firmware. Start
**one** [coordination runtime](../GETTING_STARTED.md#choose-one-orchestration-runtime).
For a local test broker on this computer and Node.js installed, validate first.

```bash
npx labo-smart-home-coordinator --config generated/system-config.json --validate-config
```

When ready to enable remote actions, start the service.

```bash
npx labo-smart-home-coordinator --broker mqtt://localhost:1883 --config generated/system-config.json
```

Alternatively import `generated/node-red-flow.json` following
`generated/node-red-setup.md`. A tap switches the hall lamp locally. Hold the button to
toggle the other room's light. If only taps work, check both devices with
`bridge verify --all` after [configuring the broker](../STACK_CONFIG.md#bridge-uploads).
Check for a stale flow or missing coordinator. Next,
[show both rooms in Home Assistant](#see-your-lights-in-home-assistant).

## See your lights in Home Assistant

Use provisioned bridges and Home Assistant's MQTT integration with discovery enabled on
the same broker. This step works without the coordinator. Check for `ready` on
`homie/5/panel/$state`. With Node.js and the same local test broker, start the
[standalone discovery service](https://github.com/labodj/homie-home-assistant-discovery).

```bash
npx homie-home-assistant-discovery --broker mqtt://localhost:1883
```

For an existing Node-RED system, use the
[discovery node](https://github.com/labodj/node-red-contrib-homie-home-assistant-discovery)
instead. In Home Assistant, open the MQTT integration and find the relay entity. Press
the wall button and watch the state change. If the device is missing, check the broker
address, discovery prefix and Homie descriptions. For other broker addresses and
authentication use the discovery project's own guide.

### Where to go next

- Combine outputs in a
  [scene](https://github.com/labodj/lsh-core/blob/main/docs/cookbook.md#scenes).
- Learn how
  [interlocks](https://github.com/labodj/lsh-core/blob/main/docs/cookbook.md#motor-direction-interlock)
  relate two outputs.
- Adjust
  [button timing](https://github.com/labodj/lsh-core/blob/main/docs/static-toml-config.md#timing)
  or explore [persistent overrides](../STACK_CONFIG.md#persistent-overrides).
