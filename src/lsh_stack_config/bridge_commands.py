"""Sequential firmware updates and read-only bridge probes."""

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
from .errors import StackConfigError
from .launcher import lsh_stack_command
from .models import BridgeProfileSettings, JsonObject, StackConfig
from .operations import bridge_profile_groups, prepare_bridge_files, selected_devices
from .paths import DEFAULT_OUTPUT_DIR
from .render import generated_file_problems
from .render_common import bridge_build_env, bridge_devices, bridge_label, mqtt_device_name


def update(args: argparse.Namespace, config: StackConfig, stack: JsonObject) -> int:
    """Validate all profiles before the first build and stop on failed verification."""
    available_devices = list(bridge_devices(stack))
    if args.list_devices:
        sys.stdout.write("\n".join(available_devices) + ("\n" if available_devices else ""))
        return 0

    targets = selected_devices(tuple(available_devices), args.devices, all_devices=args.all_devices)
    groups = bridge_profile_groups(config, targets, args.profile, debug=args.debug)
    for profile in groups:
        if not profile.ota:
            raise StackConfigError(f"bridge profile {profile.name} has ota = false.")
    if args.verify and not args.dry_run and not shutil.which("uv"):
        raise StackConfigError("ota --verify requires uv to run the MQTT probe.")
    failed = False
    for profile, devices in groups.items():
        if _ota_profile(args, config, stack, profile, devices):
            if args.verify:
                return 1
            failed = True
    return int(failed)


def _ota_profile(
    args: argparse.Namespace,
    config: StackConfig,
    stack: JsonObject,
    profile: BridgeProfileSettings,
    targets: list[str],
) -> int:
    """Build one compatible firmware and send it only to its prevalidated device group."""
    output_dir = config.path.parent / DEFAULT_OUTPUT_DIR
    bridge_project = _bridge_project(config)
    build_env = bridge_build_env(config, profile)
    labels = [bridge_label(stack, key) for key in targets]
    sys.stdout.write(f"OTA targets: {', '.join(labels)}; profile: {profile.name} ({build_env})\n")
    firmware = bridge_project / ".pio" / "build" / build_env / "firmware.bin"
    ota_script = output_dir / "bridge-ota.py"
    ota_config = output_dir / "bridge-ota.json"
    env = None
    if not args.dry_run:
        prepare_bridge_files(config, stack)
        if not ota_script.is_file() or not ota_config.is_file():
            raise StackConfigError("generated bridge OTA files are missing; run setup first.")
        env = subprocess_env_with_ota_password(ota_config, dry_run=False)

    build_result = run_or_print(
        [
            *required_platformio_invocation(
                dry_run=args.dry_run,
            ),
            "run",
            "-d",
            str(bridge_project),
            "-e",
            build_env,
        ],
        dry_run=args.dry_run,
    )
    if build_result != 0:
        return build_result

    if not args.dry_run and not firmware.is_file():
        raise StackConfigError(f"firmware not found: {firmware}")

    failures = 0
    outcomes = []
    for device in targets:
        command = _bridge_ota_command_args(
            ota_script=ota_script,
            ota_config=ota_config,
            device=mqtt_device_name(stack, device),
            firmware=firmware,
        )
        result, state = _upload_and_verify(args, command, ota_config, device, env)
        if result:
            failures += 1
        outcomes.append(f"- {device}: {state}")
        if args.verify and result:
            break

    sys.stdout.write("OTA summary:\n" + "\n".join(outcomes) + "\n")

    return 1 if failures else 0


def _verify_command(ota_config: Path, device: str, mode: str) -> list[str]:
    return [
        "uv",
        "run",
        "--no-project",
        "--script",
        str(ota_config.with_name("bridge-verify.py")),
        str(ota_config),
        str(ota_config.with_name("lsh-stack-config.json")),
        device,
        mode,
    ]


def verify_bridges(
    args: argparse.Namespace, config: StackConfig, stack: JsonObject, output: Path
) -> int:
    """Run one probe process for the broker, irrespective of firmware profiles."""
    if args.port or args.profile or args.debug or args.duration is not None:
        raise StackConfigError(
            "Use bridge verify DEVICE or bridge verify --all without build or serial options."
        )
    devices = selected_devices(
        tuple(bridge_devices(stack)), args.devices, all_devices=args.all_devices
    )
    broker = output / "bridge-ota.json"
    if config.broker is None:
        raise StackConfigError(
            f"Configure the built-in [broker] MQTT settings in {config.path}, "
            f"then run {stack_command('generate', config)}."
        )
    env = None if args.dry_run else _probe_environment(output, config, stack)
    command = _verify_command(broker, devices[0], "fleet")
    return run_or_print([*command, *devices[1:]], dry_run=args.dry_run, env=env)


def _probe_environment(
    output: Path, config: StackConfig, stack: JsonObject
) -> dict[str, str] | None:
    problems = generated_file_problems(output, config, stack)
    if problems:
        raise StackConfigError(
            f"{problems[0]} Run {stack_command('generate', config)} before verifying."
        )
    if not shutil.which("uv"):
        raise StackConfigError("Install uv to run the MQTT probe, then retry bridge verify.")
    return subprocess_env_with_ota_password(output / "bridge-ota.json", dry_run=False)


def _upload_and_verify(
    args: argparse.Namespace,
    command: list[str],
    ota_config: Path,
    device: str,
    env: dict[str, str] | None,
) -> tuple[int, str]:
    """Report upload and post-boot failures separately so operators know which step failed."""
    result = run_or_print(command, dry_run=args.dry_run, env=env)
    if result:
        return result, f"FAILED ({result}) during upload"
    if args.verify:
        verify_command = _verify_command(ota_config, device, args.verify)
        result = run_or_print(verify_command, dry_run=args.dry_run, env=env)
        if result:
            return result, f"upload OK, verification FAILED ({result})"
    if args.dry_run:
        return 0, "planned"
    return 0, f"OK ({args.verify} verified)" if args.verify else "OK (updated or already current)"


def _bridge_ota_command_args(
    *,
    ota_script: Path,
    ota_config: Path,
    device: str,
    firmware: Path,
) -> list[str]:
    command = [sys.executable, str(ota_script)]
    command.extend(["--config", str(ota_config), f"--device-id={device}", str(firmware)])
    return command


def _bridge_project(config: StackConfig) -> Path:
    if config.platformio.bridge_project is None:
        raise StackConfigError(
            f"platformio.bridge_project is required for {lsh_stack_command()} ota."
        )
    return config.platformio.bridge_project
