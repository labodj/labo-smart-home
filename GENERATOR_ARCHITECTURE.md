# Stack Generator Architecture

This note is for maintainers of the `lsh-stack` generator. User-facing bring-up lives in
[`GETTING_STARTED.md`](./GETTING_STARTED.md) and [`STACK_CONFIG.md`](./STACK_CONFIG.md);
this page explains how the generator is put together so future changes stay small and
predictable.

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
`render_platformio_core_ini`. [`test_stack_config.py`](./tests/test_stack_config.py)
shows the input TOML and the expected script order. While editing, run just those cases:

```bash
uv run pytest tests/test_stack_config.py -k 'base_scripts or prepend_system_tools'
```

Run the full check again before sharing your change. For changes to generated build
files or the launcher, also install PlatformIO Core and run the
[starter firmware check](./QUALITY_GATE.md#starter-firmware-check).

## Data Flow

The generator has one main pipeline:

1. `parser.py` reads `lsh_stack.toml` into typed dataclasses from `models.py`.
2. `core_export.py` asks `lsh-core` for the controller contract described by
   `lsh_devices.toml`.
3. `composer.py` merges the stack TOML and the controller contract into one stack JSON
   document.
4. `render_output_tree` in `render.py` pairs each output path with its contents. It uses
   the PlatformIO, Node-RED and guide renderers and the deployment plan from
   `deploy.py`.
5. Generation writes changed files under `generated/`. Read-only checks use the same
   output tree to find missing or outdated files.

Keep that direction one-way. Parsing should not render files, rendering should not parse
TOML, and deployment command building should not know how controller topology is
computed.

## Module Ownership

| Module                                                                | Owns                                                       |
| --------------------------------------------------------------------- | ---------------------------------------------------------- |
| `cli.py`                                                              | command dispatch and user-visible command output           |
| `models.py`                                                           | typed configuration shape                                  |
| `parser.py`                                                           | TOML validation and friendly errors                        |
| `core_export.py`                                                      | the boundary with `lsh-core`                               |
| `composer.py`                                                         | stack JSON semantics and cross-component values            |
| [`render.py`](./src/lsh_stack_config/render.py)                       | output paths, file writes, freshness checks and CLI report |
| [`render_platformio.py`](./src/lsh_stack_config/render_platformio.py) | controller and bridge INI files for builds and uploads     |
| [`render_node_red.py`](./src/lsh_stack_config/render_node_red.py)     | nodes and wiring in `node-red-flow.json`                   |
| [`render_guides.py`](./src/lsh_stack_config/render_guides.py)         | `README.generated.md` and `node-red-setup.md`              |
| `deploy.py`                                                           | PlatformIO profile planning, USB and MQTT OTA commands     |
| `render_common.py`                                                    | tiny shared helpers used by CLI/render/deploy              |
| `bridge_ota_script.py`                                                | source text for the generated bridge OTA wrapper           |
| `platformio_bridge_targets_script.py`                                 | source text for generated bridge OTA targets               |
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

- Generated files are disposable outputs. The source of truth is TOML plus the
  controller contract exported by `lsh-core`.
- Generated commands must show the config files they consume. Bridge OTA commands pass
  `--config generated/bridge-ota.json` explicitly.
- Bridge firmware OTA is MQTT/Homie only. Do not add `espota` paths for bridge firmware.
- User-facing examples use plain `python` or installed commands. Development-only gates
  may use `uv`.
- The generator must not copy protocol or OTA implementations from other projects. It
  should call stable entry points such as `homie-esp8266/scripts/homie_ota.py`.
- Stack build profiles are explicit. `platformio.core_profiles` and
  `platformio.bridge_profiles` must each define exactly one `default = true` entry.

## Where to test a change

| What changed                        | Start with                                          |
| ----------------------------------- | --------------------------------------------------- |
| TOML input or generated files       | [Stack configuration](./tests/test_stack_config.py) |
| Launcher commands and help          | [Command line](./tests/test_stack_cli.py)           |
| Status messages and recovery advice | [Status](./tests/test_status_ux.py)                 |
| USB port selection                  | [USB plans](./tests/test_usb_plan.py)               |
| OTA target selection or preview     | [User workflows](./tests/test_usability.py)         |
| Bridge state after OTA              | [OTA verification](./tests/test_ota_verify.py)      |

The Homie uploader itself is maintained in `homie-esp8266`.
[Local checks by repository](./QUALITY_GATE.md) lists its test command.
