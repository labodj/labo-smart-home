"""Shared stack-view helpers used by CLI, render and deploy modules."""

from __future__ import annotations

import re
from typing import cast

from .errors import StackConfigError
from .models import BridgeProfileSettings, CoreProfileSettings, JsonObject, StackConfig

_SLUG_RE = re.compile(r"[^A-Za-z0-9_]+")


def json_object(raw: object, path: str = "value") -> JsonObject:
    """Validate and return a JSON object value."""
    if not isinstance(raw, dict):
        raise StackConfigError(f"{path} must be a JSON object.")
    return cast("JsonObject", raw)


def json_list(raw: object, path: str = "value") -> list[object]:
    """Validate and return a JSON array value."""
    if not isinstance(raw, list):
        raise StackConfigError(f"{path} must be a JSON array.")
    return cast("list[object]", raw)


def core_build_keys(stack: JsonObject) -> list[str]:
    """Only mixed installations need a separate list of local build targets."""
    if "coreDevices" in stack:
        return [str(key) for key in json_list(stack["coreDevices"])]
    return list(bridge_devices(stack))


def mqtt_device_name(stack: JsonObject, key: str) -> str:
    """Provision this Homie ID to match the coordinator subscription for the device."""
    controller = json_object(json_object(stack["controllers"])[key], f"controllers.{key}")
    return str(controller["deviceName"])


def bridge_label(stack: JsonObject, key: str) -> str:
    """Make address translation explicit in previews while keeping commands local."""
    name = mqtt_device_name(stack, key)
    return key if name == key else f"{key} (Homie {name})"


def bridge_devices(stack: JsonObject) -> JsonObject:
    """Only controllers selected for networking are in the deployment contract."""
    return json_object(stack["controllers"], "controllers")


def default_core_profile(
    profiles: tuple[CoreProfileSettings, ...],
) -> CoreProfileSettings:
    """Return the profile marked as default."""
    return next(profile for profile in profiles if profile.default)


def default_bridge_profile(
    profiles: tuple[BridgeProfileSettings, ...],
) -> BridgeProfileSettings:
    """Return the profile marked as default."""
    return next(profile for profile in profiles if profile.default)


def bridge_profiles_for_device(
    config: StackConfig, device: str
) -> tuple[BridgeProfileSettings, ...]:
    """Return allowed profiles with the preferred one first."""
    target = next((t for t in config.bridge.devices if t.device == device), None)
    profiles = config.platformio.bridge_profiles
    if target is None or not target.profiles:
        default = default_bridge_profile(profiles)
        return (default, *(p for p in profiles if p != default))
    by_name = {p.name: p for p in profiles}
    unknown = set(target.profiles) - by_name.keys()
    if unknown:
        raise StackConfigError(
            f"unknown bridge profile(s) for {device}: {', '.join(sorted(unknown))}"
        )
    return tuple(by_name[name] for name in target.profiles)


def bridge_build_env(config: StackConfig, profile: BridgeProfileSettings) -> str:
    """Return the PlatformIO build environment name for a bridge profile."""
    return "_".join((slug(config.platformio.bridge_env_prefix), slug(profile.name)))


def core_build_env(config: StackConfig, device: str, profile: CoreProfileSettings) -> str:
    """Return the PlatformIO build environment name for a core profile and device."""
    if profile.project_envs is not None:
        env = profile.project_envs.get(device.lower())
        if not env:
            raise StackConfigError(
                f"No {profile.name} environment in platformio.ini has custom_lsh_device = {device}."
            )
        return env
    suffix = None if profile.default else profile.name
    return env_name(config.platformio.core_env_prefix, device, suffix)


def bridge_usb_upload_env(
    config: StackConfig,
    profile: BridgeProfileSettings,
    device: str,
) -> str:
    """Return the per-device USB upload environment for a bridge profile."""
    return env_name(bridge_build_env(config, profile), "usb", device)


def bridge_flag_section(device: str) -> str:
    """Return the generated PlatformIO section holding bridge build flags."""
    return f"lsh_stack_bridge_{slug(device)}"


def env_name(prefix: str, device: str | None = None, suffix: str | None = None) -> str:
    """Return a stable PlatformIO environment name from user-facing labels."""
    pieces = [slug(prefix)]
    if device is not None:
        pieces.append(slug(device))
    if suffix is not None:
        pieces.append(slug(suffix))
    return "_".join(piece for piece in pieces if piece)


def slug(value: str) -> str:
    """Return an ASCII-ish identifier segment suitable for PlatformIO names."""
    normalized = _SLUG_RE.sub("_", value.strip()).strip("_")
    return normalized or "device"
