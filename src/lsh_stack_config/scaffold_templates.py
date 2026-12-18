"""Starter project templates used by the lsh-stack CLI."""

from __future__ import annotations

import json
from importlib.resources import files as package_files

CORE_BASELINE = "6.0.0"


# Release and debug profiles have sensible defaults. Custom projects can
# declare profiles explicitly without copying the standard ones here.
def stack_template(
    keys: list[str] | None = None,
    *,
    devices_path: str = "core/lsh_devices.toml",
    hardware: tuple[str, int, int] = ("esp32dev", 16, 17),
) -> str:
    """Keep deployment details separate from the existing controller TOML."""
    board, rx, tx = hardware
    selection = f"selected_devices = {json.dumps(keys)}\n" if keys else ""
    return f"""schema_version = 3

[core]
# Edit physical wiring and local actions here.
devices = "{devices_path}"

[bridge]
board = "{board}"
rx_pin = {rx}
tx_pin = {tx}
{selection}
[mqtt]
codec = "json"
lsh_base_path = "LSH/"
homie_base_path = "homie/5/"
service_topic = "LSH/Node-RED/SRV"
"""


DEVICES_HEADER = (
    f"#:schema https://raw.githubusercontent.com/labodj/lsh-core/v{CORE_BASELINE}/docs/lsh_devices.schema.json"
    """

schema_version = 3
preset = "controllino-maxi/fast-msgpack"

"""
)

LOCAL_DEVICES_TEMPLATE = (
    DEVICES_HEADER
    + """[devices.panel]
name = "panel"

[devices.panel.actuators.light]
id = 1
pin = "R0"

[devices.panel.buttons.wall_button]
id = 1
pin = "A0"
short = "light"
"""
)

_CORE_HEADER = """[platformio]
"""

_CORE_SETTINGS = f"""\
    platformio.local*.ini
build_cache_dir = ./.build_cache

[common_base]
platform = atmelavr@5.3.0
framework = arduino
board = controllino_maxi
monitor_speed = 500000
lib_deps =
    labodj/lsh-core @ {CORE_BASELINE}
    controllino-plc/CONTROLLINO @ 3.0.10
lib_ldf_mode = deep+
lib_compat_mode = strict
build_unflags = -std=gnu++11 -std=c++11
build_flags =
    -I include
    -std=gnu++17

    ; Set timings and features in lsh_devices.toml so the generator and build agree.
    ; Keep custom compiler settings in platformio.local.ini beside this file.

[common_release]
extends = common_base
build_type = release
build_flags =
    ${{common_base.build_flags}}
    -D NDEBUG

[common_debug]
extends = common_base
build_type = debug
build_flags =
    ${{common_base.build_flags}}
    -D LSH_DEBUG
"""

# Keep device-specific sections in the generated fragment. A fallback
# environment here would survive a rename and offer the wrong upload target.
CORE_PLATFORMIO_TEMPLATE = (
    _CORE_HEADER + "; Edit lsh_devices.toml and build the affected environment.\n"
    "extra_configs = ../generated/platformio-core.ini\n" + _CORE_SETTINGS
)

BRIDGE_PLATFORMIO_TEMPLATE = """[platformio]
; Run setup once to generate the environments for your actual hardware.
extra_configs = ../generated/platformio-bridge.ini
    platformio.local*.ini
build_cache_dir = ./.build_cache

[env]
platform = https://github.com/pioarduino/platform-espressif32/releases/download/61.04.00/platform-espressif32.zip
framework = arduino
board = esp32dev
board_build.partitions = min_spiffs.csv
board_build.filesystem = littlefs
monitor_speed = 500000
lib_ldf_mode = deep
lib_compat_mode = strict
lib_deps =
    ESP32Async/AsyncTCP @ 3.6.1
    labodj/homie-v5 @ 4.2.1
    labodj/lsh-bridge @ 3.0.0
build_unflags =
    -std=gnu++11 -std=gnu++17 -std=gnu++20 -std=gnu++23
build_flags =
    -I include
    -D ARDUINOJSON_DEBUG=0
    -D HOMIE_CONVENTION_VERSION=5
    -D HOMIE_USE_LITTLEFS=1
    -D EMC_ALLOW_NOT_CONNECTED_PUBLISH=0

[lsh_bridge_release]
build_flags =
    ${env.build_flags}
    -D CORE_DEBUG_LEVEL=0

[lsh_bridge_debug]
build_type = debug
build_flags =
    ${env.build_flags}
    -D LSH_DEBUG
    -D CORE_DEBUG_LEVEL=2
    -g3
"""

# Direct PlatformIO builds and the standalone launcher use the same comparison.
CORE_BOOTSTRAP_SCRIPT_TEMPLATE = (
    package_files("lsh_stack_config").joinpath("core_inputs.py").read_text(encoding="utf-8")
    + """

Import(\"env\")


def _linked_script(marker: Path) -> Path | None:
    try:
        link = json.loads(marker.read_text(encoding=\"utf-8\"))
        uri = link.get(\"spec\", {}).get(\"uri\")
        cwd = link.get(\"cwd\")
    except (OSError, json.JSONDecodeError, AttributeError):
        return None
    if not isinstance(uri, str) or not uri.startswith(\"symlink://\"):
        return None
    root = Path(uri.removeprefix(\"symlink://\"))
    if not root.is_absolute():
        root = Path(cwd) / root if isinstance(cwd, str) else marker.parent / root
    # Like PlatformIO, collapse ".." before looking up a moved project's link.
    return root.resolve() / \"tools\" / \"platformio_lsh_static_config.py\"


def _candidate_scripts() -> list[Path]:
    project_dir = Path(env.subst(\"$PROJECT_DIR\"))
    pioenv = env.subst(\"$PIOENV\")
    libdeps = project_dir / \".pio\" / \"libdeps\"
    exact = libdeps / pioenv / \"lsh-core\" / \"tools\" / \"platformio_lsh_static_config.py\"
    candidates = [exact]
    linked = _linked_script(libdeps / pioenv / \"lsh-core.pio-link\")
    if linked is not None:
        candidates.append(linked)
    # Only this environment's resolved dependency may drive its build.
    return candidates


for script in _candidate_scripts():
    if script.is_file():
        exec(compile(script.read_text(encoding=\"utf-8\"), str(script), \"exec\"), globals())
        break
else:
    raise RuntimeError(
        \"lsh-core is not installed yet. Run the setup command in the project README, \"
        \"then build your selected controller again.\"
    )


def _record_build(source, target, env):
    firmware = Path(env.subst("$BUILD_DIR")) / "firmware.hex"
    note = firmware.with_name(BUILD_NOTE)
    if firmware.is_file() and not note.is_symlink():
        try:
            note.write_text(build_note(_wiring, firmware), encoding="ascii")
        except OSError:
            print("Could not save the optional Core build note.")


# Capture inputs before compilation, after the Core has assigned IDs.
_config = env.GetProjectOption("custom_lsh_config") or "lsh_devices.toml"
_source = Path(env.subst("$PROJECT_DIR")) / _config
_wiring = wiring_hashes(_source).get(env.GetProjectOption("custom_lsh_device").lower())
if _wiring:
    env.AddPostAction("buildprog", _record_build)
"""
)

CORE_MAIN_TEMPLATE = """#include <lsh.hpp>

void setup()
{
    lsh::core::setup();
}

void loop()
{
    lsh::core::loop();
}
"""

ETL_PROFILE_OVERRIDE_TEMPLATE = """#pragma once

#ifndef ETL_VERBOSE_ERRORS
#define ETL_VERBOSE_ERRORS
#endif

#ifndef ETL_NO_STL
#define ETL_NO_STL
#endif
"""

BRIDGE_MAIN_TEMPLATE = """#include <Arduino.h>
#include <lsh_bridge.hpp>

// The library selects a hardware UART. Set the two pins in lsh_stack.toml.
lsh::bridge::LSHBridge bridge;

void setup()
{
    bridge.begin();
}

void loop()
{
    bridge.loop();
}
"""

_LOCAL_GUIDE = """
## Change existing wiring

Find `[devices.NAME.buttons.BUTTON]` in `WIRINGlsh_devices.toml`.
Keep button names, pins and the ID lock. Change only the action you need.

- Move a light by exchanging two `short` values.
- Edit one list under `[devices.NAME.groups]` to change its members.
- Edit a scene under `[devices.NAME.scenes.SCENE]`. OFF runs before ON and toggle.
- Set global thresholds in `[timing]`, per-device values in `[devices.NAME.timing]`
  or use `long = {{ after = "900ms", action = "off", targets = "light" }}` on one button.
- A short-only button acts on press. Adding a hold moves the short action to
  release. Holding through both thresholds can fire `long` and `super_long`.
- Indicator rules use `when`. A relay can use `auto_off` or `pulse`.
  Pair mutually exclusive outputs under `[devices.NAME.interlocks.PAIR]`.

Replace NAME with a key from `core list`. Preview with `{lsh_stack_command} explain NAME`.
Run `{lsh_stack_command} core build NAME` or open `WIRINGplatformio.ini` in
PlatformIO and build that environment. The build regenerates the headers.
Run `{lsh_stack_command} status` to see which controllers need rebuilding.
Use local keys for commands and rules. Each Bridge uses the Homie Device ID
from its Core's `name` field on the network.
After adding controllers run `{lsh_stack_command} setup`. For errors use
`{lsh_stack_command} doctor`. Builds do not upload firmware.

## Keep a small, restorable project

Save this whole folder, including `WIRINGlsh_devices.lock.toml`, all TOML and INI
files, `src/`, `include/`, `scripts/`, `generated/`, the launcher and hidden
`.lsh-stack/` metadata. You may omit `.pio/` and `.build_cache/` directories.
Keep private overrides and credentials private. The last successful setup
records build versions in `.lsh-stack/build.txt` when available.

After moving or restoring this folder, run `{lsh_stack_command} setup` once
with the saved launcher. PlatformIO may clear its build cache when the path
changes. You can also build the saved environments directly. A fresh machine
needs downloads that may no longer be available. Recover a lost lock from backup.
Try upgrades only on a copy. Inspect `{lsh_stack_command} templates diff`
before `templates apply`. Keep local compiler settings in `platformio.local.ini`.

Windows can use `py -3`. On macOS or Linux use `python3`. Python 3.11+ is required.
"""


PROJECT_README_TEMPLATE = """# Labo Smart Home

Check `core/lsh_devices.toml` and the ESP32 board and RX/TX in `lsh_stack.toml`.
Run `{lsh_stack_command} core list` then `{lsh_stack_command} setup` here.
See `generated/README.generated.md` for firmware paths and network setup.
Use `{lsh_stack_command} commands` for the commands for your devices.

## Bridge and Node-RED

Edit `lsh_stack.toml` for MQTT, Bridge selection and distributed actions.
Use `{lsh_stack_command} status` to see which components changed. Run
`{lsh_stack_command} generate` to refresh the files. For an existing LSH
Logic node, use **Import Stack Config** with `generated/lsh-stack-config.json`.
Import the disabled `generated/node-red-flow.json` only for a new flow.
Keep one active coordinator per group.
""" + _LOCAL_GUIDE.replace("WIRING", "core/")

CORE_PROJECT_README_TEMPLATE = (
    """# Labo Smart Home · Core

Check pins in `lsh_devices.toml`. Run `{lsh_stack_command} status` then
`{lsh_stack_command} setup`. Setup prints the path of every `firmware.hex`.
Use `{lsh_stack_command} commands` for the commands for your devices.
"""
    + _LOCAL_GUIDE.replace("WIRING", "")
    + """
## Optional ESP32 Bridge

If `lsh_stack.toml` already exists, see `generated/README.generated.md` after setup.
Otherwise preview `{lsh_stack_command} bridge add --dry-run`. To connect one controller,
use `{lsh_stack_command} bridge add NAME`. To connect all controllers from the start,
use `{lsh_stack_command} bridge add`. The Core keeps its serial port reserved.
Run `{lsh_stack_command} setup` and follow `generated/README.generated.md`.
The Core and its ID lock stay in this directory.
"""
)
