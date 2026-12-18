"""Render bridge build, USB upload and MQTT OTA deployment commands."""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path

from .errors import StackConfigError
from .models import BridgeDeployTarget, JsonObject, StackConfig
from .paths import expand_home
from .platformio_utils import path_for_platformio


@dataclass(frozen=True)
class BridgeOtaArtifacts:
    """Generated helper files used by the standard Homie bridge OTA flow."""

    script: Path | None = None
    config: Path | None = None


def bridge_usb_port(config: StackConfig, device: str) -> str | None:
    """Return the configured USB port for a bridge device, if any."""
    target = _bridge_deploy_target(config, device)
    if target is not None and target.usb_port is not None:
        return target.usb_port
    template = config.bridge.usb_port_template
    return template.format(device=device) if template is not None else None


def bridge_ota_template(
    config: StackConfig, bridge_ota: BridgeOtaArtifacts | None = None
) -> str | None:
    """The target helper fills in the interpreter, Homie ID and binary at run time."""
    if config.broker is None:
        return None
    if not bridge_ota or not bridge_ota.script or not bridge_ota.config:
        raise StackConfigError("The generated Bridge OTA helper and settings are required.")
    project = config.platformio.bridge_project
    script = shlex.quote(path_for_platformio(bridge_ota.script, project))
    settings = shlex.quote(path_for_platformio(bridge_ota.config, project))
    return f"{{python}} {script} --config {settings} --device-id={{device}} {{firmware}}"


def render_bridge_ota_config(config: StackConfig) -> JsonObject:
    """Return file-based defaults for the standard Homie OTA updater."""
    settings = config.broker
    if settings is None:
        return {}

    broker: JsonObject = {"host": settings.host, "port": settings.port}
    _set_if_not_none(broker, "username", settings.username)
    _set_if_not_none(broker, "username_env", settings.username_env)
    _set_if_not_none(broker, "password_env", settings.password_env)
    # Both the launcher and the IDE run the helper from different directories.
    for key, value in (
        ("tls_cacert", settings.tls_cacert),
        ("tls_certfile", settings.tls_certfile),
        ("tls_keyfile", settings.tls_keyfile),
    ):
        if value is not None:
            broker[key] = str(config.path.parent / expand_home(Path(value), f"broker.{key}"))
    if settings.tls_insecure:
        broker["tls_insecure"] = True

    return {
        "schema": "homie-ota-config/v1",
        "broker": broker,
        "homie": {"base_topic": config.mqtt.homie_base_path, "version": "5"},
        "ota": {"timeout": settings.timeout} if settings.timeout is not None else {},
    }


def pio_command(project: str, envs: list[str], target: str | None) -> list[str]:
    """Return a PlatformIO CLI command as argv data."""
    command = ["platformio", "run", "-d", project]
    for platformio_env in envs:
        command.extend(["-e", platformio_env])
    if target is not None:
        command.extend(["-t", target])
    return command


def _bridge_deploy_target(config: StackConfig, device: str) -> BridgeDeployTarget | None:
    return next((target for target in config.bridge.devices if target.device == device), None)


def _set_if_not_none(target: JsonObject, key: str, value: object | None) -> None:
    if value is not None:
        target[key] = value
