"""Bridge operations over the existing PlatformIO and diagnostic tools."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from .cli_runtime import (
    required_platformio_invocation,
    run_or_print,
    subprocess_env_with_ota_password,
)
from .commands import stack_command
from .core_export import managed_core, project_core, run_core_tool
from .deploy import bridge_usb_port
from .development import project_tools
from .errors import StackConfigError
from .models import BridgeProfileSettings, JsonObject, StackConfig
from .paths import DEFAULT_OUTPUT_DIR
from .render import STACK_OUTPUTS, check_output_paths, render_output_tree, write_rendered_files
from .render_common import (
    bridge_build_env,
    bridge_devices,
    bridge_profiles_for_device,
    mqtt_device_name,
)


def select_bridge_profile(
    config: StackConfig, name: str | None, *, debug: bool
) -> BridgeProfileSettings:
    """Pair release/debug base sections only within the same hardware family."""
    profiles = config.platformio.bridge_profiles
    selected = next((p for p in profiles if p.name == name or (name is None and p.default)), None)
    if selected is None:
        raise StackConfigError(
            f"unknown bridge profile: {name}. "
            f"Available profiles: {', '.join(p.name for p in profiles)}. "
            f"Run `{stack_command('bridge', config, 'list')}` to see their environments."
        )
    if not debug:
        return selected
    family, _, variant = selected.base_env.rpartition("_")
    if family and variant == "debug":
        return selected
    matches = [
        p for p in profiles if family and variant == "release" and p.base_env == f"{family}_debug"
    ]
    if len(matches) != 1:
        raise StackConfigError(
            "cannot safely choose a debug profile for this family; select --profile explicitly "
            "without --debug."
        )
    return matches[0]


def selected_devices(
    available: tuple[str, ...], devices: list[str], *, all_devices: bool
) -> list[str]:
    """Require an explicit target set before any device operation."""
    if all_devices and devices:
        raise StackConfigError("choose DEVICE or --all, not both.")
    selected = list(dict.fromkeys(available if all_devices else (key.lower() for key in devices)))
    if not selected:
        raise StackConfigError("select at least one DEVICE or use --all; see bridge list.")
    unknown = set(selected) - set(available)
    if unknown:
        raise StackConfigError(
            "unknown bridge device(s): "
            + ", ".join(sorted(unknown))
            + ". Known devices: "
            + ", ".join(available)
            + "."
        )
    return selected


def bridge_profile_groups(
    config: StackConfig, devices: list[str], name: str | None, *, debug: bool
) -> dict[BridgeProfileSettings, list[str]]:
    """Resolve every device before starting work; reject explicit incompatible profiles."""
    groups: dict[BridgeProfileSettings, list[str]] = {}
    for device in devices:
        allowed = bridge_profiles_for_device(config, device)
        profile = select_bridge_profile(config, name or allowed[0].name, debug=debug)
        if profile not in allowed:
            raise StackConfigError(f"bridge profile {profile.name} is not allowed for {device}.")
        groups.setdefault(profile, []).append(device)
    return groups


def _operation_profile(
    args: argparse.Namespace, config: StackConfig, available: tuple[str, ...]
) -> BridgeProfileSettings:
    """Resolve a USB/build operation to one compatible hardware profile."""
    if not args.devices and not args.all_devices:
        return select_bridge_profile(config, args.profile, debug=args.debug)
    devices = selected_devices(available, args.devices, all_devices=args.all_devices)
    groups = bridge_profile_groups(config, devices, args.profile, debug=args.debug)
    if len(groups) != 1:
        raise StackConfigError("bridge operation requires devices with the same firmware profile.")
    return next(iter(groups))


def prepare_bridge_files(
    config: StackConfig, stack: JsonObject, *, include_core: bool = False
) -> dict[Path, str]:
    """Persist local IDs before the first export, even when starting with the Bridge."""
    output = config.path.parent / DEFAULT_OUTPUT_DIR
    files = render_output_tree(output, config, stack)
    first_export = not (output / STACK_OUTPUTS.export).is_file()
    if managed_core(config) and (include_core or first_export):
        check_output_paths(config, files)
        # PlatformIO fingerprints the include tree before running pre-build scripts.
        # An empty first tree would invalidate every sibling build on the next run.
        sys.stdout.write(run_core_tool(project_core(config)))
    return write_rendered_files(config, files)


def bridge_operation(args: argparse.Namespace, config: StackConfig, stack: JsonObject) -> int:
    """Build once per firmware, but require an explicit target/port for USB operations."""
    available = tuple(bridge_devices(stack))
    project = config.platformio.bridge_project or config.path.parent / "bridge"
    if args.action == "list":
        if (
            args.devices
            or args.all_devices
            or args.port
            or args.debug
            or args.profile
            or args.duration is not None
        ):
            raise StackConfigError("bridge list does not accept target/profile options.")
        sys.stdout.write("devices: " + ", ".join(available) + "\n")
        sys.stdout.writelines(
            f"{p.name}{' (default)' if p.default else ''}: {bridge_build_env(config, p)}\n"
            for p in config.platformio.bridge_profiles
        )
        return 0
    if args.action == "diagnose":
        if args.port or args.debug or args.profile:
            raise StackConfigError("bridge diagnose does not accept --port/--debug/--profile.")
        devices = selected_devices(available, args.devices, all_devices=args.all_devices)
        return _diagnose(args, config, stack, project, devices)
    if args.duration is not None:
        raise StackConfigError("--duration is only supported by bridge diagnose.")
    profile = _operation_profile(args, config, available)
    environment = bridge_build_env(config, profile)
    port = _serial_port(args, config, available)
    sys.stdout.write(f"bridge {args.action}: profile {profile.name}, environment {environment}\n")
    pio = required_platformio_invocation(dry_run=args.dry_run)
    if args.action == "monitor":
        command = [
            *pio,
            "device",
            "monitor",
            "-d",
            str(project),
            "-e",
            environment,
            "--port",
            str(port),
        ]
    else:
        command = [*pio, "run", "-d", str(project), "-e", environment]
        if args.action != "build":
            command.extend(["-t", args.action])
        if port:
            command.extend(["--upload-port", port])
    if not args.dry_run:
        prepare_bridge_files(config, stack)
    return run_or_print(command, dry_run=args.dry_run)


def _serial_port(
    args: argparse.Namespace, config: StackConfig, available: tuple[str, ...]
) -> str | None:
    """Validate USB selection before regeneration or starting any PlatformIO process."""
    port = args.port
    if args.action in ("upload", "monitor"):
        devices = selected_devices(available, args.devices, all_devices=args.all_devices)
        if args.all_devices or len(devices) != 1:
            raise StackConfigError("USB upload/monitor requires exactly one explicit DEVICE.")
        port = port or bridge_usb_port(config, devices[0])
        if not port:
            raise StackConfigError("specify --port for this device, or configure its usb_port.")
    elif args.port:
        raise StackConfigError("--port is only supported by bridge upload/monitor.")
    elif args.devices or args.all_devices:
        selected_devices(available, args.devices, all_devices=args.all_devices)
    return str(port) if port else None


def _diagnostic_tool(project: Path) -> Path:
    candidates = project_tools(project, "bridge", Path("tools/mqtt_diagnostics.py"))
    tool = next((p for p in candidates if p.is_file()), None)
    if tool is None:
        raise StackConfigError(
            "installed lsh-bridge lacks tools/mqtt_diagnostics.py; run setup with a version "
            "containing the diagnostics, or enable dev local first."
        )
    return tool


def _diagnose(
    args: argparse.Namespace,
    config: StackConfig,
    stack: JsonObject,
    project: Path,
    devices: list[str],
) -> int:
    if config.broker is None:
        raise StackConfigError("configure [broker] for MQTT connection settings.")
    uv = shutil.which("uv")
    if uv is None and not args.dry_run:
        raise StackConfigError("MQTT diagnostics require uv to run the shared lsh-bridge script.")
    tool = _diagnostic_tool(project)
    settings = config.path.parent / "generated" / "bridge-ota.json"
    env = None
    if not args.dry_run:
        prepare_bridge_files(config, stack)
        env = subprocess_env_with_ota_password(settings, dry_run=False)
    # No passthrough of active/burst flags: this command is deliberately passive.
    return run_or_print(
        [
            uv or "uv",
            "run",
            "--script",
            str(tool),
            "--config",
            str(settings),
            "--duration",
            str(args.duration if args.duration is not None else 30),
            "--",
            *(mqtt_device_name(stack, key) for key in devices),
        ],
        dry_run=args.dry_run,
        env=env,
    )
