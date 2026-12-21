"""Sequential firmware updates and read-only bridge probes."""

from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import dataclass, field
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
from .ota_batch import firmware_image
from .paths import DEFAULT_OUTPUT_DIR
from .platformio_utils import build_directory
from .project_inputs import Snapshot, project_snapshot
from .render import STACK_OUTPUTS, generated_file_problems
from .render_common import bridge_build_env, bridge_devices, bridge_label, mqtt_device_name


@dataclass(frozen=True, repr=False)
class _Deployment:
    """Keep the original destinations and one password prompt across all profiles."""

    config: StackConfig
    stack: JsonObject
    files: Snapshot
    env: dict[str, str] | None
    outcomes: dict[str, str] = field(default_factory=dict)

    def check_current(self) -> None:
        try:
            if not self.files or project_snapshot(self.config) == self.files:
                return
        except (OSError, ValueError, StackConfigError) as exc:
            raise StackConfigError("OTA deployment changed. Review and retry.") from exc
        raise StackConfigError("OTA deployment changed. Review and retry.")


def _prepare_deployment(config: StackConfig, stack: JsonObject, *, dry_run: bool) -> _Deployment:
    if dry_run:
        return _Deployment(config, stack, {}, None)
    output = config.path.parent / DEFAULT_OUTPUT_DIR
    before = project_snapshot(config)
    prepare_bridge_files(config, stack)
    files = project_snapshot(config)
    for path in (config.path, config.core.devices):
        if files[path] != before[path]:
            raise StackConfigError(f"OTA deployment changed at {path}. Review and retry.")
    for name in (
        STACK_OUTPUTS.settings,
        STACK_OUTPUTS.updater,
        STACK_OUTPUTS.verifier,
        STACK_OUTPUTS.export,
    ):
        path = output / name
        if not path.is_file():
            raise StackConfigError(f"Missing {path}. Run setup first.")
    env = subprocess_env_with_ota_password(output / STACK_OUTPUTS.settings, dry_run=False)
    return _Deployment(config, stack, files, env)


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
    deployment = _prepare_deployment(config, stack, dry_run=args.dry_run)
    failed = False
    deployment.outcomes.update(dict.fromkeys(targets, "not sent"))
    try:
        for profile, devices in groups.items():
            deployment.check_current()
            if _ota_profile(args, deployment, profile, devices):
                if args.verify:
                    return 1
                failed = True
    finally:
        sys.stdout.write("OTA summary:\n")
        for device, state in deployment.outcomes.items():
            sys.stdout.write(f"- {device}: {state}\n")
    return int(failed)


def _ota_profile(
    args: argparse.Namespace,
    deployment: _Deployment,
    profile: BridgeProfileSettings,
    targets: list[str],
) -> int:
    """Build one compatible firmware and send it only to its prevalidated device group."""
    config, stack = deployment.config, deployment.stack
    output_dir = config.path.parent / DEFAULT_OUTPUT_DIR
    bridge_project = _bridge_project(config)
    build_env = bridge_build_env(config, profile)
    labels = [bridge_label(stack, key) for key in targets]
    sys.stdout.write(f"OTA targets: {', '.join(labels)}; profile: {profile.name} ({build_env})\n")
    firmware = build_directory(bridge_project) / build_env / "firmware.bin"
    ota_script = output_dir / STACK_OUTPUTS.updater
    ota_config = output_dir / STACK_OUTPUTS.settings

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
        deployment.outcomes.update(dict.fromkeys(targets, f"build FAILED ({build_result})"))
        return build_result

    deployment.check_current()
    failed = False
    with firmware_image(firmware, dry_run=args.dry_run) as image:
        for device in targets:
            if not image.current():
                raise StackConfigError("OTA firmware changed. Review the build and retry.")
            command = _bridge_ota_command_args(
                ota_script=ota_script,
                ota_config=ota_config,
                device=mqtt_device_name(stack, device),
                firmware=image.path,
            )
            result, state = _upload_and_verify(args, command, ota_config, device, deployment)
            deployment.outcomes[device] = state
            if result:
                failed = True
                if args.verify:
                    break
    return int(failed)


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
    deployment: _Deployment,
) -> tuple[int, str]:
    """Report upload and post-boot failures separately so operators know which step failed."""
    deployment.check_current()
    deployment.outcomes[device] = "upload interrupted, check device"
    result = run_or_print(command, dry_run=args.dry_run, env=deployment.env)
    if result:
        return result, f"FAILED ({result}) during upload"
    if args.verify:
        deployment.outcomes[device] = "upload OK, verification pending"
        deployment.check_current()
        verify_command = _verify_command(ota_config, device, args.verify)
        result = run_or_print(verify_command, dry_run=args.dry_run, env=deployment.env)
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
