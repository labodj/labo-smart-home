"""Renderer for the generated PlatformIO bridge helper script."""

from __future__ import annotations


def render_platformio_bridge_targets_script() -> str:
    """Render a tiny PlatformIO extra script that adds IDE-visible stack targets."""
    return """\
\"\"\"Generated PlatformIO targets for LSH bridge environments.\"\"\"

from __future__ import annotations

import shlex
import sys

Import(\"env\")


def _items(option_name: str) -> list[str]:
    raw = env.GetProjectOption(option_name, \"\")
    return [
        item.strip()
        for line in str(raw).splitlines()
        for item in line.split(\",\")
        if item.strip()
    ]


def _option(option_name: str) -> str:
    return str(env.GetProjectOption(option_name, \"\")).strip()


def _platformio_command(envs: list[str], target: str | None = None) -> str:
    args = [
        env.subst(\"$PYTHONEXE\"),
        \"-m\",
        \"platformio\",
        \"run\",
        \"-d\",
        env.subst(\"$PROJECT_DIR\"),
    ]
    for env_name in envs:
        args.extend([\"-e\", env_name])
    if target is not None:
        args.extend([\"-t\", target])
    return \" \".join(shlex.quote(arg) for arg in args)


def _run_platformio(envs: list[str], target: str | None = None) -> None:
    _execute(_platformio_command(envs, target))


def _execute(command: str) -> None:
    exit_code = env.Execute(command)
    if exit_code:
        sys.exit(exit_code)


def _firmware_path() -> str:
    return env.subst(\"$BUILD_DIR/${PROGNAME}.bin\")


def _format_ota_command(template: str, device: str) -> str:
    firmware = shlex.quote(_firmware_path())
    return template.format(
        firmware=firmware,
        device=shlex.quote(device),
        env=env.subst(\"$PIOENV\"),
        profile=_option(\"custom_lsh_stack_profile\"),
        python=shlex.quote(env.subst(\"$PYTHONEXE\")),
    )


def _run_ota(devices: list[str]) -> None:
    template = _option(\"custom_lsh_stack_ota_template\")
    if not template:
        raise RuntimeError(\"custom_lsh_stack_ota_template is required for LSH OTA targets\")
    _run_platformio([env.subst(\"$PIOENV\")])
    for device in devices:
        _execute(_format_ota_command(template, device))


def _make_ota_target(device: str):
    def lsh_ota_target(*_args, **_kwargs) -> None:
        _run_ota([device])

    lsh_ota_target.__name__ = f\"lsh_ota_{device}\"
    return lsh_ota_target


def _lsh_ota_all_target(*_args, **_kwargs) -> None:
    _run_ota(list(ota_devices.values()))


ota_devices = {}
for entry in _items("custom_lsh_stack_ota_devices"):
    key, _, mqtt_id = entry.partition("=")
    ota_devices[key] = mqtt_id or key

if ota_devices:
    for device_id, mqtt_id in ota_devices.items():
        env.AddCustomTarget(
            f\"lsh_ota_{device_id}\",
            None,
            _make_ota_target(mqtt_id),
            title=f\"LSH OTA {device_id}\",
            description=f\"Build this bridge firmware and OTA-upload it to {device_id}.\",
        )

    env.AddCustomTarget(
        \"lsh_ota_all\",
        None,
        _lsh_ota_all_target,
        title=\"LSH OTA All\",
        description=\"Build this bridge firmware and OTA-upload it to all configured devices.\",
    )
"""
