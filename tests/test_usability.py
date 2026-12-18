"""First-run and operational regression checks; no real device/broker is contacted."""

from __future__ import annotations

import configparser
import json
import tomllib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from lsh_stack_config import (
    bridge_commands,
    cli,
    cli_runtime,
    operations,
    scaffold,
    status,
    template_updates,
    wizard,
)
from lsh_stack_config.composer import compose_stack
from lsh_stack_config.deploy import render_bridge_ota_config
from lsh_stack_config.errors import StackConfigError
from lsh_stack_config.models import BrokerSettings, JsonObject, StackConfig
from lsh_stack_config.operations import select_bridge_profile
from lsh_stack_config.parser import load_stack_config
from lsh_stack_config.paths import stack_config_path
from lsh_stack_config.render import generated_file_problems, write_output_tree
from lsh_stack_config.render_node_red import node_red_settings, render_node_red_flow
from test_stack_config import _core_export, _fake_tool


def _local_export() -> JsonObject:
    """The starter has no network gestures that need a coordinator rule."""
    export = _core_export()
    export["controllers"]["panel"]["buttons"][0]["networkClicks"] = []
    return export


@pytest.fixture
def installation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[StackConfig, JsonObject]:
    """Create an isolated stack with a mocked controller contract, not live hardware."""
    root = tmp_path / "home"
    scaffold.write_starter(root, mode="bridge")
    config = load_stack_config(root / "lsh_stack.toml")
    devices = config.core.devices
    devices.write_text(devices.read_text() + "\n[devices.lights]\n")
    monkeypatch.setattr("lsh_stack_config.status.core_file_problems", lambda _: [])
    config = replace(config, broker=BrokerSettings(host="localhost"))
    stack = compose_stack(config, _local_export())
    monkeypatch.setattr(cli, "_compose", lambda _path: (config, stack))
    monkeypatch.setattr(operations, "run_core_tool", lambda _core: "")
    monkeypatch.chdir(root)
    return config, stack


def test_root_discovery_and_explicit_config(
    installation: tuple[StackConfig, JsonObject], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Subdirectories select the nearest stack; explicit paths always win."""
    config, _ = installation
    monkeypatch.chdir(config.path.parent / "core/src")
    assert stack_config_path(None) == config.path
    assert stack_config_path(Path("custom.toml")) == Path.cwd() / "custom.toml"
    assert cli.main(["core", "list"]) == 0
    nested = Path.cwd() / "lsh_stack.toml"
    nested.touch()
    assert stack_config_path(None) == nested


@pytest.mark.parametrize("arguments", [[], ["panel", "--all"], ["missing"], ["--all", "missing"]])
@pytest.mark.usefixtures("installation")
def test_ota_requires_valid_explicit_targets(
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
) -> None:
    """Invalid selections must fail before building or contacting a device."""
    monkeypatch.setattr(
        bridge_commands, "run_or_print", lambda *_a, **_kw: pytest.fail("must not build/upload")
    )
    assert cli.main(["ota", *arguments]) == 2


def test_bridge_probe_summary(
    installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fleet verification starts a single helper and propagates its exit code."""
    config, stack = installation
    write_output_tree(config.path.parent / "generated", config, stack)
    run = Mock(return_value=1)
    monkeypatch.setattr(bridge_commands, "run_or_print", run)
    monkeypatch.setattr(bridge_commands.shutil, "which", lambda _: "uv")
    assert cli.main(["bridge", "verify", "--all"]) == 1
    run.assert_called_once()
    assert run.call_args.args[0][-3:] == ["panel", "fleet", "lights"]


def test_ota_preview_and_partial_failure_summary(
    installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A failed target is reported while subsequent targets can still finish."""
    config, _ = installation
    firmware = config.path.parent / "bridge/.pio/build/bridge_release/firmware.bin"
    firmware.parent.mkdir(parents=True)
    firmware.write_bytes(b"test firmware")
    calls = []

    def run(command: list[str], **_kwargs: object) -> int:
        calls.append(command)
        return 5 if "--device-id=lights" in command else 0

    monkeypatch.setattr(bridge_commands, "run_or_print", run)
    monkeypatch.setattr(
        bridge_commands, "required_platformio_invocation", lambda **_kw: ["platformio"]
    )
    assert cli.main(["ota", "--all"]) == 1
    output = capsys.readouterr().out
    assert "OTA targets: panel, lights; profile: release" in output
    assert "panel: OK" in output
    assert "lights: FAILED (5)" in output
    assert len(calls) == 3


def test_ota_dry_run_debug_keeps_family_and_does_not_write(
    installation: tuple[StackConfig, JsonObject], capsys: pytest.CaptureFixture[str]
) -> None:
    """A debug preview preserves LittleFS and leaves generated files unchanged."""
    config, _ = installation
    before = {
        p: p.read_bytes() for p in (config.path.parent / "generated").rglob("*") if p.is_file()
    }
    assert cli.main(["ota", "panel", "--debug", "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "profile: debug (bridge_debug)" in output
    assert "panel: planned" in output
    assert before == {p: p.read_bytes() for p in before}
    assert not (config.path.parent / "generated/bridge-ota.json").exists()


def test_debug_rejects_ambiguous_custom_and_migration_profiles(
    installation: tuple[StackConfig, JsonObject],
) -> None:
    """A custom board must never fall back to another board's debug image."""
    config, _ = installation
    assert select_bridge_profile(config, "release", debug=True).name == "debug"
    candidate = select_bridge_profile(config, "debug", debug=True)
    assert candidate.name == "debug"
    custom = replace(
        config,
        platformio=replace(
            config.platformio,
            bridge_profiles=(
                *config.platformio.bridge_profiles,
                replace(candidate, name="s3", base_env="board_s3_release"),
                replace(candidate, name="usb", base_env="board_s3_debug", ota=False),
            ),
        ),
    )
    assert select_bridge_profile(custom, "s3", debug=True).name == "usb"
    assert select_bridge_profile(custom, "usb", debug=True).ota is False
    assert select_bridge_profile(custom, None, debug=True) == candidate
    ambiguous = replace(
        config,
        platformio=replace(
            config.platformio,
            bridge_profiles=(
                *config.platformio.bridge_profiles,
                replace(candidate, name="another"),
            ),
        ),
    )
    with pytest.raises(StackConfigError, match="safely"):
        select_bridge_profile(ambiguous, None, debug=True)
    with pytest.raises(StackConfigError, match="unknown"):
        select_bridge_profile(config, "nope", debug=False)


@pytest.mark.parametrize(
    "command",
    [
        ["build", "--debug"],
        ["clean"],
        ["upload", "panel", "--port", "/dev/ttyUSB0"],
        ["monitor", "panel", "--port", "/dev/ttyUSB0"],
    ],
)
@pytest.mark.usefixtures("installation")
def test_bridge_dry_run(
    capsys: pytest.CaptureFixture[str],
    command: list[str],
) -> None:
    """Bridge commands resolve ordinary PlatformIO operations without executing them."""
    assert cli.main(["bridge", *command, "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "platformio" in output
    assert ("bridge_debug" if "--debug" in command else "bridge_release") in output
    if command[0] == "monitor":
        assert "device monitor" in output
    if command[0] == "upload":
        assert "--upload-port /dev/ttyUSB0" in output


@pytest.mark.parametrize(
    "command",
    [
        ["upload", "--all", "--port", "/dev/ttyUSB0"],
        ["upload", "panel"],
        ["monitor", "panel", "lights", "--port", "/dev/ttyUSB0"],
        ["build", "--port", "bad"],
        ["diagnose", "panel", "--duration", "0"],
        ["diagnose", "--all", "--debug"],
        ["list", "panel"],
        ["build", "--duration", "10"],
    ],
)
@pytest.mark.usefixtures("installation")
def test_bridge_rejects_unsafe_or_irrelevant_arguments(command: list[str]) -> None:
    """USB target/port selection and action-specific options are enforced."""
    assert cli.main(["bridge", *command, "--dry-run"]) == 2


def test_passive_diagnostics_reuses_installed_tool(
    installation: tuple[StackConfig, JsonObject], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The launcher delegates to the shared script without active-test flags."""
    config, _ = installation
    tool = (
        config.path.parent
        / "bridge/.pio/libdeps/bridge_littlefs/lsh-bridge/tools/mqtt_diagnostics.py"
    )
    tool.parent.mkdir(parents=True)
    (tool.parent.parent / "library.json").write_text('{"name":"lsh-bridge","version":"3.0.0"}')
    tool.touch()
    calls = []
    monkeypatch.setattr(
        operations, "run_or_print", lambda command, **_kw: calls.append(command) or 0
    )
    assert cli.main(["bridge", "diagnose", "panel", "--duration", "4", "--dry-run"]) == 0
    assert str(tool) in calls[0]
    assert calls[0][-4:] == ["--duration", "4", "--", "panel"]
    assert "--burst" not in calls[0]


@pytest.mark.parametrize(
    "name",
    [
        "platformio-core-targets.py",
        "platformio-bridge-targets.py",
        "bridge-ota.py",
        "bridge-ota.json",
        "node-red-flow.json",
    ],
)
def test_doctor_detects_missing_helpers(
    installation: tuple[StackConfig, JsonObject], capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """Every generated executable, OTA config and import flow is required when enabled."""
    config, stack = installation
    directory = config.path.parent / "generated"
    write_output_tree(directory, config, stack)
    assert cli.main(["doctor", "--strict"]) == 0
    (directory / name).unlink()
    assert cli.main(["doctor"]) == 1
    assert name in capsys.readouterr().out


def test_freshness_checks_contents_not_just_existence(
    installation: tuple[StackConfig, JsonObject], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A corrupted helper is stale even when configuration validation succeeds."""
    config, stack = installation
    directory = config.path.parent / "generated"
    config = replace(config, broker=None)
    write_output_tree(directory, config, stack)
    guide = directory / "README.generated.md"
    original = guide.read_text()
    assert "python lsh-stack.pyz status" in original
    assert str(config.path.parent) not in original
    guide.write_text(original.replace("firmware.hex", "bad.hex"))
    assert any(
        "README.generated.md" in p for p in generated_file_problems(directory, config, stack)
    )
    obsolete = directory / "bridge-ota.json"
    obsolete.touch()
    user_file = directory / "notes.txt"
    user_file.write_text("custom")
    assert any("obsolete" in p for p in generated_file_problems(directory, config, stack))
    unchanged = (directory / "lsh-stack-config.json").stat().st_mtime_ns
    changes = write_output_tree(directory, config, stack)
    assert changes == {obsolete: "removed", guide: "modified"}
    assert not obsolete.exists()
    assert user_file.read_text() == "custom"
    assert (directory / "lsh-stack-config.json").stat().st_mtime_ns == unchanged
    (directory / "platformio-core-targets.py").write_text("# corrupted\n", encoding="utf-8")
    assert any("outdated" in p for p in generated_file_problems(directory, config, stack))
    tool = _fake_tool(config.path.parent)
    config = replace(config, core=replace(config.core, tool=tool))
    monkeypatch.setattr(status, "load_core_export", lambda _c: _core_export())
    report = status.render_stack_status(status.inspect_stack_status(config, directory))
    assert "configuration: valid" in report
    assert "generated content: outdated/incomplete" in report
    assert "firmware: not verified" in report
    assert "run " in report
    assert " generate" in report


@pytest.mark.parametrize("codec", ["json", "msgpack"])
def test_node_red_flow_is_disabled_linked_and_secret_free(
    installation: tuple[StackConfig, JsonObject], codec: str
) -> None:
    """All wires resolve and both codecs use a raw-buffer dynamic MQTT subscription."""
    config, _ = installation
    config = replace(config, mqtt=replace(config.mqtt, codec=codec))
    stack = compose_stack(config, _core_export())
    flow = render_node_red_flow(node_red_settings(stack))
    by_id = {node["id"]: node for node in flow}
    assert len(by_id) == len(flow)
    assert by_id["lsh-stack-flow"]["disabled"] is True
    logic = by_id["lsh-stack-logic"]
    assert logic["protocol"] == codec
    assert logic["wires"][3] == ["lsh-stack-in"]
    assert by_id["lsh-stack-in"]["inputs"] == 1
    assert by_id["lsh-stack-in"]["datatype"] == "buffer"
    assert by_id["lsh-stack-in"]["broker"] == by_id["lsh-stack-out"]["broker"] == ""
    assert json.loads(logic["systemConfigJson"]) == stack["coordinator"]["systemConfig"]
    for node in flow:
        for output in node.get("wires", []):
            assert all(target in by_id for target in output)
    assert "password" not in json.dumps(flow)


def test_generated_scripts_preserve_platformio_precedence_and_phases(
    installation: tuple[StackConfig, JsonObject],
) -> None:
    """A lower-priority parent or a post hook cannot supply the needed pre hook."""
    config, stack = installation
    root = config.path.parent
    project = root / "core/platformio.ini"
    pre = "pre:scripts/lsh_core_bootstrap.py"
    project.write_text(
        project.read_text().replace(
            "[common_release]\nextends = common_base",
            f"[early]\nextra_scripts = {pre}\n"
            "[late]\nextra_scripts = post:scripts/lsh_core_bootstrap.py\n"
            "[common_release]\nextends = early, late",
        )
    )
    bridge = root / "bridge/platformio.ini"
    bridge.write_text(
        bridge.read_text().replace("platformio.local*.ini", "platformio.local*.ini\n    board.ini")
    )
    (bridge.parent / "board.ini").write_text(
        "[lsh_bridge_release]\nextra_scripts = pre:board_setup.py\n"
    )
    out = root / "generated"
    write_output_tree(out, config, stack)
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(out / "platformio-core.ini")
    scripts = ini["env:core_panel"]["extra_scripts"].split()
    assert "${common_release.extra_scripts}" in scripts
    assert pre in scripts
    ini.read(out / "platformio-bridge.ini")
    assert ini["env:bridge_release"]["extra_scripts"].split() == [
        "${lsh_bridge_release.extra_scripts}",
        "post:../generated/platformio-bridge-targets.py",
    ]


def test_template_update_backup_and_custom_preservation(
    installation: tuple[StackConfig, JsonObject], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only original files update; backups are exact and reruns are idempotent."""
    config, _ = installation
    root = config.path.parent
    core = root / "core/src/main.cpp"
    bridge = root / "bridge/src/main.cpp"
    before = core.read_text(encoding="utf-8")
    bridge.write_text("// customized\n", encoding="utf-8")
    monkeypatch.setattr(template_updates, "CORE_MAIN_TEMPLATE", before + "// updated template\n")
    assert template_updates.update_templates(config, action="check") == 1
    assert core.read_text(encoding="utf-8") == before
    assert template_updates.update_templates(config, action="apply") == 1
    assert core.read_text(encoding="utf-8") == before + "// updated template\n"
    assert bridge.read_text(encoding="utf-8") == "// customized\n"
    backups = list((root / ".lsh-stack/backups").glob("*/core/src/main.cpp"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == before
    assert template_updates.update_templates(config, action="apply") == 1
    assert list((root / ".lsh-stack/backups").glob("*/core/src/main.cpp")) == backups


def test_interrupted_template_replace_preserves_original(
    installation: tuple[StackConfig, JsonObject], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed replacement leaves a usable original and can be retried."""
    config, _ = installation
    target = config.path.parent / "core/src/main.cpp"
    original_entries = set(target.parent.iterdir())
    target.chmod(0o640)
    original = target.read_bytes()
    desired = "// replacement\n"
    monkeypatch.setattr(template_updates, "CORE_MAIN_TEMPLATE", desired)

    def fail_replace(_source: Path, _destination: Path) -> Path:
        raise OSError("replacement interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail_replace)
        with pytest.raises(OSError, match="replacement interrupted"):
            template_updates.update_templates(config, action="apply")
    assert target.read_bytes() == original
    assert set(target.parent.iterdir()) == original_entries
    assert template_updates.update_templates(config, action="apply") == 0
    assert target.read_text() == desired
    assert target.stat().st_mode & 0o777 == 0o640


def test_template_update_unknown_original_and_symlink_are_not_overwritten(
    installation: tuple[StackConfig, JsonObject], tmp_path: Path
) -> None:
    """Unrecorded custom files and paths escaping through symlinks are protected."""
    config, _ = installation
    (config.path.parent / template_updates.MANIFEST).unlink()
    target = config.path.parent / "core/src/main.cpp"
    target.write_text("// unknown\n", encoding="utf-8")
    assert template_updates.update_templates(config, action="apply") == 1
    assert target.read_text(encoding="utf-8") == "// unknown\n"
    external = tmp_path / "outside.cpp"
    external.write_text("// do not touch\n", encoding="utf-8")
    target.unlink()
    target.symlink_to(external)
    with pytest.raises(StackConfigError, match="symlink"):
        template_updates.update_templates(config, action="apply")
    assert external.read_text(encoding="utf-8") == "// do not touch\n"


def test_vscode_platformio_discovery_without_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Find Core in VSCode's penv even when neither executable is on PATH."""
    executable = tmp_path / "pio/penv/bin/platformio"
    executable.parent.mkdir(parents=True)
    executable.touch(mode=0o755)
    monkeypatch.setenv("PLATFORMIO_CORE_DIR", str(tmp_path / "pio"))
    monkeypatch.setattr(cli_runtime.shutil, "which", lambda _name: None)
    assert cli_runtime.platformio_invocation() == [str(executable)]


def test_preflight_failure_does_not_remove_generated_files(
    installation: tuple[StackConfig, JsonObject], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prerequisites are checked before touching existing generated fragments."""
    config, _ = installation
    fragment = config.path.parent / "generated/platformio-core.ini"
    before = fragment.read_bytes()
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: None)
    assert cli.main(["setup"]) == 1
    assert fragment.read_bytes() == before


def test_core_default_environment_tracks_configured_devices(
    installation: tuple[StackConfig, JsonObject],
) -> None:
    """IDE/default Upload selects one real device; all other build environments still exist."""
    config, stack = installation
    directory = config.path.parent / "generated"
    write_output_tree(directory, config, stack)
    content = (directory / "platformio-core.ini").read_text(encoding="utf-8")
    assert "default_envs = core_panel\n" in content
    assert "[env:core_lights]" in content


def test_tls_paths_do_not_depend_on_current_directory(
    installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OTA and shared diagnostics receive the same absolute TLS paths from any subdirectory."""
    config, _ = installation
    ota = replace(
        config.broker,
        tls_cacert="certs/ca.pem",
        tls_keyfile="/etc/lsh/example-key.pem",
    )
    config = replace(config, broker=ota)
    expected = render_bridge_ota_config(config)
    monkeypatch.chdir(config.path.parent / "core")
    assert render_bridge_ota_config(config) == expected
    assert expected["broker"]["tls_cacert"] == str(config.path.parent / "certs/ca.pem")
    assert expected["broker"]["tls_keyfile"] == "/etc/lsh/example-key.pem"


def test_new_refuses_symlinked_metadata_before_writing(tmp_path: Path) -> None:
    """Existing metadata redirects must not cause a partially created or external project."""
    project, external = tmp_path / "home", tmp_path / "external"
    project.mkdir()
    external.mkdir()
    (project / ".lsh-stack").symlink_to(external, target_is_directory=True)
    assert cli.main(["new", str(project), "--bridge"]) == 2
    assert not (project / "lsh_stack.toml").exists()
    assert not list(external.iterdir())


@pytest.mark.usefixtures("installation")
@pytest.mark.parametrize(
    "arguments",
    [
        ["ota", "--list-devices", "--all"],
        ["ota", "--list-devices", "panel"],
        ["core", "list", "--debug"],
        ["bridge", "list", "--duration", "4"],
    ],
)
def test_listing_rejects_ignored_options(arguments: list[str]) -> None:
    """Listing must not silently swallow options that look like device operations."""
    assert cli.main(arguments) == 2


def test_read_only_template_check_leaves_legacy_metadata_absent(
    installation: tuple[StackConfig, JsonObject],
) -> None:
    """A check never adopts files or creates state for an older installation."""
    config, _ = installation
    manifest = config.path.parent / template_updates.MANIFEST
    manifest.unlink()
    assert template_updates.update_templates(config, action="check") == 0
    assert not manifest.exists()
    assert template_updates.update_templates(config, action="apply") == 0
    assert manifest.exists()


def test_wizard_unicode_strings_and_long_invalid_port(tmp_path: Path) -> None:
    """Write valid TOML even outside the BMP and retry oversized ports."""
    username = "user\U0001f680"
    answers = iter(["", "", "mqtt.test", "9" * 5000, "1883", username])
    path = tmp_path / "lsh_stack.toml"
    text = wizard._network(lambda _: next(answers), [])  # noqa: SLF001 - network step only
    path.write_text(text, encoding="utf-8")
    broker = load_stack_config(path).broker
    assert broker.username == username
    assert broker.password_env == "LSH_OTA_PASSWORD"  # noqa: S105 - variable name


@pytest.fixture
def mixed_installation(
    installation: tuple[StackConfig, JsonObject], monkeypatch: pytest.MonkeyPatch
) -> tuple[StackConfig, JsonObject]:
    """Parse a heterogeneous installation, using the same configuration as real users."""
    original, _ = installation
    original.path.write_text(
        original.path.read_text()
        + """
[[platformio.bridge_profiles]]
name = "littlefs"
extends = "lsh_bridge_release"
default = true
ota = true
[[platformio.bridge_profiles]]
name = "littlefs_debug"
extends = "lsh_bridge_debug"
ota = true
[[platformio.bridge_profiles]]
name = "pico_littlefs"
extends = "lsh_bridge_pico_littlefs"
ota = true

[bridge.devices.panel]
profiles = ["littlefs", "littlefs_debug"]
usb_port = "/dev/test-esp32"

[bridge.devices.lights]
profiles = ["pico_littlefs"]
usb_port = "/dev/test-s3"
"""
    )
    parsed = load_stack_config(original.path)
    config = replace(parsed, broker=original.broker)
    stack = compose_stack(config, _local_export())
    monkeypatch.setattr(cli, "_compose", lambda _path: (config, stack))
    return config, stack


def test_mixed_hardware_generated_targets(
    mixed_installation: tuple[StackConfig, JsonObject],
) -> None:
    """IDE targets never associate a device with the other architecture."""
    config, stack = mixed_installation
    output = config.path.parent / "generated"
    write_output_tree(output, config, stack)
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(output / "platformio-bridge.ini")
    for profile in config.platformio.bridge_profiles:
        name = profile.name
        section = ini[f"env:bridge_{name}"]
        allowed = (
            ["lights"]
            if name == "pico_littlefs"
            else ["panel"]
            if name in {"littlefs", "littlefs_debug"}
            else []
        )
        assert section.get("custom_lsh_stack_ota_devices", "").split() == allowed
    assert "env:bridge_pico_littlefs_usb_lights" in ini
    assert "env:bridge_pico_littlefs_usb_panel" not in ini
    assert "env:bridge_littlefs_usb_lights" not in ini


@pytest.mark.usefixtures("mixed_installation")
def test_mixed_hardware_ota_all_preview(capsys: pytest.CaptureFixture[str]) -> None:
    """Mixed OTA builds separate binaries and selects the correct path for each device."""
    assert cli.main(["ota", "--all", "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "OTA targets: panel; profile: littlefs (bridge_littlefs)" in output
    assert "OTA targets: lights; profile: pico_littlefs (bridge_pico_littlefs)" in output
    assert "--device-id=panel" in output
    assert "build/bridge_littlefs/firmware.bin" in output
    assert "--device-id=lights" in output
    assert "build/bridge_pico_littlefs/firmware.bin" in output


@pytest.mark.parametrize(
    "arguments",
    [
        ["ota", "--all", "--profile", "littlefs"],
        ["ota", "panel", "--profile", "pico_littlefs"],
        ["ota", "lights", "--debug"],
        ["bridge", "upload", "lights", "--profile", "littlefs"],
        ["bridge", "upload", "panel", "--profile", "pico_littlefs"],
    ],
)
@pytest.mark.usefixtures("mixed_installation")
def test_mixed_hardware_rejects_wrong_profile_before_execution(
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
) -> None:
    """A bad member of a batch fails preflight before any build, write or network action."""
    monkeypatch.setattr(cli, "run_or_print", lambda *_a, **_kw: pytest.fail("must not execute"))
    monkeypatch.setattr(
        operations, "run_or_print", lambda *_a, **_kw: pytest.fail("must not execute")
    )
    monkeypatch.setattr(
        cli, "prepare_bridge_files", lambda *_a, **_kw: pytest.fail("must not write")
    )
    monkeypatch.setattr(bridge_commands, "run_or_print", cli.run_or_print)
    monkeypatch.setattr(bridge_commands, "prepare_bridge_files", cli.prepare_bridge_files)
    monkeypatch.setattr(operations, "prepare_bridge_files", cli.prepare_bridge_files)
    assert cli.main(arguments) == 2


@pytest.mark.usefixtures("mixed_installation")
def test_mixed_hardware_usb_profile_default(capsys: pytest.CaptureFixture[str]) -> None:
    """The device hardware default also applies to direct USB upload previews."""
    assert cli.main(["bridge", "upload", "lights", "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "environment bridge_pico_littlefs" in output
    assert "--upload-port /dev/test-s3" in output


@pytest.mark.parametrize("profiles", ["[]", '["littlefs", "littlefs"]', '["typo"]', '"littlefs"'])
def test_invalid_device_profiles_are_rejected(
    installation: tuple[StackConfig, JsonObject], profiles: str
) -> None:
    """Typos and empty or malformed restrictions must not silently enable all profiles."""
    config, _ = installation
    config.path.write_text(
        config.path.read_text() + f"\n[bridge.devices.panel]\nprofiles = {profiles}\n"
    )
    with pytest.raises(StackConfigError):
        compose_stack(load_stack_config(config.path), _core_export())


def test_release_starter_wiring_and_schema_hints(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Match the starter's guidance and editor schemas to its installed releases."""
    root = tmp_path / "installation"
    assert cli.main(["new", str(root), "--bridge"]) == 0
    output = capsys.readouterr().out
    assert "wall_button (A0)" in output
    assert "light (R0)" in output
    assert "setup" in output
    assert tomllib.loads((root / "lsh_stack.toml").read_text())["schema_version"] == 3
    core_ini = (root / "core/platformio.ini").read_text()
    core_baseline = next(
        line.split("@")[1].strip() for line in core_ini.splitlines() if "labodj/lsh-core @" in line
    )
    devices = (root / "core/lsh_devices.toml").read_text()
    assert f"/v{core_baseline}/docs/" in devices.splitlines()[0]
    panel = tomllib.loads(devices)["devices"]["panel"]
    assert panel["buttons"]["wall_button"] == {"id": 1, "pin": "A0", "short": "light"}
    assert panel["actuators"]["light"]["pin"] == "R0"


def test_mixed_profiles_explain_and_setup_build_the_assigned_firmware(
    mixed_installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Build each installed profile once and identify the configured USB port."""
    assert cli.main(["explain", "lights"]) == 0
    output = capsys.readouterr().out
    assert "bridge firmware environment: bridge_pico_littlefs" in output
    assert "PlatformIO Upload on bridge_pico_littlefs_usb_lights" in output
    commands: list[list[str]] = []
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["pio"])
    monkeypatch.setattr(cli, "run_or_print", lambda cmd, **_kw: commands.append(cmd) or 0)
    monkeypatch.setattr(cli.standalone, "prepare_generator", lambda *_: 0)
    generated = []
    monkeypatch.setattr(operations, "run_core_tool", lambda core: generated.append(core) or "")
    assert cli.main(["setup"]) == 2
    assert not commands
    assert "[lsh_bridge_pico_littlefs]" in capsys.readouterr().err
    config, stack = mixed_installation
    monkeypatch.setattr(cli, "load_stack_config", lambda _path: config)
    assert cli.main(["doctor"]) == 1
    assert "platformio.local.ini" in capsys.readouterr().out
    write_output_tree(config.path.parent / "generated", config, stack)
    Path("generated/platformio-bridge.ini").write_text("interrupted write\n")
    Path("bridge/platformio.local.ini").write_text(
        "[lsh_bridge_pico_littlefs]\nbuild_flags = ${lsh_bridge_release.build_flags}\n"
        "extra_scripts = pre:board.py\n"
    )
    assert cli.main(["setup"]) == 0
    assert generated == [config.core]
    assert "Next: follow generated/README.generated.md" in capsys.readouterr().out
    assert (
        "${lsh_bridge_pico_littlefs.extra_scripts}"
        in Path("generated/platformio-bridge.ini").read_text()
    )
    assert cli.main(["doctor", "--strict"]) == 0
    assert [cmd[4:] for cmd in commands] == [
        ["-e", "core_panel", "-e", "core_lights"],
        ["-e", "bridge_littlefs", "-e", "bridge_pico_littlefs"],
    ]


def test_usb_only_profile_is_absent_from_ota_examples_and_plan(
    mixed_installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Only devices with an eligible profile appear in the OTA instructions."""
    config, _ = mixed_installation
    profiles = tuple(
        replace(p, ota=False) if p.name == "littlefs" else p
        for p in config.platformio.bridge_profiles
    )
    config = replace(config, platformio=replace(config.platformio, bridge_profiles=profiles))
    stack = compose_stack(config, _core_export())
    monkeypatch.setattr(cli, "_compose", lambda _: (config, stack))
    output = config.path.parent / "generated"
    write_output_tree(output, config, stack)
    ini = (output / "platformio-bridge.ini").read_text()
    assert "env:bridge_littlefs_usb_panel" in ini
    guide = (output / "README.generated.md").read_text()
    assert "bridge_pico_littlefs/firmware.bin" in guide
    assert "ota --all" not in guide
    assert cli.main(["explain", "panel"]) == 0
    assert "OTA target: not configured" in capsys.readouterr().out
    assert cli.main(["ota", "panel", "--dry-run"]) == 2


def test_hardware_key_and_mqtt_identity_through_build_deploy_and_ota(
    installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Keep firmware selectors, IDE targets and MQTT identifiers consistent."""
    config, _ = installation
    export = _core_export()
    controllers = export["controllers"]
    export["controllers"] = {"electrical": controllers["panel"], "lights": controllers["lights"]}
    source = config.core.devices
    source.write_text(source.read_text().replace("devices.panel", "devices.electrical"))
    stack = compose_stack(config, export)
    monkeypatch.setattr(cli, "_compose", lambda _: (config, stack))
    output = config.path.parent / "generated"
    write_output_tree(output, config, stack)
    ini = (output / "platformio-core.ini").read_text()
    assert "[env:core_electrical]" in ini
    assert "custom_lsh_device = electrical" in ini
    # The controller order determines the default build.
    assert ini.index("[env:core_electrical]") < ini.index("[env:core_lights]")
    assert "default_envs = core_electrical" in ini
    assert "electrical=panel" in (output / "platformio-bridge.ini").read_text()
    assert stack["controllers"]["electrical"]["deviceName"] == "panel"
    assert cli.main(["explain", "ELECTRICAL"]) == 0
    assert "controller environment: core_electrical" in capsys.readouterr().out
    assert cli.main(["explain", "panel"]) == 2
    assert cli.main(["ota", "panel", "--dry-run"]) == 2
    assert cli.main(["ota", "electrical", "--dry-run"]) == 0
    assert "--device-id=panel" in capsys.readouterr().out


def test_ide_ota_actions_address_public_homie_ids(
    installation: tuple[StackConfig, JsonObject],
) -> None:
    """Run the generated IDE actions with an alias and two different MQTT endpoints."""
    config, _ = installation
    export = _core_export()
    controllers = export["controllers"]
    export["controllers"] = {"electrical": controllers["panel"], "lights": controllers["lights"]}
    output = config.path.parent / "generated"
    write_output_tree(output, config, compose_stack(config, export))
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(output / "platformio-bridge.ini")
    profile = ini["env:bridge_release"]
    targets = {}
    commands = []
    env = SimpleNamespace(
        GetProjectOption=profile.get,
        subst=lambda key: {
            "$PIOENV": "bridge_release",
            "$PROJECT_DIR": "bridge",
            "$PYTHONEXE": "python",
            "$BUILD_DIR/${PROGNAME}.bin": "firmware.bin",
        }[key],
        AddCustomTarget=lambda key, _deps, action, **_kw: targets.update({key: action}),
        Execute=lambda cmd: commands.append(cmd) or 0,
    )
    exec(  # noqa: S102 - execute only the generated SCons actions under test.
        (output / "platformio-bridge-targets.py").read_text(),
        {"env": env, "Import": lambda _: None},
    )
    targets["lsh_ota_electrical"]()
    assert commands[-1].endswith("--device-id=panel firmware.bin")
    commands.clear()
    targets["lsh_ota_all"]()
    assert len(commands) == 3
    assert {cmd.split("--device-id=")[1] for cmd in commands[1:]} == {
        "lights firmware.bin",
        "panel firmware.bin",
    }


@pytest.mark.parametrize("name", ["different_name", "Kitchen", "x" * 33])
def test_unprovisionable_homie_name_is_rejected(
    installation: tuple[StackConfig, JsonObject], name: str
) -> None:
    """Fail during composition when the public name cannot be provisioned."""
    config, _ = installation
    export = _core_export()
    export["controllers"]["panel"]["deviceName"] = name
    with pytest.raises(StackConfigError, match=r"devices.panel.name.*Homie device ID"):
        compose_stack(config, export)


@pytest.mark.parametrize("collision", ["profile", "usb", "core"])
def test_rendered_environment_collisions_preserve_last_good_generation(
    mixed_installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    collision: str,
) -> None:
    """Conflicting generated identifiers leave the previous tree intact."""
    original, stack = mixed_installation
    output = original.path.parent / "generated"
    write_output_tree(output, original, stack)
    before = {p: p.read_bytes() for p in output.rglob("*") if p.is_file()}
    export = _core_export()
    if collision == "core":
        export["controllers"]["panel_debug"] = {
            **export["controllers"]["lights"],
            "deviceName": "hall",
        }
    else:
        names = ["test-a", "test_a"] if collision == "profile" else ["pico_littlefs_usb_lights"]
        with original.path.open("a") as stream:
            for name in names:
                stream.write(
                    f'\n[[platformio.bridge_profiles]]\nname = "{name}"\nextends = "common"\n'
                )
    # Exercise the normal CLI preflight and filesystem write order.
    monkeypatch.undo()
    monkeypatch.chdir(original.path.parent)
    monkeypatch.setattr(cli, "load_core_export", lambda _: export)
    assert cli.main(["generate"]) == 2
    assert "generated by both" in capsys.readouterr().err
    assert before == {p: p.read_bytes() for p in output.rglob("*") if p.is_file()}


def test_schema_accepts_the_same_minimal_sections_as_the_parser(tmp_path: Path) -> None:
    """The editor and CLI accept the same omitted sections."""
    path = tmp_path / "lsh_stack.toml"
    path.write_text(
        "schema_version = 3\n"
        '[[platformio.core_profiles]]\nname="release"\nextends="base"\ndefault=true\n'
        '[[platformio.bridge_profiles]]\nname="release"\nextends="base"\ndefault=true\n'
    )
    config = load_stack_config(path)
    assert config.core.devices.name == "lsh_devices.toml"
    schema = json.loads((Path(__file__).parents[1] / "schemas/lsh_stack.schema.json").read_text())
    assert set(schema["required"]) <= tomllib.loads(path.read_text()).keys()
    assert not schema["properties"]["core"].get("required")


def test_option_like_key_and_public_id_are_passed_as_data(
    installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Pass legal leading hyphens to OTA, diagnostics, and generated CLI examples."""
    config, _ = installation
    export = _core_export()
    renamed = export["controllers"].pop("panel")
    renamed["deviceName"] = "--help"
    export["controllers"]["-cabinet"] = renamed
    stack = compose_stack(config, export)
    monkeypatch.setattr(cli, "_compose", lambda _: (config, stack))
    output = config.path.parent / "generated"
    write_output_tree(output, config, stack)
    assert cli.main(["ota", "--dry-run", "--", "-cabinet"]) == 0
    assert "--device-id=--help" in capsys.readouterr().out
    tool = (
        config.path.parent
        / "bridge/.pio/libdeps/bridge_release/lsh-bridge/tools/mqtt_diagnostics.py"
    )
    tool.parent.mkdir(parents=True)
    (tool.parent.parent / "library.json").write_text('{"name":"lsh-bridge","version":"3.0.0"}')
    tool.touch()
    assert cli.main(["bridge", "diagnose", "--dry-run", "--", "-cabinet"]) == 0
    assert "-- --help" in capsys.readouterr().out


@pytest.mark.parametrize("command", ["core", "bridge", "ota"])
@pytest.mark.usefixtures("installation")
def test_device_list_after_option_terminator(command: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep target selection identical across supported Python versions."""
    handler = Mock(return_value=0)
    monkeypatch.setattr(cli, f"_{command}", handler)
    upload = [command] if command == "ota" else [command, "upload"]
    assert cli.main([*upload, "--dry-run", "--", "-cabinet", "--all"]) == 0
    args = handler.call_args.args[0]
    assert args.devices == ["-cabinet", "--all"]
    assert args.dry_run
    assert not args.all_devices

    assert cli.main([*upload, "first", "--dry-run", "second"]) == 0
    assert handler.call_args.args[0].devices == ["first", "second"]
    handler.reset_mock()
    for suffix in (["--unknown", "--", "-cabinet"], ["--a"], ["--al"]):
        with pytest.raises(SystemExit) as exc:
            cli.main([*upload, *suffix])
        assert exc.value.code == 2
    handler.assert_not_called()


@pytest.mark.parametrize("fail_at", ["upload", "probe", None])
def test_verified_ota_stops_before_next_device(
    installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    fail_at: str | None,
) -> None:
    """Verify each successful upload and stop on the first failure."""
    config, _ = installation
    firmware = config.path.parent / "bridge/.pio/build/bridge_release/firmware.bin"
    firmware.parent.mkdir(parents=True)
    firmware.write_bytes(b"firmware")
    calls = []

    def run(command: list[str], **_kwargs: object) -> int:
        kind = "probe" if "--script" in command else "upload" if "--config" in command else "build"
        calls.append(kind)
        return int(kind == fail_at)

    monkeypatch.setattr(bridge_commands, "run_or_print", run)
    monkeypatch.setattr(
        bridge_commands, "required_platformio_invocation", lambda **_kw: ["platformio"]
    )
    assert cli.main(["ota", "--all", "--verify"]) == int(fail_at is not None)
    expected = ["build", "upload", "probe", "upload", "probe"]
    assert calls == (expected[: expected.index(fail_at) + 1] if fail_at else expected)


@pytest.mark.usefixtures("mixed_installation")
def test_verified_ota_failure_stops_later_hardware_profiles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A first-profile failure must not start a build for the second family."""
    run_profile = Mock(return_value=1)
    monkeypatch.setattr(bridge_commands, "_ota_profile", run_profile)
    assert cli.main(["ota", "--all", "--verify-mirror", "--dry-run"]) == 1
    run_profile.assert_called_once()
