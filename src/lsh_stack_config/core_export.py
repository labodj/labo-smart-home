"""Adapter that asks ``lsh-core`` for its controller-derived stack contract."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from dataclasses import replace
from pathlib import Path

from .development import library_version, pinned_version, project_tools, require_core_version
from .errors import StackConfigError
from .launcher import lsh_stack_command
from .models import CoreSettings, JsonObject, StackConfig
from .paths import expand_home
from .render_common import core_build_env

_CORE_SCHEMA = 3
_TOOL_RELATIVE_PATH = Path("tools/generate_lsh_static_config.py")


def check_core_format(source: Path) -> None:
    """Check the device file even before the first generator download."""
    if not source.is_file():
        return
    try:
        with source.open("rb") as file:
            version = tomllib.load(file).get("schema_version")
    except (OSError, ValueError) as exc:
        raise StackConfigError(f"Cannot read Core configuration {source}: {exc}") from exc
    if type(version) is not int or version != _CORE_SCHEMA:
        raise StackConfigError(f"{source} requires integer schema_version = {_CORE_SCHEMA}.")


def _topology(source: Path) -> dict[str, dict[str, object]]:
    # Keep list/status and dry runs usable before the first package download.
    try:
        table = tomllib.loads(source.read_text(encoding="utf-8")).get("devices")
    except tomllib.TOMLDecodeError as exc:
        raise StackConfigError(f"{source} is not valid TOML: {exc}") from exc
    if not isinstance(table, dict) or not table:
        raise StackConfigError(f"Expected at least one [devices.NAME] in {source}.")
    devices = {}
    for key, device in table.items():
        name = key.lower()
        if (
            not isinstance(device, dict)
            or not re.fullmatch(r"[a-z0-9_-][a-z0-9_.-]*", name)
            or name in devices
        ):
            raise StackConfigError(f"Invalid or duplicate controller key {key!r} in {source}.")
        devices[name] = device
    return devices


def core_keys(config: StackConfig, *, validate: bool = False) -> list[str]:
    """Catch aliases that would select the wrong PlatformIO target, even on dry runs."""
    core = project_core(config)
    if validate and core_tool_candidate(core)[0] is not None:
        names = run_core_tool(core, "--list-devices").splitlines()
        if not names:
            raise StackConfigError("No controllers found.")
    else:
        names = list(_topology(config.core.devices))
    if core.selected_devices:
        names = _selection(names, core.selected_devices, "core")
    environments: dict[str, str] = {}
    for name in names:
        for profile in config.platformio.core_profiles:
            env = core_build_env(config, name, profile)
            env = env.casefold()
            if env in environments:
                raise StackConfigError(
                    f"{name} and {environments[env]} both select {env}. Rename a controller."
                )
            environments[env] = name
    return names


def _selection(available: list[str], keys: tuple[str, ...], section: str) -> list[str]:
    names = list(keys)
    if len(set(names)) != len(names) or not set(names) <= set(available):
        raise StackConfigError(f"Choose {section}.selected_devices from: {', '.join(available)}.")
    return names


def network_core(config: StackConfig) -> CoreSettings:
    """Only bridged controllers must share a serial contract and valid Homie IDs."""
    core = project_core(config)
    selected = config.bridge.selected_devices
    if not selected:
        return core
    names = _selection(core_keys(config), selected, "bridge")
    return replace(core, selected_devices=tuple(names))


def load_core_export(core: CoreSettings) -> JsonObject:
    """Run the lsh-core generator and return its machine-readable export."""
    output = run_core_tool(core, "--print-stack-config")

    try:
        parsed = json.loads(output)
    except json.JSONDecodeError as exc:
        raise StackConfigError(f"lsh-core generator did not return valid JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise StackConfigError("lsh-core generator returned a non-object JSON value.")
    return parsed


def run_core_tool(core: CoreSettings, *options: str) -> str:
    """Delegate topology validation, ID locking and header generation to lsh-core."""
    tool = _resolve_core_tool(core)
    args = [sys.executable, "-X", "utf8", str(tool), str(core.devices), *options]
    if core.tool_project is not None:
        args.extend(["--project-dir", str(core.tool_project)])
    args.extend(f"--device={device}" for device in core.selected_devices)
    try:
        completed = subprocess.run(  # noqa: S603 - local generator and explicit arguments
            args,
            check=False,
            capture_output=True,
            encoding="utf-8",
            # This pipe carries JSON and paths, independent of the terminal code page.
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
    except OSError as exc:
        raise StackConfigError(f"cannot run lsh-core generator at {tool}: {exc}") from exc
    if completed.returncode:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise StackConfigError(f"lsh-core generator failed: {detail}")
    return completed.stdout


def core_wiring(config: StackConfig, key: str) -> str | None:
    """Offline projects can show raw declarations before the first setup."""
    core = project_core(config)
    tool, _ = core_tool_candidate(core)
    if tool is None or not tool.is_file():
        return None
    return run_core_tool(replace(core, selected_devices=(key,)), "--explain")


def core_diagnostics(core: CoreSettings) -> tuple[str, bool]:
    """Format the same structured diagnostics in both project layouts."""
    try:
        items = json.loads(run_core_tool(core, "--doctor-json"))
        report = "".join(f"{i['level']}: {i['path']}: {i['message']}\n" for i in items)
        return report, any(i["level"] in {"warning", "error"} for i in items)
    except (ValueError, KeyError, TypeError) as exc:
        raise StackConfigError(f"Invalid diagnostics from the Core generator: {exc}") from exc


def changed_controllers(names: tuple[str, ...], problems: list[str]) -> tuple[str, ...]:
    """Only the Core can attribute stale output to a specific controller."""
    lines = {line for problem in problems for line in problem.splitlines()}
    return tuple(key for key in names if f"stale device: {key}" in lines)


def unbridged_clicks(core: CoreSettings, names: tuple[str, ...]) -> tuple[str, ...]:
    """Local-only controllers are intentionally absent from the MQTT export."""
    if not names:
        return ()
    devices = _topology(core.devices)
    notes = []
    for key in names:
        buttons = devices.get(key, {}).get("buttons")
        if not isinstance(buttons, dict):
            continue
        for name, button in buttons.items():
            if not isinstance(button, dict):
                continue
            for kind in ("long", "super_long"):
                action = button.get(kind)
                if isinstance(action, dict) and action.get("network") is True:
                    notes.append(
                        f"{key}.{name} {kind} has no Bridge in this project. "
                        "Add a Bridge and a coordinator rule, or verify your external integration."
                    )
    return tuple(notes)


def core_file_problems(config: StackConfig) -> list[str]:
    """The Core owns header paths, ID allocation and freshness checks."""
    try:
        run_core_tool(project_core(config), "--check")
    except StackConfigError as exc:
        return [str(exc)]
    return []


def managed_core(config: StackConfig) -> bool:
    """An installation may read an independent Core project outside its directory."""
    return config.core.devices.resolve().is_relative_to(config.path.parent.resolve())


def _resolve_core_tool(core: CoreSettings) -> Path:
    candidate, _ = core_tool_candidate(core)
    if candidate is not None:
        return _existing_tool(candidate)

    raise StackConfigError(
        "cannot find lsh-core generator. Run "
        f"`{lsh_stack_command()} setup` from the project folder "
        "to install the generator and build your devices."
    )


def project_core(config: StackConfig) -> CoreSettings:
    """A custom PlatformIO project may install the tool away from the device TOML."""
    project = config.platformio.core_project
    if project is None or project == config.core.devices.parent:
        return config.core
    # Keep the search directory even before installation. A missing tool must
    # not fall back to a different project's .pio cache beside the wiring TOML.
    return replace(config.core, tool_project=project)


def core_tool_candidate(core: CoreSettings, project: Path | None = None) -> tuple[Path | None, str]:
    """Resolve the same path for status, read-only validation and generation."""
    project = project or core.tool_project or core.devices.parent
    pin = pinned_version(project, "lsh-core")
    if pin:
        require_core_version(pin, project / "platformio.ini")

    if core.tool is not None:
        tool, label = core.tool, "configured"
    elif env_tool := os.environ.get("LSH_CORE_TOOL"):
        tool, label = expand_home(Path(env_tool), "LSH_CORE_TOOL"), "LSH_CORE_TOOL"
    else:
        tools = installed_lsh_core_tools(project)
        if not tools:
            return None, "not installed yet"
        tool, label = tools[0], "installed at"
    if tool.is_file():
        version = library_version(tool.resolve().parent.parent, "lsh-core")
        require_core_version(version, tool, pin=pin)
    return tool, label


def installed_lsh_core_tools(project_dir: Path) -> tuple[Path, ...]:
    """Return lsh-core generator tools installed in a PlatformIO project."""
    return project_tools(project_dir, "core", _TOOL_RELATIVE_PATH)


def _existing_tool(path: Path) -> Path:
    candidate = path.resolve()
    if not candidate.is_file():
        raise StackConfigError(
            f"lsh-core generator not found: {candidate}. "
            "Correct the explicit tool path ([core].tool or LSH_CORE_TOOL), "
            f"or remove the override and run `{lsh_stack_command()} setup`."
        )
    return candidate
