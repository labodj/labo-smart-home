"""Human-readable setup status for an LSH stack project."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, cli_runtime
from .commands import command_arguments, device_arguments, display_command, stack_command
from .composer import compose_stack, unmapped_clicks
from .core_export import (
    CoreToolError,
    core_file_problems,
    core_keys,
    core_tool_candidate,
    load_core_export,
    lock_recovery,
    managed_core,
    network_core,
    stale_controllers,
    unbridged_clicks,
)
from .core_inputs import BUILD_NOTE, build_note, wiring_hashes
from .development import CustomOverrideError, dependency_modes
from .doctor import profile_problems, project_warnings
from .errors import StackConfigError
from .launcher import lsh_stack_command
from .models import JsonObject, StackConfig
from .paths import display_path
from .platformio_utils import BRIDGE_INI, CORE_INI, build_directory, firmware_project
from .render import check_output_paths, render_core_files, render_output_tree, rendered_file_issues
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
class NextStep:
    """Only explicit local operations carry executable arguments."""

    message: str
    arguments: tuple[str, ...] = ()
    targets: tuple[str, ...] = ()


@dataclass
class StackStatus:
    """One read-only inspection for standalone and expanded installations."""

    config: StackConfig
    output_dir: Path
    core_project: Path
    bridge_project: Path
    platformio: list[str] | None
    core_tool: str = "not verified"
    core_tool_ready: bool = False
    missing_override: bool = False
    missing_shell: bool = False
    generated_missing: tuple[Path, ...] = ()
    warnings: tuple[str, ...] = ()
    firmware: dict[Path, str] = field(default_factory=dict)
    controllers: tuple[str, ...] = ()
    bridges: tuple[str, ...] = ()
    problem: str = ""
    recovery: Path | None = None
    generated_problems: tuple[str, ...] = ()
    local_dependencies: dict[str, Path | None] | None = None
    dependency_problem: str | None = None
    custom_overrides: bool = False
    unmapped: tuple[str, ...] = ()
    changes: tuple[str, ...] = ()
    local_edits: tuple[str, ...] = ()
    shared_changes: bool = False

    @property
    def standalone(self) -> bool:
        """A Core can be built without a network export."""
        return self.config.path == self.config.core.devices

    @property
    def valid(self) -> bool:
        """True only after validation by the generator."""
        return self.core_tool_ready and not self.problem

    @property
    def validation(self) -> str:
        """Keep presentation separate from decisions."""
        if self.problem:
            return f"invalid: {self.problem}"
        return "valid" if self.valid else "not verified (Core generator unavailable)"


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


def _core_outputs(config: StackConfig, names: tuple[str, ...]) -> dict[str, Path]:
    output = build_directory(config.platformio.core_project or config.core.devices.parent)
    profile = default_core_profile(config.platformio.core_profiles)
    return {key: output / core_build_env(config, key, profile) / "firmware.hex" for key in names}


def firmware_outputs(config: StackConfig, stack: JsonObject) -> dict[str, Path]:
    """List the default builds once per controller or assigned Bridge profile."""
    output = build_directory(config.platformio.bridge_project or config.path.parent / "bridge")
    outputs = _core_outputs(config, tuple(core_build_keys(stack)))
    for key in bridge_devices(stack):
        env = bridge_build_env(config, bridge_profiles_for_device(config, key)[0])
        outputs[f"Bridge ({env})"] = output / env / "firmware.bin"
    return outputs


def firmware_report(state: StackStatus, outputs: dict[str, Path]) -> None:
    """Keep the exact build targets even after generate has refreshed every header."""
    hashes = wiring_hashes(state.config.core.devices)
    state.firmware = {
        path: firmware_status(
            state.config, path, hashes.get(key), shared_core=len(state.controllers) > 1
        )
        for key, path in outputs.items()
    }
    state.local_edits = tuple(
        key for key in state.controllers if state.firmware[outputs[key]] == _CORE_CHANGED
    )


def firmware_status(
    config: StackConfig, path: Path, wiring: str | None, *, shared_core: bool
) -> str:
    """A newer input calls for a build check. File timestamps cannot prove a successful build."""
    if not path.is_file():
        return "missing"
    project = firmware_project(config, path)
    inputs = [
        project / "platformio.ini",
        project / "src/main.cpp",
        *project.glob("platformio.local*.ini"),
    ]
    if path.suffix == ".hex":
        if not config.platformio.uses_project_envs:
            inputs.append(project / CORE_INI)
    else:
        inputs.append(project / BRIDGE_INI)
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


def _operation(state: StackStatus, command: str, *args: str, targets: tuple[str, ...]) -> NextStep:
    if command != "generate" and not state.platformio:
        return NextStep(_INSTALL_PLATFORMIO)
    arguments = command_arguments(command, state.config, *args)
    return NextStep(f"run {display_command(arguments)}", arguments, targets)


def _setup_action(state: StackStatus) -> NextStep:
    targets = tuple(path.parent.name for path in state.firmware)
    if not targets:
        targets = tuple(
            path.parent.name for path in _core_outputs(state.config, state.controllers).values()
        )
        if not state.standalone:
            targets += tuple(
                dict.fromkeys(
                    bridge_build_env(
                        state.config, bridge_profiles_for_device(state.config, name)[0]
                    )
                    for name in state.bridges
                )
            )
    return _operation(state, "setup", targets=targets)


def core_build_advice(state: StackStatus, affected: tuple[str, ...]) -> NextStep:
    """Name just the controllers that can be proven to need a build."""
    keys = ("--", *affected) if any(k.startswith("-") for k in affected) else affected
    targets = tuple(path.parent.name for path in _core_outputs(state.config, affected).values())
    return _operation(state, "core", "build", *keys, targets=targets)


def _build_step(state: StackStatus, paths: set[Path]) -> NextStep:
    """Each distinct Bridge profile produces one binary, even with multiple devices."""
    config = state.config
    keys = tuple(k for k, p in _core_outputs(config, state.controllers).items() if p in paths)
    if keys:
        return core_build_advice(state, keys)
    for profile in config.platformio.bridge_profiles:
        env = bridge_build_env(config, profile)
        if any(path.parent.name == env for path in paths):
            return _operation(state, "bridge", "build", f"--profile={profile.name}", targets=(env,))
    return NextStep("check the assigned PlatformIO profiles")


def firmware_advice(state: StackStatus) -> NextStep:
    """An old timestamp alone is inconclusive after a PlatformIO cache hit."""
    files = state.firmware
    missing = {p for p, status in files.items() if status == "missing"}
    if files and len(missing) == len(files):
        return _setup_action(state)
    if missing:
        return _build_step(state, missing)
    older = {p for p, status in files.items() if status == "older than configuration"}
    if older:
        step = _build_step(state, older)
        if not step.arguments:
            return step
        return NextStep(
            "A build cache can restore older files. Only if you edited these inputs "
            f"after the last successful build, {step.message}"
        )
    if _OLDER_THAN_SHARED_TOML in files.values():
        return NextStep(
            "The Core TOML is shared. Only build controllers affected by your edit. "
            f"Skip any already built. See {stack_command('commands', state.config)}."
        )
    return _ready_action(state)


def _coordinator_changed(path: Path, stack: JsonObject) -> bool:
    """The CLI reads the coordinator section. The flow omits its external MQTT topic."""
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return True
    return not isinstance(previous, dict) or previous.get("coordinator") != stack["coordinator"]


def _inspect_dependencies(state: StackStatus) -> None:
    try:
        state.local_dependencies = dependency_modes(state.config)
    except StackConfigError as exc:
        state.dependency_problem = str(exc)
        state.custom_overrides = isinstance(exc, CustomOverrideError)
        return
    for name, source in state.local_dependencies.items():
        if source and not (source / "library.json").is_file():
            state.dependency_problem = f"Missing local {name} library at {source}"
            break


def _inspect_files(state: StackStatus) -> None:
    config = state.config
    stack = None
    if state.standalone:
        files: dict[Path, str | None] = dict(render_core_files(config, list(state.controllers)))
        outputs = _core_outputs(config, state.controllers)
    else:
        stack = compose_stack(config, load_core_export(network_core(config)))
        state.controllers = tuple(core_build_keys(stack))
        state.bridges = tuple(bridge_devices(stack))
        state.unmapped = unmapped_clicks(config, stack)
        files = render_output_tree(state.output_dir, config, stack)
        outputs = firmware_outputs(config, stack)
    check_output_paths(config, files)
    issues = rendered_file_issues(files)
    state.generated_missing = tuple(
        p for p, content in files.items() if content is not None and not p.is_file()
    )
    state.shared_changes = bool(issues)
    if issues and not state.generated_missing:
        state.changes = ("changed files: " + ", ".join(display_path(path) for path in issues),)
    core_issues = core_file_problems(config) if managed_core(config) else []
    state.generated_problems = (*issues.values(), *core_issues)
    firmware_report(state, outputs)
    if core_issues and not issues and not state.local_edits:
        state.local_edits = stale_controllers(core_issues, state.controllers)
    if stack is not None and not state.generated_missing:
        if state.output_dir / "node-red-flow.json" in issues:
            state.changes += ("Node-RED: existing flows use Import Stack Config.",)
        deployment = state.output_dir / "lsh-stack-config.json"
        if deployment in issues and _coordinator_changed(deployment, stack):
            state.changes += ("The standalone Coordinator reads the changed deployment.",)


def _inspect_project(state: StackStatus) -> None:
    config = state.config
    if not config.core.devices.is_file():
        state.problem = f"Core configuration not found: {display_path(config.core.devices)}"
        return
    state.controllers = tuple(core_keys(config))
    if state.standalone:
        state.unmapped = unbridged_clicks(config.core, state.controllers)
    else:
        state.bridges = network_core(config).selected_devices or state.controllers
        # The profile and controller names are available before the first
        # download. Never suggest setup for a selection it cannot build.
        for target in config.bridge.devices:
            if target.device not in state.bridges:
                raise StackConfigError(f"unknown deploy bridge device: {target.device}")
            bridge_profiles_for_device(config, target.device)
    projects = (
        (state.core_project,) if state.standalone else (state.core_project, state.bridge_project)
    )
    state.missing_shell = any(not (p / "platformio.ini").is_file() for p in projects)
    if not state.missing_shell:
        _inspect_dependencies(state)
    if problems := profile_problems(config):
        state.problem = "\n".join(problems)
        return
    tool, label = core_tool_candidate(config.core, state.core_project)
    if tool is None:
        state.core_tool = label
    elif not tool.is_file():
        state.core_tool = f"{label} missing: {display_path(tool)}"
        state.missing_override = True
    else:
        state.core_tool = f"{label} {display_path(tool)}"
        state.core_tool_ready = True
    if state.core_tool_ready:
        _inspect_files(state)
    state.warnings = tuple(project_warnings(config))


def inspect_stack_status(config: StackConfig, output_dir: Path) -> StackStatus:
    """Inspect local setup state without generating files or building firmware."""
    state = StackStatus(
        config=config,
        output_dir=output_dir,
        core_project=config.platformio.core_project or config.core.devices.parent,
        bridge_project=config.platformio.bridge_project or config.path.parent / "bridge",
        platformio=cli_runtime.platformio_invocation(),
    )
    try:
        _inspect_project(state)
    except CoreToolError as exc:
        state.problem = f"{display_path(config.core.devices)}: {exc}"
        if exc.returncode == CoreToolError.INVALID and (lock := lock_recovery(config, exc)):
            state.recovery = lock
            state.problem = f"missing or invalid ID lock at {display_path(lock)}"
    except (StackConfigError, OSError, UnicodeError) as exc:
        state.problem = str(exc)
    return state


def _dependency_summary(status: StackStatus) -> str:
    if status.dependency_problem or status.local_dependencies is None:
        return status.dependency_problem or "not verified"
    return ", ".join(
        f"{key} {'local' if path else 'release'}" for key, path in status.local_dependencies.items()
    )


def _summary(status: StackStatus) -> list[str]:
    generated = "not verified"
    if status.valid:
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
    label = "Standalone Core" if status.standalone else "Labo Smart Home"
    lines = [
        f"{label} {__version__} | {status.config.path.parent}",
        f"- controllers: {len(status.controllers)} | bridges: {len(status.bridges)}",
        f"- configuration: {status.validation}",
        f"- generated files: {generated}",
        f"- dependencies: {_dependency_summary(status)}",
        f"- firmware files: {artifacts} (build not verified)",
    ]
    if status.standalone:
        lines.extend(
            f"- {name}: {status.firmware[path]} ({display_path(path)})"
            for name, path in _core_outputs(status.config, status.controllers).items()
            if path in status.firmware
        )
    if not status.platformio:
        lines.append("- PlatformIO CLI: not available in this shell")
    return lines


def render_stack_status(
    status: StackStatus, *, verbose: bool = True, step: NextStep | None = None
) -> str:
    """Finish with exactly the same arguments that an interactive confirmation would run."""
    lines = _details(status) if verbose else _summary(status)
    lines.extend(f"Warning: {note}" for note in status.unmapped)
    lines.extend(f"- {description}" for description in status.changes)
    lines.append("- live devices: not checked")
    step = step or next_action(status)
    if step.targets:
        lines.append("- targets: " + ", ".join(step.targets))
    lines.extend(("next action:", f"- {step.message}"))
    return "\n".join(lines) + "\n"


def _details(status: StackStatus) -> list[str]:
    config = status.config
    lines = [
        "Standalone Core status" if status.standalone else "LSH stack status",
        f"- generator: lsh-stack {__version__}",
        f"- generator path: {Path(__file__).parent}",
        f"- launcher: {lsh_stack_command()}",
        f"- core config: {_file_status(config.core.devices)}",
        f"- core project: {display_path(status.core_project)}",
        f"- dependencies: {_dependency_summary(status)}",
        f"- PlatformIO CLI: {_platformio_status(status.platformio)}",
        f"- lsh-core generator: {status.core_tool}",
        f"- configuration: {status.validation}",
        "- generated files: "
        + (_generated_status(status.generated_missing) if status.valid else "not verified"),
        "- generated content: "
        + (
            "outdated/incomplete"
            if status.generated_problems
            else "current"
            if status.valid
            else "not verified"
        ),
        "- firmware: not verified by status.",
    ]
    if not status.standalone:
        lines.extend(
            (
                f"- stack config: {display_path(config.path)}",
                f"- bridge project: {display_path(status.bridge_project)}",
                f"- OTA: {_ota_status(config)}",
            )
        )
    lines.extend(
        f"- firmware file: {display_path(path)} ({state})"
        for path, state in status.firmware.items()
    )
    lines.extend(f"Warning: {warning}" for warning in status.warnings)
    lines.extend(f"- {problem}" for problem in status.generated_problems)
    if status.valid:
        lines.append(f"- controllers: {len(status.controllers)} | bridges: {len(status.bridges)}")
    lines.append(f"Command reference: {stack_command('commands', config)}")
    return lines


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


def next_action(status: StackStatus) -> NextStep:
    """Choose one action from validation results, never from human-readable messages."""
    config = status.config
    if status.recovery:
        return NextStep(f"restore the ID lock from backup at {display_path(status.recovery)}")
    if status.problem:
        paths = display_path(config.core.devices)
        if not status.standalone:
            paths += f" or {display_path(config.path)}"
        return NextStep(f"correct the reported settings in {paths} or the indicated project file")
    if status.missing_override:
        return NextStep(f"correct the generator override ({status.core_tool}) before setup")
    if status.dependency_problem and not status.custom_overrides:
        return NextStep(f"resolve dependency overrides: {status.dependency_problem}")
    return _project_action(status)


def _project_action(status: StackStatus) -> NextStep:
    config = status.config
    if status.missing_shell and status.standalone:
        return NextStep(f"restore {display_path(status.core_project / 'platformio.ini')}")
    if not status.valid or status.missing_shell:
        return _setup_action(status)
    if status.shared_changes or (status.generated_problems and not status.local_edits):
        targets: tuple[str, ...] = (display_path(config.core.devices),)
        if not status.standalone:
            targets += (display_path(config.path),)
        return _operation(status, "generate", targets=targets)
    if status.warnings:
        return NextStep(status.warnings[0])
    if status.local_edits:
        return core_build_advice(status, status.local_edits)
    return firmware_advice(status)


def _ready_action(status: StackStatus) -> NextStep:
    config = status.config
    explain = stack_command("explain", config, *device_arguments(status.controllers[0]))
    if status.standalone:
        return NextStep(f"run {explain} to review the wiring before a separate USB upload")
    guide = display_path(status.output_dir / "README.generated.md")
    return NextStep(f"run {explain} and follow {guide} for USB upload and first state verification")
