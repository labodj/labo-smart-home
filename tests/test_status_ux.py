"""Actionable status/error reports without touching hardware or publishing messages."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import zipapp
from dataclasses import replace
from pathlib import Path

import pytest

from lsh_stack_config import __version__, cli, cli_runtime, development, launcher, scaffold, status
from lsh_stack_config.commands import stack_command
from lsh_stack_config.composer import compose_stack
from lsh_stack_config.core_export import load_core_export
from lsh_stack_config.errors import StackConfigError
from lsh_stack_config.models import JsonObject, StackConfig
from lsh_stack_config.parser import load_stack_config
from lsh_stack_config.render import write_output_tree
from lsh_stack_config.scaffold_templates import BRIDGE_BASELINE, CORE_BASELINE
from test_stack_config import _core_export, _fake_tool, _starter_core_export


@pytest.fixture
def configured_stack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[StackConfig, JsonObject]:
    """Provide a complete isolated project with a mocked controller export."""
    root = tmp_path / "home"
    scaffold.write_starter(root, mode="bridge")
    config = load_stack_config(root / "lsh_stack.toml")
    devices = config.core.devices
    devices.write_text(devices.read_text() + "\n[devices.lights]\n")
    tool = _fake_tool(root)
    config = replace(config, core=replace(config.core, tool=tool))
    stack = compose_stack(config, _core_export())
    write_output_tree(root / "generated", config, stack)
    monkeypatch.setattr(status, "load_core_export", lambda _config: _core_export())
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["platformio"])
    monkeypatch.setattr(cli, "_compose", lambda _path: (config, stack))
    monkeypatch.chdir(root)
    return config, stack


@pytest.mark.parametrize(
    ("core_local", "bridge_local"), [(False, False), (True, True), (True, False)]
)
def test_status_identifies_generator_and_dependency_selection(
    configured_stack: tuple[StackConfig, JsonObject], *, core_local: bool, bridge_local: bool
) -> None:
    """Status exposes the code being used and never completes a switch itself."""
    config, _ = configured_stack
    root = config.path.parent
    for name, local in (("core", core_local), ("bridge", bridge_local)):
        if local:
            source = root.parent / f"lsh-{name}"
            source.mkdir()
            (source / "library.json").write_text(
                json.dumps(
                    {
                        "version": CORE_BASELINE if name == "core" else BRIDGE_BASELINE,
                        "name": source.name,
                    }
                )
            )
            (source / "tools").mkdir()
            (source / "tools/generate_lsh_static_config.py").touch()
            development.switch_dependencies(config, root.parent, local=True, targets=(name,))
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    report = status.render_stack_status(status.inspect_stack_status(config, root / "generated"))
    assert f"generator: lsh-stack {__version__}" in report
    assert f"generator path: {Path(status.__file__).parent}" in report
    assert f"launcher: {launcher.python_command()} " in report
    assert f"core {'local' if core_local else 'release'}" in report
    assert f"bridge {'local' if bridge_local else 'release'}" in report
    assert "generated content: current" in report
    next_action = report.split("next action:\n")[1]
    assert " setup" in next_action
    assert "homie release" in report
    assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_status_does_not_label_custom_overrides_as_release_or_local(
    configured_stack: tuple[StackConfig, JsonObject],
) -> None:
    """Custom overrides are visible but do not require entering development mode."""
    config, _ = configured_stack
    override = config.path.parent / "core/platformio.local.ini"
    override.write_text("[env]\nlib_deps = Custom\n", encoding="utf-8")
    state = status.inspect_stack_status(config, config.path.parent / "generated")
    report = status.render_stack_status(state)
    assert "Custom lib_deps" in report
    assert "Custom lib_deps" in status.render_stack_status(state, verbose=False)
    assert " setup" in report.split("next action:\n")[1]
    assert cli.main(["dev", "release", "--no-build"]) == 2
    assert override.read_text(encoding="utf-8") == "[env]\nlib_deps = Custom\n"


def test_invalid_config_takes_priority_over_missing_outputs(
    configured_stack: tuple[StackConfig, JsonObject], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An invalid source config needs diagnosis before regenerating its missing files."""
    config, _ = configured_stack
    (config.path.parent / "generated/lsh-stack-config.json").unlink()

    def fail(_config: object) -> JsonObject:
        raise StackConfigError("unknown actuator: typo")

    monkeypatch.setattr(status, "load_core_export", fail)
    report = status.render_stack_status(
        status.inspect_stack_status(config, config.path.parent / "generated")
    )
    assert "configuration: invalid: unknown actuator: typo" in report
    assert "lsh_devices.toml" in report.split("next action:\n")[1]
    assert " generate" not in report.split("next action:\n")[1]


@pytest.mark.parametrize(
    "command",
    [["core", "build", "typo"], ["bridge", "upload", "typo"], ["ota", "typo"], ["explain", "typo"]],
)
def test_unknown_device_lists_valid_targets_without_running_an_operation(
    configured_stack: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: list[str],
) -> None:
    """The failing command tells the user how to correct its target immediately."""
    config, _ = configured_stack
    monkeypatch.setattr(cli, "_validate_stack_ota_support", lambda _config: None)
    monkeypatch.setattr(cli, "run_or_print", lambda *_args, **_kwargs: pytest.fail("operation"))
    assert cli.main(command) == 2
    error = capsys.readouterr().err
    assert "typo" in error
    assert "Known devices:" in error
    assert "panel" in error
    assert "lights" in error
    assert (config.path.parent / "generated/lsh-stack-config.json").is_file()


@pytest.mark.parametrize("kind", ["core", "bridge"])
@pytest.mark.usefixtures("configured_stack")
def test_unknown_profile_lists_available_profiles_and_listing_command(
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    """Core and bridge use the same actionable profile selection errors."""
    args = [kind, "build"]
    if kind == "core":
        args.append("panel")
    args.extend(["--profile", "typo"])
    assert cli.main(args) == 2
    error = capsys.readouterr().err
    assert "Available profiles:" in error
    assert "release" in error
    assert "debug" in error
    assert f" {kind} list" in error


def test_doctor_provides_repair_commands_for_custom_config_path(
    configured_stack: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The repair command keeps the current launcher and a quoted custom config."""
    config, _ = configured_stack
    config = replace(config, path=config.path.parent / "custom stack.toml")
    monkeypatch.setattr(cli, "load_stack_config", lambda _: config)
    (config.path.parent / "core/generated/platformio-core-targets.py").unlink()
    assert cli.main(["doctor", "--config", str(config.path)]) == 1
    output = capsys.readouterr().out
    assert output.count("generated files need attention:\n") == 1
    assert "missing or unreadable core/generated/platformio-core-targets.py" in output
    assert "generate --config 'custom stack.toml'" in output
    assert "doctor --config" not in output


def test_missing_explicit_generator_explains_override_recovery(
    configured_stack: tuple[StackConfig, JsonObject],
) -> None:
    """A stale tool override must be corrected rather than silently replaced."""
    config, _ = configured_stack
    missing = config.path.parent / "missing-generator.py"
    with pytest.raises(StackConfigError) as exc:
        load_core_export(replace(config.core, tool=missing))
    assert str(missing) in str(exc.value)
    assert "[core].tool or LSH_CORE_TOOL" in str(exc.value)
    assert " setup`" in str(exc.value)


def test_zipapp_status_reports_archive_actually_running(tmp_path: Path) -> None:
    """Exercise real zip imports so a packaged launcher cannot look like the checkout."""
    source = Path(__file__).parents[1] / "src"
    archive = tmp_path / "release bundle" / "lsh-stack.pyz"
    archive.parent.mkdir()
    zipapp.create_archive(source, target=archive, main="lsh_stack_config.cli:entrypoint")
    project = tmp_path / "installation"
    subprocess.run(  # noqa: S603 - isolated generated launcher
        [sys.executable, str(archive), "new", str(project), "--bridge"],
        check=True,
        capture_output=True,
    )
    launcher = project / archive.name
    result = subprocess.run(  # noqa: S603 - isolated generated launcher, read-only status
        [sys.executable, str(launcher), "status", "--verbose"],
        cwd=project / "core",
        check=True,
        capture_output=True,
        text=True,
    )
    assert f"generator: lsh-stack {__version__}" in result.stdout
    assert f"generator path: {launcher}/lsh_stack_config" in result.stdout
    assert str(launcher) in result.stdout.split("- launcher: ")[1].splitlines()[0]
    assert str(source) not in result.stdout


def test_lsh_stack_status_guides_fresh_project_without_core_generator(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Status should work before lsh-core can be executed."""
    project = tmp_path / "fresh-installation"
    assert cli.main(["new", str(project), "--bridge"]) == 0
    capsys.readouterr()

    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: None)
    monkeypatch.chdir(project)

    assert cli.main(["status", "--verbose"]) == 0

    output = capsys.readouterr().out
    assert "LSH stack status" in output
    assert "core config: core/lsh_devices.toml (present)" in output
    assert "PlatformIO CLI: not available in this shell" in output
    assert "lsh-core generator: not installed yet" in output
    assert "generated files: not verified" in output
    assert "next action:" in output
    assert "install PlatformIO" in output
    assert " setup" not in output
    assert "LSH stack composer" not in output


def _touch_firmware(path: Path) -> Path:
    path.parent.mkdir(parents=True)
    path.touch()
    return path


def test_lsh_stack_status_reports_ready_project_next_step(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Status should stay concise after generated files and the core tool exist."""
    project = tmp_path / "ready-installation"
    assert cli.main(["new", str(project), "--bridge"]) == 0
    capsys.readouterr()

    core_tool = project / "core" / ".pio" / "libdeps" / "core_panel" / "lsh-core" / "tools"
    core_tool.mkdir(parents=True)
    (core_tool.parent / "library.json").write_text(
        json.dumps({"name": "lsh-core", "version": CORE_BASELINE})
    )
    (core_tool / "generate_lsh_static_config.py").write_text("", encoding="utf-8")
    config = load_stack_config(project / "lsh_stack.toml")
    write_output_tree(project / "generated", config, compose_stack(config, _starter_core_export()))
    monkeypatch.setattr(
        "lsh_stack_config.status.load_core_export", lambda _core: _starter_core_export()
    )

    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["platformio"])
    monkeypatch.chdir(project)

    assert cli.main(["status"]) == 0

    output = capsys.readouterr().out
    assert "generator path:" not in output
    assert "firmware files: 0/2 present" in output
    assert "controllers: 1 | bridges: 1" in output
    binary = _touch_firmware(project / "core/.pio/build/core_panel/firmware.hex")
    assert cli.main(["status"]) == 0
    assert "firmware files: 1/2 present" in capsys.readouterr().out
    assert cli.main(["status", "--verbose"]) == 0
    output = capsys.readouterr().out
    assert "lsh-core generator: installed at core/.pio/libdeps" in output
    assert "generated files: key files present" in output
    assert "configuration: valid" in output
    assert "generated content: current" in output
    assert "firmware: not verified" in output
    assert "OTA: not configured" in output
    assert "next action:" in output
    assert "bridge build" in output.split("next action:\n")[1]
    bridge = _touch_firmware(project / "bridge/.pio/build/bridge_release/firmware.bin")
    assert cli.main(["status"]) == 0
    ready = capsys.readouterr().out
    assert "explain panel" in ready
    assert "generated/README.generated.md" in ready
    os.utime(binary, (1, 1))
    assert cli.main(["status"]) == 0
    stale = capsys.readouterr().out
    assert "older than configuration" in stale
    assert "core build panel" in stale
    assert "cache" in stale
    bridge.unlink()
    assert cli.main(["status"]) == 0
    missing = capsys.readouterr().out.split("next action:\n")[1]
    assert "bridge build" in missing
    assert "core build" not in missing


def test_lsh_stack_status_prefers_guided_setup_when_generated_files_are_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """With a generator available, restore missing outputs before proposing a build."""
    project = tmp_path / "half-ready-installation"
    assert cli.main(["new", str(project), "--bridge"]) == 0
    capsys.readouterr()

    core_tool = _fake_tool(project)
    config_path = project / "lsh_stack.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            "[core]",
            f'[core]\ntool = "{core_tool}"',
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "lsh_stack_config.status.load_core_export", lambda _core: _starter_core_export()
    )

    monkeypatch.chdir(project)

    assert cli.main(["status"]) == 0

    output = capsys.readouterr().out
    assert "generator path:" not in output
    assert "generated files: incomplete" in output
    assert "next action:" in output
    next_action = output.split("next action:\n", maxsplit=1)[1]
    assert " generate" in next_action
    assert " setup" not in next_action


def test_commands_keep_the_selected_installation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An explicit config survives a copy/paste from outside the installation."""
    a, b = tmp_path / "home A", tmp_path / "home B"
    for project in (a, b):
        scaffold.write_starter(project, mode="bridge")
    config = load_stack_config(b / "lsh_stack.toml")
    for cwd in (tmp_path, a, a / "core", b / "core"):
        monkeypatch.chdir(cwd)
        command = stack_command("core", config, "build", "--all")
        assert ("--config" in command) == (cwd != b / "core")
        assert "--config" not in stack_command("setup", config, config_base_dir=b)
        if cwd == a:
            # Exercise the actual launcher with an isolated, deterministic export.
            tool = _fake_tool(b)
            tool.write_text(
                "import sys\n"
                "if '--list-devices' in sys.argv: print('panel')\n"
                "if '--print-stack-config' in sys.argv: print("
                + repr(json.dumps(_starter_core_export()))
                + ")",
                encoding="utf-8",
            )
            monkeypatch.setenv("LSH_CORE_TOOL", str(tool))
            result = subprocess.run(  # noqa: S603 - command from our synthetic stack.
                [*shlex.split(command), "--dry-run"], capture_output=True, text=True, check=True
            )
            assert str(b / "core") in result.stdout
            assert "core_panel" in result.stdout

            subprocess.run(  # noqa: S603 - build the test installation only.
                [*shlex.split(stack_command("generate", config))], check=True
            )
            for firmware in (
                "core/.pio/build/core_panel/firmware.hex",
                "bridge/.pio/build/bridge_release/firmware.bin",
            ):
                (b / firmware).parent.mkdir(parents=True)
                (b / firmware).touch()
            monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["platformio"])
            assert cli.main(["status", "--config", "../home B/lsh_stack.toml"]) == 0
            report = capsys.readouterr().out
            hint = report.split("next action:\n- run ")[1].split(" and follow")[0]
            assert "--config" in hint
            assert shlex.split(hint)[-1] == "panel"
            result = subprocess.run(  # noqa: S603 - generated explain hint.
                shlex.split(hint), capture_output=True, text=True, check=True
            )
            assert "panel" in result.stdout


def test_status_checks_ota_verifier_from_render_plan(
    configured_stack: tuple[StackConfig, JsonObject],
) -> None:
    """Optional files must not be reported present when the verifier is missing."""
    original, stack = configured_stack
    path = original.path
    with path.open("a", encoding="utf-8") as file:
        file.write('\n[broker]\nhost = "example.invalid"\n')
    config = replace(load_stack_config(path), core=original.core)
    generated = path.parent / "generated"
    write_output_tree(generated, config, stack)
    verifier = generated / "bridge-verify.py"
    verifier.unlink()
    report = status.inspect_stack_status(config, generated)
    assert report.generated_missing == (verifier,)
    assert "key files present" not in status.render_stack_status(report)


def test_command_menu_is_local_and_parseable(
    configured_stack: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Check that the offline menu uses the configured devices and the real CLI grammar."""
    config, _ = configured_stack
    monkeypatch.setattr(cli, "load_stack_config", lambda _: config)
    monkeypatch.setattr("lsh_stack_config.commands.lsh_stack_command", lambda **_: "lsh-stack")
    capsys.readouterr()
    assert cli.main(["commands"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "lsh-stack core build panel" in lines
    assert [s for s in lines if s.startswith("lsh-stack bridge build")] == [
        "lsh-stack bridge build --profile=release"
    ]
    assert any("panel" in line and "lights" in line for line in lines)
    assert "lsh-stack bridge verify panel" not in lines
    parser = cli._parser()  # noqa: SLF001
    for line in lines:
        if line.startswith("lsh-stack "):
            parser.parse_args(shlex.split(line)[1:])
            if " upload " in line:
                assert "--dry-run" in line


@pytest.mark.parametrize(
    "targets", [[], ["unknown"], ["panel", "--all"], ["panel", "--port", "COM3"], ["panel"]]
)
def test_verify_requires_a_valid_target_and_broker(
    configured_stack: tuple[StackConfig, JsonObject],
    targets: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Fail before any connection when targets or the MQTT settings are missing."""
    assert configured_stack[0].broker is None
    assert cli.main(["bridge", "verify", *targets]) == 2
    assert "lsh-stack error" in capsys.readouterr().err
