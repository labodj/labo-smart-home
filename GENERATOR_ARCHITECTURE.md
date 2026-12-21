# Stack Generator Architecture

Start with the smallest component that owns the behavior. A local switch can be changed,
built and tested using a single Core checkout. If a change requires touching other
repositories, identify the public contract that actually changed first.

## Where a change belongs

| Change                                                            | Edit here                        | How to check it                                                                                                                                          |
| ----------------------------------------------------------------- | -------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A button, pin, group or scene                                     | Your Core's `lsh_devices.toml`   | Build that controller. Keep its ID lock.                                                                                                                 |
| Local behavior, topology, IDs, generated headers                  | `lsh-core`                       | Build [one button](https://github.com/labodj/lsh-core/tree/main/examples/one-button) and run the generator tests.                                        |
| ESP32, UART, MQTT or Homie                                        | `lsh-bridge`                     | Build the standalone example and test the native codecs.                                                                                                 |
| Wire contract, reference reader or golden payloads                | `lsh-protocol`                   | [Import the same protocol revision](https://github.com/labodj/lsh-protocol#consumer-integration) and regenerate each consumer's files from its own copy. |
| Project creation, deployment, network choices or generated guides | This repository                  | [Test the launcher](./QUALITY_GATE.md#starter-firmware-check).                                                                                           |
| Distributed actions                                               | `labo-smart-home-coordinator`    | Run the service tests and offline demo. Keep the Node-RED editor and flow adapter in `node-red-contrib-lsh-logic`.                                       |
| Discovery for generic Homie devices                               | `homie-home-assistant-discovery` | Test the standalone package. Keep Node-RED details in its wrapper.                                                                                       |

Use the [repository map](./DOCS.md#public-repositories) for links. The protocol
publishes a specification and test vectors so a third-party implementation can work
independently. Its checked-in snapshots let each consumer build without fetching another
checkout. Test a proposed change to a shared contract with matching candidates. Record
incompatible changes in that component's release notes.

## Your first change

Use the [repository map](./DOCS.md#public-repositories) to find which component owns the
behavior. To work on the generator, open a checkout of `labo-smart-home`. Install
Node.js LTS with npm, Python 3.11 or newer, and uv. From the repository root, run:

```bash
npm ci
uv sync --locked --all-groups
npm run check
```

To try the TOML files in `examples/`, clone `lsh-core` beside `labo-smart-home`. Those
examples refer to controller definitions in that checkout.

For example, to change how a controller build inherits PlatformIO scripts, open
[`render_platformio.py`](./src/lsh_stack_config/render_platformio.py) at
`render_core_profiles`. [`test_stack_config.py`](./tests/test_stack_config.py) shows the
input TOML and the expected script order. While editing, run just those cases:

```bash
uv run pytest tests/test_stack_config.py -k 'base_scripts'
```

Run the full check again before sharing your change. For changes to generated build
files or the launcher, also install PlatformIO Core and run the
[starter firmware check](./QUALITY_GATE.md#starter-firmware-check).

## Data Flow

The launcher resolves the project before selecting tools. A standalone Core uses
`standalone.py` for local checks and PlatformIO profiles. The Core generator owns
headers and the ID lock. Adding a Bridge keeps the same project and enables the
following deployment steps.

1. `parser.py` reads `lsh_stack.toml` into typed dataclasses from `models.py`.
2. `core_export.py` lists build keys separately from the optional network selection. It
   asks `lsh-core` for the public contract of the connected devices. A controller-only
   build bypasses the network contract.
3. `controller_contract.py` reads `lsh-core-config/v2`. `composer.py` combines it with
   deployment choices and stores shared firmware flags once in
   [stack JSON v3](./STACK_CONFIG.md#generated-files).
4. `render_output_tree` in `render.py` pairs output paths with their contents. The
   PlatformIO, Node-RED and guide renderers consume the same settings.
5. Generation writes the deployment and broker tools under the stack's `generated/`. The
   [firmware profiles and IDE scripts](./STACK_CONFIG.md#generated-files) live under
   each PlatformIO project's own `generated/`. Read-only checks use the same inventory
   to find missing or outdated files.

Keep that direction one-way. Parsing should not render files, rendering should not parse
TOML, and deployment command building should not know how controller topology is
computed.

## Module Ownership

| Module                                                                | Owns                                                       |
| --------------------------------------------------------------------- | ---------------------------------------------------------- |
| `cli.py`                                                              | command dispatch and user-visible command output           |
| `standalone.py`                                                       | Core-only operations and local build profiles              |
| `controller_contract.py`                                              | Core export validation, capacities and serial settings     |
| `models.py`                                                           | typed configuration shape                                  |
| `parser.py`                                                           | TOML validation and friendly errors                        |
| `core_export.py`                                                      | the boundary with `lsh-core`                               |
| `composer.py`                                                         | stack JSON semantics and cross-component values            |
| [`render.py`](./src/lsh_stack_config/render.py)                       | output paths, file writes, freshness checks and CLI report |
| [`render_platformio.py`](./src/lsh_stack_config/render_platformio.py) | controller and bridge INI files for builds and uploads     |
| [`render_node_red.py`](./src/lsh_stack_config/render_node_red.py)     | nodes and wiring in `node-red-flow.json`                   |
| [`render_guides.py`](./src/lsh_stack_config/render_guides.py)         | `README.generated.md`                                      |
| `deploy.py`                                                           | PlatformIO profile planning, USB and MQTT OTA commands     |
| `render_common.py`                                                    | tiny shared helpers used by CLI/render/deploy              |
| [`resources/`](./src/lsh_stack_config/resources)                      | portable scripts for PlatformIO and the Homie updater      |
| `platformio_utils.py`                                                 | PlatformIO INI parsing, inherited hooks and paths          |
| `ota_verify.py`                                                       | post-update checks for bridge and controller state         |
| `doctor.py`                                                           | plain-language diagnostics                                 |
| `scaffold.py`                                                         | starter project file writing                               |

For first-run behavior, follow `wizard.py` (interactive inputs), `scaffold_templates.py`
(project contents) and `launcher.py` (command paths). For the next action and
maintenance, follow `status.py`, `development.py` and `template_updates.py`. The
user-visible contracts are exercised by `tests/test_usability.py`,
`tests/test_status_ux.py` and the packaged-launcher smoke test.

## Explicit Behavior Rules

- Regenerate shared outputs from TOML and the controller contract exported by
  `lsh-core`. Keep each project's local INI files. The Bridge reads board and UART pins
  from `[hardware]` at build time.
- Generated commands must show the config files they consume. Bridge OTA commands pass
  `--config generated/bridge-ota.json` explicitly.
- Bridge firmware OTA is MQTT/Homie only. Do not add `espota` paths for bridge firmware.
- User-facing examples use plain `python` or installed commands. Development-only gates
  may use `uv`.
- The generator must not copy protocol or OTA implementations from other projects. It
  should call stable entry points such as `homie-esp8266/scripts/homie_ota.py`.
- Each generated profile list has exactly one `default = true` entry. With an
  [independent Core](./STACK_CONFIG.md#existing-core-projects), omit `core_profiles`.
  Read the controller bindings from the existing INI and leave its build files alone.

## Where to test a change

| What changed                           | Start with                                            |
| -------------------------------------- | ----------------------------------------------------- |
| Local builds and adding a Bridge       | [Core projects](./tests/test_core_project.py)         |
| Moving an installation between folders | [Portable archive](./tests/test_portable_launcher.py) |
| Guided setup and working examples      | [Onboarding](./tests/test_onboarding.py)              |
| TOML input or generated files          | [Stack configuration](./tests/test_stack_config.py)   |
| Launcher commands and help             | [Command line](./tests/test_stack_cli.py)             |
| Status messages and recovery advice    | [Status](./tests/test_status_ux.py)                   |
| USB port selection                     | [USB targets](./tests/test_usb_plan.py)               |
| OTA target selection or preview        | [User workflows](./tests/test_usability.py)           |
| Bridge state after OTA                 | [OTA verification](./tests/test_ota_verify.py)        |

The Homie uploader itself is maintained in `homie-esp8266`.
[Local checks by repository](./QUALITY_GATE.md) lists its test command.
