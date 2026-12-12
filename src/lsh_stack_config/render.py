"""Assemble the generated file tree, write changed outputs and check their freshness."""

from __future__ import annotations

import json
from importlib.resources import files as package_files
from pathlib import Path

from .bridge_ota_script import render_bridge_ota_script
from .deploy import (
    BridgeOtaArtifacts,
    render_bridge_ota_config,
    render_deploy_plan,
    uses_generated_bridge_ota_script,
)
from .models import JsonObject, StackConfig
from .paths import display_path
from .platformio_bridge_targets_script import render_platformio_bridge_targets_script
from .platformio_core_system_tools_script import render_platformio_core_system_tools_script
from .platformio_core_targets_script import render_platformio_core_targets_script
from .render_common import json_list, json_object
from .render_guides import render_generated_readme, render_node_red_setup_guide
from .render_node_red import render_node_red_flow
from .render_platformio import render_platformio_bridge_ini, render_platformio_core_ini


def stack_json(stack: JsonObject) -> str:
    """Return stable JSON for generated stack artifacts."""
    return json.dumps(stack, indent=2, sort_keys=True) + "\n"


def render_report(config: StackConfig, stack: JsonObject) -> str:
    """Render a concise bring-up report for the generated stack config."""
    coordinator = json_object(stack["coordinator"])
    system_config = json_object(coordinator["systemConfig"])
    devices = json_list(system_config["devices"])
    bridge = json_object(stack["bridge"])
    bridge_devices = json_object(bridge["devices"])
    bridge_flags = json_list(bridge["platformioBuildFlags"])
    profiles = config.platformio.bridge_profiles
    profile_word = "profile" if len(profiles) == 1 else "profiles"
    mapped_clicks = json_list(stack.get("mappedNetworkClicks", []))
    unmapped_clicks = json_list(coordinator.get("unmappedNetworkClicks", []))

    lines = [
        "LSH stack composer",
        f"- stack config: {display_path(config.path)}",
        f"- core config: {display_path(config.core.devices)}",
        f"- transport: {json_object(stack['transport'])['mode']}",
        f"- MQTT protocol: {stack['protocol']}",
        f"- devices: {len(devices)}",
        f"- mapped network clicks: {len(mapped_clicks)}",
        f"- core network-click declarations: {len(unmapped_clicks)}",
        f"- bridge firmware: wide firmware, {len(profiles)} {profile_word} "
        f"({len(bridge_flags)} build flags)",
        "- bridge upload targets:",
    ]
    lines.extend(f"  - {device_key}" for device_key in bridge_devices)

    return "\n".join(lines) + "\n"


def _write_if_changed(path: Path, content: str) -> None:
    """Write changed content while preserving useful build-input modification times."""
    try:
        if path.read_bytes() == content.encode("utf-8"):
            return
    except FileNotFoundError:
        pass
    path.write_text(content, encoding="utf-8")


def write_output_tree(output_dir: Path, config: StackConfig, stack: JsonObject) -> list[Path]:
    """Write the generated files consumed by bridge, coordinator and Node-RED."""
    files = render_output_tree(output_dir, config, stack)
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_if_changed(path, content)
    # Remove only known disposable outputs, never arbitrary user files.
    optional = (
        "platformio-core-system-tools.py",
        "platformio-bridge-targets.py",
        "platformio-bridge-batch.py",
        "bridge-ota.py",
        "bridge-ota.json",
        "bridge-verify.py",
    )
    stale = [output_dir / name for name in optional]
    stale.extend((output_dir / "bridge-platformio-flags").glob("*.txt"))
    for path in stale:
        if path not in files:
            path.unlink(missing_ok=True)
    return list(files)


def render_output_tree(output_dir: Path, config: StackConfig, stack: JsonObject) -> dict[Path, str]:
    """One source of truth for generation and read-only freshness checks."""
    coordinator = json_object(stack["coordinator"])
    flags = json_list(json_object(stack["bridge"])["platformioBuildFlags"])
    files = {
        output_dir / "lsh-stack-config.json": stack_json(stack),
        output_dir / "system-config.json": stack_json(json_object(coordinator["systemConfig"])),
        output_dir / "node-red-lsh-logic.json": stack_json(
            json_object(json_object(stack["nodeRed"])["lshLogic"])
        ),
        output_dir / "node-red-setup.md": render_node_red_setup_guide(stack),
        output_dir / "node-red-flow.json": json.dumps(render_node_red_flow(stack), indent=2) + "\n",
        output_dir / "bridge-platformio-flags/bridge.txt": "\n".join(map(str, flags)) + "\n",
        output_dir / "platformio-core-targets.py": render_platformio_core_targets_script(),
    }
    system_tools = None
    if config.platformio.core_prefer_system_tools:
        system_tools = output_dir / "platformio-core-system-tools.py"
        files[system_tools] = render_platformio_core_system_tools_script()
    bridge_targets = None
    bridge_ota = BridgeOtaArtifacts()
    if uses_generated_bridge_ota_script(config):
        script, settings = output_dir / "bridge-ota.py", output_dir / "bridge-ota.json"
        files[output_dir / "bridge-verify.py"] = (
            package_files("lsh_stack_config").joinpath("ota_verify.py").read_text(encoding="utf-8")
        )
        files[script] = render_bridge_ota_script()
        files[settings] = stack_json(render_bridge_ota_config(config))
        bridge_ota = BridgeOtaArtifacts(script=script, config=settings)
        bridge_targets = output_dir / "platformio-bridge-targets.py"
        files[bridge_targets] = render_platformio_bridge_targets_script()
    core_ini, bridge_ini = output_dir / "platformio-core.ini", output_dir / "platformio-bridge.ini"
    files[core_ini] = render_platformio_core_ini(
        config, stack, core_ini, system_tools, output_dir / "platformio-core-targets.py"
    )
    files[bridge_ini] = render_platformio_bridge_ini(
        config, stack, bridge_ini, bridge_targets, bridge_ota
    )
    files[output_dir / "deploy-plan.json"] = stack_json(
        render_deploy_plan(config, stack, bridge_ota)
    )
    files[output_dir / "README.generated.md"] = render_generated_readme(config, stack, output_dir)
    return files


def generated_file_problems(output_dir: Path, config: StackConfig, stack: JsonObject) -> list[str]:
    """Check every expected output without writing files or displaying secrets."""
    return check_rendered_files(render_output_tree(output_dir, config, stack))


def check_rendered_files(files: dict[Path, str]) -> list[str]:
    """Compare the planned text with disk, normalizing platform line endings."""
    problems = []
    for path, expected in files.items():
        try:
            actual = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            problems.append(f"missing or unreadable {display_path(path)}; run generate.")
            continue
        # This guide embeds the invoking launcher's location; it is informational,
        # so its presence is enough. Compare the other files as UTF-8 text.
        if path.name != "README.generated.md" and actual != expected:
            problems.append(f"outdated {display_path(path)}; run generate.")
    return problems
