"""Project diagnostics for generated LSH stack files."""

from __future__ import annotations

import configparser
import re
from pathlib import Path

from .commands import stack_command
from .models import StackConfig
from .parser import BOARD_ID, MAX_SERIAL_PIN
from .paths import display_path
from .platformio_utils import (
    PLATFORMIO_CONFIG_ERRORS,
    bridge_fragment,
    core_fragment,
    extra_configs_include,
    load_platformio_config,
    option_values,
    path_for_platformio,
    read_platformio_config,
    section_refs,
)


def doctor_fix(message: str, config_path: Path) -> str:
    """Return a short remediation hint for a known validation error."""
    if "cannot find lsh-core generator" in message:
        return f"run `{stack_command('setup', config_path)}` to install the generator and build."
    if "not declared as network=true" in message:
        return "edit lsh_devices.toml and mark that long or super-long click as network=true."
    if "unknown actuator" in message or "unknown LSH actor device" in message:
        return "check the device and actuator names against lsh_devices.toml."
    if "contains unknown keys" in message:
        return "check the spelling of the reported TOML keys against the configuration reference."
    if "must end with '/'" in message or "must not end with '/'" in message:
        return "check MQTT base paths versus concrete publish topics."
    return "run the check command after editing the source TOML files."


def _hardware_problem(project: Path, ini: configparser.ConfigParser) -> str | None:
    """Validate literal hardware values only for projects using the starter substitutions."""
    board = ini.get("env", "board", fallback="")
    flags = ini.get("env", "build_flags", fallback="")
    if "${hardware." not in board and "${hardware." not in flags:
        return None
    where = f"[hardware] in {display_path(project / 'platformio.local.ini')}"
    if "${hardware.board}" in board and not BOARD_ID.fullmatch(
        ini.get("hardware", "board", fallback="")
    ):
        return f"Set an unquoted PlatformIO board ID under {where}."
    pins = []
    for key in ("rx_pin", "tx_pin"):
        if f"${{hardware.{key}}}" not in flags:
            continue
        value = ini.get("hardware", key, fallback="")
        if not re.fullmatch(r"0|[1-9][0-9]{0,2}", value) or int(value) > MAX_SERIAL_PIN:
            return f"Set {key} to a decimal pin number (0..{MAX_SERIAL_PIN}) under {where}."
        pins.append(value)
    if len(set(pins)) != len(pins):
        return f"Choose different rx_pin and tx_pin values under {where}."
    pin_flag = re.search(
        r"CONFIG_ARDCOM_SERIAL_(?:RX|TX)_PIN\b", ini.get("local", "flags", fallback="")
    )
    if pin_flag:
        return f"Remove duplicate pin flag {pin_flag[0]} from [local]. Use {where}."
    return None


def profile_problems(config: StackConfig, *, bridge_only: bool = False) -> list[str]:
    """Catch missing personal profile sections before building the other controllers."""
    settings = config.platformio
    projects: dict[Path, set[str]] = {}
    if not bridge_only and not settings.uses_project_envs:
        core = settings.core_project or config.core.devices.parent
        projects[core] = {profile.base_env for profile in settings.core_profiles}
    bridge = None
    if config.path != config.core.devices:
        bridge = bridge_fragment(config).parent.parent
        projects.setdefault(bridge, set()).update(p.base_env for p in settings.bridge_profiles)

    problems = []
    for project, bases in projects.items():
        if not (project / "platformio.ini").is_file():
            continue  # setup creates missing project shells
        ini = read_platformio_config(project)
        if ini is None:
            problems.append(
                f"Cannot read {display_path(project / 'platformio.ini')} or its extra_configs."
            )
            continue
        if project == bridge and (problem := _hardware_problem(project, ini)):
            problems.append(problem)
        missing = {s for base in bases for s in section_refs(base) if not ini.has_section(s)}
        if missing:
            sections = ", ".join(f"[{s}]" for s in sorted(missing))
            problems.append(
                f"Missing PlatformIO section {sections} in {display_path(project)}. "
                "Check the profile's extends setting and platformio.local.ini."
            )
    return problems


def project_warnings(config: StackConfig) -> list[str]:
    """Report missing project profiles and incorrect extra_configs."""
    fragments = {}
    if not config.platformio.uses_project_envs:
        fragments["core"] = core_fragment(config)
    if config.path != config.core.devices:
        fragments["bridge"] = bridge_fragment(config)
    warnings = []
    for label, fragment in fragments.items():
        if not fragment.is_file():
            warnings.append(
                f"run generate before opening PlatformIO: missing {display_path(fragment)}."
            )
        warnings.extend(
            _platformio_fragment_warnings(
                label=label, project=fragment.parent.parent, fragment=fragment
            )
        )
    return warnings


def _platformio_fragment_warnings(
    *,
    label: str,
    project: Path,
    fragment: Path,
) -> list[str]:
    platformio_ini = project / "platformio.ini"
    if not platformio_ini.exists():
        return [f"{label} PlatformIO project is missing {display_path(platformio_ini)}."]

    try:
        parser = load_platformio_config(platformio_ini)
    except PLATFORMIO_CONFIG_ERRORS as exc:
        return [f"{label} PlatformIO project has an unreadable platformio.ini: {exc}."]

    warnings: list[str] = []
    extra_configs = option_values(parser.get("platformio", "extra_configs", fallback=""))
    if not extra_configs_include(project, fragment, extra_configs):
        expected = path_for_platformio(fragment, project)
        warnings.append(
            f"{label} platformio.ini should include `{expected}` in [platformio].extra_configs."
        )
    return warnings
