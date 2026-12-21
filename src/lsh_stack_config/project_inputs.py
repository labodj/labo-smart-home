"""Bind a local confirmation or OTA batch to the selected installation."""

from __future__ import annotations

import tomllib
from pathlib import Path

from .core_export import core_tool_candidate
from .models import StackConfig
from .ota_batch import file_digest
from .paths import DEFAULT_OUTPUT_DIR
from .platformio_utils import bridge_fragment, core_fragment, platformio_inputs, target_script
from .render import STACK_OUTPUTS
from .template_updates import MANIFEST, template_files

Snapshot = dict[Path, tuple[Path, bytes | None]]


def _core_paths(source: Path) -> set[Path]:
    with source.open("rb") as stream:
        settings = tomllib.load(stream).get("generator", {})
    if not isinstance(settings, dict):
        return set()
    directory = settings.get("output_dir", "include")
    lock = settings.get("id_lock_file", "lsh_devices.lock.toml")
    if not isinstance(lock, str) or Path(lock).name != lock or not isinstance(directory, str):
        return set()
    paths = {source.with_name(lock)}
    output = (source.parent / directory).resolve()
    if output.is_relative_to(source.parent.resolve()):
        # A generated router and per-controller headers can survive a partial restore.
        paths.update(output.glob("*.h*"))
        paths.update(output.glob("*/*.h*"))
    return paths


def project_snapshot(config: StackConfig) -> Snapshot:
    """Re-expand includes on every call so a newly added override also counts."""
    root = config.path.parent
    core = config.platformio.core_project or config.core.devices.parent
    paths = {config.path, config.core.devices, root / MANIFEST, *template_files(config)}
    paths.update(_core_paths(config.core.devices))
    paths.update(platformio_inputs(core))
    fragments = [core_fragment(config)]
    if config.path != config.core.devices:
        bridge = bridge_fragment(config)
        paths.update(platformio_inputs(bridge.parent.parent))
        paths.update(root / DEFAULT_OUTPUT_DIR / name for name in STACK_OUTPUTS)
        fragments.append(bridge)
    for fragment in fragments:
        paths.update((fragment, target_script(fragment)))
    tool, _ = core_tool_candidate(config.core, core)
    if tool is not None:
        paths.add(tool)
        paths.update((tool.parent / "lsh_static_config").rglob("*.py"))
    if config.platformio.core_extra_script:
        paths.add(config.platformio.core_extra_script)
    # Keep neither credentials nor firmware contents in the comparison.
    return {path: (path.resolve(), file_digest(path) if path.is_file() else None) for path in paths}
