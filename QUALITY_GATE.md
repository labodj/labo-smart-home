# Quality Gate

Run these commands from the corresponding repository root. Firmware builds and
hardware-dependent checks have separate entry points.

| Repository                                                                              | Local checks                                                                                                                                                                                                               |
| --------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| labo-smart-home                                                                         | `npm run check` for the launcher and demo, then `npm run smoke:firmware` for real starter builds                                                                                                                           |
| lsh-bridge                                                                              | `npm run check`, then `pio test -e native_json -e native_msgpack` and `python3 tools/update_lsh_protocol.py --check`. The CI workflow also builds the six public profiles and the registry package.                        |
| lsh-core                                                                                | `npm run check` and `python3 tools/update_lsh_protocol.py --check`. CI also builds and statically checks the public examples.                                                                                              |
| lsh-protocol                                                                            | `python3 tools/generate_lsh_protocol.py --check`, `python3 -m unittest discover -s tests` (requires msgpack and jsonschema), and `python3 tools/check_consumer_drift.py` with the three consumers checked out alongside it |
| labo-smart-home-coordinator, homie-home-assistant-discovery, and both Node-RED packages | `npm run check` in each repository                                                                                                                                                                                         |
| homie-esp8266                                                                           | Use the Makefile targets for the feature under test, including `make python-check` for the OTA updater. The PlatformIO workflow defines the firmware matrix and host-test prerequisites.                                   |
| async-mqtt-client                                                                       | `sh tests/host/run.sh` for transport regressions. CI also compiles three board profiles and checks the package.                                                                                                            |

## Conventions for npm-based checks

Use the active Node.js LTS line (`lts/*`) in CI. Keep `format`, `format:check`,
`lint:md` and `fix` available when adopting the common tooling. Include workflow files
in formatting checks. The repository's `check` script lists the checks that run
together; document separate native tests and firmware builds alongside it.

## Starter firmware check

From `labo-smart-home`, with PlatformIO Core installed, run:

```bash
npm run smoke:firmware
```

The smoke test follows the README from a clean directory. It moves the locally built
launcher after project creation, runs the installation's copy, and checks the default
controller HEX, bridge BIN and generated Homie/MQTT subscriptions. It also takes an
interactive two-controller project through setup and creates a core-only project. A
guided two-room exercise reuses the installed generator to check local and distributed
actions without recompiling. Upload examples run only in dry-run mode.

Install Mosquitto to include the isolated loopback broker tests in `npm run check`. CI
installs it automatically. These tests cover retained replies, a disconnected controller
and a stale published state. The same check parses the command reference, checks local
Markdown links and runs the demo. When editing onboarding commands, update this test and
the generated project guide together.

## Python Tooling

For repositories adopting the shared Python tooling, use `uv` to lock the toolchain.
Include formatting and linting with Ruff, strict type checking with mypy and tests with
pytest. Keep any additional type checker the repository already uses.

## TypeScript Packages

Runtime packages should keep the stricter Node.js gate:

- TypeScript type checking;
- ESLint with `--max-warnings=0`;
- Prettier;
- Markdown linting;
- `knip --strict`;
- build, tests with coverage and production dependency audit;
- package verification before publish.

## C++ and PlatformIO

Firmware repositories should include:

- `clang-format --dry-run --Werror` for tracked C/C++ sources;
- PlatformIO builds for public examples;
- PlatformIO static analysis where the signal is stable enough for CI.

Generated protocol headers may be excluded from clang-format when their layout is owned
by a generator. The exclusion should be explicit in the repository, not hidden in CI.

## Rule of Thumb

`npm run check` should be boring. If a maintainer runs it locally and it passes, the
normal CI quality job should not discover a different class of style, lint or type
failure later.

## Build a launcher from source

Use [the released launcher](./README.md#quick-start) for a new installation. If an older
download lacks `--guided`, replace it or build from a checkout containing `src/`. Run
these commands at the repository root.

```bash
python -m zipapp src -m lsh_stack_config.cli:entrypoint -o lsh-stack.pyz
python lsh-stack.pyz new --help
```

## Release preflight

Push the version commit to `main` and wait for its CI run. In a clean checkout run
`bash scripts/check_release.sh` and create the new tag at the printed commit only after
the check passes. Never move an existing tag. The tag job repeats the check and
publishes the tested zipapp. Review the resolved firmware dependencies in the job
summary. The multi-controller build also covers a bridge with no actuators or buttons,
so keep both starter builds in ordinary CI.
