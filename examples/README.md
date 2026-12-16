# Build up from one light

[Quick start](../README.md#quick-start) · [Commands](../COMMANDS.md) ·
[Troubleshooting](../TROUBLESHOOTING.md)

For exercises 1–3 you can compile with the boards unplugged. Use the launcher from
[Getting started](../GETTING_STARTED.md). All pin labels are examples. For physical
tests,
[check the wiring and install each build over USB](../GETTING_STARTED.md#test-the-core)
before trying the buttons. Rebuilding alone leaves the running system unchanged.

## One button, one light

With Python and PlatformIO installed, start a sample project.

```bash
python lsh-stack.pyz new my-home
```

Accept `panel`. Add one relay `light` on `R0` and one button `wall_button` on `A0`.
Select `light`, decline the optional Bridge, confirm and build. Open
`my-home/lsh_devices.toml` and find `short = "light"`.

```bash
cd my-home
python lsh-stack.pyz explain panel
```

Expect one controller and one local relay. A tap changes the relay even without Wi-Fi.
If the device is unknown, check `python lsh-stack.pyz core list`. Next,
[add another light](#one-room).

## One room

In the same project append these tables to `lsh_devices.toml`.

```toml
[devices.panel.actuators.desk]
pin = "R1"

[devices.panel.buttons.reading]
pin = "A1"
short = "desk"
```

Run `python lsh-stack.pyz setup`. Both switches now have independent targets. If the
generator reports a conflict, check the pin labels and confirm that you appended the
tables only once.

To move the first switch to the desk light, change `short = "light"` to `short = "desk"`
under `[devices.panel.buttons.wall_button]`. Build just `panel`. Change it back for the
next exercise. See [changing a switch](../GETTING_STARTED.md#change-a-switch).

Next, [add a second controller](#two-rooms).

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
```

Expect `panel` and `hall`. Each controller works independently. You can stop here.

## Control another room

Try the [offline demonstration](../README.md#try-it-without-hardware) first to see how
the Coordinator routes a button press without setting up a broker.

You can [connect both controllers](../GETTING_STARTED.md#add-a-bridge-later) or bring
them online one at a time. To try the second route, run

```bash
python lsh-stack.pyz bridge add panel
python lsh-stack.pyz setup
python lsh-stack.pyz core list
python lsh-stack.pyz bridge list
```

Both Core controllers are present. Only `panel` is on the Bridge list. When ready, run
`python lsh-stack.pyz bridge add hall` and `setup`. Two ESPs can share one firmware
binary. Give each its own matching Device ID during provisioning.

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
For the standalone service, validate the generated settings offline.

```bash
npx labo-smart-home-coordinator --stack generated/lsh-stack-config.json --validate-config
```

When ready, start the service with your broker address. For a test broker on this
computer, use

```bash
npx labo-smart-home-coordinator --broker mqtt://localhost:1883 --stack generated/lsh-stack-config.json
```

Alternatively
[import the Node-RED flow or update your existing LSH Logic node](../GETTING_STARTED.md#choose-one-orchestration-runtime).
A tap switches the hall lamp locally. Hold the button to toggle the other room's light.
If only taps work, check both devices with `bridge verify --all` after
[configuring the broker](../STACK_CONFIG.md#bridge-uploads). Check for a stale flow or
missing coordinator. Next,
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
