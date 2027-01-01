"""First-run and operational regression checks; no real device/broker is contacted."""

from __future__ import annotations

import configparser
import json
import tomllib
from collections.abc import Callable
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
from lsh_stack_config.scaffold_templates import BRIDGE_BASELINE
from test_stack_config import _core_export, _fake_tool, _inspect_export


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
    _inspect_export(monkeypatch, _local_export())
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
    (tool.parent.parent / "library.json").write_text(
        json.dumps({"name": "lsh-bridge", "version": BRIDGE_BASELINE})
    )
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
        "core/generated/platformio-core-targets.py",
        "bridge/generated/platformio-bridge-targets.py",
        "generated/bridge-ota.py",
        "generated/bridge-ota.json",
        "generated/node-red-flow.json",
    ],
)
def test_doctor_detects_missing_helpers(
    installation: tuple[StackConfig, JsonObject],
    capsys: pytest.CaptureFixture[str],
    name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every generated executable, OTA config and import flow is required when enabled."""
    config, stack = installation
    directory = config.path.parent / "generated"
    write_output_tree(directory, config, stack)
    monkeypatch.setattr(cli, "load_stack_config", lambda _: config)
    assert cli.main(["doctor", "--strict"]) == 0
    (config.path.parent / name).unlink()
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
    assert "python3 lsh-stack.pyz status" in original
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
    (config.path.parent / "core/generated/platformio-core-targets.py").write_text(
        "# corrupted\n", encoding="utf-8"
    )
    assert any("outdated" in p for p in generated_file_problems(directory, config, stack))
    tool = _fake_tool(config.path.parent)
    config = replace(config, core=replace(config.core, tool=tool))
    monkeypatch.setattr(status, "load_core_export", lambda _c: _core_export())
    report = status.render_stack_status(status.inspect_stack_status(config, directory))
    assert "Preserved custom script" in report
    assert "platformio-core-targets.py" in report
    assert "firmware: not verified" in report
    assert " generate" not in report.split("next action:")[1]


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
    ini.read(root / "core/generated/platformio-core.ini")
    scripts = ini["env:core_panel"]["extra_scripts"].split()
    assert "${common_release.extra_scripts}" in scripts
    assert pre in scripts
    ini.read(root / "bridge/generated/platformio-bridge.ini")
    assert ini["env:bridge_release"]["extra_scripts"].split() == [
        "${lsh_bridge_release.extra_scripts}",
        "post:generated/platformio-bridge-targets.py",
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
    fragment = config.path.parent / "core/generated/platformio-core.ini"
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
    content = (config.path.parent / "core/generated/platformio-core.ini").read_text(
        encoding="utf-8"
    )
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
    answers = iter(["mqtt.test", "9" * 5000, "1883", username])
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
    ini.read(config.path.parent / "bridge/generated/platformio-bridge.ini")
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
    assert "TOML declarations (unresolved)" in output
    assert "buttons.wall_button: id=1, pin=A0" in output
    assert "light (R0)" in output
    assert "Setup" in output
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
    Path("bridge/generated/platformio-bridge.ini").write_text("interrupted write\n")
    Path("bridge/platformio.local.profile.ini").write_text(
        "[lsh_bridge_pico_littlefs]\nbuild_flags = ${lsh_bridge_release.build_flags}\n"
        "extra_scripts = pre:board.py\n"
    )
    assert cli.main(["setup"]) == 0
    assert generated == [config.core]
    assert "Next: follow generated/README.generated.md" in capsys.readouterr().out
    assert (
        "${lsh_bridge_pico_littlefs.extra_scripts}"
        in Path("bridge/generated/platformio-bridge.ini").read_text()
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
    ini = (config.path.parent / "bridge/generated/platformio-bridge.ini").read_text()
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
    ini = (config.path.parent / "core/generated/platformio-core.ini").read_text()
    assert "[env:core_electrical]" in ini
    assert "custom_lsh_device = electrical" in ini
    # The controller order determines the default build.
    assert ini.index("[env:core_electrical]") < ini.index("[env:core_lights]")
    assert "default_envs = core_electrical" in ini
    assert (
        "electrical=panel"
        in (config.path.parent / "bridge/generated/platformio-bridge.ini").read_text()
    )
    assert stack["controllers"]["electrical"]["deviceName"] == "panel"
    assert cli.main(["explain", "ELECTRICAL"]) == 0
    assert "controller environment: core_electrical" in capsys.readouterr().out
    assert cli.main(["explain", "panel"]) == 2
    assert cli.main(["ota", "panel", "--dry-run"]) == 2
    assert cli.main(["ota", "electrical", "--dry-run"]) == 0
    assert "--device-id=panel" in capsys.readouterr().out


@pytest.fixture
def ide_ota(
    installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[StackConfig, Callable[[], dict], Mock]:
    """Capture SCons target registration and commands without running any subprocess."""
    config, _ = installation
    config.path.write_text(config.path.read_text() + '\n[broker]\nhost = "localhost"\n')
    config.core.devices.write_text('[devices.electrical]\nname = "panel"\n[devices.lights]\n')
    export = _core_export()
    controllers = export["controllers"]
    export["controllers"] = {"electrical": controllers["panel"], "lights": controllers["lights"]}
    output = config.path.parent / "generated"
    write_output_tree(output, config, compose_stack(config, export))
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(config.path.parent / "bridge/generated/platformio-bridge.ini")
    profile = ini["env:bridge_release"]
    project = config.path.parent / "bridge"
    script = (project / "generated/platformio-bridge-targets.py").read_text()
    targets = {}
    runner = Mock(return_value=0)
    monkeypatch.setattr("subprocess.call", runner)
    firmware = project / "my build/firmware.bin"
    firmware.parent.mkdir()
    firmware.write_bytes(b"firmware")
    env = SimpleNamespace(
        GetProjectOption=profile.get,
        GetProjectConfig=lambda: SimpleNamespace(get=lambda *_: ["platformio.local*.ini"]),
        subst=lambda key: {
            "$PIOENV": "bridge_release",
            "$PROJECT_DIR": str(project),
            "$PYTHONEXE": "my python",
            "$BUILD_DIR/${PROGNAME}.bin": str(firmware),
        }[key],
        AddCustomTarget=lambda key, _deps, action, **_kw: targets.update({key: action}),
    )

    def register() -> dict:
        targets.clear()
        exec(script, {"env": env, "Import": lambda _: None})  # noqa: S102 - generated SCons actions
        return targets

    return config, register, runner


def test_ide_ota_actions_address_public_homie_ids(
    ide_ota: tuple[StackConfig, Callable[[], dict], Mock],
) -> None:
    """Run the generated IDE actions with an alias and two different MQTT endpoints."""
    config, register, runner = ide_ota
    project = config.path.parent / "bridge"
    targets = register()
    assert set(targets) == {"lsh_ota_electrical", "lsh_ota_lights", "lsh_ota_all"}
    assert targets["lsh_ota_electrical"]() == 0
    assert runner.call_args.args[0][-2] == "--device-id=panel"
    image = Path(runner.call_args.args[0][-1])
    assert image.name == "firmware.bin"
    assert not image.exists()
    assert runner.call_args.kwargs == {"cwd": project}
    runner.reset_mock()
    assert targets["lsh_ota_all"]() == 0
    commands = [call.args[0] for call in runner.call_args_list]
    assert len(commands) == 3
    assert commands[0] == ["my python", "-m", "platformio", "run", "-e", "bridge_release"]
    assert {cmd[-2] for cmd in commands[1:]} == {"--device-id=lights", "--device-id=panel"}
    assert commands[1][-1] == commands[2][-1] != str(image)
    runner.reset_mock()
    runner.side_effect = [0, 17]
    assert targets["lsh_ota_all"]() == 17
    assert runner.call_count == 2


def test_copied_bridge_hides_ota_without_matching_stack(
    ide_ota: tuple[StackConfig, Callable[[], dict], Mock],
) -> None:
    """A detached copy stays buildable and a previously queued action also refuses to run."""
    config, register, runner = ide_ota
    output = config.path.parent / "generated"
    targets = register()
    queued = targets["lsh_ota_all"]
    for path in [
        config.path,
        output / "bridge-ota.json",
        output / "bridge-ota.py",
        output / "bridge-verify.py",
        output / "lsh-stack-config.json",
    ]:
        hidden = path.rename(path.with_suffix(".offline"))
        register()
        assert not targets
        hidden.rename(path)
    deployment = output / "bridge-ota.json"
    previous = deployment.read_bytes()
    deployment.write_bytes(b"{}")
    register()
    assert not targets
    deployment.write_bytes(previous)
    register()
    assert targets
    export_path = output / "lsh-stack-config.json"
    data = json.loads(export_path.read_text())
    data["controllers"]["electrical"]["deviceName"] = "elsewhere"
    export_path.write_text(json.dumps(data))
    register()
    assert not targets
    with pytest.raises(RuntimeError, match="deployment changed"):
        queued()
    runner.assert_not_called()


def test_ide_ota_checks_the_current_deployment(
    ide_ota: tuple[StackConfig, Callable[[], dict], Mock],
) -> None:
    """Keep edits to local actions independent. Never upload to a stale destination."""
    config, register, runner = ide_ota
    source = config.path.read_text()
    devices = config.core.devices.read_text()
    config.core.devices.write_text(devices + "\n[devices.lights.buttons.desk]\npin = 2\n")
    assert register()
    config.core.devices.write_text(devices.replace('"panel"', '"garage"'))
    assert not register()
    config.core.devices.write_text(devices)
    for changed in (
        source.partition("[broker]")[0],
        source.replace("localhost", "different.invalid"),
        source + "port = 8883\n",
        source.replace("homie/5/", "other/5/"),
        source + '\n[platformio]\nbridge_project = "other"\n',
        source + '\n[[platformio.bridge_profiles]]\nname = "release"\nota = false\n',
        source + '\n[bridge.devices.lights]\nprofiles = ["debug"]\n',
        source.replace("[bridge]", '[bridge]\nselected_devices = ["electrical"]'),
        source + "[broken",
    ):
        config.path.write_text(changed)
        assert not register()
    config.path.write_text(source)
    targets = register()
    assert targets

    def change_during_build(*_args: object, **_kwargs: object) -> int:
        config.path.write_text(source.replace("localhost", "different.invalid"))
        return 0

    runner.side_effect = change_during_build
    with pytest.raises(RuntimeError, match="during the build"):
        targets["lsh_ota_all"]()
    assert runner.call_count == 1


@pytest.mark.parametrize(
    "change",
    [
        "[devices.lights.serial]\nbridge_baud = 115200",
        "[devices.lights.features]\ncodec = 'json'",
        "[timing]\nping_interval = '20s'",
        "[devices.garage]",
        "[devices.lights.buttons.a]\npin = 2\n[devices.lights.buttons.b]\npin = 3",
    ],
)
def test_ide_ota_rejects_stale_profiles(
    ide_ota: tuple[StackConfig, Callable[[], dict], Mock],
    change: str,
) -> None:
    """A changed link, a larger controller or a new target requires regeneration."""
    config, register, runner = ide_ota
    assert register()
    config.core.devices.write_text(config.core.devices.read_text() + "\n" + change + "\n")
    assert not register()
    runner.assert_not_called()


@pytest.mark.parametrize("change", ["image", "ini", "generated", "copy"])
def test_ide_ota_stops_if_build_changes(
    ide_ota: tuple[StackConfig, Callable[[], dict], Mock],
    change: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An IDE batch uses a private image and preserves its first successful result."""
    config, register, runner = ide_ota
    project = config.path.parent / "bridge"
    targets = register()
    sent = []

    def run(command: list[str], **_kwargs: object) -> int:
        if "--config" in command:
            image = Path(command[-1])
            assert image.read_bytes() == b"firmware"
            sent.append(image)
            path = {
                "image": project / "my build/firmware.bin",
                "ini": project / "platformio.local.demo.ini",
                "generated": project / "generated/platformio-bridge.ini",
                "copy": image,
            }[change]
            path.unlink(missing_ok=True)
            path.write_bytes(b"changed!")
        return 0

    runner.side_effect = run
    with pytest.raises(RuntimeError, match="changed"):
        targets["lsh_ota_all"]()
    assert len(sent) == 1
    assert not sent[0].exists()
    assert "panel: OK" in capsys.readouterr().out


@pytest.mark.parametrize("change", ["image", "ini", "generated", "copy", "config"])
def test_ota_binds_the_batch_and_reports_partial_results(
    installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    change: str,
) -> None:
    """A second target cannot receive a replacement binary from a concurrent build."""
    config, _ = installation
    project = config.path.parent / "bridge"
    firmware = project / ".pio/build/bridge_release/firmware.bin"
    firmware.parent.mkdir(parents=True)
    firmware.write_bytes(b"firmware")
    sent = []

    def run(command: list[str], **_kwargs: object) -> int:
        if "--config" in command:
            image = Path(command[-1])
            assert image != firmware
            assert image.read_bytes() == b"firmware"
            sent.append(image)
            path = {
                "image": firmware,
                "ini": project / "platformio.local.demo.ini",
                "generated": project / "generated/platformio-bridge.ini",
                "copy": image,
                "config": config.path,
            }[change]
            path.unlink(missing_ok=True)
            path.write_bytes(b"changed!")
        return 0

    monkeypatch.setattr(bridge_commands, "run_or_print", run)
    monkeypatch.setattr(
        bridge_commands, "required_platformio_invocation", lambda **_kw: ["platformio"]
    )
    assert cli.main(["ota", "--all", "--verify"]) == 2
    captured = capsys.readouterr()
    assert "changed" in captured.err
    assert "panel: " in captured.out
    assert "OK" in captured.out
    assert "lights: not sent" in captured.out
    assert len(sent) == 1
    assert not sent[0].exists()


@pytest.mark.parametrize("option", ["env", "workspace", "ini"])
def test_ota_uses_the_configured_build_directory(
    installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    option: str,
) -> None:
    """A previous .pio artifact cannot stand in for today's build in a custom directory."""
    config, stack = installation
    project = config.path.parent / "bridge"
    stale = project / ".pio/build/bridge_release/firmware.bin"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old")
    override = project / "platformio.local.build.ini"
    if option == "env":
        override.write_text("[platformio]\nbuild_dir = .pio/build\n")
        monkeypatch.setenv("PLATFORMIO_BUILD_DIR", "new path/output")
    elif option == "workspace":
        monkeypatch.setenv("PLATFORMIO_WORKSPACE_DIR", "new path")
    else:
        override.write_text(
            "[platformio]\nworkspace_dir = ${PROJECT_DIR}/new path\n"
            "build_dir = ${platformio.workspace_dir}/output\n"
        )
    directory = "build" if option == "workspace" else "output"
    actual = project / "new path" / directory / "bridge_release/firmware.bin"
    sent = []

    def run(command: list[str], **_kwargs: object) -> int:
        if "--config" in command:
            sent.append(Path(command[-1]).read_bytes())
        else:
            actual.parent.mkdir(parents=True)
            actual.write_bytes(b"just built")
        return 0

    monkeypatch.setattr(bridge_commands, "run_or_print", run)
    monkeypatch.setattr(
        bridge_commands, "required_platformio_invocation", lambda **_kw: ["platformio"]
    )
    assert cli.main(["ota", "panel"]) == 0
    assert sent == [b"just built"]
    assert stale.read_bytes() == b"old"
    assert actual in status.firmware_outputs(config, stack).values()
    assert (
        actual.relative_to(config.path.parent).as_posix()
        in (config.path.parent / "generated/README.generated.md").read_text()
    )


def test_ide_ota_profile_names_follow_the_stack_parser(
    installation: tuple[StackConfig, JsonObject],
) -> None:
    """Whitespaces accepted in assignments do not hide a matching target."""
    original, stack = installation
    path = original.path
    path.write_text(
        path.read_text()
        + '\n[broker]\nhost = "localhost"\n'
        + '[bridge.devices.panel]\nprofiles = [" release "]\n'
    )
    config = load_stack_config(path)
    project = path.parent / "bridge"
    write_output_tree(path.parent / "generated", config, stack)
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(project / "generated/platformio-bridge.ini")
    keys = set()
    env = SimpleNamespace(
        GetProjectOption=ini["env:bridge_release"].get,
        GetProjectConfig=lambda: SimpleNamespace(get=lambda *_: ["platformio.local*.ini"]),
        subst=lambda _: str(project),
        AddCustomTarget=lambda key, *_args, **_kw: keys.add(key),
    )
    script = (project / "generated/platformio-bridge-targets.py").read_text()
    for name in ('" release "', '"release"'):
        keys.clear()
        path.write_text(path.read_text().replace('" release "', name))
        exec(script, {"env": env, "Import": lambda _: None})  # noqa: S102 - generated script
        assert keys == {"lsh_ota_panel", "lsh_ota_lights", "lsh_ota_all"}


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
    (tool.parent.parent / "library.json").write_text(
        json.dumps({"name": "lsh-bridge", "version": BRIDGE_BASELINE})
    )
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


@pytest.mark.parametrize(
    "path", ["lsh_stack.toml", "core/lsh_devices.toml", "generated/bridge-ota.json"]
)
def test_ota_refuses_a_deployment_edited_while_building(
    installation: tuple[StackConfig, JsonObject],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    path: str,
) -> None:
    """A successful build cannot authorize a different deployment."""
    config, _ = installation
    root = config.path.parent

    def build(command: list[str], **_kwargs: object) -> int:
        assert command[:2] == ["platformio", "run"]
        firmware = root / "bridge/.pio/build/bridge_release/firmware.bin"
        firmware.parent.mkdir(parents=True)
        firmware.write_bytes(b"firmware")
        (root / path).write_text("changed")
        return 0

    monkeypatch.setattr(bridge_commands, "run_or_print", build)
    monkeypatch.setattr(
        bridge_commands, "required_platformio_invocation", lambda **_kw: ["platformio"]
    )
    assert cli.main(["ota", "--all"]) == 2
    assert "deployment changed" in capsys.readouterr().err


@pytest.mark.usefixtures("mixed_installation")
def test_verified_ota_failure_stops_later_hardware_profiles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A first-profile failure must not start a build for the second family."""
    run_profile = Mock(return_value=1)
    monkeypatch.setattr(bridge_commands, "_ota_profile", run_profile)
    assert cli.main(["ota", "--all", "--verify-mirror", "--dry-run"]) == 1
    run_profile.assert_called_once()
