"""Update only pristine, recorded scaffold files; never overwrite customizations."""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from .errors import StackConfigError
from .models import StackConfig
from .platformio_utils import template_config
from .scaffold_templates import (
    BRIDGE_MAIN_TEMPLATE,
    BRIDGE_PLATFORMIO_TEMPLATE,
    CORE_BOOTSTRAP_SCRIPT_TEMPLATE,
    CORE_MAIN_TEMPLATE,
    CORE_PLATFORMIO_TEMPLATE,
)

MANIFEST = ".lsh-stack/templates.json"


def _digest(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def template_files(config: StackConfig) -> dict[Path, str]:
    """Limit ownership to build shells; topology, secrets and overrides are never templates."""
    root = config.path.parent
    core = config.platformio.core_project or config.core.devices.parent
    bridge = config.platformio.bridge_project or root / "bridge"
    files = (
        {}
        if config.platformio.uses_project_envs
        else {
            core / "platformio.ini": CORE_PLATFORMIO_TEMPLATE,
            core / "scripts/lsh_core_bootstrap.py": CORE_BOOTSTRAP_SCRIPT_TEMPLATE,
            core / "src/main.cpp": CORE_MAIN_TEMPLATE,
        }
    )
    if config.path == config.core.devices:
        return files
    return {
        **files,
        bridge / "platformio.ini": BRIDGE_PLATFORMIO_TEMPLATE,
        bridge / "src/main.cpp": BRIDGE_MAIN_TEMPLATE,
    }


def record_templates(config: StackConfig, created: dict[Path, str]) -> None:
    """Track only newly installed templates. Adding a Bridge keeps the original Core hashes."""
    root = config.path.parent
    manifest = root / MANIFEST
    _safe_path(root, manifest)
    hashes = _read_manifest(manifest)
    for path in template_files(config):
        if path in created:
            hashes[path.relative_to(root).as_posix()] = _digest(created[path])
    _save_manifest(root, hashes)


def _safe_path(root: Path, path: Path) -> None:
    # Refuse symlinks, including parent directories, before reads or writes.
    if not path.is_relative_to(root):
        raise StackConfigError(f"template is outside this installation: {path}")
    current = path
    while current != root:
        if current.is_symlink():
            raise StackConfigError(f"refusing a symlink in template path: {current}")
        if current.exists():
            if current == path and not current.is_file():
                raise StackConfigError(f"Expected a file at {path}.")
            if current != path and not current.is_dir():
                raise StackConfigError(f"Expected a directory at {current}.")
        current = current.parent


def _save_manifest(root: Path, hashes: dict[str, str]) -> None:
    path = root / MANIFEST
    _safe_path(root, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps({"schema": 1, "files": hashes}, indent=2) + "\n"
    if not path.is_file() or path.read_text(encoding="utf-8") != content:
        _atomic_write(path, content)


def _atomic_write(path: Path, content: str) -> None:
    """Finish writing beside the destination before replacing its directory entry."""
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            temporary = Path(handle.name)
            handle.write(content)
        if path.exists():
            temporary.chmod(path.stat().st_mode)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def update_templates(config: StackConfig, *, action: str) -> int:
    """Preview every difference; apply only files equal to their recorded originals."""
    root = config.path.parent
    manifest = root / MANIFEST
    _safe_path(root, manifest)
    hashes = _read_manifest(manifest)
    changes: list[tuple[Path, str, str]] = []
    conflicts = 0
    for path, desired in template_files(config).items():
        _safe_path(root, path)
        relative = path.relative_to(root).as_posix()
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == desired:
            hashes[relative] = _digest(desired)
            continue
        safe = current is not None and _digest(current) == hashes.get(relative)
        label = "update available" if safe else "custom/unknown: preserved"
        sys.stdout.write(f"{relative}: {label}\n")
        if action == "diff":
            sys.stdout.write(
                "".join(
                    difflib.unified_diff(
                        (current or "").splitlines(keepends=True),
                        desired.splitlines(keepends=True),
                        fromfile=relative,
                        tofile=relative + " (new template)",
                    )
                ),
            )
        if safe and current is not None:
            changes.append((path, current, desired))
        else:
            conflicts += 1
    if action != "apply":
        return 1 if changes or conflicts else 0
    # Generator discovery also uses our atomic file helpers through development.
    from .core_export import core_tool_candidate  # noqa: PLC0415

    project = config.platformio.core_project or config.core.devices.parent
    replacement = next(
        (text for path, _, text in changes if path == project / "platformio.ini"), None
    )
    preview = template_config(project, replacement) if replacement is not None else None
    core_tool_candidate(config.core, project, preview=preview)
    backup = root / ".lsh-stack/backups" / datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    for path, current, desired in changes:
        copy = backup / path.relative_to(root)
        _safe_path(root, copy)
        copy.parent.mkdir(parents=True, exist_ok=True)
        with copy.open("x", encoding="utf-8") as handle:
            handle.write(current)
        _atomic_write(path, desired)
        hashes[path.relative_to(root).as_posix()] = _digest(desired)
        sys.stdout.write(f"updated {path.relative_to(root)}; backup: {copy.relative_to(root)}\n")
    _save_manifest(root, hashes)
    sys.stdout.write(
        "Custom files need manual review with templates diff; run setup after updates.\n"
        if conflicts
        else "Templates current; run setup to regenerate and verify firmware.\n"
    )
    return 1 if conflicts else 0


def _read_manifest(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise StackConfigError(f"invalid {MANIFEST}: {exc}; restore its backup") from exc
    if (
        not isinstance(raw, dict)
        or set(raw) != {"schema", "files"}
        or type(raw["schema"]) is not int
        or raw["schema"] != 1
        or not isinstance(raw["files"], dict)
        or not all(
            isinstance(v, str) and re.fullmatch(r"[a-f0-9]{64}", v) for v in raw["files"].values()
        )
    ):
        raise StackConfigError(f"invalid {MANIFEST}; restore its backup")
    return dict(raw["files"])
