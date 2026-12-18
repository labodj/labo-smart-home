"""Compare each Core's wiring with its last local build. Also shipped in the PlatformIO hook."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError as exc:
    # PlatformIO may run a different Python than the launcher.
    raise SystemExit("Install PlatformIO Core with Python 3.11 or newer.") from exc

BUILD_NOTE = ".lsh-core.sha256"


def wiring_hashes(source: Path) -> dict[str, str]:
    """Keep local edits local, including ID assignments. Ignore comments and whitespace."""
    try:
        with source.open("rb") as stream:
            common = tomllib.load(stream)
        devices = common.pop("devices")
        lock_name = common.get("generator", {}).get("id_lock_file", "lsh_devices.lock.toml")
        with source.with_name(lock_name).open("rb") as stream:
            ids = {k.lower(): v for k, v in tomllib.load(stream)["devices"].items()}
        # Preserve declaration order, which can affect local actions.
        return {
            key.lower(): hashlib.sha256(
                json.dumps([common, key, device, ids.get(key.lower())]).encode()
            ).hexdigest()
            for key, device in devices.items()
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        # The Core generator owns validation. A build note is optional.
        return {}


def build_note(wiring: str, firmware: Path) -> str:
    """Bind the settings to this HEX even when PlatformIO restores it from cache."""
    return f"{wiring} {hashlib.sha256(firmware.read_bytes()).hexdigest()}\n"
