"""OTA invariants shared by the launcher and the generated, standalone SCons script."""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, NamedTuple


def file_digest(path: Path) -> bytes:
    """Hash a file in bounded memory, including firmware binaries."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


class FirmwareImage(NamedTuple):
    """A private copy for this batch and the build output it came from."""

    source: Path
    path: Path
    digest: bytes | None

    def current(self) -> bool:
        """Check both files. A second build must never redirect an in-progress upload."""
        if self.digest is None:
            return True
        try:
            return file_digest(self.source) == self.digest == file_digest(self.path)
        except OSError:
            return False


@contextmanager
def firmware_image(source: Path, *, dry_run: bool = False) -> Iterator[FirmwareImage]:
    """Freeze a single profile until all uploads finish, including on early return."""
    if dry_run:
        yield FirmwareImage(source, source, None)
        return
    if not source.is_file() or source.stat().st_size == 0:
        raise FileNotFoundError(f"Empty or missing firmware: {source}")
    with TemporaryDirectory(prefix="lsh-ota-") as directory:
        path = Path(directory) / "firmware.bin"
        digest = file_digest(source)
        shutil.copyfile(source, path)
        path.chmod(0o400)
        yield FirmwareImage(source, path, digest)


def _link(table: Mapping[str, Any]) -> tuple[object, ...]:
    """Only fields that change the controller's wire contract matter to the Bridge."""
    timing = table.get("timing", {})
    return (
        table.get("preset"),
        table.get("features", {}).get("codec"),
        table.get("serial", {}).get("bridge_baud"),
        timing.get("ping_interval"),
        timing.get("connection_timeout"),
    )


def _controller_inputs(path: Path, export: Mapping[str, Any]) -> dict[str, object]:
    # Older PlatformIO interpreters can still build via USB without tomllib.
    import tomllib  # noqa: PLC0415

    with path.open("rb") as stream:
        core = tomllib.load(stream)
    limits = {}
    for flag in export["bridge"]["platformioBuildFlags"]:
        if flag.startswith("-DCONFIG_MAX_"):
            name, _, value = flag.partition("=")
            limits[name] = int(value.removesuffix("U"))
    devices = {}
    for key, item in core["devices"].items():
        name = key.strip().lower()
        # A local button edit is harmless while the shared image still fits.
        if name in export["controllers"]:
            for field in ("actuators", "buttons"):
                if len(item.get(field, {})) > limits[f"-DCONFIG_MAX_{field.upper()}"]:
                    raise ValueError(f"{name} exceeds Bridge capacity for {field}")
        devices[name] = (item.get("name", name), _link(item))
    return {"schema": core.get("schema_version"), "link": _link(core), "devices": devices}


def ota_revision(  # noqa: PLR0913
    source: Path,
    core: Path,
    settings: Mapping[str, object],
    export: Mapping[str, Any],
    *,
    profile: str,
    targets: Mapping[str, str],
) -> str:
    """Bind the complete profile to its source, destinations and generated contract."""
    import tomllib  # noqa: PLC0415

    with source.open("rb") as stream:
        stack = tomllib.load(stream)
    # The parser accepts whitespace around a profile name. The same spelling
    # must work in the generated IDE target and in a hand-edited assignment.
    for spec in stack.get("platformio", {}).get("bridge_profiles", ()):
        spec["name"] = spec["name"].strip()
    for target in stack.get("bridge", {}).get("devices", {}).values():
        if "profiles" in target:
            target["profiles"] = [name.strip() for name in target["profiles"]]
    inputs = {
        "stack": {
            k: stack.get(k)
            for k in ("schema_version", "core", "bridge", "mqtt", "broker", "platformio")
        },
        "core": _controller_inputs(core, export),
        "profile": profile,
        "targets": targets,
        "settings": settings,
        "bridge": export["bridge"],
        "controllers": {k: c["deviceName"] for k, c in export["controllers"].items()},
    }
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
