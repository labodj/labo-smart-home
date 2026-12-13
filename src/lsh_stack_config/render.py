"""Assemble the generated file tree, write changed outputs and check their freshness."""

from __future__ import annotations

import json
import re
import shlex
from importlib.resources import files as package_files
from pathlib import Path

from .deploy import (
    BridgeOtaArtifacts,
    render_bridge_ota_config,
    render_deploy_plan,
    uses_generated_bridge_ota_script,
)
from .models import JsonObject, StackConfig
from .paths import display_path
from .render_common import json_list, json_object
from .render_guides import render_generated_readme, render_node_red_setup_guide
from .render_node_red import render_node_red_flow
from .render_platformio import render_platformio_bridge_ini, render_platformio_core_ini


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
    for path in _obsolete_outputs(output_dir, files):
        path.unlink()
    return list(files)


def _obsolete_outputs(output_dir: Path, files: dict[Path, str]) -> list[Path]:
    """Only retire named helpers we own. Never sweep user files by extension."""
    optional = (
        "platformio-core-system-tools.py",
        "platformio-bridge-targets.py",
        "platformio-bridge-batch.py",
        "bridge-ota.py",
        "bridge-ota.json",
        "bridge-verify.py",
    )
    return [
        path for name in optional if (path := output_dir / name) not in files and path.is_file()
    ]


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
        output_dir / "platformio-core-targets.py": _helper("platformio_core_targets.py"),
    }
    system_tools = None
    if config.platformio.core_prefer_system_tools:
        system_tools = output_dir / "platformio-core-system-tools.py"
        files[system_tools] = _helper("platformio_core_system_tools.py")
    bridge_targets = None
    bridge_ota = BridgeOtaArtifacts()
    if uses_generated_bridge_ota_script(config):
        script, settings = output_dir / "bridge-ota.py", output_dir / "bridge-ota.json"
        files[output_dir / "bridge-verify.py"] = (
            package_files("lsh_stack_config").joinpath("ota_verify.py").read_text(encoding="utf-8")
        )
        files[script] = _helper("bridge_ota.py")
        files[settings] = stack_json(render_bridge_ota_config(config))
        bridge_ota = BridgeOtaArtifacts(script=script, config=settings)
        bridge_targets = output_dir / "platformio-bridge-targets.py"
        files[bridge_targets] = _helper("platformio_bridge_targets.py")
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
    return check_rendered_files(output_dir, render_output_tree(output_dir, config, stack))


def _portable_guide(text: str) -> str:
    """Ignore the location of the launcher while preserving the commands and arguments."""
    for line in text.splitlines():
        launcher, sep, _ = line.partition(" status")
        if not sep:
            continue
        if _is_launcher(launcher):
            return text.replace(launcher + " ", "<launcher> ")
    return text


def _is_launcher(command: str) -> bool:
    if command in {"lsh-stack", "python -m lsh_stack_config"}:
        return True
    try:
        interpreter, filename = shlex.split(command.replace("\\", "/"))
    except ValueError:
        return False
    if not re.fullmatch(
        r"python(?:\d+(?:\.\d+)?)?(?:\.exe)?", Path(interpreter).name, re.IGNORECASE
    ):
        return False
    script = Path(filename)
    return script.name == "lsh-stack.py" or script.suffix == ".pyz"


def check_rendered_files(output_dir: Path, files: dict[Path, str]) -> list[str]:
    """Compare the planned text with disk, normalizing platform line endings."""
    problems = [
        f"obsolete {display_path(path)}; run generate."
        for path in _obsolete_outputs(output_dir, files)
    ]
    for path, content in files.items():
        expected = content
        try:
            actual = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            problems.append(f"missing or unreadable {display_path(path)}; run generate.")
            continue
        if path.name == "README.generated.md":
            actual, expected = _portable_guide(actual), _portable_guide(expected)
        if actual != expected:
            problems.append(f"outdated {display_path(path)}; run generate.")
    return problems
