"""Human-readable setup status for an LSH stack project."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import __version__, cli_runtime
from .commands import device_arguments, stack_command
from .composer import compose_stack
from .core_export import installed_lsh_core_tools, load_core_export
from .deploy import StackBuildPlan, stack_build_plan, uses_generated_bridge_ota_script
from .development import dependency_modes
from .doctor import project_warnings
from .errors import StackConfigError
from .launcher import lsh_stack_command
from .models import JsonObject, StackConfig
from .paths import display_path
from .render import check_rendered_files, render_output_tree
from .render_common import bridge_build_env, bridge_profiles_for_device, core_build_env

_MAX_MISSING_GENERATED_FILES_TO_LIST = 3


@dataclass(frozen=True)
class StackStatus:
    """Read-only setup progress, with full validation when lsh-core is available."""

    config: StackConfig
    output_dir: Path
    core_project: Path
    bridge_project: Path
    platformio: list[str] | None
    core_tool: str
    core_tool_ready: bool
    generated_missing: tuple[Path, ...]
    warnings: tuple[str, ...]
    firmware: tuple[Path, ...] = ()
    controllers: tuple[str, ...] = ()
    bridges: tuple[str, ...] = ()
    validation: str = "not verified (run setup)"
    generated_problems: tuple[str, ...] = ()
    local_dependencies: tuple[bool, bool] | None = None
    dependency_problem: str | None = None


def firmware_outputs(config: StackConfig, plan: StackBuildPlan) -> dict[str, Path]:
    """List the default builds once per controller or assigned bridge profile."""
    core = config.platformio.core_project or config.core.devices.parent
    bridge = config.platformio.bridge_project or config.path.parent / "bridge"
    outputs = {}
    for key in plan.core_devices:
        env = core_build_env(config, key, plan.default_core_profile)
        outputs[key] = core / ".pio/build" / env / "firmware.hex"
    for key in plan.bridge_devices:
        env = bridge_build_env(config, bridge_profiles_for_device(config, key)[0])
        outputs[f"Bridge ({env})"] = bridge / ".pio/build" / env / "firmware.bin"
    return outputs


def inspect_stack_status(
    config: StackConfig, output_dir: Path, *, stack: JsonObject | None = None
) -> StackStatus:
    """Inspect local setup state without generating files or building firmware."""
    core_project = config.platformio.core_project or config.core.devices.parent
    bridge_project = config.platformio.bridge_project or config.path.parent / "bridge"
    core_tool, core_tool_ready = _core_tool_status(config, core_project)
    generated_missing: tuple[Path, ...] = ()
    firmware: tuple[Path, ...] = ()
    controllers: tuple[str, ...] = ()
    bridges: tuple[str, ...] = ()
    validation = "not verified (run setup)"
    problems: list[str] = []
    modes = None
    dependency_problem = None
    try:
        modes = dependency_modes(config)
    except StackConfigError as exc:
        dependency_problem = str(exc)
    if core_tool_ready or stack is not None:
        try:
            if stack is None:
                stack = compose_stack(config, load_core_export(config.core))
            files = render_output_tree(output_dir, config, stack)
            generated_missing = tuple(path for path in files if not path.is_file())
            problems = check_rendered_files(output_dir, files)
            plan = stack_build_plan(config, stack)
            firmware = tuple(firmware_outputs(config, plan).values())
            controllers, bridges = plan.core_devices, plan.bridge_devices
            validation = "valid"
        except StackConfigError as exc:
            validation = f"invalid: {exc}"
    return StackStatus(
        config=config,
        output_dir=output_dir,
        core_project=core_project,
        bridge_project=bridge_project,
        platformio=cli_runtime.platformio_invocation(),
        core_tool=core_tool,
        core_tool_ready=core_tool_ready,
        generated_missing=generated_missing,
        firmware=firmware,
        controllers=controllers,
        bridges=bridges,
        warnings=tuple(project_warnings(config, output_dir)),
        validation=validation,
        generated_problems=tuple(problems),
        local_dependencies=modes,
        dependency_problem=dependency_problem,
    )


def _summary(status: StackStatus) -> list[str]:
    modes = status.local_dependencies
    dependencies = (
        "not verified"
        if modes is None
        else ("mixed" if len(set(modes)) > 1 else "local" if modes[0] else "release")
    )
    generated = "not verified"
    counts = "not verified"
    if status.validation == "valid":
        counts = f"{len(status.controllers)} controllers, {len(status.bridges)} bridges"
        generated = (
            _generated_status(status.generated_missing)
            if status.generated_missing
            else ("outdated/incomplete" if status.generated_problems else "current")
        )
    present = sum(path.is_file() for path in status.firmware)
    artifacts = f"{present}/{len(status.firmware)} present" if status.firmware else "not checked"
    return [
        f"Labo Smart Home {__version__} — {status.config.path.parent.name}",
        f"- devices: {counts}",
        f"- configuration: {status.validation}",
        f"- generated files: {generated}",
        f"- dependencies: {dependencies}",
        f"- firmware files: {artifacts} (presence only)",
        "- live devices: not checked",
        "next action:",
        f"- {next_action(status)}",
    ]


def render_stack_status(status: StackStatus, *, verbose: bool = True) -> str:
    """Summarize installation readiness and finish with one suggested action."""
    if not verbose:
        return "\n".join(_summary(status)) + "\n"
    config = status.config
    lines = [
        "LSH stack status",
        f"- generator: lsh-stack {__version__}",
        f"- generator path: {Path(__file__).parent}",
        f"- launcher: {lsh_stack_command()}",
        f"- stack config: {display_path(config.path)}",
        f"- core config: {_file_status(config.core.devices)}",
        f"- core project: {display_path(status.core_project)}",
        f"- bridge project: {display_path(status.bridge_project)}",
        "- dependencies: "
        + (
            f"core {'local' if status.local_dependencies[0] else 'release'}, "
            f"bridge {'local' if status.local_dependencies[1] else 'release'}"
            if status.local_dependencies is not None
            else f"not verified: {status.dependency_problem}"
        ),
        f"- PlatformIO CLI: {_platformio_status(status.platformio)}",
        f"- lsh-core generator: {status.core_tool}",
        f"- configuration: {status.validation}",
        "- generated files: "
        + (
            _generated_status(status.generated_missing)
            if status.validation == "valid"
            else "not verified (run setup)"
        ),
        "- generated content: "
        + (
            "outdated/incomplete"
            if status.generated_problems
            else "current"
            if status.validation == "valid"
            else "not verified"
        ),
        "- firmware: not verified by status; setup/build verifies compilation, not real devices",
        f"- OTA: {_ota_status(config)}",
    ]
    lines.extend(f"- firmware file: {_file_status(path)}" for path in status.firmware)
    if status.warnings:
        lines.append("warnings:")
        lines.extend(f"- {warning}" for warning in status.warnings)
    lines.extend(f"- {problem}" for problem in status.generated_problems)
    if status.validation == "valid":
        lines.append(f"- controllers: {len(status.controllers)} | bridges: {len(status.bridges)}")
    lines.append("- live devices: not checked")
    lines.append(f"Command reference: {stack_command('commands', config)}")
    if status.validation == "valid":
        lines.extend(
            [
                f"Build: {stack_command('setup', config)}",
                f"Inspect: {stack_command('core', config, 'list')}",
                f"Bridges: {stack_command('bridge', config, 'list')}",
                f"Diagnose: {stack_command('doctor', config)}",
            ]
        )
    lines.append("next action:")
    lines.append(f"- {next_action(status)}")
    return "\n".join(lines) + "\n"


def _core_tool_status(config: StackConfig, core_project: Path) -> tuple[str, bool]:
    if config.core.tool is not None:
        return _configured_tool_status(config.core.tool, "configured")

    env_tool = os.environ.get("LSH_CORE_TOOL")
    if env_tool:
        return _configured_tool_status(Path(env_tool).expanduser(), "LSH_CORE_TOOL")

    tools = installed_lsh_core_tools(core_project)
    if tools:
        suffix = f" (+{len(tools) - 1} more)" if len(tools) > 1 else ""
        return f"installed at {display_path(tools[0])}{suffix}", True
    return "not installed yet", False


def _configured_tool_status(path: Path, label: str) -> tuple[str, bool]:
    if path.is_file():
        return f"{label}: {display_path(path)}", True
    return f"{label} missing: {display_path(path)}", False


def _file_status(path: Path) -> str:
    state = "present" if path.is_file() else "missing"
    return f"{display_path(path)} ({state})"


def _platformio_status(platformio: list[str] | None) -> str:
    if platformio is None:
        return "not available in this shell"
    return " ".join(platformio)


def _generated_status(missing: tuple[Path, ...]) -> str:
    if not missing:
        return "key files present"
    if len(missing) > _MAX_MISSING_GENERATED_FILES_TO_LIST:
        return f"incomplete ({len(missing)} missing; first: {display_path(missing[0])})"
    return "missing " + ", ".join(display_path(path) for path in missing)


def _ota_status(config: StackConfig) -> str:
    if config.deploy.bridge.ota is None:
        return "not configured"
    return "configured"


def next_action(status: StackStatus) -> str:
    """Use one repair priority for status, doctor and post-build guidance."""
    config = status.config
    if not config.core.devices.is_file():
        return f"create or point [core].devices at {display_path(config.core.devices)}"
    if status.validation.startswith("invalid"):
        return f"run {stack_command('doctor', config)}"
    return _project_action(status)


def _project_action(status: StackStatus) -> str:
    config = status.config
    if status.local_dependencies is not None and len(set(status.local_dependencies)) > 1:
        return (
            f"complete the dependency switch: choose {stack_command('dev', config, 'local')} "
            f"or {stack_command('dev', config, 'release')}"
        )
    if status.validation != "valid" or any(
        path.name == "system-config.json" for path in status.generated_missing
    ):
        return f"run {stack_command('setup', config)}"
    if status.dependency_problem:
        return (
            f"resolve dependency overrides: {status.dependency_problem}; "
            f"then run {stack_command('dev', config, 'status')}"
        )
    if status.generated_problems:
        return f"run {stack_command('generate', config)}"
    if status.warnings:
        return f"run {stack_command('doctor', config)}"
    return _ready_action(status)


def _ready_action(status: StackStatus) -> str:
    config = status.config
    if uses_generated_bridge_ota_script(config):
        return f"after provisioning, run {stack_command('bridge', config, 'verify', '--all')}"
    guide = display_path(status.output_dir / "README.generated.md")
    if status.controllers:
        explain = stack_command("explain", config, *device_arguments(status.controllers[0]))
        return f"run {explain} and follow {guide} for USB upload and first state verification"
    return f"follow {guide} for USB upload and first state verification"
