#!/usr/bin/env python3
"""Generated LSH bridge OTA wrapper. Do not edit by hand."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# These locations follow the project when it moves. Do not search other
# checkouts in the user's home directory for an executable updater.
PROJECT = "../bridge"
LOCAL_HOMIE = ""
PAHO_REQUIREMENT = "paho-mqtt>=2.1,<3"


def _find_updater(explicit: Path | None) -> Path:
    folder = Path(__file__).resolve().parent
    if explicit:
        candidates = [explicit]
    elif LOCAL_HOMIE:
        candidates = [folder / LOCAL_HOMIE / "scripts/homie_ota.py"]
    else:
        libdeps = folder / PROJECT / ".pio/libdeps"
        candidates = sorted(libdeps.glob("*/homie-v5/scripts/homie_ota.py"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    sys.exit("Homie updater missing. Run setup or pass --updater PATH.")


def _prompt_for_password_env(config: Path, parser: argparse.ArgumentParser) -> None:
    try:
        broker = json.loads(config.read_text(encoding="utf-8"))["broker"]
        key = broker.get("password_env")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(f"Cannot read broker settings from {config}: {exc}")
    if not key or key in os.environ:
        return
    if not sys.stdin or not sys.stdin.isatty():
        parser.error(f"Set {key} in the environment or run from an interactive terminal.")
    os.environ[key] = getpass.getpass(f"MQTT password ({key}): ")


def _updater_command(updater: Path, passthrough: list[str]) -> list[str]:
    from importlib.metadata import PackageNotFoundError, version

    try:
        from paho.mqtt.enums import CallbackAPIVersion

        major, minor = version("paho-mqtt").split(".")[:2]
        if major == "2" and int(minor) >= 1 and hasattr(CallbackAPIVersion, "VERSION2"):
            return [sys.executable, str(updater), *passthrough]
    except (ImportError, PackageNotFoundError, ValueError):
        pass
    if uv := shutil.which("uv"):
        return [uv, "run", "--no-project", "--with", PAHO_REQUIREMENT, str(updater), *passthrough]
    sys.exit(f"Install uv or {PAHO_REQUIREMENT} to use the Homie updater.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generated LSH bridge OTA wrapper.",
        epilog="Normal use: lsh-stack ota DEVICE... (or --all)",
        allow_abbrev=False,
    )
    parser.add_argument("--updater", type=Path, default=os.environ.get("LSH_HOMIE_OTA_UPDATER"))
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--device-id", required=True)
    parser.add_argument("firmware")
    args = parser.parse_args()
    updater = _find_updater(args.updater)
    _prompt_for_password_env(args.config, parser)
    command = _updater_command(
        updater, ["--config", str(args.config), f"--device-id={args.device_id}", args.firmware]
    )
    return subprocess.run(command, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
