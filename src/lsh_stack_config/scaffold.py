"""Create starter LSH installation projects."""

from __future__ import annotations

import json
import re
import shutil
import sys
import tomllib
from dataclasses import replace
from pathlib import Path

from .composer import compose_stack
from .core_export import core_keys, load_core_export, network_core
from .errors import StackConfigError
from .launcher import command_arg, lsh_stack_command
from .models import StackConfig
from .parser import load_stack_config, parse_stack_config
from .render import render_output_tree
from .render_common import core_build_keys
from .scaffold_templates import (
    CORE_PROJECT_README_TEMPLATE,
    ETL_PROFILE_OVERRIDE_TEMPLATE,
    LOCAL_DEVICES_TEMPLATE,
    PROJECT_README_TEMPLATE,
    stack_template,
)
from .standalone import OVERLAY, core_overlay, core_project
from .template_updates import (
    MANIFEST,
    _atomic_write,
    _read_manifest,
    _safe_path,
    record_templates,
    template_files,
)
from .wizard import guided_config


def write_starter(path: Path, *, mode: str | None = None) -> None:
    """Create one editable project, guided unless a ready-made example was requested."""
    _validate_project_dir(path)
    if mode is None:
        stack, devices = guided_config()
    else:
        stack = stack_template() if mode == "bridge" else None
        devices = LOCAL_DEVICES_TEMPLATE

    names = list(tomllib.loads(devices)["devices"])
    command = _starter_command()
    if stack is None:
        config = core_project(path / "lsh_devices.toml", discover=False)
        files = _core_starter_files(config, names, command)
    else:
        config = parse_stack_config(path / "lsh_stack.toml", tomllib.loads(stack))
        files = _starter_files(config, names, command)
        files[config.path] = stack
    files[config.core.devices] = devices
    _write_files(config, files, copy_launcher=True)

    kind = "Core + Bridge" if stack is not None else "Core"
    wiring = config.core.devices.relative_to(path).as_posix()
    sys.stdout.write(f"Created Labo Smart Home | {kind} in {path}\n")
    if mode is not None:
        sys.stdout.write("Example wiring: panel.wall_button (A0) toggles panel.light (R0).\n")
    sys.stdout.write(f"Check the pins in {wiring}. Keep the ID lock after the first build.\n")
    sys.stdout.write(f"- cd {command_arg(path)}\n- {command} status\n- {command} setup\n")
    sys.stdout.write("Setup builds locally with PlatformIO. It never uploads firmware.\n")


def _starter_command() -> str:
    archive = Path(sys.argv[0])
    if archive.suffix == ".pyz" and archive.is_file():
        return "python lsh-stack.pyz"
    return lsh_stack_command()


def _write_files(config: StackConfig, files: dict[Path, str], *, copy_launcher: bool) -> None:
    """Preflight every target. Roll back only entries created by this invocation."""
    root = config.path.parent
    archive = Path(sys.argv[0]).absolute()
    launcher = root / "lsh-stack.pyz"
    targets = list(files)
    copy = copy_launcher and archive.suffix == ".pyz" and archive.is_file() and archive != launcher
    if copy:
        targets.append(launcher)
    for target in targets:
        _safe_path(root, target)
        if target.exists():
            raise StackConfigError(f"File already exists: {target}. Choose a new directory.")

    created = []
    try:
        for path, content in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as handle:
                created.append(path)
                handle.write(content)
        if copy:
            with archive.open("rb") as source, launcher.open("xb") as destination:
                created.append(launcher)
                shutil.copyfileobj(source, destination)
            shutil.copymode(archive, launcher)
        record_templates(config, files)
    except (OSError, StackConfigError, KeyboardInterrupt):
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise


def _extend_selection(source: Path, devices: list[str], *, dry_run: bool) -> int:
    """Keep the original file, including comments and custom tables, intact outside the list."""
    config = load_stack_config(source)
    current = tuple(key.lower() for key in config.bridge.selected_devices)
    existing = current or (tuple(core_keys(config)) if devices else ())
    added = [name for name in devices if name not in existing]
    if not added:
        sys.stdout.write("A Bridge is already configured. No changes.\n")
        return 0
    if not current:
        raise StackConfigError(f"Unknown Core key(s): {', '.join(added)}.")
    _safe_path(source.parent, source)
    text = source.read_text(encoding="utf-8")
    expected = tomllib.loads(text)
    expected["bridge"]["selected_devices"].extend(added)
    # A hand-written list may span lines or use dotted keys. Only edit a simple
    # list when parsing the result proves the intended field is the sole change.
    for match in re.finditer(r"(?m)^[ \t]*selected_devices[ \t]*=[ \t]*\[[^\]\n]*\]", text):
        before = text[: match.end() - 1].rstrip()
        separator = " " if before.endswith(",") else ", "
        content = before + separator + json.dumps(added)[1:-1] + text[match.end() - 1 :]
        try:
            if tomllib.loads(content) == expected:
                break
        except tomllib.TOMLDecodeError:
            continue
    else:
        raise StackConfigError(f"Add {added} to [bridge].selected_devices in {source} by hand.")
    config = parse_stack_config(source, expected)
    stack = compose_stack(config, load_core_export(network_core(config)))
    render_output_tree(source.parent / "generated", config, stack)
    sys.stdout.write(f"Add Bridge support for {', '.join(added)} in {source}.\n")
    if dry_run:
        sys.stdout.write("Preview only. No files written.\n")
    else:
        _atomic_write(source, content)
        sys.stdout.write(f"Next, run {lsh_stack_command()} setup.\n")
    return 0


def add_bridge(source: Path, *, dry_run: bool, devices: list[str]) -> int:
    """Expand a project in place. Validate the entire deployment before writing."""
    root = source.parent
    stack_path = root / "lsh_stack.toml"
    devices = [key.lower() for key in devices]
    if source.name != "lsh_devices.toml" or stack_path.exists():
        path = stack_path if source.name == "lsh_devices.toml" else source
        return _extend_selection(path, devices, dry_run=dry_run)
    content = stack_template(devices, devices_path="lsh_devices.toml")
    config = parse_stack_config(stack_path, tomllib.loads(content))
    if not (root / "platformio.ini").is_file():
        raise StackConfigError("Expected a Core PlatformIO project beside lsh_devices.toml.")
    stack = compose_stack(config, load_core_export(network_core(config)))
    outputs = render_output_tree(root / "generated", config, stack)
    files = {
        path: text
        for path, text in template_files(config).items()
        if path.is_relative_to(root / "bridge")
    }
    files[stack_path] = content
    targets = {*files, *outputs}
    _safe_path(root, root / MANIFEST)
    _read_manifest(root / MANIFEST)
    _check_expansion_paths(source, targets, core_build_keys(stack))
    sys.stdout.write("Keep the Core, wiring and ID lock in place. Add:\n")
    for path in files:
        sys.stdout.write(f"- {path.relative_to(root)}\n")
    if dry_run:
        sys.stdout.write("Preview only. No files written.\n")
        return 0
    _write_files(config, files, copy_launcher=False)
    sys.stdout.write("Bridge added. Check board, rx_pin and tx_pin in lsh_stack.toml.\n")
    sys.stdout.write(f"Next, run {lsh_stack_command()} setup in {root}.\n")
    return 0


def _check_expansion_paths(source: Path, targets: set[Path], devices: list[str]) -> None:
    root = source.parent
    for path in sorted(targets):
        _safe_path(root, path)
        if path.exists():
            if path != root / OVERLAY or not path.is_file():
                raise StackConfigError(f"Cannot add Bridge. Existing file or directory: {path}")
            if path.read_text(encoding="utf-8") != core_overlay(core_project(source), devices):
                raise StackConfigError(
                    f"Review changes to {path} before adding a Bridge. "
                    "If you renamed controllers, run generate first."
                )


def _validate_project_dir(path: Path) -> None:
    if path.suffix == ".toml":
        raise StackConfigError("Pass a directory path to new. It creates a project directory.")
    if path.exists() and not path.is_dir():
        raise StackConfigError(f"Project target exists but is not a directory: {path}")
    if (path / "lsh_devices.toml").exists():
        raise StackConfigError(
            "Existing Core project. Use bridge add to preserve its configuration."
        )
    for target in (path / "lsh_stack.toml", path / MANIFEST):
        _safe_path(path, target)
        if target.exists():
            raise StackConfigError(
                f"Installation already exists at {path}. Choose a new directory."
            )


def _starter_files(config: StackConfig, names: list[str], command: str) -> dict[Path, str]:
    path = config.path.parent
    connected = config.bridge.selected_devices or tuple(names)
    if "all" in connected and config.broker is not None:
        raise StackConfigError(
            "Controller 'all' would conflict with the fleet OTA target. Choose another key."
        )
    # The bootstrap hook must be named before the project has been written.
    platformio = replace(
        config.platformio, core_extra_script=path / "core/scripts/lsh_core_bootstrap.py"
    )
    return {
        **template_files(config),
        path / OVERLAY: core_overlay(replace(config, platformio=platformio), names),
        path / "README.md": PROJECT_README_TEMPLATE.format(lsh_stack_command=command),
    }


def _core_starter_files(config: StackConfig, names: list[str], command: str) -> dict[Path, str]:
    path = config.path.parent
    return {
        path / "README.md": CORE_PROJECT_README_TEMPLATE.format(lsh_stack_command=command),
        **template_files(config),
        path / OVERLAY: core_overlay(config, names),
    }


def ensure_project_scaffolds(config: StackConfig) -> list[Path]:
    """Create missing core/bridge PlatformIO shells referenced by an existing stack."""
    project_dir = config.path.parent
    core_project = config.platformio.core_project or config.core.devices.parent
    bridge_project = config.platformio.bridge_project or project_dir / "bridge"
    templates = template_files(config)
    files: dict[Path, str] = {}
    for project in (core_project, bridge_project):
        if not (project / "platformio.ini").exists():
            files.update(
                {path: text for path, text in templates.items() if path.is_relative_to(project)}
            )
    if not config.platformio.uses_project_envs:
        files.update(
            _core_optional_files(core_project=core_project, devices_path=config.core.devices)
        )

    written: list[Path] = []
    for target, content in files.items():
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written.append(target)
    return written


def _core_optional_files(*, core_project: Path, devices_path: Path) -> dict[Path, str]:
    header = _etl_profile_override_header(devices_path)
    if header is None:
        return {}
    return {core_project / "include" / header: ETL_PROFILE_OVERRIDE_TEMPLATE}


def _etl_profile_override_header(devices_path: Path) -> str | None:
    try:
        raw = tomllib.loads(devices_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    features = raw.get("features")
    if not isinstance(features, dict):
        return None
    header = features.get("etl_profile_override_header")
    return header if isinstance(header, str) and header else None
