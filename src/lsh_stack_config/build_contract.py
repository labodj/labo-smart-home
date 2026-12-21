"""Check shared firmware settings after PlatformIO inheritance and local overrides."""

from __future__ import annotations

import configparser
import os
import re
import shlex
from pathlib import Path

from .errors import StackConfigError
from .platformio_utils import expanded_option, profile_config, section_refs

# These Core values are supplied by the generator hook, after INI processing.
_CORE = {
    "CONFIG_MSG_PACK",
    "CONFIG_COM_SERIAL_BAUD",
    "CONFIG_PING_INTERVAL_MS",
    "CONFIG_CONNECTION_TIMEOUT_MS",
}
_PINS = ("CONFIG_ARDCOM_SERIAL_RX_PIN", "CONFIG_ARDCOM_SERIAL_TX_PIN")
_OPTIONS = (
    "build_flags",
    "build_unflags",
    "build_src_flags",
    "src_build_flags",
    "debug_build_flags",
)


def _macros(raw: str) -> list[tuple[str, str]]:
    """Keep duplicates and -U. Comparing just the final definition can hide conflicting flags."""
    try:
        tokens = iter(shlex.split(raw))
        flags = []
        for item in tokens:
            token = item + next(tokens, "") if item in {"-D", "-U"} else item
            if token.startswith(("-D", "-U")):
                flags.append((token[2:].partition("=")[0], token))
    except ValueError as exc:
        raise StackConfigError(f"Cannot parse quoted PlatformIO flags: {exc}") from exc
    return flags


def _environment(ini: configparser.ConfigParser, section: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for option in _OPTIONS:
        if option == "debug_build_flags" and expanded_option(ini, section, "build_type") != "debug":
            continue
        raw = expanded_option(ini, section, option)
        raw += "\n" + os.getenv(f"PLATFORMIO_{option.upper()}", "")
        for name, flag in _macros(raw):
            # Removal and source-only flags cannot satisfy a library-wide contract.
            value = flag if option == "build_flags" else f"{option} {flag}"
            result.setdefault(name, []).append(value)
    return result


def _bridge_conflicts(
    actual: dict[str, list[str]],
    expected: dict[str, str],
    ini: configparser.ConfigParser,
    *,
    complete: bool,
) -> list[str]:
    conflicts = [name for name, flag in expected.items() if actual.get(name) != [flag]]
    prefixes = ("CONFIG_MQTT_TOPIC_", "CONFIG_MQTT_QOS_", "CONFIG_MSG_PACK", "CONFIG_MAX_")
    conflicts.extend(
        name
        for name in actual.keys() - expected.keys()
        if name.startswith(prefixes) or name == "EMC_MAX_TOPIC_LENGTH"
    )
    if "HOMIE_CONVENTION_VERSION" in actual and actual["HOMIE_CONVENTION_VERSION"] != [
        "-DHOMIE_CONVENTION_VERSION=5"
    ]:
        conflicts.append("HOMIE_CONVENTION_VERSION")
    for name, field in zip(_PINS, ("rx_pin", "tx_pin"), strict=True):
        flags = actual.get(name, [])
        if ini.has_option("hardware", field) and (complete or flags):
            pin = ini.get("hardware", field)
            if len(flags) != 1 or flags[0].removesuffix("U") != f"-D{name}={pin}":
                conflicts.append(name)
        elif len(flags) > 1:
            conflicts.append(name)
    return conflicts


def check_build_flags(
    fragment: Path,
    content: str,
    *,
    bridge: list[str] | None = None,
    environments: tuple[str, ...] = (),
) -> None:
    """Check only the active build environments. Leave unrelated diagnostic flags alone."""
    ini = profile_config(fragment, content)
    if ini is None:
        return
    sections = environments or tuple(re.findall(r"^\[(env:[^]]+)\]", content, re.MULTILINE))
    expected = dict(_macros("\n".join(bridge or [])))
    for section in sections:
        # A profile can be rendered before its personal base is installed.
        # Doctor and setup diagnose the missing section by name. A USB child
        # inherits the same base through its firmware environment.
        actual = _environment(ini, section)
        conflicts = (
            _bridge_conflicts(actual, expected, ini, complete=_has_bases(ini, section))
            if bridge is not None
            else sorted(_CORE.intersection(actual))
        )
        if conflicts:
            names = ", ".join(sorted(set(conflicts)))
            raise StackConfigError(
                f"[{section}] has duplicate, missing or conflicting firmware flags for {names}. "
                f"Check {fragment.parent.parent / 'platformio.ini'}, local INIs and "
                "PLATFORMIO_BUILD_FLAGS. Keep shared flags in TOML and UART pins in [hardware]."
            )


def _has_bases(ini: configparser.ConfigParser, section: str) -> bool:
    """Missing bases may supply pins later, but never excuse an explicit conflict."""
    pending = [section]
    visited = set()
    while pending:
        parent = pending.pop()
        if parent in visited:
            continue
        if not ini.has_section(parent):
            return False
        visited.add(parent)
        pending.extend(section_refs(ini.get(parent, "extends", fallback="")))
    return True
