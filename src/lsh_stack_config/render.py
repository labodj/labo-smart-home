"""Assemble the generated file tree, write changed outputs and check their freshness."""

from __future__ import annotations

import json
from importlib.resources import files as package_files
from pathlib import Path

from .composer import network_click_index, unmapped_clicks
from .deploy import (
    BridgeOtaArtifacts,
    render_bridge_ota_config,
)
from .development import local_sources
from .models import JsonObject, StackConfig
from .paths import display_path, path_from
from .render_common import bridge_label, core_build_keys, json_list, json_object
from .render_guides import render_generated_readme
from .render_node_red import node_red_settings, render_node_red_flow
from .render_platformio import render_core_profiles, render_platformio_bridge_ini
from .template_updates import _atomic_write, _safe_path


def _helper(name: str) -> str:
    """Load executable source from the package, including inside the zipapp."""
    return (
        package_files("lsh_stack_config")
        .joinpath("resources")
        .joinpath(name)
        .read_text(encoding="utf-8")
    )


def stack_json(stack: JsonObject) -> str:
    """Return stable JSON for generated stack artifacts."""
    return json.dumps(stack, indent=2, sort_keys=True) + "\n"


def render_report(config: StackConfig, stack: JsonObject) -> str:
    """Render a concise bring-up report for the generated stack config."""
    coordinator = json_object(stack["coordinator"])
    system_config = json_object(coordinator["systemConfig"])
    devices = json_list(system_config["devices"])
    bridge = json_object(stack["bridge"])
    bridge_devices = json_object(stack["controllers"])
    bridge_flags = json_list(bridge["platformioBuildFlags"])
    profiles = config.platformio.bridge_profiles
    profile_word = "profile" if len(profiles) == 1 else "profiles"
    lines = [
        "LSH stack composer",
        f"- stack config: {display_path(config.path)}",
        f"- core config: {display_path(config.core.devices)}",
        f"- MQTT protocol: {json_object(coordinator['options'])['protocol']}",
        f"- Core controllers: {len(core_build_keys(stack))}, with Bridge: {len(devices)}",
        f"- mapped network clicks: {len(config.network_clicks)}",
        f"- core network-click declarations: {len(network_click_index(stack))}",
        f"- bridge firmware: shared binary, {len(profiles)} {profile_word} "
        f"({len(bridge_flags)} build flags)",
        "- bridge upload targets:",
    ]
    lines.extend(f"  - {bridge_label(stack, key)}" for key in bridge_devices)
    lines.extend(f"Warning: {note}" for note in unmapped_clicks(config, stack))

    return "\n".join(lines) + "\n"


def write_if_changed(path: Path, content: str) -> str | None:
    """Compare like the freshness check, including files with Windows line endings."""
    action = "modified"
    try:
        if path.read_text(encoding="utf-8") == content:
            return None
    except FileNotFoundError:
        action = "created"
    except UnicodeError:
        pass  # Replace a damaged generated file with the canonical text.
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, content)
    return action


def write_output_tree(output_dir: Path, config: StackConfig, stack: JsonObject) -> dict[Path, str]:
    """Apply one inventory. A missing value retires only that specific managed file."""
    return write_rendered_files(output_dir, render_output_tree(output_dir, config, stack))


def write_rendered_files(output_dir: Path, files: dict[Path, str | None]) -> dict[Path, str]:
    """Check all destinations before replacing a generated file."""
    for path in files:
        _safe_path(output_dir.parent, path)
    changes: dict[Path, str] = {}
    for path, content in files.items():
        if content is None:
            if path.is_file():
                path.unlink()
                changes[path] = "removed"
        elif action := write_if_changed(path, content):
            changes[path] = action
    return changes


def output_summary(changes: dict[Path, str]) -> str:
    """Keep repeated generation quiet and list only files that changed."""
    if not changes:
        return "Generated files are current.\n"
    return "".join(f"- {action} {display_path(path)}\n" for path, action in changes.items())


def render_core_files(
    output_dir: Path, config: StackConfig, names: list[str]
) -> dict[Path, str | None]:
    """Core builds can refresh their own files even when network setup is incomplete."""
    if config.platformio.uses_project_envs:
        return {}
    ini = output_dir / "platformio-core.ini"
    targets = output_dir / "platformio-core-targets.py"
    return {
        ini: render_core_profiles(config, names, ini, targets),
        targets: _helper("platformio_core_targets.py"),
    }


def _ota_helper(config: StackConfig, output_dir: Path) -> str:
    """Bind the standalone IDE helper to the same Homie checkout as the build."""
    project = config.platformio.bridge_project or config.path.parent / "bridge"
    source = local_sources(project).get("homie")
    script = _helper("bridge_ota.py")
    script = script.replace(
        'PROJECT = "../bridge"', f"PROJECT = {path_from(output_dir, project)!r}"
    )
    if source:
        script = script.replace(
            'LOCAL_HOMIE = ""', f"LOCAL_HOMIE = {path_from(output_dir, source)!r}"
        )
    return script


def render_output_tree(
    output_dir: Path, config: StackConfig, stack: JsonObject
) -> dict[Path, str | None]:
    """One source of truth for generation and read-only freshness checks."""
    logic = node_red_settings(stack)
    files: dict[Path, str | None] = {
        output_dir / "lsh-stack-config.json": stack_json(stack),
        output_dir / "node-red-flow.json": json.dumps(render_node_red_flow(logic), indent=2) + "\n",
        **render_core_files(output_dir, config, core_build_keys(stack)),
    }
    bridge_targets = output_dir / "platformio-bridge-targets.py"
    ota = config.broker is not None
    script, settings = output_dir / "bridge-ota.py", output_dir / "bridge-ota.json"
    files[bridge_targets] = _helper("platformio_bridge_targets.py") if ota else None
    files[output_dir / "bridge-verify.py"] = (
        package_files("lsh_stack_config").joinpath("ota_verify.py").read_text(encoding="utf-8")
        if ota
        else None
    )
    files[script] = _ota_helper(config, output_dir) if ota else None
    files[settings] = stack_json(render_bridge_ota_config(config)) if ota else None
    bridge_ota = BridgeOtaArtifacts(script=script, config=settings) if ota else BridgeOtaArtifacts()
    bridge_ini = output_dir / "platformio-bridge.ini"
    files[bridge_ini] = render_platformio_bridge_ini(
        config, stack, bridge_ini, bridge_targets if ota else None, bridge_ota
    )
    files[output_dir / "README.generated.md"] = render_generated_readme(config, stack, output_dir)
    return files


def generated_file_problems(output_dir: Path, config: StackConfig, stack: JsonObject) -> list[str]:
    """Check every expected output without writing files or displaying secrets."""
    return check_rendered_files(render_output_tree(output_dir, config, stack))


def check_rendered_files(files: dict[Path, str | None]) -> list[str]:
    """Return user-facing problems in render order."""
    return list(rendered_file_issues(files).values())


def rendered_file_issues(files: dict[Path, str | None]) -> dict[Path, str]:
    """Keep paths structured so build advice never depends on translated messages."""
    problems: dict[Path, str] = {}
    for path, content in files.items():
        if content is None:
            if path.exists():
                problems[path] = f"obsolete {display_path(path)}. Run generate."
            continue
        try:
            actual = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            problems[path] = f"missing or unreadable {display_path(path)}. Run generate."
            continue
        if actual != content:
            problems[path] = f"outdated {display_path(path)}. Run generate."
    return problems
