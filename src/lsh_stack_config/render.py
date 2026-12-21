"""Assemble the generated file tree, write changed outputs and check their freshness."""

from __future__ import annotations

import json
from collections.abc import Mapping
from importlib.resources import files as package_files
from pathlib import Path
from typing import NamedTuple

from .build_contract import check_build_flags
from .composer import network_click_index, unmapped_clicks
from .deploy import render_bridge_ota_config
from .development import local_sources
from .errors import StackConfigError
from .models import JsonObject, StackConfig
from .paths import display_path, path_from
from .platformio_utils import bridge_fragment, core_fragment, target_script
from .render_common import bridge_label, core_build_env, core_build_keys, json_list, json_object
from .render_guides import render_generated_readme
from .render_node_red import node_red_settings, render_node_red_flow
from .render_platformio import render_core_profiles, render_platformio_bridge_ini
from .template_updates import _atomic_write, _safe_path


class StackFiles(NamedTuple):
    """Files owned by the shared installation, including optional broker tools."""

    export: str = "lsh-stack-config.json"
    flow: str = "node-red-flow.json"
    guide: str = "README.generated.md"
    settings: str = "bridge-ota.json"
    updater: str = "bridge-ota.py"
    verifier: str = "bridge-verify.py"


STACK_OUTPUTS = StackFiles()


def _helper(name: str) -> str:
    """Load executable source from the package, including inside the zipapp."""
    package = package_files("lsh_stack_config")
    script = package.joinpath("resources").joinpath(name).read_text(encoding="utf-8")
    if name == "platformio_bridge_targets.py":
        shared = package.joinpath("ota_batch.py").read_text(encoding="utf-8")
        return shared + "\n" + script
    return script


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
    return write_rendered_files(config, render_output_tree(output_dir, config, stack))


def check_output_paths(config: StackConfig, files: Mapping[Path, str | None]) -> None:
    """Check all destinations before replacing a generated file or updating the ID lock."""
    root = config.path.parent
    projects = {
        path: fragment.parent.parent
        for fragment in (core_fragment(config), bridge_fragment(config))
        for path in (fragment, target_script(fragment))
    }
    for path in files:
        # A stack may explicitly reference a sibling project. Only its own
        # two generated files are eligible for writes outside the stack.
        owner = projects.get(path, root)
        _safe_path(root if owner.is_relative_to(root) else owner.parent, path)
        if path in projects and path.suffix == ".py" and path.is_file():
            expected = _helper(path.name.replace("-", "_"))
            if path.read_text(encoding="utf-8") != expected:
                raise StackConfigError(
                    f"Preserved custom script {display_path(path)}. Move it to scripts/ "
                    "and add it to extra_scripts before regenerating."
                )


def write_rendered_files(config: StackConfig, files: Mapping[Path, str | None]) -> dict[Path, str]:
    """Apply a complete plan. Preserve timestamps for identical inputs."""
    check_output_paths(config, files)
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


def render_core_files(config: StackConfig, names: list[str]) -> dict[Path, str]:
    """Core builds can refresh their own files even when network setup is incomplete."""
    ini = core_fragment(config)
    if config.platformio.uses_project_envs:
        environments = tuple(
            f"env:{core_build_env(config, device, profile)}"
            for profile in config.platformio.core_profiles
            for device in names
        )
        check_build_flags(ini, "", environments=environments)
        return {}
    targets = target_script(ini)
    content = render_core_profiles(config, names, ini, targets)
    check_build_flags(ini, content)
    return {
        ini: content,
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
        output_dir / STACK_OUTPUTS.export: stack_json(stack),
        output_dir / STACK_OUTPUTS.flow: json.dumps(render_node_red_flow(logic), indent=2) + "\n",
        **render_core_files(config, core_build_keys(stack)),
    }
    bridge_ini = bridge_fragment(config)
    bridge_targets = target_script(bridge_ini)
    ota = config.broker is not None
    script, settings = output_dir / STACK_OUTPUTS.updater, output_dir / STACK_OUTPUTS.settings
    files[bridge_targets] = _helper("platformio_bridge_targets.py") if ota else None
    files[output_dir / STACK_OUTPUTS.verifier] = (
        package_files("lsh_stack_config").joinpath("ota_verify.py").read_text(encoding="utf-8")
        if ota
        else None
    )
    files[script] = _ota_helper(config, output_dir) if ota else None
    files[settings] = stack_json(render_bridge_ota_config(config)) if ota else None
    files[bridge_ini] = render_platformio_bridge_ini(
        config, stack, bridge_ini, bridge_targets if ota else None, output_dir
    )
    files[output_dir / STACK_OUTPUTS.guide] = render_generated_readme(config, stack, output_dir)
    return files


def generated_file_problems(output_dir: Path, config: StackConfig, stack: JsonObject) -> list[str]:
    """Check every expected output without writing files or displaying secrets."""
    return check_rendered_files(render_output_tree(output_dir, config, stack))


def check_rendered_files(files: Mapping[Path, str | None]) -> list[str]:
    """Return user-facing problems in render order."""
    return list(rendered_file_issues(files).values())


def rendered_file_issues(files: Mapping[Path, str | None]) -> dict[Path, str]:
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
