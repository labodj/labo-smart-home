"""Command-line interface for the end-to-end LSH stack composer."""

from __future__ import annotations

import argparse
import io
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from . import __version__, bridge_commands, standalone
from .build_info import record_setup
from .cli_runtime import (
    platformio_invocation,
    required_platformio_invocation,
    run_or_print,
    setup_platformio,
)
from .commands import device_arguments, stack_command
from .composer import compose_stack, unmapped_clicks
from .core_export import (
    CoreToolError,
    check_core_format,
    core_diagnostics,
    core_file_problems,
    core_keys,
    core_tool_candidate,
    load_core_export,
    managed_core,
    network_core,
    project_core,
    unbridged_clicks,
)
from .deploy import (
    bridge_usb_port,
    pio_command,
)
from .development import development_status, switch_dependencies
from .doctor import doctor_fix, profile_problems, project_warnings
from .errors import StackConfigError
from .launcher import command_arg, lsh_stack_command, starter_command
from .models import CoreSettings, JsonObject, StackConfig
from .operations import bridge_operation, bridge_profile_groups, prepare_bridge_files
from .parser import load_stack_config
from .paths import (
    DEFAULT_OUTPUT_DIR,
    absolute_path,
    display_path,
    nearest_stack_config,
    stack_config_path,
)
from .project_inputs import project_snapshot
from .render import (
    generated_file_problems,
    output_summary,
    render_report,
    stack_json,
)
from .render_common import (
    bridge_build_env,
    bridge_devices,
    bridge_profiles_for_device,
    bridge_usb_upload_env,
    core_build_env,
    core_build_keys,
    default_core_profile,
    json_list,
    json_object,
    mqtt_device_name,
)
from .scaffold import add_bridge, ensure_project_scaffolds, write_starter
from .status import (
    StackStatus,
    check_report,
    firmware_outputs,
    generated_problem_report,
    inspect_stack_status,
    next_action,
    render_stack_status,
)
from .template_updates import update_templates
from .wizard import build_now, install_generator

if TYPE_CHECKING:
    from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``lsh-stack`` command."""
    parser = _parser()
    args, remaining = parser.parse_known_args(argv)
    if remaining:
        # argparse can leave trailing names after an option in a variable-length
        # list. Only an explicit "--" makes option-like names valid targets.
        targets = args.libraries if args.command == "dev" else getattr(args, "devices", None)
        end = remaining.index("--") if "--" in remaining else len(remaining)
        if targets is None or any(item.startswith("-") for item in remaining[:end]):
            parser.error(f"unrecognized arguments: {' '.join(remaining)}")
        targets.extend(remaining[:end] + remaining[end + 1 :])
    handlers = {
        "new": _new,
        "setup": _setup,
        "ota": _ota,
        "core": _core,
        "bridge": _bridge,
        "templates": _templates,
        "dev": _dev,
        "generate": _generate,
        "check": _check,
        "status": _status,
        "commands": _commands,
        "doctor": _doctor,
        "explain": _explain,
    }
    handler = handlers.get(args.command)
    try:
        if handler is None:
            return _welcome(parser, implicit=argv is None and len(sys.argv) == 1)
        result = _project_command(args)
        return handler(args) if result is None else result
    except StackConfigError as exc:
        message = (
            exc.message(getattr(args, "config", None))
            if isinstance(exc, CoreToolError)
            else str(exc)
        )
        sys.stderr.write(f"lsh-stack error: {message}\n")
        return 2
    except EOFError:
        sys.stderr.write("Input ended. Run the command again to finish the dialogue.\n")
        return 2
    except (OSError, UnicodeError) as exc:
        sys.stderr.write(f"lsh-stack error: {exc}\n")
        return 2
    except KeyboardInterrupt:
        sys.stderr.write("\nCancelled; no further operations will run.\n")
        return 130


def _welcome(parser: argparse.ArgumentParser, *, implicit: bool) -> int:
    """Open the current project or start the same wizard the CLI uses."""
    if not implicit or not sys.stdin or not sys.stdin.isatty():
        parser.print_help(sys.stderr)
        return 2
    project = nearest_stack_config(Path.cwd())
    archive = Path(sys.argv[0])
    if not project and archive.suffix == ".pyz" and archive.is_file():
        project = nearest_stack_config(archive.absolute().parent)
    if project:
        state = _project_state(project)
        step = next_action(state)
        sys.stdout.write(render_stack_status(state, verbose=False, step=step))
        if not step.arguments:
            return 0
        inputs = project_snapshot(state.config)
        try:
            answer = input("Run this local command? [y/N]: ").strip().lower()
        except EOFError:
            return 0
        if answer not in {"y", "yes"}:
            return 0
        # Two projects can both suggest "generate". Bind approval to the
        # selected targets, their resolved destinations and the files on disk.
        current = _project_state(project)
        if (
            current.config != state.config
            or next_action(current) != step
            or current.platformio != state.platformio
            or project_snapshot(current.config) != inputs
        ):
            sys.stdout.write(render_stack_status(current, verbose=False))
            raise StackConfigError("The selection changed. Review the project before proceeding.")
        return main(step.arguments)

    sys.stdout.write(f"Labo Smart Home | Create a Core project in {Path.cwd()}\n")
    folder = input("Project folder [my-home] or :quit to cancel: ").strip() or "my-home"
    if folder == ":quit":
        raise StackConfigError("Cancelled before writing files.")
    return main(["new", str(absolute_path(Path(folder)))])


def _project_command(args: argparse.Namespace) -> int | None:
    """Resolve the installation once. Core builds use the shared command handler."""
    if not hasattr(args, "config"):
        return None
    source = stack_config_path(args.config)
    args.config = source
    if args.command in {"status", "doctor"}:
        return None
    if source.name == "lsh_devices.toml":
        check_core_format(source)
        if args.command not in {"dev", "templates"}:
            core_tool_candidate(CoreSettings(source))
    if args.command == "bridge" and args.action == "add":
        if any(
            (
                args.all_devices,
                args.port,
                args.profile,
                args.debug,
                args.duration is not None,
            )
        ):
            raise StackConfigError("bridge add accepts controller keys, --config and --dry-run.")
        return add_bridge(source, dry_run=args.dry_run, devices=args.devices)
    if source.name == "lsh_devices.toml" and args.command not in {"core", "dev"}:
        return standalone.inspect_core(args, source)
    return None


def entrypoint() -> NoReturn:
    """Run the CLI as a Python executable entrypoint."""
    # A path outside a redirected console's code page must not turn a successful
    # installation into a reported failure after files have already been saved.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    raise SystemExit(main())


def _parser() -> argparse.ArgumentParser:
    formatter = argparse.RawDescriptionHelpFormatter
    launcher = lsh_stack_command()
    local = starter_command()
    parser = argparse.ArgumentParser(
        prog="lsh-stack",
        allow_abbrev=False,
        description="Configure local LSH controllers and optionally add an ESP32 Bridge.",
        formatter_class=formatter,
        epilog=f"""\
Typical flow:
  {launcher} new my-home
  cd my-home
  {local}

Need orientation:
  {local} status
  {local} commands

Build controllers (never uploads):
  {local} core build --all

Optional expansion:
  {local} bridge add --dry-run

After USB provisioning and MQTT setup (no updates):
  {local} bridge verify panel
  {local} ota --all --dry-run
""",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="command")

    _add_project_commands(subparsers, launcher)
    _add_setup_commands(subparsers, launcher)
    _add_ota_commands(subparsers, launcher)
    _add_core_commands(subparsers, launcher)
    _add_bridge_and_template_commands(subparsers)
    _add_dev_commands(subparsers)
    _add_inspection_commands(subparsers)
    # Subparsers do not inherit this setting. Never accept e.g. "--a" as "--all".
    for command in subparsers.choices.values():
        command.allow_abbrev = False
    return parser


def _add_project_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    launcher: str,
) -> None:
    new = subparsers.add_parser(
        "new",
        help="configure a Core and optionally add a Bridge",
        description="Start with the local relays and buttons. Add networking at the end.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""\
Guided setup:
  {launcher} new my-home

Example projects without questions:
  {launcher} new my-controller --core
  {launcher} new my-installation --bridge
""",
    )
    new.add_argument("path", metavar="PROJECT_DIR", type=Path, help="directory to create")
    new.add_argument(
        "--annotated",
        action="store_true",
        help="include commented options and defaults in the editable files",
    )
    mode = new.add_mutually_exclusive_group()
    mode.add_argument(
        "--core",
        dest="mode",
        action="store_const",
        const="core",
        help="create a local Core with one button and one relay",
    )
    mode.add_argument(
        "--bridge",
        dest="mode",
        action="store_const",
        const="bridge",
        help="create the same Core with an ESP32 Bridge",
    )


def _add_setup_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    launcher: str,
) -> None:
    setup = subparsers.add_parser(
        "setup",
        help="bootstrap, generate, check and build an installation project",
        description=(
            "Create missing project shells, generate outputs and build the assigned firmware."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""\
Run from the project directory:
  {launcher} setup

PlatformIO builds every selected controller and any assigned Bridge profiles.
Setup never uploads to a board.
""",
    )
    _add_config_option(setup)


def _add_ota_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    launcher: str,
) -> None:
    ota = subparsers.add_parser(
        "ota",
        help="build and OTA-upload bridge firmware",
        description="Build a bridge firmware profile and OTA-upload it.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""\
Preview only:
  {launcher} ota --all --dry-run

Update and restart one bridge:
  {launcher} ota panel

Update and restart two bridges:
  {launcher} ota panel lights
""",
    )
    ota.add_argument(
        "devices",
        nargs="*",
        metavar="DEVICE",
        help="local controller keys to update (or explicitly use --all)",
    )
    _add_firmware_options(ota)
    verification = ota.add_mutually_exclusive_group()
    verification.add_argument(
        "--verify",
        action="store_const",
        const="controller",
        help="require a live synchronized controller after each OTA (requires uv)",
    )
    verification.add_argument(
        "--verify-mirror",
        dest="verify",
        action="store_const",
        const="mirror",
        help="also compare every Homie actuator with the packed controller state",
    )
    ota.add_argument(
        "--list-devices",
        action="store_true",
        help="print local keys for bridged controllers and exit",
    )


def _add_firmware_options(parser: argparse.ArgumentParser) -> None:
    """Use the same selectors and preview flag for Core, Bridge and OTA."""
    _add_config_option(parser)
    parser.add_argument("--all", action="store_true", dest="all_devices", help="select all devices")
    parser.add_argument("--profile", help="configured firmware profile")
    parser.add_argument("--debug", action="store_true", help="use the configured debug profile")
    parser.add_argument("--dry-run", action="store_true", help="preview without making changes")


def _add_core_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    launcher: str,
) -> None:
    core = subparsers.add_parser(
        "core",
        help="list, build, clean or USB-upload controllers",
        description="Use configured controller names and profiles, without remembering env names.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""\
Examples:
  {launcher} core list
  {launcher} core build --all
  {launcher} core build panel --profile debug
  {launcher} core clean --all

Write firmware to one board:
  {launcher} core upload panel --port /dev/ttyACM0

USB upload accepts exactly one device. Build and clean require DEVICE or --all.
""",
    )
    core.add_argument("action", choices=("list", "build", "clean", "upload"))
    core.add_argument("devices", nargs="*", metavar="DEVICE")
    _add_firmware_options(core)
    core.add_argument("--port", help="USB port for a single upload")


def _add_dev_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    dev = subparsers.add_parser(
        "dev",
        help="show or switch release/local dependencies, then regenerate and build",
        description="Switch local libraries on/off without editing release dependency pins.",
    )
    dev.add_argument("mode", choices=("status", "local", "release"))
    dev.add_argument(
        "libraries",
        nargs="*",
        metavar="LIBRARY",
        help="core, bridge, homie or a list of these (default: all in this project)",
    )
    dev.add_argument(
        "--repositories-root",
        type=Path,
        help="directory containing lsh-core, lsh-bridge and homie-esp8266 (default: parent)",
    )
    dev.add_argument(
        "--no-build",
        action="store_true",
        help="only switch dependency files; run setup afterwards to regenerate and verify",
    )
    _add_config_option(dev)


def _add_inspection_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    command_help = {
        "generate": "generate project files",
        "check": "check the project configuration",
        "status": "show setup progress and the next action",
        "commands": "show commands for this installation",
    }
    for command, help_text in command_help.items():
        child = subparsers.add_parser(
            command, help=help_text, formatter_class=argparse.RawDescriptionHelpFormatter
        )
        _add_config_option(child)
        if command == "check":
            child.add_argument(
                "--generated",
                action="store_true",
                help="also verify headers, ID lock and generated project files",
            )
        if command == "status":
            child.add_argument(
                "--verbose", "-v", action="store_true", help="show paths and diagnostic details"
            )
    doctor = subparsers.add_parser(
        "doctor",
        help="diagnose configuration problems",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_config_option(doctor)
    doctor.add_argument(
        "--strict",
        action="store_true",
        help="return non-zero when non-fatal warnings are found",
    )
    explain = subparsers.add_parser(
        "explain",
        help="explain generated config for one device",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    explain.add_argument(
        "device", metavar="DEVICE", type=str.lower, help="local controller key to explain"
    )
    explain.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="include raw fields, compiler flags and coordinator JSON",
    )
    _add_config_option(explain)


def _add_bridge_and_template_commands(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    bridge = subparsers.add_parser(
        "bridge", help="add, build, USB upload, monitor, diagnose or verify bridges"
    )
    bridge.add_argument(
        "action",
        choices=("add", "list", "build", "clean", "upload", "monitor", "diagnose", "verify"),
    )
    bridge.add_argument("devices", nargs="*", metavar="DEVICE")
    _add_firmware_options(bridge)
    bridge.add_argument("--port", help="explicit serial port for upload or monitor")
    bridge.add_argument(
        "--duration", type=int, default=None, help="passive diagnostic duration (default 30s)"
    )
    templates = subparsers.add_parser("templates", help="check/diff/apply safe template updates")
    templates.add_argument("action", choices=("check", "diff", "apply"))
    _add_config_option(templates)


def _add_config_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="explicit config path (otherwise search this directory and its parents)",
    )


def _new(args: argparse.Namespace) -> int:
    path = absolute_path(args.path)
    config = write_starter(path, mode=args.mode, annotated=args.annotated)
    built = False
    try:
        build = args.mode is None and build_now()
        result = _prepare_new(config, guided=args.mode is None, build=build)
        built = build and result == 0
        standalone.initial_wiring(config)
        return result
    finally:
        if built:
            sys.stdout.write(
                "After a separate USB upload, try the local button and relay first. "
                "Set up MQTT only after the local test.\n"
                if config.path != config.core.devices
                else "After a separate USB upload, try the local button and relay.\n"
            )
        else:
            sys.stdout.write(
                "Resume from the saved project. Setup builds locally without uploading.\n"
            )
        if not (path / "lsh-stack.pyz").is_file():
            sys.stdout.write(
                "For a portable launcher, copy lsh-stack.pyz from a release or build it "
                "with scripts/build_launcher.py in the source checkout.\n"
            )
        sys.stdout.write(f"cd {command_arg(path)}\n{starter_command()}\n")


def _prepare_new(config: StackConfig, *, guided: bool, build: bool) -> int:
    path = config.path.parent
    if build:
        # Generated commands must survive removal of the downloaded archive.
        if Path(sys.argv[0]).suffix == ".pyz" and (path / "lsh-stack.pyz").is_file():
            return run_or_print(
                [
                    sys.executable,
                    str(path / "lsh-stack.pyz"),
                    "setup",
                    "--config",
                    str(config.path),
                ],
                dry_run=False,
            )
        return main(["setup", "--config", str(config.path)])
    if core_tool_candidate(config.core, config.platformio.core_project)[0] is None:
        pio = platformio_invocation() if guided else None
        if not pio or not install_generator():
            pending = "Core headers and ID lock"
            if config.path != config.core.devices:
                pending += ", Bridge profiles and stack exports"
            sys.stdout.write(
                f"Saved the configuration and Core profiles. Still to prepare: {pending}.\n"
                "Setup can install the Core generator with PlatformIO. Firmware build deferred.\n"
            )
            return 0
        if result := standalone.prepare_generator(config, pio):
            return result
    # Keep successful creation concise. Explicit commands retain their full reports.
    output = io.StringIO()
    with redirect_stdout(output):
        for command in (["generate"], ["check", "--generated"]):
            if result := main([*command, "--config", str(config.path)]):
                break
    if result:
        sys.stdout.write(output.getvalue())
        return result
    sys.stdout.write("Project files prepared and checked. Firmware build deferred.\n")
    return 0


def _templates(args: argparse.Namespace) -> int:
    config = load_stack_config(args.config)
    return update_templates(config, action=args.action)


def _controller_selection(path: Path) -> tuple[StackConfig, list[str]]:
    config = (
        standalone.core_project(path)
        if path.name == "lsh_devices.toml"
        else load_stack_config(path, core_only=True)
    )
    return config, core_keys(config, validate=True)


def _core(args: argparse.Namespace) -> int:
    config, available = _controller_selection(args.config)
    profiles = config.platformio.core_profiles
    if args.action == "list":
        if args.devices or args.all_devices or args.port or args.debug or args.profile:
            raise StackConfigError("core list does not accept target/profile options.")
        for listed_profile in profiles:
            suffix = " (default)" if listed_profile.default else ""
            sys.stdout.write(f"{listed_profile.name}{suffix}:\n")
            for device in available:
                sys.stdout.write(f"  {device}: {core_build_env(config, device, listed_profile)}\n")
        return 0
    devices = _selected_core_devices(args, available)
    if args.debug:
        if args.profile not in (None, "release", "debug"):
            raise StackConfigError("select a custom debug profile explicitly without --debug.")
        args.profile = "debug"
    profile = next(
        (profile for profile in profiles if profile.name == args.profile),
        default_core_profile(profiles) if args.profile is None else None,
    )
    if profile is None:
        raise StackConfigError(
            f"unknown core profile: {args.profile}. "
            f"Available profiles: {', '.join(p.name for p in profiles)}. "
            f"Run `{stack_command('core', config, 'list')}` to see their environments."
        )
    platformio = required_platformio_invocation(dry_run=args.dry_run)
    project = config.platformio.core_project or config.core.devices.parent
    command = pio_command(
        str(project),
        [core_build_env(config, device, profile) for device in devices],
        target=None if args.action == "build" else args.action,
    )
    command = [*platformio, *command[1:]]
    if args.port:
        command.extend(["--upload-port", args.port])
    if not args.dry_run:
        standalone.write_profiles(config, available)
    return run_or_print(command, dry_run=args.dry_run)


def _bridge(args: argparse.Namespace) -> int:
    if args.duration is not None and args.duration <= 0:
        raise StackConfigError("--duration must be positive.")
    config, stack = _compose(args.config)
    if args.action == "verify":
        return bridge_commands.verify_bridges(args, config, stack, _output_dir(config.path))
    return bridge_operation(args, config, stack)


def _selected_core_devices(args: argparse.Namespace, available: list[str]) -> list[str]:
    if args.all_devices and args.devices:
        raise StackConfigError("choose DEVICE or --all, not both.")
    devices = list(
        dict.fromkeys(available if args.all_devices else (key.lower() for key in args.devices))
    )
    if not devices:
        raise StackConfigError("select at least one DEVICE or use --all; see core list.")
    unknown = set(devices) - set(available)
    if unknown:
        raise StackConfigError(
            "unknown core device(s): "
            + ", ".join(sorted(unknown))
            + ". Known devices: "
            + ", ".join(available)
            + "."
        )
    if args.action == "upload" and (args.all_devices or len(devices) != 1):
        raise StackConfigError("USB upload requires exactly one explicit DEVICE, never --all.")
    if args.port and args.action != "upload":
        raise StackConfigError("--port is only supported by core upload.")
    return devices


def _dev(args: argparse.Namespace) -> int:
    config = (
        standalone.core_project(args.config)
        if args.config.name == "lsh_devices.toml"
        else load_stack_config(args.config, core_only=set(args.libraries) == {"core"})
    )
    if args.mode == "status":
        if args.libraries or args.repositories_root or args.no_build:
            raise StackConfigError("dev status only accepts --config.")
        return development_status(config)

    # A linked checkout can change branches. Validate the replacement in
    # switch_dependencies so an incompatible generator can still be detached.
    targets = tuple(args.libraries)
    core = not targets or "core" in targets
    if core and (config.core.tool or os.environ.get("LSH_CORE_TOOL")):
        raise StackConfigError("Remove [core].tool or LSH_CORE_TOOL before switching the Core.")
    root = absolute_path(args.repositories_root or config.path.parent.parent)
    switch_dependencies(config, root, local=args.mode == "local", targets=targets)
    if args.no_build:
        if config.path == config.core.devices or set(targets) == {"core"}:
            command = stack_command("core", config, "build", "--all")
            sys.stdout.write("For one controller, replace --all with its key.\n")
        elif not core:
            command = stack_command("bridge", config, "build")
        else:
            command = stack_command("setup", config)
        sys.stdout.write(
            f"The next build uses this selection. Existing binaries are unchanged.\n{command}\n"
        )
        return 0
    if config.path == config.core.devices:
        return main(["setup", "--config", str(config.path)])
    if set(targets) == {"core"}:
        return main(["core", "build", "--all", "--config", str(config.path)])
    return _setup(args, bridge_only=not core)


def _setup(args: argparse.Namespace, *, bridge_only: bool = False) -> int:
    config_path = args.config
    output_dir = _output_dir(config_path)
    config = load_stack_config(config_path)
    core_tool_candidate(config.core, config.platformio.core_project)
    sys.stdout.write("[1/4] Checking prerequisites\n")
    platformio = setup_platformio(config)
    if not platformio:
        return 1
    if not config.core.devices.is_file():
        raise StackConfigError(f"core configuration not found: {config.core.devices}")
    sys.stdout.write("[2/4] Preparing projects and installing generator\n")
    scaffolded = ensure_project_scaffolds(config)
    if issues := profile_problems(config, bridge_only=bridge_only):
        raise StackConfigError("\n".join(issues))
    if result := standalone.prepare_generator(config, platformio):
        return result

    sys.stdout.write("[3/4] Validating configuration and generating files\n")
    _, stack = _compose(config)
    written = prepare_bridge_files(config, stack, include_core=not bridge_only)
    _print_setup_report(config, stack, written, scaffolded)

    scope = "Bridge firmware" if bridge_only else "controllers and assigned Bridge firmware"
    sys.stdout.write(f"[4/4] Building {scope}\n")
    build_result = _build_stack_firmware(config, stack, platformio, bridge_only=bridge_only)
    if build_result != 0:
        sys.stderr.write(
            f"Check the first PlatformIO error above and the project settings "
            f"in {config_path.parent}. Retry with {stack_command('setup', config)}.\n"
        )
        return build_result

    if not bridge_only:
        record_setup(config, platformio, list(firmware_outputs(config, stack).values()))
    sys.stdout.write("setup complete\n")
    _print_setup_next_steps(config, stack, output_dir, bridge_only=bridge_only)
    return 0


def _print_setup_report(
    config: StackConfig,
    stack: JsonObject,
    written: dict[Path, str],
    scaffolded: list[Path],
) -> None:
    """Print generated files, diagnostics and newly scaffolded project files."""
    sys.stdout.write(render_report(config, stack))
    sys.stdout.write(output_summary(written))

    warnings = project_warnings(config)
    if warnings:
        sys.stdout.write("warnings:\n")
        for warning in warnings:
            sys.stdout.write(f"- {warning}\n")

    if scaffolded:
        sys.stdout.write("created project files:\n")
        for path in scaffolded:
            sys.stdout.write(f"- {display_path(path)}\n")


def _validate_ota_selection(args: argparse.Namespace) -> None:
    """Reject ambiguous selectors before invoking the generator or any subprocess."""
    if args.list_devices and (
        args.devices or args.all_devices or args.debug or args.profile or args.verify
    ):
        raise StackConfigError("ota --list-devices does not accept target/profile options.")
    if not args.list_devices and (bool(args.devices) == args.all_devices):
        raise StackConfigError("choose DEVICE or --all, not both; see ota --list-devices.")


def _ota(args: argparse.Namespace) -> int:
    _validate_ota_selection(args)
    config, stack = _compose(args.config)
    if not args.list_devices:
        _validate_stack_ota_support(config)
    return bridge_commands.update(args, config, stack)


def _generate(args: argparse.Namespace) -> int:
    config_path = args.config
    config, stack = _compose(config_path)
    written = prepare_bridge_files(config, stack, include_core=True)
    sys.stdout.write(render_report(config, stack))
    sys.stdout.write(output_summary(written))
    return 0


def _check(args: argparse.Namespace) -> int:
    config, stack = _compose(args.config)
    sys.stdout.write(render_report(config, stack))
    problems = None
    if args.generated:
        problems = generated_file_problems(_output_dir(config.path), config, stack)
        problems.extend(profile_problems(config))
        if managed_core(config):
            problems.extend(core_file_problems(config))
    sys.stdout.write(check_report(problems))
    if args.generated:
        sys.stdout.write(
            "Checked starter board and pin values where used. "
            "The Bridge build checks GPIO capabilities. Verify the wiring separately.\n"
        )
    return 0


def _commands(args: argparse.Namespace) -> int:
    """List operations using local device keys and selected profiles."""
    config = load_stack_config(args.config)
    state = inspect_stack_status(config, _output_dir(config.path))

    def show(action: str, *args: str) -> None:
        sys.stdout.write(stack_command(action, config, *args) + "\n")

    sys.stdout.write("Inspect locally\n")
    show("status")
    show("doctor")
    show("check")
    show("core", "list")
    show("bridge", "list")
    sys.stdout.write("Build locally\n")
    show("setup")
    if not state.valid:
        sys.stdout.write(render_stack_status(state))
        return 0
    show("core", "build", "--all")
    for key in state.controllers:
        show("core", "build", *device_arguments(key))
        show("explain", *device_arguments(key))
    groups = bridge_profile_groups(config, list(state.bridges), None, debug=False)
    for profile, members in groups.items():
        sys.stdout.write(f"Bridge firmware for {', '.join(members)}\n")
        show("bridge", "build", f"--profile={profile.name}")
    sys.stdout.write("Preview USB uploads only (replace PORT)\n")
    for target, devices in (("core", state.controllers), ("bridge", state.bridges)):
        for key in devices:
            show(target, "--dry-run", "upload", *device_arguments(key, "--port", "PORT"))
    if config.broker is not None:
        sys.stdout.write("Preview MQTT verification and OTA without connecting\n")
        show("bridge", "verify", "--all", "--dry-run")
        for key in state.bridges:
            if bridge_profiles_for_device(config, key)[0].ota:
                show("ota", *device_arguments(key, "--dry-run"))
    sys.stdout.write("Template maintenance\n")
    show("templates", "check")
    show("templates", "diff")
    return 0


def _project_state(path: Path) -> StackStatus:
    if path.name == "lsh_devices.toml":
        check_core_format(path)
        config = standalone.core_project(path)
    else:
        config = load_stack_config(path)
    return inspect_stack_status(config, _output_dir(path))


def _status(args: argparse.Namespace) -> int:
    state = _project_state(args.config)
    sys.stdout.write(render_stack_status(state, verbose=args.verbose))
    return 0


def _doctor(args: argparse.Namespace) -> int:
    sys.stdout.write("LSH project doctor\n")
    try:
        state = _project_state(args.config)
    except StackConfigError as exc:
        sys.stdout.write(f"problem: {exc}\n")
        sys.stdout.write(f"fix: {doctor_fix(str(exc), args.config)}\n")
        return 1
    step = next_action(state)
    if not state.valid or (state.dependency_problem and not state.custom_overrides):
        problem = state.problem or state.dependency_problem or state.core_tool
        sys.stdout.write(f"problem: {problem}\nfix: {step.message}\n")
        return 1
    for note in state.unmapped:
        sys.stdout.write(f"Warning: {note}\n")
    if state.generated_problems:
        sys.stdout.write(generated_problem_report(state))
        sys.stdout.write(f"fix: {step.message}\n")
        return 1
    findings = False
    if managed_core(state.config):
        report, findings = core_diagnostics(project_core(state.config))
        sys.stdout.write(report)
    if state.warnings:
        sys.stdout.write("warnings:\n")
        sys.stdout.writelines(f"- {warning}\n" for warning in state.warnings)
    elif not findings and not state.unmapped:
        sys.stdout.write("No stack configuration problems found.\n")
    sys.stdout.write(f"next action:\n- {step.message}\n")
    return int(args.strict and (findings or bool(state.warnings) or bool(state.unmapped)))


def _explain(args: argparse.Namespace) -> int:
    config_path = args.config
    try:
        config, stack = _compose(config_path)
    except StackConfigError as exc:
        # A local pin map remains useful while repairing a deployment.
        config = load_stack_config(config_path, core_only=True)
        if args.device not in core_keys(config):
            raise
        standalone.show_wiring(config, args.device, verbose=args.verbose)
        sys.stderr.write(f"Network configuration unavailable: {exc}\n")
        return 0
    key = args.device
    available = core_build_keys(stack)
    if key not in available:
        raise StackConfigError(f"unknown device: {key}. Known devices: {', '.join(available)}.")
    sys.stdout.write(f"LSH stack explain: {key}\n")
    standalone.show_wiring(config, key, verbose=args.verbose, stack=stack)
    if key not in bridge_devices(stack):
        for note in unbridged_clicks(config.core, (key,)):
            sys.stdout.write(f"Warning: {note}\n")
        return 0
    controller = json_object(bridge_devices(stack)[key])
    _explain_bridge(config, stack, key, controller, verbose=args.verbose)
    for note in unmapped_clicks(config, stack, device=key):
        sys.stdout.write(f"Warning: {note}\n")
    if args.verbose:
        system = json_object(json_object(stack["coordinator"])["systemConfig"])
        public_name = mqtt_device_name(stack, key)
        for entry in json_list(system["devices"]):
            if json_object(entry)["name"] == public_name:
                sys.stdout.write("- coordinator systemConfig entry:\n")
                sys.stdout.write(stack_json(json_object(entry)))
    return 0


def _explain_bridge(
    config: StackConfig,
    stack: JsonObject,
    bridge_key: str,
    bridge_entry: JsonObject,
    *,
    verbose: bool,
) -> None:
    default_profile = bridge_profiles_for_device(config, bridge_key)[0]
    bridge_env = bridge_build_env(config, default_profile)
    topics = {**json_object(bridge_entry["topics"]), "service": config.mqtt.service_topic}
    public_name = mqtt_device_name(stack, bridge_key)
    sys.stdout.write(f"- controller key: {bridge_key}\n- Homie Device ID: {public_name}\n")
    sys.stdout.write(f"- bridge firmware environment: {bridge_env}\n")
    if bridge_usb_port(config, bridge_key) is not None:
        usb_env = bridge_usb_upload_env(config, default_profile, bridge_key)
        sys.stdout.write(f"- bridge USB upload: PlatformIO Upload on {usb_env}\n")
    else:
        sys.stdout.write(
            "- bridge USB upload: configure usb_port or pass --port to bridge upload.\n"
        )
    if config.broker is not None and default_profile.ota:
        sys.stdout.write(f"- bridge OTA target: LSH OTA {bridge_key}\n")
    else:
        sys.stdout.write("- bridge OTA target: not configured\n")
    if topics:
        sys.stdout.write("- MQTT topics:\n")
        for name, topic in sorted(topics.items()):
            sys.stdout.write(f"  - {name}: {topic}\n")
    if verbose:
        bridge = json_object(stack["bridge"])
        flags = json_list(bridge["platformioBuildFlags"])
        sys.stdout.write(f"- generated Bridge flags ({len(flags)}), before PlatformIO overrides:\n")
        for flag in flags:
            sys.stdout.write(f"  - {flag}\n")


def _compose(source: Path | StackConfig) -> tuple[StackConfig, JsonObject]:
    """Reuse the settings that selected the project and its dependencies during setup."""
    config = load_stack_config(source) if isinstance(source, Path) else source
    return config, compose_stack(config, load_core_export(network_core(config)))


def _validate_stack_ota_support(config: StackConfig) -> None:
    if config.broker is None:
        raise StackConfigError(f"configure [broker] before using {lsh_stack_command()} ota.")


def _output_dir(config_path: Path) -> Path:
    return absolute_path(config_path).parent / DEFAULT_OUTPUT_DIR


def _build_stack_firmware(
    config: StackConfig, stack: JsonObject, platformio: list[str], *, bridge_only: bool = False
) -> int:
    """Build every controller and each assigned primary bridge profile."""
    default_profile = default_core_profile(config.platformio.core_profiles)
    core = config.platformio.core_project or config.core.devices.parent
    bridge = config.platformio.bridge_project or config.path.parent / "bridge"
    controllers = [core_build_env(config, key, default_profile) for key in core_build_keys(stack)]
    # One Bridge binary can serve multiple controllers.
    bridges = dict.fromkeys(
        bridge_build_env(config, bridge_profiles_for_device(config, key)[0])
        for key in bridge_devices(stack)
    )
    sys.stdout.write("verifying firmware builds:\n")
    for label, project, envs in (
        ("controller", core, [] if bridge_only else controllers),
        ("bridge", bridge, list(bridges)),
    ):
        if not envs:
            continue
        command = pio_command(str(project), envs, target=None)
        if run_or_print([*platformio, *command[1:]], dry_run=False):
            sys.stderr.write(f"lsh-stack setup stopped: {label} firmware build failed.\n")
            return 1

    sys.stdout.write("firmware builds succeeded\n")
    return 0


def _print_setup_next_steps(
    config: StackConfig, stack: JsonObject, output_dir: Path, *, bridge_only: bool = False
) -> None:
    sys.stdout.write("Built locally. Nothing has been flashed.\n")
    for label, path in firmware_outputs(config, stack).items():
        if bridge_only and path.suffix == ".hex":
            continue
        sys.stdout.write(f"- {label}: {display_path(path)}\n")
    sys.stdout.write(f"Command reference: {stack_command('commands', config)}\n")
    # A successful build is stronger evidence than the timestamp on a cached image.
    guide = display_path(output_dir / "README.generated.md")
    if not bridge_only:
        key = core_build_keys(stack)[0]
        sys.stdout.write(
            f"Review the wiring: {stack_command('explain', config, *device_arguments(key))}\n"
            "After a separate USB upload, test the local action before setting up MQTT.\n"
        )
    sys.stdout.write(f"Next: follow {guide} to check one device at a time.\n")


if __name__ == "__main__":
    entrypoint()
