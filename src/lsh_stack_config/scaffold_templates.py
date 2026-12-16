"""Starter project templates used by the lsh-stack CLI."""

from __future__ import annotations

import json

CORE_BASELINE = "5.0.0"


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
    return f"""schema_version = 2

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

schema_version = 2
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
    ; See STACK_CONFIG.md for advanced compiler overrides.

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
    _CORE_HEADER + "; Run setup after editing lsh_devices.toml.\n"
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
    labodj/homie-v5 @ 4.2.0
    labodj/lsh-bridge @ 2.0.0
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

CORE_BOOTSTRAP_SCRIPT_TEMPLATE = """\
\"\"\"Bootstrap lsh-core's TOML pre-build hook before the first stack generation.\"\"\"

from __future__ import annotations

import json
from pathlib import Path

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
    return root / \"tools\" / \"platformio_lsh_static_config.py\"


def _candidate_scripts() -> list[Path]:
    project_dir = Path(env.subst(\"$PROJECT_DIR\"))
    pioenv = env.subst(\"$PIOENV\")
    libdeps = project_dir / \".pio\" / \"libdeps\"
    exact = libdeps / pioenv / \"lsh-core\" / \"tools\" / \"platformio_lsh_static_config.py\"
    candidates = [exact]
    linked = _linked_script(libdeps / pioenv / \"lsh-core.pio-link\")
    if linked is not None:
        candidates.append(linked)
    if libdeps.is_dir():
        candidates.extend(
            sorted(libdeps.glob(\"*/lsh-core/tools/platformio_lsh_static_config.py\"))
        )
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
"""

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

PROJECT_README_TEMPLATE = """# Labo Smart Home

## Start here

Check the pins and actions in `core/lsh_devices.toml`. Check the ESP32
board and its RX/TX pins in `lsh_stack.toml`. Build from this directory.

```bash
{lsh_stack_command} core list
{lsh_stack_command} setup
```

Open `generated/README.generated.md` for the current controller names, firmware
paths and network setup. Run `{lsh_stack_command} commands` to see commands for your devices.

## Change a button later

In `core/lsh_devices.toml` find the button under `[devices.NAME.buttons.…]`.
For a simple toggle change `short` to the name of another existing relay.
Keep its key and pin. Keep `core/lsh_devices.lock.toml` with the project.

Open `core/` in PlatformIO and build the matching controller. The pre-build
hook regenerates the headers. Run `{lsh_stack_command} explain NAME` to check
the result. Replace NAME with a controller key from `core list`.

## Network and upgrades

Change MQTT, Bridge selection and distributed actions in `lsh_stack.toml`.
Run `{lsh_stack_command} setup` after these changes or after adding controllers.
Use `{lsh_stack_command} status` for the next step. See `generated/README.generated.md`
for device-specific instructions and Node-RED import.
Run only one coordinator per group. If setup stops, run `{lsh_stack_command} doctor`.

Keep build overrides in `platformio.local.ini` beside the relevant `platformio.ini`.
Use `{lsh_stack_command} templates diff` before updating templates. Keep the two TOMLs,
the ID lock, your local files, the launcher and `.lsh-stack/`. Regenerate `generated/`.

On Windows the Python command may be `py`. On macOS or Linux it may be `python3`.
"""

CORE_PROJECT_README_TEMPLATE = """# Labo Smart Home · Core

Check the example pins against your board. Build locally without uploading.

```bash
{lsh_stack_command} status
{lsh_stack_command} core list
{lsh_stack_command} setup
```

Setup prints the path of every `firmware.hex`. Use `{lsh_stack_command} commands`
to see the current build commands. Run `{lsh_stack_command} explain NAME` with a
controller key from `core list` to check which button operates each relay.

## Change a button later

Open `lsh_devices.toml` and find the button under `[devices.NAME.buttons.…]`.
For a simple toggle change `short` to the name of another existing relay.
Keep the button key and pin. Save `lsh_devices.lock.toml` with the project
so later edits preserve IDs.

Select the controller environment in PlatformIO and click **Build**.
The pre-build hook regenerates the headers. If setup stops, run
`{lsh_stack_command} doctor`. Keep local compiler settings in
`platformio.local.ini`. Keep `.lsh-stack/` for protected template updates.
After changing the controller list run
`{lsh_stack_command} setup` to refresh the build profiles.

## Optional ESP32 Bridge

If `lsh_stack.toml` already exists, see `generated/README.generated.md` after setup.
Otherwise preview `{lsh_stack_command} bridge add --dry-run`. To connect one controller,
use `{lsh_stack_command} bridge add NAME`. To connect them all from the start,
use `{lsh_stack_command} bridge add`. The Core keeps its serial port reserved.
Run `{lsh_stack_command} setup` and follow `generated/README.generated.md`.
The Core and its ID lock stay in this directory.

On Windows the Python command may be `py`. On macOS or Linux it may be `python3`.
"""
