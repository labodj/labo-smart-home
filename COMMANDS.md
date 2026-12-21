# LSH command reference

[First installation](./GETTING_STARTED.md) · [Examples](./examples/README.md) ·
[Troubleshooting](./TROUBLESHOOTING.md)

Open the Core folder containing `lsh_devices.toml` and `platformio.ini`, or the expanded
installation containing `lsh_stack.toml`. The launcher also works from subdirectories.
Select another project explicitly with `--config PATH`. In a terminal, running the
archive with no arguments shows the current project or offers to create one. For an
existing project it shows one local step. Check the directory, targets and command. Only
`y` or `yes` runs that command. Enter leaves the installation untouched. It never
uploads firmware. Open it again after generation to reassess the builds. For a read-only
summary without prompts, use the following command.

```bash
python lsh-stack.pyz status
```

Run `python lsh-stack.pyz commands` for your own device keys and profiles. The menu
groups Bridges that share one build and previews USB and MQTT operations with
`--dry-run`. In this guide replace `panel` with a key from the list. Use `py -3` on
Windows or `python3` on Linux and macOS in place of `python`. If a command is missing,
[check the launcher version](./README.md#quick-start).

## Start local

Choose one way to start. The last two commands skip the wizard and create a one-button
example that you can edit before building.

| Goal                                            | Command                                     |
| ----------------------------------------------- | ------------------------------------------- |
| Choose the wiring, then optionally add a Bridge | `python lsh-stack.pyz new my-home`          |
| Start with a local Core                         | `python lsh-stack.pyz new my-home --core`   |
| Start with a Core and a Bridge                  | `python lsh-stack.pyz new my-home --bridge` |

Append `--annotated` to any `new` command to include commented options in the editable
files. Both forms use the same active configuration. The wizard also offers this choice.
Use `setup` to build and `check --generated` to verify headers and the ID lock. Firmware
uploads are separate.

To expand the existing Core, run these from its folder after the first setup.

```bash
python lsh-stack.pyz bridge add --dry-run
python lsh-stack.pyz bridge add
python lsh-stack.pyz setup
```

To connect only one of several Core controllers, use its key from the start. Run
`python lsh-stack.pyz bridge add kitchen --dry-run` and
`python lsh-stack.pyz bridge add kitchen`. Later, add another using
`python lsh-stack.pyz bridge add hall`. Repeat `setup` after each expansion. With no
names, `bridge add` leaves an existing installation unchanged.

## Inspect locally

| Task                      | Command                                  |
| ------------------------- | ---------------------------------------- |
| Check configuration       | `python lsh-stack.pyz check`             |
| Check generated files too | `python lsh-stack.pyz check --generated` |
| Diagnose files and tools  | `python lsh-stack.pyz doctor`            |
| List controllers          | `python lsh-stack.pyz core list`         |
| List bridges and profiles | `python lsh-stack.pyz bridge list`       |
| Inspect one device        | `python lsh-stack.pyz explain panel`     |

`check` validates the configuration without writing files. Once the Core generator is
installed, you can run it before the first build. Add `--generated` to compare the files
on disk, including Core headers and the ID lock. These checks work with or without a
Bridge. `doctor` includes local timing and fallback advice even after you add a Bridge.
`doctor --strict` also fails on warnings. Informational notes alone pass. `explain`
shows the selected Core generator's explanation. Recent Core versions include named
group members, effective actions and where each hold threshold comes from. Use
`python lsh-stack.pyz explain panel --verbose` for the full build settings.

`status` reports a completed inspection with exit code 0 even when it finds a problem.
Use `check --generated` or `doctor --strict` for automated validation. If the Core
reports a lost ID lock in an existing installation with automatic IDs, restore the
indicated file from backup. A new project or a file with every wire ID specified
explicitly can generate a missing lock.

Use `python lsh-stack.pyz status --verbose` for generator paths, dependencies and
firmware locations. If an input is newer than the firmware and you have not built since
the edit, build that component. A successful PlatformIO build may reuse a cached file
with its original date. There is no need to repeat a successful build to change this
date. Check the physical board separately.

Several controllers can share one TOML. Before regenerating, `status` compares the
expected output with the files on disk. A local edit can point to just one Core. A
change to the Bridge profile or coordinator rules has separate instructions. When only
timestamps are available, use your edit to decide what needs a build. The date of the
common TOML alone cannot identify a controller.

A network press without a destination triggers a warning. If you use an external
coordinator, check that it handles the press. Normal checks and builds remain available.
`doctor --strict` reports a failure until the local configuration accounts for the
press.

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
For a local Core use `status` for firmware paths. Expanded projects also include
`generated/README.generated.md` with assigned profiles.

## Work with local libraries

From a project beside the library checkouts, choose what to try. With no names, a switch
applies to all firmware dependencies managed by LSH in this project.

| Task                                                       | Command                                                                |
| ---------------------------------------------------------- | ---------------------------------------------------------------------- |
| Show the selected sources                                  | `python lsh-stack.pyz dev status`                                      |
| Build only the local controller code                       | `python lsh-stack.pyz dev local core`                                  |
| Use a local Bridge and Homie                               | `python lsh-stack.pyz dev local bridge homie`                          |
| Select everything from another directory without compiling | `python lsh-stack.pyz dev local --repositories-root ../src --no-build` |
| Return just Homie to its registry version                  | `python lsh-stack.pyz dev release homie`                               |
| Restore all declared versions                              | `python lsh-stack.pyz dev release`                                     |

To test one controller with a local Core, run
`python lsh-stack.pyz dev local core --no-build` and then
`python lsh-stack.pyz core build panel`. Replace `panel` with its key. The selection
applies to the whole Core project. PlatformIO can clear the other environments in
`.pio/build/` when the dependency list changes. Use a separate project copy for a
one-off experiment if you need to keep those build outputs.

[Local checkouts and manual overrides](./STACK_CONFIG.md#local-libraries) also work for
a single Core. For Node-RED use
[two independent preview packages](./QUALITY_GATE.md#try-a-node-red-node).

## Check live devices

Configure the [built-in MQTT settings](./STACK_CONFIG.md#bridge-uploads), run `generate`
and install uv. A verification sends a service PING, waits for a connected, synchronized
controller and compares its published state with Homie. A successful response cannot
confirm physical wiring. With `--all` a group shares one connection and one PING. Each
Bridge must still provide its own fresh reply.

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

Preview every destination with
`python lsh-stack.pyz ota --all --verify-mirror --dry-run`. Review the profile, MQTT ID
and order for each device. With verification enabled, the first failed upload or
verification stops the batch. Check the summary before retrying. A device marked
`not sent` received no upload attempt.

## Maintain project templates

Keep the original folder intact. On a copy, replace the launcher and
[review changes](./STACK_CONFIG.md#updating-an-installation) before applying them. In a
standalone project the template commands inspect only the Core files. Edited files stay
untouched. Keep `.lsh-stack/templates.json` with the project. Run `setup` again after
applying changes. For an eligible Core template, the launcher checks the proposed
dependency against your local INI files and any explicit generator before updating. An
older cached copy in `.pio` can stay in place until `setup` installs the new version.

| Task                    | Command                                |
| ----------------------- | -------------------------------------- |
| Check template versions | `python lsh-stack.pyz templates check` |
| Read proposed edits     | `python lsh-stack.pyz templates diff`  |
| Apply eligible changes  | `python lsh-stack.pyz templates apply` |
