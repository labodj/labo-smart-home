"""Local-only projects share PlatformIO profiles with the expanded installation."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .build_info import record_setup
from .cli_runtime import (
    bootstrap_core_project,
    platformio_invocation,
    run_or_print,
    setup_platformio,
)
from .commands import device_arguments, stack_command
from .core_export import (
    _topology,
    changed_controllers,
    core_diagnostics,
    core_file_problems,
    core_keys,
    core_tool_candidate,
    core_wiring,
    installed_lsh_core_tools,
    run_core_tool,
    unbridged_clicks,
)
from .deploy import pio_command
from .doctor import profile_problems, project_warnings
from .errors import StackConfigError
from .models import DEFAULT_CORE_PROFILES, CoreSettings, JsonObject, PlatformioSettings, StackConfig
from .paths import display_path
from .platformio_utils import project_core_profiles
from .render import check_rendered_files, write_if_changed
from .render_common import bridge_label, core_build_env, default_core_profile
from .render_platformio import render_core_profiles
from .status import check_report, core_build_advice, firmware_advice, firmware_status
from .template_updates import _safe_path, update_templates

OVERLAY = "generated/platformio-core.ini"


def core_project(source: Path, *, discover: bool = True) -> StackConfig:
    """Supply just the project and build settings needed by the Core tools."""
    profiles = project_core_profiles(source.parent, source) if discover else ()
    return StackConfig(
        path=source,
        core=CoreSettings(source),
        platformio=PlatformioSettings(
            core_project=source.parent,
            core_extra_script=None if profiles else source.parent / "scripts/lsh_core_bootstrap.py",
            core_profiles=profiles or DEFAULT_CORE_PROFILES,
        ),
    )


def core_overlay(config: StackConfig, names: list[str]) -> str:
    """Render one default target and explicit release/debug builds per controller."""
    return render_core_profiles(config, names, config.path.parent / OVERLAY)


def write_profiles(config: StackConfig, names: list[str]) -> None:
    """Refresh the project before a direct PlatformIO operation."""
    if config.platformio.uses_project_envs:
        return
    path = config.path.parent / OVERLAY
    _safe_path(config.path.parent, path)
    if action := write_if_changed(path, core_overlay(config, names)):
        sys.stdout.write(f"- {action} {OVERLAY}\n")


def _generate(config: StackConfig, names: list[str]) -> None:
    # Let the generator finish (including the ID lock) before switching the IDE target.
    sys.stdout.write(run_core_tool(config.core))
    write_profiles(config, names)


def prepare_generator(
    config: StackConfig, platformio: list[str], names: list[str] | None = None
) -> int:
    """Resolve the same Core package for local and expanded installations."""
    project = config.platformio.core_project or config.core.devices.parent
    if config.core.tool or os.environ.get("LSH_CORE_TOOL") or installed_lsh_core_tools(project):
        return 0
    # Refresh the default target first. The previous controller may have been renamed.
    write_profiles(config, names or core_keys(config))
    if result := bootstrap_core_project(config, platformio):
        return result
    if not installed_lsh_core_tools(project):
        raise StackConfigError(
            f"PlatformIO finished without installing the lsh-core generator in {project}. "
            "Check lib_deps in platformio.ini for the default environment."
        )
    sys.stdout.write("lsh-core generator installed; no firmware compiled yet.\n")
    return 0


def _setup(config: StackConfig, names: list[str]) -> int:
    platformio = setup_platformio(config)
    if not platformio:
        return 1
    if issues := profile_problems(config):
        raise StackConfigError("\n".join(issues))
    if result := prepare_generator(config, platformio, names):
        return result
    root = config.path.parent
    _generate(config, names)
    profile = default_core_profile(config.platformio.core_profiles)
    envs = [core_build_env(config, key, profile) for key in names]
    command = pio_command(str(root), envs, target=None)
    result = run_or_print([*platformio, *command[1:]], dry_run=False)
    if result:
        sys.stderr.write(
            "Check the first PlatformIO error above. "
            f"Retry with {stack_command('setup', config)}.\n"
        )
        return result
    record_setup(root, platformio, [root / ".pio/build" / env / "firmware.hex" for env in envs])
    sys.stdout.write("Core setup complete. Keep lsh_devices.lock.toml with your configuration.\n")
    for env in envs:
        sys.stdout.write(f"- {display_path(root / '.pio/build' / env / 'firmware.hex')}\n")
    sys.stdout.write(
        f"Check the wiring: {stack_command('explain', config, *device_arguments(names[0]))}\n"
    )
    return 0


def _generated_problems(config: StackConfig, names: list[str]) -> list[str]:
    """The Core owns its headers and lock. The launcher owns the PlatformIO profiles."""
    if config.platformio.uses_project_envs:
        return core_file_problems(config)
    problems = check_rendered_files({config.path.parent / OVERLAY: core_overlay(config, names)})
    return problems + core_file_problems(config)


def _status(config: StackConfig, names: list[str], *, verbose: bool) -> None:
    root = config.path.parent
    sys.stdout.write(f"Standalone Core | {display_path(config.path)}\n")
    platformio = platformio_invocation()
    if not platformio:
        sys.stdout.write("Install PlatformIO Core to build your controllers.\n")
    tool, source = core_tool_candidate(config.core)
    problems: list[str] = []
    if tool is None:
        sys.stdout.write("First setup will install the Core generator.\n")
    else:
        problems = _generated_problems(config, names)
        for problem in problems:
            sys.stdout.write(f"{problem}\n")
    firmware: dict[Path, str] = {}
    profile = default_core_profile(config.platformio.core_profiles)
    for name in names:
        env = core_build_env(config, name, profile)
        path = root / ".pio/build" / env / "firmware.hex"
        firmware[path] = firmware_status(config, path, shared_core=len(names) > 1)
        sys.stdout.write(f"- {name}: {firmware[path]} ({display_path(path)})\n")
    if verbose:
        sys.stdout.write(f"Project: {root}\nPlatformIO: {platformio}\nGenerator: {source} {tool}\n")
    advice = stack_command("setup", config)
    changes = changed_controllers(tuple(names), problems)
    if changes and platformio:
        advice = core_build_advice(config, changes)
    elif problems and not changes:
        advice = stack_command("generate", config)
    elif tool and platformio and not problems:
        advice = firmware_advice(config, firmware) or stack_command(
            "explain", config, *device_arguments(names[0])
        )
    sys.stdout.write(f"Next: {advice}\n")


def _commands(config: StackConfig, names: list[str]) -> None:
    sys.stdout.write(stack_command("templates", config, "diff") + "\n")
    for action in ("status", "setup", "doctor", "check", "generate"):
        sys.stdout.write(stack_command(action, config) + "\n")
    sys.stdout.write(stack_command("core", config, "list") + "\n")
    sys.stdout.write(stack_command("core", config, "build", "--all") + "\n")
    for name in names:
        sys.stdout.write(stack_command("explain", config, *device_arguments(name)) + "\n")
        sys.stdout.write(stack_command("core", config, "build", *device_arguments(name)) + "\n")
        args = device_arguments(name, "--port", "PORT")
        sys.stdout.write(stack_command("core", config, "--dry-run", "upload", *args) + "\n")
    sys.stdout.write(
        "Optional expansion\n" + stack_command("bridge", config, "add", "--dry-run") + "\n"
    )


def _show_declarations(device: dict[str, object]) -> None:
    # Before setup the generator is unavailable. Resolve only literal relay references.
    outputs = device.get("actuators")
    for group in ("buttons", "actuators", "indicators"):
        items = device.get(group)
        if isinstance(items, dict):
            for name, details in items.items():
                if isinstance(details, dict):
                    fields = details.copy()
                    short = fields.get("short")
                    if isinstance(short, str) and isinstance(outputs, dict):
                        target = outputs.get(short)
                        if isinstance(target, dict) and "pin" in target:
                            fields["short"] = f"{short} ({target['pin']})"
                    values = ", ".join(f"{k}={v}" for k, v in fields.items())
                    sys.stdout.write(f"- {group}.{name}: {values}\n")


def show_wiring(
    config: StackConfig, key: str, *, verbose: bool = False, stack: JsonObject | None = None
) -> None:
    """Show the editable fields, even on a computer without PlatformIO."""
    devices = _topology(config.core.devices)
    if key not in devices:
        raise StackConfigError(f"Unknown controller {key}. Choose from {', '.join(devices)}.")
    device = devices[key]
    sys.stdout.write(f"- controller TOML: {display_path(config.core.devices)}\n")
    resolved = core_wiring(config, key)
    if resolved:
        sys.stdout.write(resolved)
    if not resolved or verbose:
        sys.stdout.write(f"{key} | TOML declarations (unresolved)\n")
        _show_declarations(device)
    for click in config.network_clicks:
        if click.source_device != key:
            continue
        targets = [
            f"{bridge_label(stack, actor.device) if stack else actor.device}.{target}"
            for actor in click.actors
            for target in (
                ("* (all actuators, including protected)",)
                if actor.actuators == "all"
                else actor.actuators
            )
        ]
        sys.stdout.write(
            f"- Network: {click.source_button}.{click.click_type} -> "
            f"{', '.join([*targets, *click.other_actors])}\n"
        )

    env = core_build_env(config, key, default_core_profile(config.platformio.core_profiles))
    sys.stdout.write(f"- controller environment: {env}\n")
    sys.stdout.write(f"Build: {stack_command('core', config, 'build', *device_arguments(key))}\n")


def _doctor(config: StackConfig, names: list[str], *, strict: bool) -> int:
    if issues := profile_problems(config):
        sys.stdout.write("\n".join(issues) + "\n")
        return 1
    report, problems = core_diagnostics(config.core)
    if stale := _generated_problems(config, names):
        sys.stdout.write("\n".join(stale) + f"\nRun {stack_command('generate', config)}.\n")
        return 1
    warnings = project_warnings(config, config.path.parent / "generated")
    warnings.extend(unbridged_clicks(config.core, tuple(names)))
    sys.stdout.write(report or ("" if warnings else "No doctor findings.\n"))
    for warning in warnings:
        sys.stdout.write(f"warning: {warning}\n")
    return int(strict and (bool(warnings) or problems))


def _show_network_advice(config: StackConfig, names: list[str], args: argparse.Namespace) -> None:
    """Keep warnings scoped to the controller being inspected."""
    if args.command in {"status", "setup", "explain", "check", "generate"}:
        selected = (args.device,) if args.command == "explain" else tuple(names)
        for note in unbridged_clicks(config.core, selected):
            sys.stdout.write(f"Warning: {note}\n")


def inspect_core(args: argparse.Namespace, source: Path) -> int:
    """Handle commands that need no MQTT deployment or stack export."""
    config = core_project(source)
    names = core_keys(config)
    _show_network_advice(config, names, args)
    if args.command == "setup":
        return _setup(config, names)
    if args.command == "status":
        _status(config, names, verbose=args.verbose)
    elif args.command == "commands":
        _commands(config, names)
    elif args.command == "explain":
        show_wiring(config, args.device, verbose=args.verbose)
    elif args.command == "doctor":
        return _doctor(config, names, strict=args.strict)
    elif args.command == "templates":
        return update_templates(config, action=args.action)
    elif args.command == "check":
        problems = None
        if args.generated:
            problems = _generated_problems(config, names)
        else:
            # Ask the Core to parse every controller without checking output files or MQTT.
            run_core_tool(config.core, "--list-devices")
        sys.stdout.write(check_report(problems))
    elif args.command == "generate":
        _generate(config, names)
        sys.stdout.write("Core headers, ID lock and PlatformIO profiles are current.\n")
    else:
        raise StackConfigError(
            "This is a standalone Core. To expand it, run "
            f"{stack_command('bridge', config, 'add', '--dry-run')}."
        )
    return 0
