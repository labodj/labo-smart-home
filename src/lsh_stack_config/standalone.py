"""Local-only projects share PlatformIO profiles with the expanded installation."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .build_info import record_setup
from .cli_runtime import (
    bootstrap_core_project,
    run_or_print,
    setup_platformio,
)
from .commands import device_arguments, stack_command
from .core_export import (
    _topology,
    core_file_problems,
    core_keys,
    core_tool_candidate,
    core_wiring,
    installed_lsh_core_tools,
    project_core,
    run_core_tool,
    unbridged_clicks,
)
from .deploy import pio_command
from .doctor import profile_problems
from .errors import StackConfigError
from .models import DEFAULT_CORE_PROFILES, CoreSettings, JsonObject, PlatformioSettings, StackConfig
from .paths import display_path
from .platformio_utils import build_directory, project_core_profiles
from .render import (
    check_output_paths,
    check_rendered_files,
    render_core_files,
    write_rendered_files,
)
from .render_common import (
    bridge_build_env,
    bridge_label,
    bridge_profiles_for_device,
    core_build_env,
    default_core_profile,
)
from .status import check_report
from .template_updates import update_templates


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


def write_profiles(config: StackConfig, names: list[str], *, generate: bool = False) -> None:
    """Refresh the project before a direct PlatformIO operation."""
    files = render_core_files(config, names)
    if generate:
        check_output_paths(config, files)
        sys.stdout.write(run_core_tool(config.core))
    changes = write_rendered_files(config, files)
    for path, action in changes.items():
        sys.stdout.write(f"- {action} {display_path(path)}\n")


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
    write_profiles(config, names, generate=True)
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
    build = build_directory(root)
    binaries = [build / env / "firmware.hex" for env in envs]
    record_setup(config, platformio, binaries)
    sys.stdout.write("Core setup complete. Keep the ID lock with your configuration.\n")
    for binary in binaries:
        sys.stdout.write(f"- {display_path(binary)}\n")
    sys.stdout.write(
        f"Check the wiring: {stack_command('explain', config, *device_arguments(names[0]))}\n"
        "Built locally. Nothing has been flashed. USB upload is a separate step.\n"
    )
    return 0


def _generated_problems(config: StackConfig, names: list[str]) -> list[str]:
    """The Core owns its headers and lock. The launcher owns the PlatformIO profiles."""
    problems = check_rendered_files(render_core_files(config, names))
    return problems + core_file_problems(config)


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


def initial_wiring(config: StackConfig) -> None:
    """Display the final saved choices once. Never store a second copy of the wiring."""
    devices = _topology(config.core.devices)
    core = project_core(config)
    try:
        tool, _ = core_tool_candidate(core)
        resolved = run_core_tool(core, "--explain") if tool and tool.is_file() else None
    except StackConfigError as exc:
        # A failed installation must not hide the saved wiring or the build result.
        sys.stderr.write(f"Cannot resolve the initial wiring: {exc}\n")
        resolved = None
    if resolved:
        sys.stdout.write(f"Initial wiring | resolved by the Core generator\n{resolved}")
    else:
        sys.stdout.write("Initial wiring | TOML declarations (unresolved)\n")
    profile = default_core_profile(config.platformio.core_profiles)
    for key, device in devices.items():
        sys.stdout.write(f"- Core key {key} | {core_build_env(config, key, profile)}\n")
        if not resolved:
            _show_declarations(device)
        if config.path != config.core.devices and (
            not config.bridge.selected_devices or key in config.bridge.selected_devices
        ):
            env = bridge_build_env(config, bridge_profiles_for_device(config, key)[0])
            sys.stdout.write(f"  Bridge {env} | Homie Device ID: {device.get('name', key)}\n")
    sys.stdout.write("Check the pins against your wiring. No live devices were checked.\n")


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


def _show_network_advice(config: StackConfig, names: list[str], args: argparse.Namespace) -> None:
    """Keep warnings scoped to the controller being inspected."""
    if args.command in {"setup", "explain", "check", "generate"}:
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
    if args.command == "commands":
        _commands(config, names)
    elif args.command == "explain":
        show_wiring(config, args.device, verbose=args.verbose)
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
        write_profiles(config, names, generate=True)
        sys.stdout.write("Core headers, ID lock and PlatformIO profiles are current.\n")
    else:
        raise StackConfigError(
            "This is a standalone Core. To expand it, run "
            f"{stack_command('bridge', config, 'add', '--dry-run')}."
        )
    return 0
