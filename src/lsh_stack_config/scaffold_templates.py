"""Starter project templates used by the lsh-stack CLI."""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib.resources import files as package_files

from .platformio_utils import BRIDGE_INI, CORE_INI

CORE_BASELINE = "7.0.1"
BRIDGE_BASELINE = "4.0.1"
HOMIE_BASELINE = "4.2.2"


@dataclass(frozen=True)
class BridgeHardware:
    """Entered once and kept entirely in the Bridge's personal INI."""

    board: str = "esp32-s3-devkitc1-n16r2"
    rx: int = 16
    tx: int = 17

    def render(self) -> str:
        """PlatformIO substitutes these values in release and debug profiles."""
        return (
            "; Match the board and UART wiring before uploading.\n"
            f"[hardware]\nboard = {self.board}\nrx_pin = {self.rx}\ntx_pin = {self.tx}\n"
        )


# Release and debug profiles have sensible defaults. Custom projects can
# declare profiles explicitly without copying the standard ones here.
def stack_template(
    keys: list[str] | None = None,
    *,
    devices_path: str = "core/lsh_devices.toml",
) -> str:
    """Keep deployment details separate from the existing controller TOML."""
    selection = f"selected_devices = {json.dumps(keys)}\n" if keys else ""
    return f"""schema_version = 3

[core]
# Edit physical wiring and local actions here.
devices = "{devices_path}"

[bridge]
# Board and UART pins live in the Bridge project's platformio.local.ini.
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

CORE_PLATFORMIO_TEMPLATE = f"""[platformio]
; Edit lsh_devices.toml and build the affected environment.
extra_configs = {CORE_INI.as_posix()}
    platformio.local*.ini
build_cache_dir = ./.build_cache

[local]
flags =

[common_base]
platform = atmelavr@5.3.0
framework = arduino
board = controllino_maxi
monitor_speed = 115200
lib_deps =
    labodj/lsh-core @ {CORE_BASELINE}
    controllino-plc/CONTROLLINO @ 3.0.10
lib_ldf_mode = deep+
lib_compat_mode = strict
build_unflags = -std=gnu++11 -std=c++11
build_flags =
    -I include
    -std=gnu++17
    ${{local.flags}}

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

BRIDGE_PLATFORMIO_TEMPLATE = f"""[platformio]
; Change the board and UART pins in platformio.local.ini.
extra_configs = {BRIDGE_INI.as_posix()}
    platformio.local*.ini
build_cache_dir = ./.build_cache

[local]
flags =

[env]
platform = https://github.com/pioarduino/platform-espressif32/releases/download/61.04.00/platform-espressif32.zip
framework = arduino
board = ${{hardware.board}}
board_build.partitions = min_spiffs.csv
board_build.filesystem = littlefs
monitor_speed = 500000
lib_ldf_mode = deep
lib_compat_mode = strict
lib_deps =
    ESP32Async/AsyncTCP @ 3.6.1
    labodj/homie-v5 @ {HOMIE_BASELINE}
    labodj/lsh-bridge @ {BRIDGE_BASELINE}
build_unflags =
    -std=gnu++11 -std=gnu++17 -std=gnu++20 -std=gnu++23
build_flags =
    -I include
    -D ARDUINOJSON_DEBUG=0
    -D HOMIE_CONVENTION_VERSION=5
    -D HOMIE_USE_LITTLEFS=1
    -D EMC_ALLOW_NOT_CONNECTED_PUBLISH=0
    -D CONFIG_ARDCOM_SERIAL_RX_PIN=${{hardware.rx_pin}}U
    -D CONFIG_ARDCOM_SERIAL_TX_PIN=${{hardware.tx_pin}}U
    ${{local.flags}}

[lsh_bridge_release]
build_flags =
    ${{env.build_flags}}
    -D CORE_DEBUG_LEVEL=0

[lsh_bridge_debug]
build_type = debug
build_flags =
    ${{env.build_flags}}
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

#if !defined(LSH_BRIDGE_HAS_INDEPENDENT_TIMERS) && \\
    (defined(CONFIG_STATE_REFRESH_TIMEOUT_MS) || \\
     defined(CONFIG_SERIAL_REQUEST_TX_RETRY_MS) || defined(CONFIG_MQTT_RETRY_INTERVAL_MS))
#error "This build requires a Bridge with independent timers. Check the lsh-bridge version."
#endif

// Set the board and both UART pins in [hardware] in platformio.local.ini.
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

_START_GUIDE = """
## Open this project

Use Python 3.11 or newer from this directory. The launcher shows the next local
step and waits for confirmation before running it.

| System | Command |
| --- | --- |
| Linux or macOS | `python3 lsh-stack.pyz` |
| Windows (PowerShell) | `py -3 lsh-stack.pyz` |
| Alternative with Python 3.11+ | `python lsh-stack.pyz` |

Append `commands` to your command for examples with this project's device names.
Use `status` for a read-only summary, `doctor` for diagnostics and `setup` to build
all assigned firmware. USB uploads are always separate.

Missing `lsh-stack.pyz`? Restore your saved copy, download it from the
[launcher releases](https://github.com/labodj/labo-smart-home/releases)
or run `python3 scripts/build_launcher.py` in the source checkout and copy
`dist/lsh-stack.pyz` here. Developers can also run `lsh-stack.py` from source.
"""

_LOCAL_GUIDE = """
## Change existing wiring

Find `[devices.NAME.buttons.BUTTON]` in `WIRINGlsh_devices.toml`.
Keep button names, pins and the ID lock. Change only the action you need.

- Move a light by exchanging two `short` values.
- Edit one list under `[devices.NAME.groups]` to change its members.
- Edit a scene under `[devices.NAME.scenes.SCENE]`. OFF runs before ON and toggle.
- Set global thresholds in `[timing]`, per-device values in `[devices.NAME.timing]`
  or use `long = { after = "900ms", action = "off", targets = "light" }` on one button.
- A short-only button acts on press. Adding a hold moves the short action to
  release. Holding through both thresholds can fire `long` and `super_long`.
- Indicator rules use `when`. A relay can use `auto_off` or `pulse`.
  Pair mutually exclusive outputs under `[devices.NAME.interlocks.PAIR]`.

Use `core list` to find local keys and PlatformIO environments. Replace NAME with
a key in `explain NAME` to inspect the current actions. Run `core build NAME`
or open `WIRINGplatformio.ini` in PlatformIO and build that environment.
The build refreshes its headers. Run `status` again after editing shared settings.

## Keep a small, restorable project

Save this whole folder, including `WIRINGlsh_devices.lock.toml` (or your configured
ID lock), TOML and INI files, `src/`, `include/`, `scripts/`, `generated/`, the launcher
and hidden `.lsh-stack/` metadata. You may omit `.pio/` and `.build_cache/`.
Keep overrides and credentials private. The last successful setup records build
versions in `.lsh-stack/build.txt` when available.

Restore a lost lock from backup before building. Run `setup` after moving this
folder or build the saved environments directly. A fresh machine needs downloads
that may no longer be available. Try upgrades on a copy. Inspect `templates diff`
before `templates apply`. Put local compiler settings in `platformio.local.ini`.
"""


PROJECT_README_TEMPLATE = (
    """# Labo Smart Home

Check `core/lsh_devices.toml` and the board and RX/TX in `bridge/platformio.local.ini`.
Keep each controller's local key for commands. Its `name` is the Homie Device ID
on the network. The matching environments and firmware paths are in
[the installation guide](generated/README.generated.md) after generation.
"""
    + _START_GUIDE
    + """
## Bridge and Node-RED

Test a local action over USB before configuring Wi-Fi and MQTT. Edit `lsh_stack.toml`
for MQTT, Bridge selection and distributed actions. Run `generate` to refresh shared files.
For an existing LSH Logic node, use **Import Stack Config** with `generated/lsh-stack-config.json`.
Import the disabled `generated/node-red-flow.json` only for a new flow.
Keep one active coordinator per group.
"""
    + _LOCAL_GUIDE.replace("WIRING", "core/")
)


CORE_PROJECT_README_TEMPLATE = (
    """# Labo Smart Home · Core

Check pins in `lsh_devices.toml`. Setup prints the path of every `firmware.hex`.
"""
    + _START_GUIDE
    + _LOCAL_GUIDE.replace("WIRING", "")
    + """
## Optional ESP32 Bridge

If `lsh_stack.toml` already exists, see `generated/README.generated.md` after setup.
Otherwise preview `bridge add --dry-run`. To connect one controller, use
`bridge add NAME`. To connect all controllers from the start, use `bridge add`.
The Core keeps its serial port reserved. Check `bridge/platformio.local.ini`.
Run `setup` and follow `generated/README.generated.md`.
The Core and its ID lock stay in this directory.
"""
)
