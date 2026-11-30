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


def core_device_keys(stack: JsonObject) -> list[str]:
    """Use hardware keys in the ordered device selection from the core export."""
    by_name = {
        str(json_object(device)["deviceName"]): key
        for key, device in json_object(stack["controllers"]).items()
    }
    system = json_object(json_object(stack["coordinator"])["systemConfig"])
    try:
        return [
            by_name[str(json_object(device)["name"])] for device in json_list(system["devices"])
        ]
    except KeyError as exc:
        raise StackConfigError(f"coordinator device has no matching controller: {exc}") from exc


def mqtt_device_name(stack: JsonObject, key: str) -> str:
    """Provision this Homie ID to match the coordinator subscription for the device."""
    return str(json_object(bridge_devices(stack)[key])["deviceName"])


def bridge_devices(stack: JsonObject) -> JsonObject:
    """Return bridge devices keyed by generated bridge identifier."""
    return json_object(json_object(stack["bridge"])["devices"])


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
    """Return allowed profiles in default-first order, preserving legacy unrestricted devices."""
    target = next((t for t in config.deploy.bridge.devices if t.device == device), None)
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


def profile_key(profile: BridgeProfileSettings | CoreProfileSettings) -> str:
    """Return the stable deploy-plan key for a firmware profile."""
    return profile.name


def bridge_build_env(config: StackConfig, profile: BridgeProfileSettings) -> str:
    """Return the PlatformIO build environment name for a bridge profile."""
    return "_".join((slug(config.platformio.bridge_env_prefix), slug(profile.name)))


def core_build_env(config: StackConfig, device: str, profile: CoreProfileSettings) -> str:
    """Return the PlatformIO build environment name for a core profile and device."""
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
