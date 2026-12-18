"""Path presentation helpers for CLI output and generated docs."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

from .errors import StackConfigError

DEFAULT_OUTPUT_DIR = Path("generated")


def stack_config_path(explicit: Path | None) -> Path:
    """Prefer an explicit config; otherwise find the nearest installation root."""
    if explicit is not None:
        source = absolute_path(explicit)
        # Explicit paths win over the working directory. Still use the owner's
        # profiles when the user points at a controller in an expanded project.
        if source.name == "lsh_devices.toml" and source.is_file():
            owner = nearest_stack_config(source.parent)
            if owner and owner.name == "lsh_stack.toml" and _owns_core(owner, source):
                return owner
        return source
    candidate = nearest_stack_config(Path.cwd())
    if candidate is not None:
        return candidate
    raise StackConfigError(
        "cannot find lsh_stack.toml or a standalone Core project here or in a parent directory; "
        "enter your stack directory or pass --config PATH. Start with new PROJECT_DIR."
    )


def nearest_stack_config(current: Path) -> Path | None:
    """Prefer a nested Core unless its topology belongs to the enclosing stack."""
    core = None
    for directory in (current, *current.parents):
        candidate = directory / "lsh_stack.toml"
        if candidate.is_file():
            if core is None or _owns_core(candidate, core):
                return candidate
            return core
        devices = directory / "lsh_devices.toml"
        if core is None and devices.is_file() and (directory / "platformio.ini").is_file():
            core = devices
    return core


def _owns_core(stack: Path, devices: Path) -> bool:
    # Do not silently detach a controller when a broken stack needs repair.
    try:
        table = tomllib.loads(stack.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    core = table.get("core", {})
    source = core.get("devices", "lsh_devices.toml") if isinstance(core, dict) else None
    return not isinstance(source, str) or (stack.parent / source).resolve() == devices.resolve()


def expand_home(path: Path, field: str) -> Path:
    """Turn an unavailable home directory into a useful configuration error."""
    try:
        return path.expanduser()
    except RuntimeError as exc:
        raise StackConfigError(
            f"{field}: cannot expand {path}. Use a relative or absolute path."
        ) from exc


def absolute_path(path: Path) -> Path:
    """Return an absolute path without resolving symlinks."""
    return Path(os.path.abspath(expand_home(path, "path")))  # noqa: PTH100


def display_path(path: Path, *, base_dir: Path | None = None) -> str:
    """Return a readable path, relative to ``base_dir`` when possible."""
    root = absolute_path(Path.cwd() if base_dir is None else base_dir)
    candidate = absolute_path(path)
    try:
        relative = candidate.relative_to(root)
    except ValueError:
        return str(path)
    return "." if str(relative) == "." else str(relative)


def path_from(base_dir: Path, path: Path) -> str:
    """Return ``path`` relative to ``base_dir`` for shell commands and docs."""
    try:
        return Path(os.path.relpath(path, base_dir)).as_posix()
    except ValueError:
        # Windows cannot express a relative path across drive letters.
        return path.as_posix()
