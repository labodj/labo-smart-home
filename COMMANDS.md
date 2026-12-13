# LSH command reference

[First installation](./GETTING_STARTED.md) · [Examples](./examples/README.md) ·
[Troubleshooting](./TROUBLESHOOTING.md)

Open the folder containing `lsh_stack.toml`. If you remember one command, use this one.

```bash
python lsh-stack.pyz status
```

Run `python lsh-stack.pyz commands` for your own device keys and profiles. In this guide
replace `panel` with a key from the list. Use `py` on Windows or `python3` if needed. If
a command is missing, [check the launcher version](./README.md#quick-start).

## Inspect locally

| Task                      | Command                              |
| ------------------------- | ------------------------------------ |
| Check configuration       | `python lsh-stack.pyz check`         |
| Diagnose files and tools  | `python lsh-stack.pyz doctor`        |
| List controllers          | `python lsh-stack.pyz core list`     |
| List bridges and profiles | `python lsh-stack.pyz bridge list`   |
| Inspect one device        | `python lsh-stack.pyz explain panel` |

Use `python lsh-stack.pyz status --verbose` for generator paths, dependency diagnostics
and individual firmware locations. File counts only show what is present. Run `setup` to
rebuild after changing the configuration.

## Generate and compile

| Task                                     | Command                                   |
| ---------------------------------------- | ----------------------------------------- |
| Build the installation                   | `python lsh-stack.pyz setup`              |
| Refresh generated files only             | `python lsh-stack.pyz generate`           |
| Build one controller                     | `python lsh-stack.pyz core build panel`   |
| Build every controller                   | `python lsh-stack.pyz core build --all`   |
| Build default bridge firmware            | `python lsh-stack.pyz bridge build`       |
| Build the profile assigned to one bridge | `python lsh-stack.pyz bridge build panel` |

Start with `setup` to install dependencies. These commands leave the boards untouched.
See `generated/README.generated.md` for firmware paths and assigned profiles.

## Check live devices

Configure the [built-in MQTT settings](./STACK_CONFIG.md#bridge-uploads), run `generate`
and install uv. A verification sends a service PING, waits for a connected, synchronized
controller and compares its published state with Homie. A successful response cannot
confirm physical wiring.

| Task             | Command                                                    |
| ---------------- | ---------------------------------------------------------- |
| Check one bridge | `python lsh-stack.pyz bridge verify panel`                 |
| Check the fleet  | `python lsh-stack.pyz bridge verify --all`                 |
| Listen passively | `python lsh-stack.pyz bridge diagnose panel --duration 30` |

## First installation over USB

Use [one board at a time](./GETTING_STARTED.md#connect-one-controller-and-bridge).
Replace `PORT` with its serial port. A real upload replaces firmware and restarts the
board.

| Preview only | Command                                                          |
| ------------ | ---------------------------------------------------------------- |
| Controller   | `python lsh-stack.pyz core --dry-run upload panel --port PORT`   |
| Bridge       | `python lsh-stack.pyz bridge --dry-run upload panel --port PORT` |

| Write firmware  | Command                                                |
| --------------- | ------------------------------------------------------ |
| Controller only | `python lsh-stack.pyz core upload panel --port PORT`   |
| Bridge only     | `python lsh-stack.pyz bridge upload panel --port PORT` |

## Update a provisioned bridge over MQTT

Preview without uploading.

```bash
python lsh-stack.pyz ota panel --dry-run
```

Only when ready to restart that ESP32, update and verify its state.

```bash
python lsh-stack.pyz ota panel --verify-mirror
```

## Maintain project templates

After replacing the launcher,
[review changes](./STACK_CONFIG.md#updating-an-installation) and back up your
installation before applying them.

| Task                    | Command                                |
| ----------------------- | -------------------------------------- |
| Check template versions | `python lsh-stack.pyz templates check` |
| Read proposed edits     | `python lsh-stack.pyz templates diff`  |
| Apply eligible changes  | `python lsh-stack.pyz templates apply` |
