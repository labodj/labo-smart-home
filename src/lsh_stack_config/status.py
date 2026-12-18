"""Human-readable setup status for an LSH stack project."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, cli_runtime
from .commands import device_arguments, stack_command
from .composer import compose_stack, unmapped_clicks
from .core_export import (
    changed_controllers,
    core_file_problems,
    core_tool_candidate,
    load_core_export,
    managed_core,
    network_core,
)
from .core_inputs import BUILD_NOTE, build_note, wiring_hashes
from .development import CustomOverrideError, dependency_modes
from .doctor import profile_problems, project_warnings
from .errors import StackConfigError
from .launcher import lsh_stack_command
from .models import JsonObject, StackConfig
from .paths import display_path
from .render import render_output_tree, rendered_file_issues
from .render_common import (
    bridge_build_env,
    bridge_devices,
    bridge_profiles_for_device,
    core_build_env,
    core_build_keys,
    default_core_profile,
)

_MAX_MISSING_GENERATED_FILES_TO_LIST = 3
_OLDER_THAN_SHARED_TOML = "older than shared Core TOML"
_CORE_CHANGED = "Core settings or HEX changed since build"
_INSTALL_PLATFORMIO = f"install PlatformIO Core ({cli_runtime.PLATFORMIO_INSTALL_URL})"


def check_report(problems: list[str] | None) -> str:
    """None means the user requested configuration validation alone."""
    if problems is None:
        return "Configuration valid. Use check --generated to also check files.\n"
    if problems:
        raise StackConfigError("\n".join(problems))
    return "Generated files are current.\n"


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
    firmware: dict[Path, str] = field(default_factory=dict)
    controllers: tuple[str, ...] = ()
    bridges: tuple[str, ...] = ()
    validation: str = "not verified (run setup)"
    generated_problems: tuple[str, ...] = ()
    local_dependencies: dict[str, Path | None] | None = None
    dependency_problem: str | None = None
    custom_overrides: bool = False
    unmapped: tuple[str, ...] = ()
    changes: tuple[str, ...] = ()


def generated_problem_report(state: StackStatus) -> str:
    """Keep first setup short. A missing project can mean dozens of absent headers."""
    messages = list(state.generated_problems)
    if any(p.name == "lsh-stack-config.json" for p in state.generated_missing):
        messages = [
            f"missing or unreadable {display_path(p)}"
            for p in state.generated_missing
            if p.suffix == ".ini" or p.name == "lsh-stack-config.json"
        ]
        messages.append(f"Details: {stack_command('check', state.config, '--generated')}")
    return "generated files need attention:\n" + "\n".join(messages) + "\n"


def firmware_outputs(config: StackConfig, stack: JsonObject) -> dict[str, Path]:
    """List the default builds once per controller or assigned bridge profile."""
    core = config.platformio.core_project or config.core.devices.parent
    bridge = config.platformio.bridge_project or config.path.parent / "bridge"
    outputs = {}
    profile = default_core_profile(config.platformio.core_profiles)
    for key in core_build_keys(stack):
        env = core_build_env(config, key, profile)
        outputs[key] = core / ".pio/build" / env / "firmware.hex"
    for key in bridge_devices(stack):
        env = bridge_build_env(config, bridge_profiles_for_device(config, key)[0])
        outputs[f"Bridge ({env})"] = bridge / ".pio/build" / env / "firmware.bin"
    return outputs


def firmware_report(
    config: StackConfig, outputs: dict[str, Path], problems: list[str]
) -> tuple[dict[Path, str], tuple[str, ...]]:
    """Keep the exact build targets even after generate has refreshed every header."""
    names = tuple(key for key, path in outputs.items() if path.suffix == ".hex")
    hashes = wiring_hashes(config.core.devices)
    firmware = {
        path: firmware_status(config, path, hashes.get(key), shared_core=len(names) > 1)
        for key, path in outputs.items()
    }
    stale = changed_controllers(names, problems)
    affected = tuple(k for k in names if k in stale or firmware[outputs[k]] == _CORE_CHANGED)
    return firmware, affected


def firmware_status(
    config: StackConfig, path: Path, wiring: str | None, *, shared_core: bool
) -> str:
    """A newer input calls for a build check. File timestamps cannot prove a successful build."""
    if not path.is_file():
        return "missing"
    project = path.parents[3]
    inputs = [
        project / "platformio.ini",
        project / "src/main.cpp",
        *project.glob("platformio.local*.ini"),
    ]
    if path.suffix == ".hex":
        if not config.platformio.uses_project_envs:
            inputs.append(config.path.parent / "generated/platformio-core.ini")
    else:
        inputs.append(config.path.parent / "generated/platformio-bridge.ini")
    stamp = path.stat().st_mtime_ns
    # A cache hit can restore an older HEX. Compare contents for the wiring,
    # without claiming that custom sources or the toolchain were verified.
    if wiring:
        note = path.with_name(BUILD_NOTE)
        try:
            if note.read_text(encoding="ascii") != build_note(wiring, path):
                return _CORE_CHANGED
            stamp = note.stat().st_mtime_ns
        except (OSError, UnicodeError):
            wiring = None
    if any(p.is_file() and p.stat().st_mtime_ns > stamp for p in inputs):
        return "older than configuration"
    # Independent projects without a build note only have file dates.
    if (
        not wiring
        and path.suffix == ".hex"
        and config.core.devices.is_file()
        and config.core.devices.stat().st_mtime_ns > stamp
    ):
        return _OLDER_THAN_SHARED_TOML if shared_core else "older than configuration"
    return "present"


def _build_commands(config: StackConfig, files: set[Path]) -> list[str]:
    """The Bridge profile is part of the binary path, even on a single-device stack."""
    core = any(p.suffix == ".hex" for p in files)
    bridges = {p.parent.name for p in files if p.suffix == ".bin"}
    if core:
        if bridges:
            return [stack_command("setup", config)]
        return [stack_command("core", config, "build", "--all")]
    return [
        stack_command("bridge", config, "build", f"--profile={profile.name}")
        for profile in config.platformio.bridge_profiles
        if bridge_build_env(config, profile) in bridges
    ]


def firmware_advice(config: StackConfig, files: dict[Path, str]) -> str:
    """A missing file needs a build. Cached artifacts can retain their original dates."""
    missing = {p for p, state in files.items() if state == "missing"}
    older = {p for p, state in files.items() if state == "older than configuration"}
    actions = [f"run {cmd}" for cmd in _build_commands(config, missing)]
    if {p.suffix for p in missing} == {".bin", ".hex"}:
        return "\n".join(actions)  # Setup covers all assigned firmware.
    if any(p.suffix == ".hex" for p in missing):
        older = {p for p in older if p.suffix != ".hex"}
    if older:
        actions.append(
            "Only if you edited the project after the last successful build, run "
            + "\n".join(_build_commands(config, older))
            + ". PlatformIO can reuse a cached file with an earlier date."
        )
    if _OLDER_THAN_SHARED_TOML in files.values() and not any(
        p.suffix == ".hex" for p in missing | older
    ):
        actions.append(
            "The Core TOML is shared. Only build controllers affected by your edit. "
            f"Skip any already built. See {stack_command('commands', config)}."
        )
    return "\n".join(actions)


def core_build_advice(config: StackConfig, affected: tuple[str, ...]) -> str:
    """One explicit command even for a controller key beginning with a hyphen."""
    keys = ("--", *affected) if any(k.startswith("-") for k in affected) else affected
    return stack_command("core", config, "build", *keys)


def _coordinator_changed(path: Path, stack: JsonObject) -> bool:
    """The CLI reads the coordinator section. The flow omits its external MQTT topic."""
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return True
    return not isinstance(previous, dict) or previous.get("coordinator") != stack["coordinator"]


def _change_advice(
    config: StackConfig,
    changed: set[str],
    affected: tuple[str, ...],
    *,
    firmware: dict[Path, str],
    can_build: bool,
) -> tuple[str, ...]:
    """Separate build inputs from derived reports and deployment-only settings."""
    actions = []
    # A local build regenerates the selected Core's headers itself.
    if changed or not affected:
        actions.append(f"run {stack_command('generate', config)}")
    if not can_build and (affected or "platformio-bridge.ini" in changed):
        actions.append(f"{_INSTALL_PLATFORMIO} before building")
    if affected:
        actions.append(("Core: " if changed else "run ") + core_build_advice(config, affected))
    if "platformio-core.ini" in changed:
        actions.append("Core profiles changed. Review controller selection before building.")
    if "platformio-bridge.ini" in changed:
        binaries = {p for p in firmware if p.suffix == ".bin"}
        actions.extend(
            f"Bridge settings changed: {cmd}" for cmd in _build_commands(config, binaries)
        )
    if "node-red-flow.json" in changed:
        actions.append("In Node-RED, use Import Stack Config on the existing LSH Logic node.")
    return tuple(actions)


def inspect_stack_status(
    config: StackConfig, output_dir: Path, *, stack: JsonObject | None = None
) -> StackStatus:
    """Inspect local setup state without generating files or building firmware."""
    core_project = config.platformio.core_project or config.core.devices.parent
    bridge_project = config.platformio.bridge_project or config.path.parent / "bridge"
    core_tool, core_tool_ready = _core_tool_status(config, core_project)
    platformio = cli_runtime.platformio_invocation()
    generated_missing: tuple[Path, ...] = ()
    firmware: dict[Path, str] = {}
    controllers: tuple[str, ...] = ()
    bridges: tuple[str, ...] = ()
    validation = "not verified (run setup)"
    problems: list[str] = []
    modes = None
    dependency_problem = None
    custom_overrides = False
    changes: tuple[str, ...] = ()
    unmapped: tuple[str, ...] = ()
    try:
        modes = dependency_modes(config)
        for name, source in modes.items():
            if source and not (source / "library.json").is_file():
                dependency_problem = f"Missing local {name} library at {source}"
                break
    except StackConfigError as exc:
        dependency_problem = str(exc)
        custom_overrides = isinstance(exc, CustomOverrideError)
    if core_tool_ready or stack is not None:
        try:
            if stack is None:
                stack = compose_stack(config, load_core_export(network_core(config)))
            files = render_output_tree(output_dir, config, stack)
            generated_missing = tuple(
                path
                for path, content in files.items()
                if content is not None and not path.is_file()
            )
            issues = rendered_file_issues(files)
            problems = list(issues.values())
            controllers, bridges = tuple(core_build_keys(stack)), tuple(bridge_devices(stack))
            core_issues = core_file_problems(config) if managed_core(config) else []
            problems.extend(core_issues)
            unmapped = unmapped_clicks(config, stack)
            firmware, affected = firmware_report(
                config, firmware_outputs(config, stack), core_issues
            )
            if not generated_missing and (problems or affected):
                deployment = output_dir / "lsh-stack-config.json"
                changes = _change_advice(
                    config,
                    {path.name for path in issues},
                    affected,
                    firmware=firmware,
                    can_build=bool(platformio),
                )
                if deployment in issues and _coordinator_changed(deployment, stack):
                    changes += (
                        "If using the standalone Coordinator, reload lsh-stack-config.json.",
                    )
            validation = "valid"
        except StackConfigError as exc:
            validation = f"invalid: {exc}"
    if not validation.startswith("invalid") and (errors := profile_problems(config)):
        validation = "invalid: " + "\n".join(errors)
    return StackStatus(
        config=config,
        output_dir=output_dir,
        core_project=core_project,
        bridge_project=bridge_project,
        platformio=platformio,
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
        custom_overrides=custom_overrides,
        changes=changes,
        unmapped=unmapped,
    )


def _dependency_summary(status: StackStatus) -> str:
    if status.dependency_problem or status.local_dependencies is None:
        return status.dependency_problem or "not verified"
    return ", ".join(
        f"{key} {'local' if path else 'release'}" for key, path in status.local_dependencies.items()
    )


def _summary(status: StackStatus) -> list[str]:
    generated = "not verified"
    counts = "devices: not verified"
    if status.validation == "valid":
        counts = f"controllers: {len(status.controllers)} | bridges: {len(status.bridges)}"
        generated = (
            _generated_status(status.generated_missing)
            if status.generated_missing
            else ("outdated/incomplete" if status.generated_problems else "current")
        )
    builds = list(status.firmware.values())
    present = len(builds) - builds.count("missing")
    artifacts = f"{present}/{len(builds)} present" if builds else "not checked"
    if older := builds.count("older than configuration"):
        artifacts += f", {older} older than configuration"
    if shared := builds.count(_OLDER_THAN_SHARED_TOML):
        artifacts += f", {shared} {_OLDER_THAN_SHARED_TOML}"
    if changed := builds.count(_CORE_CHANGED):
        artifacts += f", {changed} with changed Core settings or HEX"
    return [
        f"Labo Smart Home {__version__} | {status.config.path.parent.name}",
        f"- {counts}",
        f"- configuration: {status.validation}",
        f"- generated files: {generated}",
        f"- dependencies: {_dependency_summary(status)}",
        f"- firmware files: {artifacts} (build not verified)",
        *(f"Warning: {note}" for note in status.unmapped),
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
        f"- dependencies: {_dependency_summary(status)}",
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
        "- firmware: not verified by status. Use setup or build to check compilation.",
        f"- OTA: {_ota_status(config)}",
    ]
    lines.extend(
        f"- firmware file: {display_path(path)} ({state})"
        for path, state in status.firmware.items()
    )
    if status.warnings:
        lines.append("warnings:")
        lines.extend(f"- {warning}" for warning in status.warnings)
    lines.extend(f"Warning: {note}" for note in status.unmapped)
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
    path, label = core_tool_candidate(config.core, core_project)
    if path is None:
        return label, False
    if not path.is_file():
        return f"{label} missing: {display_path(path)}", False
    return f"{label} {display_path(path)}", True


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
    if config.broker is None:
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
    if status.validation != "valid" or any(
        path.name == "lsh-stack-config.json" for path in status.generated_missing
    ):
        return _setup_action(status)
    if status.dependency_problem and not status.custom_overrides:
        return (
            f"resolve dependency overrides: {status.dependency_problem} "
            f"Then run {stack_command('dev', config, 'status')}"
        )
    if status.generated_problems or status.changes:
        return "\n".join(status.changes) or f"run {stack_command('generate', config)}"
    if status.warnings:
        return f"run {stack_command('doctor', config)}"
    if not status.platformio:
        return _setup_action(status)
    return firmware_advice(config, status.firmware) or _ready_action(status)


def _setup_action(status: StackStatus) -> str:
    command = f"run {stack_command('setup', status.config)}"
    return command if status.platformio else f"{_INSTALL_PLATFORMIO}, then {command}"


def _ready_action(status: StackStatus) -> str:
    config = status.config
    if config.broker is not None:
        return f"after provisioning, run {stack_command('bridge', config, 'verify', '--all')}"
    guide = display_path(status.output_dir / "README.generated.md")
    if status.controllers:
        explain = stack_command("explain", config, *device_arguments(status.controllers[0]))
        return f"run {explain} and follow {guide} for USB upload and first state verification"
    return f"follow {guide} for USB upload and first state verification"
