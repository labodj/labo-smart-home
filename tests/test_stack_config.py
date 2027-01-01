"""Tests for the public LSH stack composer."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from lsh_stack_config import cli, cli_runtime, scaffold
from lsh_stack_config.composer import compose_stack
from lsh_stack_config.core_export import installed_lsh_core_tools
from lsh_stack_config.errors import StackConfigError
from lsh_stack_config.launcher import command_arg
from lsh_stack_config.models import JsonObject
from lsh_stack_config.parser import load_stack_config
from lsh_stack_config.render import write_output_tree
from lsh_stack_config.render_guides import render_generated_readme
from lsh_stack_config.scaffold_templates import (
    BRIDGE_BASELINE,
    CORE_BASELINE,
    CORE_BOOTSTRAP_SCRIPT_TEMPLATE,
    HOMIE_BASELINE,
)


def test_lsh_stack_entrypoint_preserves_error_exit_code(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Zipapp execution must exit non-zero when the CLI rejects input."""
    monkeypatch.setattr(sys, "argv", ["lsh-stack", "new", str(tmp_path / "legacy.toml")])

    with pytest.raises(SystemExit) as exc:
        cli.entrypoint()

    assert exc.value.code == 2


def test_stack_config_generates_end_to_end_node_red_and_bridge_config(tmp_path: Path) -> None:
    """Friendly TOML names become validated coordinator and Node-RED JSON."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [mqtt]
        codec = "json"

        [coordinator]
        click_timeout = "2500ms"

        [[network_clicks]]
        source = "panel.logic_button"
        type = "long"
        actors = [{ device = "lights", actuators = ["ceiling"] }]
        other_actors = ["zigbee_table_lamp"]
        """,
    )

    stack = compose_stack(load_stack_config(config_path), _core_export())
    panel = _device_entry(stack, "panel")
    action = panel["longClickButtons"][0]

    assert stack["coordinator"]["options"]["protocol"] == "json"
    assert stack["schema"] == "lsh-stack-config/v3"
    assert "-DCONFIG_MSG_PACK_ARDUINO" in stack["bridge"]["platformioBuildFlags"]
    assert "-DCONFIG_MSG_PACK_MQTT" not in stack["bridge"]["platformioBuildFlags"]
    assert all("platformioBuildFlags" not in device for device in stack["controllers"].values())
    assert stack["coordinator"]["options"]["clickTimeout"] == 2.5
    assert action == {
        "id": 7,
        "actors": [{"name": "lights", "actuators": [3]}],
        "otherActors": ["zigbee_table_lamp"],
    }
    assert "externalActors" not in stack["nodeRed"]["lshLogic"]
    assert "systemConfigJson" not in stack["nodeRed"]["lshLogic"]


def test_stack_config_writes_platformio_fragments_and_deploy_plan(tmp_path: Path) -> None:
    """Generated PlatformIO files build one wide bridge firmware for the stack."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [platformio]
        core_project = "core"
        bridge_project = "bridge"

        [[platformio.core_profiles]]
        name = "release"
        extends = "core_release"
        default = true

        [[platformio.bridge_profiles]]
        name = "release"
        extends = "bridge_base"
        default = true

        [bridge]

        [broker]
        host = "mqtt.lan"
        username = "homie"
        password_env = "LSH_OTA_PASSWORD"

        [bridge.devices.panel]
        usb_port = "/dev/ttyUSB0"
        """,
    )
    config = load_stack_config(config_path)
    stack = compose_stack(config, _core_export())

    output_dir = tmp_path / "generated"
    write_output_tree(output_dir, config, stack)

    bridge_ini = (tmp_path / "bridge/generated/platformio-bridge.ini").read_text(encoding="utf-8")
    generated_readme = (output_dir / "README.generated.md").read_text(encoding="utf-8")
    core_ini = (tmp_path / "core/generated/platformio-core.ini").read_text()
    assert core_ini.count("core_panel core_lights") == 1
    assert core_ini.count("custom_lsh_stack_core_envs = ${lsh_stack_core.envs_0}") == 2

    assert "[lsh_stack_bridge_wide]" in bridge_ini
    assert "-DCONFIG_MAX_ACTUATORS=1U" in bridge_ini
    assert "[env:bridge_release]" in bridge_ini
    assert "extends = bridge_base" in bridge_ini
    assert "${bridge_base.build_flags}" in bridge_ini
    assert "${lsh_stack_bridge_wide.build_flags}" in bridge_ini
    assert "custom_lsh_stack_ota_dir = ../generated" in bridge_ini
    assert "custom_lsh_stack_source = ../lsh_stack.toml" in bridge_ini
    assert "custom_lsh_stack_ota_devices =" in bridge_ini
    assert "    panel" in bridge_ini
    assert "    lights" in bridge_ini
    assert "[env:bridge_release_usb_panel]" in bridge_ini
    assert "extends = env:bridge_release" in bridge_ini
    assert "upload_port = /dev/ttyUSB0" in bridge_ini
    assert "bridge verify --all" in generated_readme
    assert "LSH_OTA_PASSWORD" not in json.dumps(stack)


def test_output_generation_skips_unchanged_files(tmp_path: Path) -> None:
    """Regenerating identical output should preserve build-input modification times."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [broker]
        host = "mqtt.lan"
        """,
    )
    config = load_stack_config(config_path)
    stack = compose_stack(config, _core_export())
    output_dir = tmp_path / "generated"
    created = write_output_tree(output_dir, config, stack)
    assert set(created.values()) == {"created"}
    original = output_dir / "lsh-stack-config.json"
    original.write_bytes(original.read_bytes().replace(b"\n", b"\r\n"))
    timestamps = {path: path.stat().st_mtime_ns for path in created}
    assert write_output_tree(output_dir, config, stack) == {}
    assert {path: path.stat().st_mtime_ns for path in created} == timestamps
    original.write_text("changed")
    assert write_output_tree(output_dir, config, stack) == {original: "modified"}
    # Removing the broker retires its helpers, while the flow and stack config stay intact.
    local = load_stack_config(_write_stack_config(tmp_path, ""))
    changes = write_output_tree(output_dir, local, compose_stack(local, _core_export()))
    assert changes[output_dir / "bridge-ota.py"] == "removed"
    assert changes[output_dir / "bridge-verify.py"] == "removed"
    assert original not in changes


def test_rendered_commands_quote_paths_with_spaces(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Displayed commands remain executable when a project path contains spaces."""
    project_dir = tmp_path / "stack project"
    project_dir.mkdir()
    config_path = _write_stack_config(
        project_dir,
        """
        [core]
        devices = "lsh_devices.toml"

        [platformio]
        core_project = "core project"
        bridge_project = "bridge project"
        """,
    )
    config = load_stack_config(config_path)
    stack = compose_stack(config, _core_export())
    output_dir = project_dir / "generated"
    write_output_tree(output_dir, config, stack)

    readme = (output_dir / "README.generated.md").read_text(encoding="utf-8")
    assert "core project/.pio/build/core_panel/firmware.hex" in readme
    assert "bridge project/.pio/build/bridge_release/firmware.bin" in readme

    monkeypatch.chdir(tmp_path)
    command = ["platformio", "run", "-d", str(tmp_path / "bridge project")]
    assert cli_runtime.format_command(command) == (
        f"platformio run -d {command_arg('bridge project')}"
    )


def test_stack_config_writes_typed_mqtt_ota_command(tmp_path: Path) -> None:
    """Users can configure broker-specific OTA arguments without shell templates."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [mqtt]
        homie_base_path = "lab/5/"

        [bridge]

        [broker]
        host = "mqtt.lan"
        port = 8883
        username = "lsh"
        password_env = "LSH_OTA_PASSWORD"
        timeout = "180s"
        tls_cacert = "certs/ca.pem"
        tls_insecure = true
        """,
    )
    config = load_stack_config(config_path)
    stack = compose_stack(config, _core_export())

    output_dir = tmp_path / "generated"
    write_output_tree(output_dir, config, stack)

    bridge_ini = (tmp_path / "bridge/generated/platformio-bridge.ini").read_text(encoding="utf-8")
    generated_readme = (output_dir / "README.generated.md").read_text(encoding="utf-8")
    stack_export = json.loads((output_dir / "lsh-stack-config.json").read_text(encoding="utf-8"))
    ota_script = output_dir / "bridge-ota.py"
    ota_config = output_dir / "bridge-ota.json"

    assert "custom_lsh_stack_ota_dir = ../generated" in bridge_ini
    assert "mqtt.lan" not in bridge_ini
    assert "bridge verify --all" in generated_readme
    assert "broker" not in stack_export
    assert "deploy" not in stack_export
    assert ota_script.is_file()
    assert ota_config.is_file()
    updater = tmp_path / "bridge/.pio/libdeps/test/homie-v5/scripts/homie_ota.py"
    updater.parent.mkdir(parents=True)
    updater.write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\nsys.exit(17)\n")
    args = ["--config", str(ota_config), "--device-id=panel", "dummy.bin"]
    command = [sys.executable, str(ota_script), *args]
    # The test updater can only echo its arguments and return a nonzero status.
    missing = subprocess.run(  # noqa: S603
        command, cwd=tmp_path, env={}, input="", capture_output=True, text=True, check=False
    )
    assert missing.returncode == 2
    assert "LSH_OTA_PASSWORD" in missing.stderr
    assert missing.stdout == ""
    forwarded = subprocess.run(  # noqa: S603
        command,
        cwd=tmp_path,
        env={"LSH_OTA_PASSWORD": "fake"},
        input="",
        capture_output=True,
        text=True,
        check=False,
    )
    assert forwarded.returncode == 17, forwarded.stderr
    assert json.loads(forwarded.stdout) == args
    assert "fake" not in forwarded.stdout + forwarded.stderr
    assert json.loads(ota_config.read_text(encoding="utf-8")) == {
        "schema": "homie-ota-config/v1",
        "broker": {
            "host": "mqtt.lan",
            "port": 8883,
            "username": "lsh",
            "password_env": "LSH_OTA_PASSWORD",
            "tls_cacert": str(tmp_path / "certs/ca.pem"),
            "tls_insecure": True,
        },
        "homie": {"base_topic": "lab/5/", "version": "5"},
        "ota": {"timeout": 180},
    }


def test_generated_ota_wrapper_help_is_offline_and_uv_supplies_paho(tmp_path: Path) -> None:
    """Wrapper help is dependency-free and uv supplies Paho when Python cannot."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [broker]
        host = "mqtt.lan"
        """,
    )
    config = load_stack_config(config_path)
    output_dir = tmp_path / "generated"
    write_output_tree(output_dir, config, compose_stack(config, _core_export()))
    ota_script = output_dir / "bridge-ota.py"
    fake_updater = tmp_path / "fake_homie_ota.py"
    fake_updater.write_text("raise SystemExit(99)\n", encoding="utf-8")

    help_result = subprocess.run(  # noqa: S603 - generated tmp_path script under test.
        [sys.executable, str(ota_script), "--updater", str(fake_updater), "--help"],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )
    assert help_result.returncode == 0
    assert "Generated LSH bridge OTA wrapper." in help_result.stdout
    assert "lsh-stack ota DEVICE... (or --all)" in help_result.stdout
    assert "Could not find" not in help_result.stderr

    uv_args = tmp_path / "uv-args.txt"
    fake_uv = tmp_path / "uv"
    fake_uv.write_text('#!/bin/sh\nprintf \'%s\\n\' "$@" > "$UV_ARGS_FILE"\n', encoding="utf-8")
    fake_uv.chmod(0o755)
    uv_result = subprocess.run(  # noqa: S603 - generated tmp_path script under test.
        [
            sys.executable,
            "-S",
            str(ota_script),
            "--updater",
            str(fake_updater),
            "--config",
            str(output_dir / "bridge-ota.json"),
            "--device-id",
            "panel",
            "firmware.bin",
        ],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "UV_ARGS_FILE": str(uv_args)},
    )
    assert uv_result.returncode == 0, uv_result.stderr
    assert uv_args.read_text(encoding="utf-8").splitlines() == [
        "run",
        "--no-project",
        "--with",
        "paho-mqtt>=2.1,<3",
        str(fake_updater),
        "--config",
        str(output_dir / "bridge-ota.json"),
        "--device-id=panel",
        "firmware.bin",
    ]


def test_generated_readme_uses_zipapp_launcher_for_stack_ota(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Generated OTA docs should match the launcher used to run the pyz."""
    archive = tmp_path / "lsh-stack.pyz"
    archive.write_bytes(b"zipapp")
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [bridge]

        [broker]
        host = "mqtt.lan"
        """,
    )
    config = load_stack_config(config_path)
    stack = compose_stack(config, _core_export())
    monkeypatch.setattr(sys, "argv", [str(archive), "generate"])
    monkeypatch.setattr(sys, "executable", "/usr/bin/python3")

    output_dir = tmp_path / "generated"
    write_output_tree(output_dir, config, stack)

    generated_readme = (output_dir / "README.generated.md").read_text(encoding="utf-8")
    assert "python3 lsh-stack.pyz bridge verify --all" in generated_readme
    assert str(archive) not in generated_readme
    assert "lsh-stack ota" not in generated_readme


def test_stack_config_generated_readme_hides_ota_when_no_ota_template(
    tmp_path: Path,
) -> None:
    """The generated guide only documents OTA targets when they really exist."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [platformio]
        core_project = "core"
        bridge_project = "bridge"
        """,
    )
    config = load_stack_config(config_path)
    stack = compose_stack(config, _core_export())

    output_dir = tmp_path / "generated"
    write_output_tree(output_dir, config, stack)

    generated_readme = (output_dir / "README.generated.md").read_text(encoding="utf-8")

    assert "bridge verify" not in generated_readme
    assert "--stack generated/lsh-stack-config.json" in generated_readme
    assert not (output_dir / "bridge-ota.py").exists()


def test_stack_config_writes_bridge_profiles_custom_ota_and_batch_targets(
    tmp_path: Path,
) -> None:
    """PlatformIO IDE users get wide profile envs plus Homie OTA custom targets."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [platformio]
        bridge_project = "bridge"
        bridge_env_prefix = "bridge"

        [[platformio.bridge_profiles]]
        name = "release"
        extends = "stack_bridge_release"

        [[platformio.bridge_profiles]]
        name = "littlefs"
        extends = "stack_bridge_littlefs"
        default = true

        [bridge]

        [broker]
        host = "mqtt.lan"
        username = "homie"
        password_env = "LSH_OTA_PASSWORD"
        """,
    )
    config = load_stack_config(config_path)
    stack = compose_stack(config, _core_export())

    output_dir = tmp_path / "generated"
    write_output_tree(output_dir, config, stack)

    bridge_ini = (tmp_path / "bridge/generated/platformio-bridge.ini").read_text(encoding="utf-8")

    assert "[env:bridge_release]" in bridge_ini
    assert "extends = stack_bridge_release" in bridge_ini
    assert "[env:bridge_littlefs]" in bridge_ini
    assert "extends = stack_bridge_littlefs" in bridge_ini
    assert "[platformio]\ndefault_envs = bridge_littlefs" in bridge_ini
    assert "[env:bridge]\n" not in bridge_ini
    assert "extends = env:bridge_littlefs" not in bridge_ini
    assert bridge_ini.count("custom_lsh_stack_ota_dir = ../generated") == 2
    assert bridge_ini.count("post:generated/platformio-bridge-targets.py") == 2
    assert "custom_lsh_stack_ota_devices =" in bridge_ini


def test_node_red_and_existing_nodes_share_one_configuration(tmp_path: Path) -> None:
    """Check the minimal outputs and the two Node-RED entry points together."""
    config = load_stack_config(_write_stack_config(tmp_path, '[mqtt]\ncodec = "msgpack"'))
    output = tmp_path / "generated"
    stack = compose_stack(config, _core_export())
    write_output_tree(output, config, stack)
    assert {p.name for p in output.iterdir()} == {
        "lsh-stack-config.json",
        "node-red-flow.json",
        "README.generated.md",
        "platformio-core.ini",
        "platformio-core-targets.py",
    }
    assert {p.name for p in (tmp_path / "bridge/generated").iterdir()} == {"platformio-bridge.ini"}
    flow = json.loads((output / "node-red-flow.json").read_text())
    node = next(n for n in flow if n["type"] == "lsh-logic")
    assert node["protocol"] == "msgpack"
    assert json.loads(node["systemConfigJson"]) == stack["coordinator"]["systemConfig"]
    assert stack["nodeRed"]["lshLogic"].items() <= node.items()
    guide = (output / "README.generated.md").read_text(encoding="utf-8")
    assert "Import Stack Config" in guide
    assert "Apply import" in guide


@pytest.mark.parametrize("inherited", [False, True], ids=["add-core-hook", "inherit-core-hook"])
def test_stack_config_preserves_base_scripts_and_adds_core_hook_once(
    tmp_path: Path, *, inherited: bool
) -> None:
    """Append the local hook only when the base project does not already provide it."""
    hook = "pre:../lsh-core/tools/platformio_lsh_static_config.py"
    core_project = tmp_path / "lsh-core-personal"
    core_project.mkdir()
    (core_project / "platformio.ini").write_text(
        f"""
        [common_base]
        extra_scripts =
            {hook if inherited else ""}
            scripts/setup_build_actions.py

        [common_release]
        extends = common_base
        """,
        encoding="utf-8",
    )
    core_tool = tmp_path / "lsh-core" / "tools" / "generate_lsh_static_config.py"
    core_tool.parent.mkdir(parents=True)
    core_tool.write_text("", encoding="utf-8")
    (core_tool.parent / "platformio_lsh_static_config.py").write_text("", encoding="utf-8")
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"
        tool = "lsh-core/tools/generate_lsh_static_config.py"

        [platformio]
        core_project = "lsh-core-personal"

        [[platformio.core_profiles]]
        name = "release"
        extends = "common_release"
        default = true
        """,
    )
    config = load_stack_config(config_path)
    stack = compose_stack(config, _starter_core_export())

    output_dir = tmp_path / "generated"
    write_output_tree(output_dir, config, stack)

    core_ini = (tmp_path / "lsh-core-personal/generated/platformio-core.ini").read_text(
        encoding="utf-8"
    )
    assert "extra_scripts =\n    ${common_release.extra_scripts}\n" in core_ini
    assert (hook in core_ini) is not inherited
    assert "post:generated/platformio-core-targets.py" in core_ini
    assert ".pio/libdeps/core_panel/lsh-core/tools/platformio_lsh_static_config.py" not in core_ini


def test_stack_config_uses_environment_core_tool_for_platformio_script(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The environment override selects one checkout for export and PlatformIO generation."""
    core_project = tmp_path / "core"
    core_project.mkdir()
    (core_project / "platformio.ini").write_text(
        "[platformio]\nextra_configs = generated/platformio-core.ini\n"
        "[common_release]\nframework = arduino\n",
        encoding="utf-8",
    )
    core_tool = tmp_path / "lsh-core" / "tools" / "generate_lsh_static_config.py"
    core_tool.parent.mkdir(parents=True)
    core_tool.write_text("", encoding="utf-8")
    (core_tool.parent / "platformio_lsh_static_config.py").write_text("", encoding="utf-8")
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [platformio]
        core_project = "core"
        """,
    )
    monkeypatch.setenv("LSH_CORE_TOOL", str(core_tool))
    config = load_stack_config(config_path)
    stack = compose_stack(config, _starter_core_export())

    output_dir = tmp_path / "generated"
    write_output_tree(output_dir, config, stack)

    core_ini = (tmp_path / "core/generated/platformio-core.ini").read_text(encoding="utf-8")
    assert "pre:../lsh-core/tools/platformio_lsh_static_config.py" in core_ini
    assert ".pio/libdeps/core_panel/lsh-core/tools/platformio_lsh_static_config.py" not in core_ini


def test_stack_config_uses_core_project_bootstrap_when_available(tmp_path: Path) -> None:
    """Generated environments keep working with release and symlinked libraries."""
    core_project = tmp_path / "core"
    bootstrap = core_project / "scripts" / "lsh_core_bootstrap.py"
    bootstrap.parent.mkdir(parents=True)
    bootstrap.write_text("", encoding="utf-8")
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [platformio]
        core_project = "core"
        """,
    )
    config = load_stack_config(config_path)

    output_dir = tmp_path / "generated"
    write_output_tree(output_dir, config, compose_stack(config, _starter_core_export()))

    core_ini = (tmp_path / "core/generated/platformio-core.ini").read_text(encoding="utf-8")
    assert "extra_scripts =\n    pre:scripts/lsh_core_bootstrap.py" in core_ini
    assert "post:generated/platformio-core-targets.py" in core_ini


def test_stack_config_writes_core_profiles_for_each_device(tmp_path: Path) -> None:
    """Core profiles generate one environment per profile and selected controller."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [platformio]
        core_project = "core"

        [[platformio.core_profiles]]
        name = "release"
        extends = "common_release"
        default = true

        [[platformio.core_profiles]]
        name = "debug"
        extends = "common_debug"
        """,
    )
    config = load_stack_config(config_path)
    stack = compose_stack(config, _core_export())

    output_dir = tmp_path / "generated"
    write_output_tree(output_dir, config, stack)

    core_ini = (tmp_path / "core/generated/platformio-core.ini").read_text(encoding="utf-8")

    assert "[env:core_panel]" in core_ini
    assert "extends = common_release" in core_ini
    assert "[env:core_panel_debug]" in core_ini
    assert "extends = common_debug" in core_ini
    assert "[env:core_lights]" in core_ini
    assert "[env:core_lights_debug]" in core_ini


def test_stack_config_preserves_symlinked_core_config_paths(tmp_path: Path) -> None:
    """Generated paths should match the user's project layout, not resolved symlink targets."""
    core_project = tmp_path / "core"
    core_project.mkdir()
    real_devices = tmp_path / "real" / "lsh_devices.toml"
    real_devices.parent.mkdir()
    real_devices.write_text("schema_version = 3\n", encoding="utf-8")
    try:
        (core_project / "lsh_devices.toml").symlink_to(real_devices)
    except OSError:
        pytest.skip("filesystem does not support symlinks in this test environment")

    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "core/lsh_devices.toml"

        [platformio]
        core_project = "core"
        """,
    )
    config = load_stack_config(config_path)
    stack = compose_stack(config, _starter_core_export())

    output_dir = tmp_path / "generated"
    write_output_tree(output_dir, config, stack)

    core_ini = (tmp_path / "core/generated/platformio-core.ini").read_text(encoding="utf-8")

    assert "custom_lsh_config = lsh_devices.toml" in core_ini
    assert str(real_devices) not in core_ini


def test_stack_config_rejects_duplicate_core_profiles(tmp_path: Path) -> None:
    """Core profile names are env suffixes and must stay unique."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [[platformio.core_profiles]]
        name = "debug"
        extends = "common_debug"

        [[platformio.core_profiles]]
        name = "debug"
        extends = "other_debug"
        """,
    )

    with pytest.raises(StackConfigError, match=r"platformio\.core_profiles\.name\[1\]"):
        load_stack_config(config_path)


def test_stack_config_requires_explicit_platformio_profiles(tmp_path: Path) -> None:
    """Custom profiles must identify a default. Templates already have one."""
    missing_platformio = tmp_path / "missing-platformio.toml"
    missing_platformio.write_text(
        """
        schema_version = 3
        [core]
        devices = "lsh_devices.toml"
        """,
        encoding="utf-8",
    )
    missing_default = tmp_path / "missing-default.toml"
    missing_default.write_text(
        """
        schema_version = 3
        [core]
        devices = "lsh_devices.toml"

        [platformio]

        [[platformio.core_profiles]]
        name = "release"
        extends = "env:release"

        [[platformio.bridge_profiles]]
        name = "release"
        extends = "env:release"
        default = true
        """,
        encoding="utf-8",
    )

    defaults = load_stack_config(missing_platformio)
    assert [p.name for p in defaults.platformio.bridge_profiles] == ["release", "debug"]
    with pytest.raises(StackConfigError, match=r"exactly one platformio\.core_profiles"):
        load_stack_config(missing_default)


def test_stack_config_applies_bridge_define_overrides_without_duplicate_flags(
    tmp_path: Path,
) -> None:
    """Typed bridge defaults replace generated defines before raw flags append."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [mqtt]
        codec = "json"

        [bridge]
        build_flags = ["-Wall"]
        [bridge.defines]
        CONFIG_MAX_ACTUATORS = "8U"
        LSH_DEBUG = true
        """,
    )

    stack = compose_stack(load_stack_config(config_path), _core_export())
    flags = stack["bridge"]["platformioBuildFlags"]

    assert "-DCONFIG_MAX_ACTUATORS=1U" not in flags
    assert flags.count("-DCONFIG_MAX_ACTUATORS=8U") == 1
    assert "-DCONFIG_MSG_PACK_MQTT" not in flags
    assert all("_PIN=" not in flag and "_QOS" not in flag for flag in flags)
    assert not any(flag.startswith("-DCONFIG_MQTT_TOPIC_STATE=") for flag in flags)
    assert "-DLSH_DEBUG" in flags
    assert flags[-1] == "-Wall"


def test_stack_config_rejects_bridge_device_build_override_section(tmp_path: Path) -> None:
    """One wide bridge firmware has only stack-wide bridge build overrides."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [bridge.devices.panel.defines]
        LSH_DEBUG = true
        """,
    )

    with pytest.raises(
        StackConfigError, match=r"bridge\.devices\.panel contains unknown keys: defines"
    ):
        load_stack_config(config_path)


def test_stack_config_rejects_duplicate_selected_devices(tmp_path: Path) -> None:
    """Selected core devices are a set, not an ordered multiset."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"
        selected_devices = ["panel", "panel"]
        """,
    )

    with pytest.raises(StackConfigError, match=r"core\.selected_devices\[1\] duplicates"):
        load_stack_config(config_path)


def test_stack_config_rejects_duplicate_bridge_profile_names(tmp_path: Path) -> None:
    """PlatformIO bridge profile names must map to one generated env."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [[platformio.bridge_profiles]]
        name = "littlefs"
        extends = "base_littlefs"

        [[platformio.bridge_profiles]]
        name = "littlefs"
        extends = "base_debug"
        """,
    )

    with pytest.raises(
        StackConfigError, match=r"platformio\.bridge_profiles\.name\[1\] duplicates"
    ):
        load_stack_config(config_path)


def test_stack_config_rejects_homie_firmware_version_as_stack_option(
    tmp_path: Path,
) -> None:
    """The bridge firmware version is not a normal stack-level user option."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [bridge.defines]
        CONFIG_HOMIE_FIRMWARE_VERSION = '\\"custom\\"'
        """,
    )

    with pytest.raises(StackConfigError, match="CONFIG_HOMIE_FIRMWARE_VERSION"):
        compose_stack(load_stack_config(config_path), _core_export())


def test_lsh_stack_new_creates_personal_project_shape(tmp_path: Path) -> None:
    """A new user gets a buildable Core and an ESP32 project awaiting setup."""
    project = tmp_path / "my-lsh-installation"

    assert cli.main(["new", str(project), "--bridge"]) == 0

    assert (project / "README.md").is_file()
    assert (project / "lsh_stack.toml").is_file()
    assert (project / "core" / "lsh_devices.toml").is_file()
    assert (project / "core" / "platformio.ini").is_file()
    assert (project / "bridge" / "platformio.ini").is_file()
    assert (project / "core/generated").is_dir()
    assert (project / "core" / "src" / "main.cpp").is_file()
    assert (project / "bridge" / "src" / "main.cpp").is_file()
    assert (project / "core" / "scripts" / "lsh_core_bootstrap.py").is_file()
    assert (project / "core/generated/platformio-core.ini").is_file()
    assert not (project / "bridge/generated/platformio-bridge.ini").is_file()

    bootstrap_core = (project / "core/generated/platformio-core.ini").read_text(encoding="utf-8")
    assert "pre:scripts/lsh_core_bootstrap.py" in bootstrap_core
    core_platformio = (project / "core" / "platformio.ini").read_text(encoding="utf-8")
    assert "extra_configs = generated/platformio-core.ini" in core_platformio
    assert "[env:core_panel]" in bootstrap_core
    assert "[env:core_panel]" not in core_platformio
    bridge_platformio = (project / "bridge" / "platformio.ini").read_text(encoding="utf-8")
    assert "extra_configs = generated/platformio-bridge.ini" in bridge_platformio
    assert "[env:" not in bridge_platformio
    config = load_stack_config(project / "lsh_stack.toml")
    assert config.platformio.core_project == project / "core"
    assert config.platformio.bridge_project == project / "bridge"
    assert config.core.devices == project / "core/lsh_devices.toml"
    assert config.node_red.expose_state_context == "global"
    assert config.node_red.expose_config_context == "global"
    profiles = {profile.name for profile in config.platformio.bridge_profiles}
    assert profiles == {"release", "debug"}
    assert not config.network_clicks


def test_lsh_stack_new_reports_existing_files_on_separate_lines(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Existing starter conflicts stay readable when many files already exist."""
    project = tmp_path / "my-lsh-installation"
    assert cli.main(["new", str(project), "--bridge"]) == 0
    capsys.readouterr()

    assert cli.main(["new", str(project), "--bridge"]) == 2

    error = capsys.readouterr().err
    assert "already exists" in error
    assert "--force" not in error


def test_lsh_stack_new_core_creates_standalone_core_project(tmp_path: Path) -> None:
    """Core-only adopters can start without bridge, MQTT or Node-RED files."""
    project = tmp_path / "my-lsh-core"

    assert cli.main(["new", str(project), "--core"]) == 0

    assert (project / "README.md").is_file()
    assert (project / "lsh_devices.toml").is_file()
    assert (project / "platformio.ini").is_file()
    assert (project / "generated/platformio-core.ini").is_file()
    assert (project / "scripts" / "lsh_core_bootstrap.py").is_file()
    assert (project / "src" / "main.cpp").is_file()
    assert not (project / "lsh_stack.toml").exists()
    assert not (project / "bridge").exists()

    platformio_ini = (project / "platformio.ini").read_text(encoding="utf-8")
    assert "extra_configs = generated/platformio-core.ini" in platformio_ini
    assert f"labodj/lsh-core @ {CORE_BASELINE}" in platformio_ini
    readme = (project / "README.md").read_text(encoding="utf-8")
    assert "core list" in readme
    assert "panel" not in readme
    assert "bridge add --dry-run" in readme
    assert "lsh_devices.lock.toml" in readme


def test_core_bootstrap_follows_platformio_symlink_dependency(tmp_path: Path) -> None:
    """The pre-build hook resolves PlatformIO's .pio-link local-library marker."""
    project = tmp_path / "installation" / "core"
    hook = tmp_path / "lsh-core" / "tools" / "platformio_lsh_static_config.py"
    hook.parent.mkdir(parents=True)
    hook.write_text("bootstrap_hook_ran = True\n", encoding="utf-8")
    marker = project / ".pio" / "libdeps" / "core_panel" / "lsh-core.pio-link"
    marker.parent.mkdir(parents=True)
    marker.write_text(
        json.dumps(
            {
                "cwd": str(project),
                "spec": {"uri": "symlink://../../lsh-core"},
            }
        ),
        encoding="utf-8",
    )
    project = project.rename(project.with_name("moved"))
    fake_env = SimpleNamespace(
        subst=lambda value: {"$PROJECT_DIR": str(project), "$PIOENV": "core_panel"}[value],
        GetProjectOption={
            "custom_lsh_config": "lsh_devices.toml",
            "custom_lsh_device": "panel",
        }.__getitem__,
    )
    namespace = {"Import": lambda _name: None, "env": fake_env}

    exec(CORE_BOOTSTRAP_SCRIPT_TEMPLATE, namespace)  # noqa: S102 - generated hook under test.

    assert namespace["bootstrap_hook_ran"] is True


@pytest.mark.parametrize("command", ["--bridge", "--core"])
def test_lsh_stack_new_commands_reject_legacy_toml_targets(
    tmp_path: Path,
    command: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Starter commands only accept project directories, not historical TOML targets."""
    target = tmp_path / "lsh_stack.toml"

    assert cli.main(["new", str(target), command]) == 2

    captured = capsys.readouterr()
    assert "creates a project directory" in captured.err
    assert not target.exists()


def test_lsh_stack_setup_bootstraps_core_and_generates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A fresh project has one simple setup command for the normal first run."""
    project = tmp_path / "fresh-installation"
    assert cli.main(["new", str(project), "--bridge"]) == 0

    commands: list[list[str]] = []

    def simulate_pio(command: list[str], *, dry_run: bool) -> int:
        assert not dry_run
        commands.append(command)
        if command[1:3] == ["pkg", "install"]:
            assert (
                "default_envs = core_panel"
                in (project / "core/generated/platformio-core.ini").read_text()
            )
            tool = (
                project
                / "core/.pio/libdeps/core_panel/lsh-core/tools/generate_lsh_static_config.py"
            )
            tool.parent.mkdir(parents=True)
            (tool.parent.parent / "library.json").write_text(
                json.dumps({"name": "lsh-core", "version": CORE_BASELINE})
            )
            tool.write_text(f"print({json.dumps(_core_export())!r})", encoding="utf-8")
        return 0

    monkeypatch.delenv("LSH_CORE_TOOL", raising=False)
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["platformio"])
    monkeypatch.setattr(cli_runtime, "run_or_print", simulate_pio)
    monkeypatch.setattr(cli, "run_or_print", simulate_pio)
    monkeypatch.chdir(project)

    assert cli.main(["setup"]) == 0

    assert commands == [
        ["platformio", "pkg", "install", "-d", str(project / "core"), "-e", "core_panel"],
        [
            "platformio",
            "run",
            "-d",
            str(project / "core"),
            "-e",
            "core_panel",
            "-e",
            "core_lights",
        ],
        ["platformio", "run", "-d", str(project / "bridge"), "-e", "bridge_release"],
    ]
    assert (project / "generated" / "README.generated.md").is_file()
    output = capsys.readouterr().out
    assert "Installing lsh-core generator" in output
    assert "lsh-core generator installed; no firmware compiled yet." in output
    assert "firmware builds succeeded" in output
    assert "setup complete" in output
    assert "Nothing has been flashed" in output
    assert "firmware.hex" in output
    assert "firmware.bin" in output
    assert " upload panel " not in output
    assert "README.generated.md" in output


def test_setup_next_steps_default_to_bridge_subdirectory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Report the bridge build path and the installation-specific command guide."""
    project = tmp_path / "installation"
    project.mkdir()
    config = load_stack_config(
        _write_stack_config(
            project,
            """
            [core]
            devices = "core/lsh_devices.toml"
            """,
        )
    )
    stack = compose_stack(config, _core_export())
    monkeypatch.chdir(tmp_path)

    cli._print_setup_next_steps(config, stack, project / "generated")  # noqa: SLF001

    output = capsys.readouterr().out
    assert "commands --config installation/lsh_stack.toml" in output
    guide = render_generated_readme(config, stack, project / "generated")
    assert "<platformio-project>" not in guide
    assert "core/.pio/build/" in guide
    assert "bridge/.pio/build/" in guide
    assert "installation/bridge/.pio/build/" in output
    assert "bridge build:" not in output


def test_lsh_stack_setup_without_platformio_prints_actionable_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A missing PlatformIO CLI should provide the installer and exact retry command."""
    archive = tmp_path / "lsh-stack.pyz"
    archive.write_bytes(b"zipapp")
    project = tmp_path / "fresh-installation"
    monkeypatch.setattr(sys, "argv", [str(archive), "setup"])
    monkeypatch.setattr(sys, "executable", "/usr/bin/python3")
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: None)

    assert cli.main(["new", str(project), "--bridge"]) == 0
    capsys.readouterr()
    monkeypatch.chdir(project)

    assert cli.main(["setup"]) == 1

    error = capsys.readouterr().err
    expected_command = f"/usr/bin/python3 {archive.resolve()} setup"
    assert "PlatformIO CLI is required" in error
    assert "https://docs.platformio.org/en/latest/core/installation/" in error
    assert expected_command in error
    assert (project / "core/generated/platformio-core.ini").is_file()


@pytest.mark.parametrize("starter", ["--bridge", "--core"])
def test_setup_does_not_repeat_an_incomplete_install(
    starter: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Report missing files after pkg install without retrying the same download."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LSH_CORE_TOOL", raising=False)
    assert cli.main(["new", "house", starter]) == 0
    monkeypatch.chdir("house")
    calls = []

    def record(command: list[str], **_kwargs: object) -> SimpleNamespace:
        calls.append(command)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["pio"])
    monkeypatch.setattr(subprocess, "run", record)
    assert cli.main(["setup"]) == 2
    assert [cmd[:3] for cmd in calls] == [["pio", "pkg", "install"]]
    captured = capsys.readouterr()
    assert "generator installed" not in captured.out
    assert "lib_deps" in captured.err


def test_lsh_stack_setup_bootstrap_failure_ends_with_recovery_hint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """PlatformIO failures should end with a clear next action, not only raw logs."""
    project = tmp_path / "fresh-installation"
    assert cli.main(["new", str(project), "--bridge"]) == 0
    capsys.readouterr()

    def fake_run(command: list[str], *, dry_run: bool) -> int:
        assert not dry_run
        assert command == [
            "platformio",
            "pkg",
            "install",
            "-d",
            str(project / "core"),
            "-e",
            "core_panel",
        ]
        sys.stdout.write("platformio stdout\n")
        sys.stderr.write("tool failed\n")
        return 1

    monkeypatch.delenv("LSH_CORE_TOOL", raising=False)
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["platformio"])
    monkeypatch.setattr(cli_runtime, "run_or_print", fake_run)
    monkeypatch.chdir(project)

    assert cli.main(["setup"]) == 1

    captured = capsys.readouterr()
    assert "platformio stdout" in captured.out
    assert "tool failed" in captured.err
    assert "lsh-core dependency installation failed" in captured.err
    assert "rerun: python" in captured.err
    assert "setup" in captured.err


def test_lsh_stack_setup_materializes_missing_personal_projects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Existing stack/core TOML files are enough to recreate project shells."""
    stack_project = tmp_path / "lsh-stack-personal"
    core_project = tmp_path / "lsh-core-personal"
    stack_project.mkdir()
    core_project.mkdir()
    (core_project / "lsh_devices.toml").write_text(
        """
        schema_version = 3
        [features]
        etl_profile_override_header = "lsh_etl_profile_override.h"

        [devices.panel]
        name = "panel"
        """,
        encoding="utf-8",
    )
    config_path = stack_project / "lsh_stack.toml"
    config_path.write_text(
        """
        schema_version = 3
        [core]
        devices = "../lsh-core-personal/lsh_devices.toml"
        selected_devices = ["panel"]

        [platformio]
        core_project = "../lsh-core-personal"
        bridge_project = "../lsh-bridge-personal"

        [[platformio.core_profiles]]
        name = "release"
        extends = "common_release"
        default = true

        [[platformio.bridge_profiles]]
        name = "release"
        extends = "lsh_bridge_release"
        default = true
        """,
        encoding="utf-8",
    )
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["pio"])
    monkeypatch.setattr(cli.standalone, "prepare_generator", lambda *_: 0)
    monkeypatch.setattr(cli, "load_core_export", lambda _: _starter_core_export())
    monkeypatch.setattr(cli, "run_or_print", lambda *_a, **_kw: 0)
    monkeypatch.chdir(stack_project)

    assert cli.main(["setup"]) == 0

    assert (core_project / "platformio.ini").is_file()
    assert (core_project / "scripts" / "lsh_core_bootstrap.py").is_file()
    assert (core_project / "src" / "main.cpp").is_file()
    assert (core_project / "include" / "lsh_etl_profile_override.h").is_file()
    bridge_ini = (tmp_path / "lsh-bridge-personal" / "platformio.ini").read_text(encoding="utf-8")
    assert "/download/61.04.00/platform-espressif32.zip" in bridge_ini
    assert "ESP32Async/AsyncTCP @ 3.6.1" in bridge_ini
    assert f"labodj/homie-v5 @ {HOMIE_BASELINE}" in bridge_ini
    assert f"labodj/lsh-bridge @ {BRIDGE_BASELINE}" in bridge_ini
    assert (tmp_path / "lsh-bridge-personal" / "src" / "main.cpp").is_file()
    generated_readme = (stack_project / "generated" / "README.generated.md").read_text(
        encoding="utf-8"
    )
    assert "`../lsh-core-personal/lsh_devices.toml`" in generated_readme
    output = capsys.readouterr().out
    assert "created project files:" in output


def test_lsh_stack_setup_materializes_missing_etl_header_for_existing_core_project(
    tmp_path: Path,
) -> None:
    """Changing core TOML features should still create the optional ETL header."""
    core_project = tmp_path / "core"
    core_project.mkdir()
    (core_project / "platformio.ini").write_text(
        "[platformio]\nextra_configs = generated/platformio-core.ini\n", encoding="utf-8"
    )
    devices_path = core_project / "lsh_devices.toml"
    devices_path.write_text(
        """
        schema_version = 3
        [features]
        etl_profile_override_header = "lsh_etl_profile_override.h"
        """,
        encoding="utf-8",
    )
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "core/lsh_devices.toml"

        [platformio]
        core_project = "core"
        """,
    )

    written = scaffold.ensure_project_scaffolds(load_stack_config(config_path))

    header = core_project / "include" / "lsh_etl_profile_override.h"
    assert header in written
    assert header.is_file()


def _prepare_ota_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "bridge").mkdir()
    (tmp_path / "lsh_devices.toml").write_text(
        'schema_version = 3\npreset = "controllino-maxi/fast-msgpack"\n'
        "[devices.panel]\n[devices.lights]\n"
    )
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [platformio]
        bridge_project = "bridge"

        [broker]
        host = "mqtt.lan"
        username = "homie"
        password_env = "LSH_OTA_PASSWORD"
        """,
    )
    config = load_stack_config(config_path)
    stack = compose_stack(config, _core_export())
    monkeypatch.setattr(cli, "_compose", lambda _path: (config, stack))
    monkeypatch.chdir(tmp_path)


def test_lsh_stack_ota_builds_and_updates_selected_devices(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The public stack CLI can OTA one bridge subset without shell-specific env setup."""
    _prepare_ota_project(tmp_path, monkeypatch)
    output_dir = tmp_path / "generated"

    run_commands: list[list[str]] = []

    def fake_run(
        command: list[str],
        *,
        check: bool = False,
        env: dict[str, str] | None = None,
        capture_output: bool = False,
        text: bool = False,
    ) -> SimpleNamespace:
        assert not check
        assert not capture_output
        assert not text
        assert env is None
        run_commands.append(command)
        if command[:2] == ["platformio", "run"]:
            firmware = tmp_path / "bridge" / ".pio" / "build" / "bridge_release" / "firmware.bin"
            firmware.parent.mkdir(parents=True)
            firmware.write_bytes(b"firmware")
        else:
            assert Path(command[-1]).read_bytes() == b"firmware"
        return SimpleNamespace(returncode=0)

    monkeypatch.setenv("LSH_OTA_PASSWORD", "secret")
    monkeypatch.setattr("lsh_stack_config.operations.run_core_tool", lambda _core: "")
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["platformio"])
    monkeypatch.setattr("lsh_stack_config.cli_runtime.subprocess.run", fake_run)

    assert cli.main(["ota", "panel", "lights"]) == 0

    firmware = Path(run_commands[1][-1])
    assert firmware.name == "firmware.bin"
    assert not firmware.exists()
    assert run_commands == [
        ["platformio", "run", "-d", str(tmp_path / "bridge"), "-e", "bridge_release"],
        [
            sys.executable,
            str(output_dir / "bridge-ota.py"),
            "--config",
            str(output_dir / "bridge-ota.json"),
            "--device-id=panel",
            str(firmware),
        ],
        [
            sys.executable,
            str(output_dir / "bridge-ota.py"),
            "--config",
            str(output_dir / "bridge-ota.json"),
            "--device-id=lights",
            str(firmware),
        ],
    ]
    output = capsys.readouterr().out
    assert "platformio run" in output
    assert "bridge-ota.py" in output
    assert "OTA summary:\n- panel: OK (updated or already current)\n- lights: OK" in output


def test_lsh_stack_ota_checks_password_before_building(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing OTA secrets fail before an expensive bridge firmware build starts."""
    _prepare_ota_project(tmp_path, monkeypatch)
    run_commands: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: object) -> SimpleNamespace:
        run_commands.append(command)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("lsh_stack_config.operations.run_core_tool", lambda _core: "")
    monkeypatch.delenv("LSH_OTA_PASSWORD", raising=False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["platformio"])
    monkeypatch.setattr("lsh_stack_config.cli_runtime.subprocess.run", fake_run)

    assert cli.main(["ota", "panel"]) == 2
    assert "LSH_OTA_PASSWORD is not set" in capsys.readouterr().err
    assert run_commands == []


def test_lsh_stack_ota_dry_run_does_not_require_platformio(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Users can inspect OTA commands before installing PlatformIO."""
    _prepare_ota_project(tmp_path, monkeypatch)

    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: None)

    assert cli.main(["ota", "panel", "--dry-run"]) == 0

    output = capsys.readouterr().out
    assert "running: platformio run" in output
    assert "OTA summary:\n- panel: planned\n" in output
    assert "bridge-ota.py" in output
    assert str(tmp_path) not in output


def test_lsh_stack_new_supports_documented_first_use_without_sibling_repos(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fresh project can be parsed before any generated file regeneration."""
    platformio = shutil.which("platformio")
    if platformio is None:
        pytest.skip("PlatformIO is required for the first-use bootstrap smoke test.")

    project = tmp_path / "fresh-installation"
    assert cli.main(["new", str(project), "--bridge"]) == 0

    core_config = subprocess.run(  # noqa: S603 - executable comes from shutil.which in test env.
        [platformio, "project", "config"],
        cwd=project / "core",
        check=False,
        capture_output=True,
        text=True,
    )
    assert core_config.returncode == 0, core_config.stderr + core_config.stdout
    assert "env:core_panel" in core_config.stdout
    assert "ProjectEnvsNotAvailableError" not in core_config.stderr

    core_tool = project / "core" / ".pio" / "libdeps" / "core_panel" / "lsh-core" / "tools"
    core_tool.mkdir(parents=True)
    (core_tool.parent / "library.json").write_text(
        json.dumps({"name": "lsh-core", "version": CORE_BASELINE})
    )
    (core_tool / "generate_lsh_static_config.py").write_text(
        "import json\nprint(" + repr(json.dumps(_starter_core_export())) + ")\n",
        encoding="utf-8",
    )

    monkeypatch.chdir(project)
    assert cli.main(["generate"]) == 0

    bridge_config = subprocess.run(  # noqa: S603 - executable comes from shutil.which in test env.
        [platformio, "project", "config"],
        cwd=project / "bridge",
        check=False,
        capture_output=True,
        text=True,
    )
    assert bridge_config.returncode == 0, bridge_config.stderr + bridge_config.stdout
    assert "env:bridge_release" in bridge_config.stdout
    assert "env:bridge\n" not in bridge_config.stdout
    assert "ProjectEnvsNotAvailableError" not in bridge_config.stderr

    generated_core = (project / "core/generated/platformio-core.ini").read_text(encoding="utf-8")
    assert "extra_scripts =\n    pre:scripts/lsh_core_bootstrap.py" in generated_core
    assert "post:generated/platformio-core-targets.py" in generated_core
    assert "custom_lsh_config = lsh_devices.toml" in generated_core
    generated_bridge = (project / "bridge/generated/platformio-bridge.ini").read_text(
        encoding="utf-8"
    )
    assert "[env:bridge_debug]" in generated_bridge


def test_lsh_stack_explain_reports_one_device(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The explain command shows the generated firmware and runtime contract."""
    _local_controllers(tmp_path, monkeypatch)
    config_path = _write_stack_config(tmp_path, "[core]\ndevices = 'lsh_devices.toml'\n")
    config = load_stack_config(config_path)
    stack = compose_stack(config, _core_export())

    monkeypatch.setattr(cli, "_compose", lambda _path: (config, stack))

    assert cli.main(["explain", "panel", "--config", str(config_path)]) == 0
    capsys.readouterr()

    monkeypatch.chdir(tmp_path)
    assert cli.main(["explain", "panel", "--verbose"]) == 0

    output = capsys.readouterr().out
    assert "controller TOML: lsh_devices.toml" in output
    assert "controller environment: core_panel" in output
    assert "bridge firmware environment: bridge" in output
    assert "bridge OTA target: not configured" in output
    assert "coordinator systemConfig entry" in output


def _inspect_export(monkeypatch: pytest.MonkeyPatch, export: JsonObject) -> None:
    """Provide an isolated generator for tests of the surrounding project layout."""
    monkeypatch.setattr(
        "lsh_stack_config.status.core_tool_candidate", lambda *_: (Path(__file__), "test")
    )
    monkeypatch.setattr("lsh_stack_config.status.load_core_export", lambda _: export)
    monkeypatch.setattr("lsh_stack_config.status.core_file_problems", lambda _: [])
    monkeypatch.setattr(cli, "core_diagnostics", lambda _: ("", False))


def test_lsh_stack_doctor_does_not_warn_for_separate_platformio_projects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A stack-only repo should not be told to create a local PlatformIO project."""
    (tmp_path / "lsh_devices.toml").write_text(
        "schema_version = 3\n[devices.panel]\n[devices.lights]\n"
    )
    (tmp_path / "lsh-core-personal").mkdir()
    (tmp_path / "lsh-core-personal" / "platformio.ini").write_text(
        """
        [platformio]
        extra_configs = generated/platformio-core.ini
        [common_release]
        [common_debug]
        """,
        encoding="utf-8",
    )
    (tmp_path / "lsh-bridge-personal").mkdir()
    (tmp_path / "lsh-bridge-personal" / "platformio.ini").write_text(
        """
        [platformio]
        extra_configs = generated/platformio-bridge.ini
        [lsh_bridge_release]
        [lsh_bridge_debug]
        """,
        encoding="utf-8",
    )
    (tmp_path / "overrides").mkdir()

    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [platformio]
        core_project = "lsh-core-personal"
        bridge_project = "lsh-bridge-personal"
        """,
    )
    config = load_stack_config(config_path)
    export = _core_export()
    export["controllers"]["panel"]["buttons"][0]["networkClicks"] = []
    stack = compose_stack(config, export)
    write_output_tree(tmp_path / "generated", config, stack)

    _inspect_export(monkeypatch, export)
    monkeypatch.chdir(tmp_path)

    assert cli.main(["doctor"]) == 0

    output = capsys.readouterr().out
    assert "warnings:" not in output
    assert "No stack configuration problems found." in output
    assert "LSH stack composer" not in output


def test_lsh_stack_doctor_warns_when_platformio_does_not_include_generated_fragment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Doctor catches scaffold drift without mutating user-owned PlatformIO files."""
    _inspect_export(monkeypatch, _starter_core_export())
    project = tmp_path / "install"
    assert cli.main(["new", str(project), "--bridge"]) == 0
    with (project / "lsh_stack.toml").open("a") as file:
        file.write(
            '\n[[platformio.core_profiles]]\nname = "release"\n'
            'extends = "common_release"\ndefault = true\n'
        )
    (project / "core" / "platformio.ini").write_text(
        "[platformio]\n[common_release]\n", encoding="utf-8"
    )

    config = load_stack_config(project / "lsh_stack.toml")
    stack = compose_stack(config, _starter_core_export())
    write_output_tree(project / "generated", config, stack)
    assert cli.main(["doctor", "--config", str(project / "lsh_stack.toml")]) == 0

    output = capsys.readouterr().out
    assert "warnings:" in output
    assert "core platformio.ini should include `generated/platformio-core.ini`" in output

    assert cli.main(["doctor", "--strict", "--config", str(project / "lsh_stack.toml")]) == 1


def test_lsh_stack_doctor_uses_project_relative_missing_file_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Doctor output should stay readable from the project root."""
    _inspect_export(monkeypatch, _starter_core_export())
    project = tmp_path / "install"
    assert cli.main(["new", str(project), "--bridge"]) == 0
    capsys.readouterr()
    (project / "core/generated/platformio-core.ini").unlink()

    monkeypatch.chdir(project)

    assert cli.main(["doctor"]) == 1

    output = capsys.readouterr().out
    assert "missing or unreadable core/generated/platformio-core.ini" in output
    assert "missing or unreadable bridge/generated/platformio-bridge.ini" in output
    assert "check --generated" in output
    assert " generate" in output
    assert "node-red-flow.json" not in output
    assert str(tmp_path) not in output


@pytest.mark.parametrize(
    ("rule", "problem"),
    [
        ('actors = [{device = "lights", actuators = "all"}]', "type is required"),
        ('type = "long"\nactors = [{device = "lights"}]', "actuators is required"),
        ('type = "long"\nactors = [{device = "lights", actuators = []}]', "must not be empty"),
        (
            'type = "long"\nactors = [{device = "lights", actuators = [1], allActuators = true}]',
            "unknown keys",
        ),
        (
            'type = "long"\nactors = [{device = "lights", actuators = [1]}, '
            '{device = "LIGHTS", actuators = "all"}]',
            "duplicates",
        ),
    ],
)
def test_explicit_actor_selection(tmp_path: Path, rule: str, problem: str) -> None:
    """Require the gesture and a non-empty, unambiguous set of targets."""
    path = _write_stack_config(
        tmp_path, '[[network_clicks]]\nsource = "panel.logic_button"\n' + rule
    )
    with pytest.raises(StackConfigError, match=problem):
        load_stack_config(path)


@pytest.mark.parametrize(
    "setting",
    [
        '[broker]\nhost = "localhost"\ntimeout = 1',
        '[broker]\nhost = "localhost"\ntimeout = "1500ms"',
        "[coordinator]\nclick_timeout = 2",
        '[coordinator]\nclick_timeout = "1.5s"',
        '[coordinator]\nclick_timeout = "250 ms"',
        '[coordinator]\nclick_timeout = "9007199254740991ms"',
        '[bridge]\nmsgpack_frame_idle_timeout = "0ms"',
        "[bridge]\nbootstrap_request_interval = 500",
        '[bridge]\nbootstrap_request_interval = "2147483648ms"',
        '[bridge]\nmsgpack_frame_idle_timeout = "4294967295ms"',
        "[bridge]\nmax_rx_bytes_per_loop = 65536",
        '[bridge]\nbootstrap_request_interval = "1s"\n[bridge.defines]\n'
        "CONFIG_BOOTSTRAP_REQUEST_INTERVAL_MS = 500",
        '[bridge]\nbuild_flags = ["-D", "CONFIG_ARDCOM_SERIAL_MSGPACK_FRAME_IDLE_TIMEOUT_MS=1"]',
        """[bridge]\nbuild_flags = ["-D 'CONFIG_BOOTSTRAP_REQUEST_INTERVAL_MS=1'"]""",
        """[bridge]\nbuild_flags = ["'-UCONFIG_MSG_PACK_ARDUINO'"]""",
    ],
)
def test_stack_units_and_bridge_settings(tmp_path: Path, setting: str) -> None:
    """Reject ambiguous durations and duplicate definitions before rendering."""
    with pytest.raises(StackConfigError):
        compose_stack(load_stack_config(_write_stack_config(tmp_path, setting)), _core_export())


def test_exact_time_units_and_explicit_all(tmp_path: Path) -> None:
    """Keep sub-second precision in JSON and honor explicit fleet selections."""
    source = _write_stack_config(
        tmp_path,
        '[broker]\nhost = "localhost"\ntimeout = "1h"\n'
        '[coordinator]\nclick_timeout = "1500ms"\n'
        'initial_state_timeout = "2101127055ms"\nping_timeout = "46356092ms"\n'
        '[[network_clicks]]\nsource="panel.logic_button"\ntype="long"\n'
        'actors=[{device="lights", actuators="all"}]\n',
    )
    config = load_stack_config(source)
    assert config.broker.timeout == 3600
    stack = compose_stack(config, _core_export())
    assert stack["coordinator"]["options"]["clickTimeout"] == 1.5
    assert stack["coordinator"]["options"]["initialStateTimeout"] == 2_101_127.055
    assert _device_entry(stack, "panel")["longClickButtons"][0]["actors"] == [
        {"name": "lights", "actuators": "all"}
    ]


@pytest.mark.parametrize("key", ["lights", "lights.desk", "lights.desk.state"])
def test_external_state_survives_context_exports(tmp_path: Path, key: str) -> None:
    """Reserve each configured external actor's branch only in its own store."""
    settings = f"""
        [coordinator]
        other_devices_prefix = "lights"
        [node_red]
        expose_state_key = "{key}"
    """
    click = """
        [[network_clicks]]
        source = "panel.logic_button"
        type = "long"
        other_actors = ["desk"]
    """
    with pytest.raises(StackConfigError, match=r"global\.lights\.desk"):
        load_stack_config(_write_stack_config(tmp_path, settings + click))
    for valid in (
        settings,
        settings + 'other_actors_context = "flow"\n' + click,
        settings.replace(f'expose_state_key = "{key}"', 'expose_state_key = "lights.desk_lamp"')
        + click,
    ):
        load_stack_config(_write_stack_config(tmp_path, valid))


def test_stack_config_rejects_clicks_not_declared_as_network_clicks(tmp_path: Path) -> None:
    """The stack cannot invent coordinator actions for local-only firmware clicks."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [[network_clicks]]
        source = "panel.local_only"
        type = "long"
        actors = [{ device = "lights", actuators = "all" }]
        """,
    )

    with pytest.raises(StackConfigError, match="not declared as network=true"):
        compose_stack(load_stack_config(config_path), _core_export())


def test_stack_config_rejects_unknown_actuator_names(tmp_path: Path) -> None:
    """Actor targets are checked against the controller contract before output."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [[network_clicks]]
        source = "panel.logic_button"
        type = "long"
        actors = [{ device = "lights", actuators = ["missing"] }]
        """,
    )

    with pytest.raises(StackConfigError, match="unknown actuator 'missing'"):
        compose_stack(load_stack_config(config_path), _core_export())


def test_stack_config_rejects_duplicate_network_click_entries(tmp_path: Path) -> None:
    """Duplicate click bindings fail at the TOML boundary instead of overriding later."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [[network_clicks]]
        source = "panel.logic_button"
        type = "long"
        actors = [{ device = "lights", actuators = ["ceiling"] }]

        [[network_clicks]]
        source = "panel.logic_button"
        type = "long"
        other_actors = ["zigbee_table_lamp"]
        """,
    )

    with pytest.raises(StackConfigError, match=r"network_clicks\[1\] duplicates"):
        load_stack_config(config_path)


def test_stack_config_rejects_duplicate_network_click_targets(tmp_path: Path) -> None:
    """The stack config must not silently deduplicate actor or external targets."""
    duplicate_actor_config = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [[network_clicks]]
        source = "panel.logic_button"
        type = "long"
        actors = [
          { device = "lights", actuators = ["ceiling"] },
          { device = "lights", actuators = "all" },
        ]
        """,
    )
    with pytest.raises(
        StackConfigError, match=r"network_clicks\[0\]\.actors\.device\[1\] duplicates"
    ):
        load_stack_config(duplicate_actor_config)

    duplicate_other_config = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [[network_clicks]]
        source = "panel.logic_button"
        type = "long"
        other_actors = ["zigbee_table_lamp", "zigbee_table_lamp"]
        """,
    )
    with pytest.raises(
        StackConfigError, match=r"network_clicks\[0\]\.other_actors\[1\] duplicates"
    ):
        load_stack_config(duplicate_other_config)

    duplicate_actuator_config = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [[network_clicks]]
        source = "panel.logic_button"
        type = "long"
        actors = [{ device = "lights", actuators = ["ceiling", "ceiling"] }]
        """,
    )
    with pytest.raises(
        StackConfigError, match=r"network_clicks\[0\]\.actors\.actuators\[1\] duplicates"
    ):
        load_stack_config(duplicate_actuator_config)


def test_stack_config_rejects_duplicate_resolved_actor_actuator_ids(tmp_path: Path) -> None:
    """A name and numeric id pointing to the same actuator are still a duplicate target."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [[network_clicks]]
        source = "panel.logic_button"
        type = "long"
        actors = [{ device = "lights", actuators = ["ceiling", 3] }]
        """,
    )

    with pytest.raises(StackConfigError, match="duplicate actuator target 3 on device lights"):
        compose_stack(load_stack_config(config_path), _core_export())


def test_stack_config_rejects_unsupported_transport_mode(tmp_path: Path) -> None:
    """Only transport modes implemented by the composer are accepted."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"

        [transport]
        mode = "ethernet"
        """,
    )

    with pytest.raises(StackConfigError, match=r"unknown keys: transport"):
        load_stack_config(config_path)


def _local_controllers(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (root / "lsh_devices.toml").write_text(
        "schema_version = 3\n[devices.panel]\n[devices.lights]\n"
    )
    monkeypatch.setattr("lsh_stack_config.core_export.core_tool_candidate", lambda *_: (None, ""))


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["build", "--all"], ["-e", "core_panel", "-e", "core_lights"]),
        (["build", "panel", "panel", "--profile", "debug"], ["-e", "core_panel_debug"]),
        (["clean", "lights"], ["-e", "core_lights", "-t", "clean"]),
        (
            ["upload", "panel", "--port", "/dev/usb test"],
            ["-e", "core_panel", "-t", "upload", "--upload-port", "/dev/usb test"],
        ),
    ],
)
def test_core_commands_use_shared_plan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    expected: list[str],
) -> None:
    """Build/clean/upload preserve device order, profiles and argv-safe port paths."""
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"
        [platformio]
        core_project = "core project"
        [[platformio.core_profiles]]
        name = "release"
        extends = "common_release"
        default = true
        [[platformio.core_profiles]]
        name = "debug"
        extends = "common_debug"
    """,
    )
    _local_controllers(tmp_path, monkeypatch)
    commands = []
    monkeypatch.setattr(
        cli_runtime, "platformio_invocation", lambda: [sys.executable, "-m", "platformio"]
    )

    def run(command: list[str], *, check: bool, env: object) -> SimpleNamespace:
        assert not check
        assert env is None
        commands.append(command)
        return SimpleNamespace(returncode=7)

    monkeypatch.setattr(cli_runtime.subprocess, "run", run)
    assert cli.main(["core", *arguments, "--config", str(config_path)]) == 7
    assert commands == [
        [sys.executable, "-m", "platformio", "run", "-d", str(tmp_path / "core project"), *expected]
    ]
    assert (tmp_path / "core project/generated/platformio-core.ini").is_file()
    assert not (tmp_path / "generated/deploy-plan.json").exists()


@pytest.mark.parametrize(
    "arguments",
    [
        ["build"],
        ["upload", "--all"],
        ["upload", "panel", "lights"],
        ["build", "absent"],
        ["build", "panel", "--all"],
        ["build", "panel", "--profile", "absent"],
        ["clean", "panel", "--port", "any"],
        ["list", "panel"],
    ],
)
def test_core_selection_errors_have_no_side_effects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
) -> None:
    """Unsafe or ambiguous selections are rejected before writes or PlatformIO calls."""
    config_path = _write_stack_config(tmp_path, '[core]\ndevices = "lsh_devices.toml"\n')
    _local_controllers(tmp_path, monkeypatch)
    monkeypatch.setattr(
        cli_runtime, "platformio_invocation", lambda: pytest.fail("unexpected probe")
    )
    assert cli.main(["core", *arguments, "--config", str(config_path)]) == 2
    assert not (tmp_path / "generated").exists()


@pytest.mark.parametrize(
    "command",
    [
        ["core", "build", "--all", "--dry-run"],
        ["core", "list"],
        ["ota", "panel", "--profile", "debug", "--dry-run"],
    ],
)
def test_inspection_does_not_write_or_probe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: list[str],
) -> None:
    """Dry runs and listing work without generated files, credentials or PlatformIO."""
    _local_controllers(tmp_path, monkeypatch)
    config_path = _write_stack_config(
        tmp_path,
        """
        [core]
        devices = "lsh_devices.toml"
        [platformio]
        bridge_project = "bridge"
        [[platformio.bridge_profiles]]
        name = "release"
        extends = "common_release"
        default = true
        [[platformio.bridge_profiles]]
        name = "debug"
        extends = "common_debug"
        [broker]
        host = "localhost"
        username = "test-user"
        password_env = "UNSET_TEST_PASSWORD"
    """,
    )
    config = load_stack_config(config_path)
    monkeypatch.setattr(
        cli, "_compose", lambda _path: (config, compose_stack(config, _core_export()))
    )
    monkeypatch.setattr(
        cli_runtime, "platformio_invocation", lambda: pytest.fail("unexpected probe")
    )
    monkeypatch.setattr(
        cli.bridge_commands,
        "subprocess_env_with_ota_password",
        lambda *_a, **_k: pytest.fail("unexpected prompt"),
    )
    assert cli.main([*command, "--config", str(config_path)]) == 0
    assert not (tmp_path / "generated").exists()
    if command[0] == "ota":
        assert "bridge_debug/firmware.bin" in capsys.readouterr().out


def test_explicit_project_link_selects_its_own_generator(tmp_path: Path) -> None:
    """Use only the generator selected by the hand-written project."""
    project = tmp_path / "project"
    project.mkdir()
    tool = tmp_path / "local/tools/generate_lsh_static_config.py"
    tool.parent.mkdir(parents=True)
    tool.touch()
    (project / "platformio.ini").write_text("[env]\nlib_deps = lsh-core=symlink://../local\n")
    assert installed_lsh_core_tools(project) == (tool,)


def _write_stack_config(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "lsh_stack.toml"
    path.write_text("schema_version = 3\n" + content, encoding="utf-8")
    return path


def _fake_tool(root: Path) -> Path:
    tool = root / "tools/generate_lsh_static_config.py"
    tool.parent.mkdir()
    tool.touch()
    (root / "library.json").write_text(json.dumps({"name": "lsh-core", "version": CORE_BASELINE}))
    return tool


def _device_entry(stack: dict[str, object], name: str) -> dict[str, object]:
    devices = stack["coordinator"]["systemConfig"]["devices"]
    return next(device for device in devices if device["name"] == name)


def _controller(name: str, button: str, relay: str) -> JsonObject:
    return {
        "deviceName": name,
        "actuators": [{"name": relay, "id": 3 if relay == "ceiling" else 1}] if relay else [],
        "buttons": [
            {
                "name": button,
                "id": 7 if button == "logic_button" else 1,
                "networkClicks": ["long"] if button == "logic_button" else [],
            }
        ]
        if button
        else [],
        "indicators": [],
        "serial": {
            "codec": "msgpack",
            "baud": 250000,
            "pingIntervalMs": 10000,
            "connectionTimeoutMs": 10200,
        },
    }


def _core_export() -> JsonObject:
    return {
        "schema": "lsh-core-config/v2",
        "controllers": {
            "panel": _controller("panel", "logic_button", ""),
            "lights": _controller("lights", "", "ceiling"),
        },
        "wire": {"major": 3, "deviceDetails": 1, "actuatorsState": 2, "ping": 5},
    }


def _starter_core_export() -> JsonObject:
    return {
        **_core_export(),
        "controllers": {"panel": _controller("panel", "wall_button", "light")},
    }


def test_deployment_keeps_each_controller_once_and_does_not_mutate_input(tmp_path: Path) -> None:
    """Keep deployment settings separate from local controllers."""
    config = load_stack_config(_write_stack_config(tmp_path, ""))
    original = _core_export()
    result = compose_stack(config, original)
    assert original == _core_export()
    assert result["bridge"]["serial"]["codec"] == "msgpack"
    assert result["coordinator"]["options"]["protocol"] == "json"
    assert json.dumps(result).count('"platformioBuildFlags"') == 1
    assert "devices" not in result["bridge"]
    assert all("serial" not in item for item in result["controllers"].values())
    with pytest.raises(StackConfigError, match="Unsupported Core export"):
        compose_stack(config, result)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("baud", 0),
        ("timeoutMs", 0),
        ("frameIdleTimeoutMs", 256),
        ("pingIntervalMs", 10200),
        ("maxRxBytesPerLoop", -1),
        ("bootRetryMs", False),
        ("codec", "cbor"),
    ],
)
def test_incompatible_contract(tmp_path: Path, field: str, value: object) -> None:
    """Reject invalid controller facts before creating a shared firmware."""
    config = load_stack_config(_write_stack_config(tmp_path, ""))
    compact = _core_export()
    compact["controllers"]["panel"]["serial"][field] = value
    with pytest.raises(StackConfigError, match="serial"):
        compose_stack(config, compact)


@pytest.mark.parametrize(
    ("field", "different"),
    [("baud", 115200), ("codec", "json"), ("pingIntervalMs", 9800), ("connectionTimeoutMs", 10500)],
)
def test_one_firmware_requires_compatible_links(
    tmp_path: Path, field: str, different: int | str
) -> None:
    """Serial settings must match even when MQTT uses a different codec."""
    config = load_stack_config(_write_stack_config(tmp_path, ""))
    compact = _core_export()
    compact["controllers"]["lights"]["serial"][field] = different
    with pytest.raises(StackConfigError, match="shared Bridge firmware"):
        compose_stack(config, compact)
    with pytest.raises(StackConfigError, match="Unsupported Core export"):
        compose_stack(config, {"schema": "future"})


@pytest.mark.parametrize("problem", ["duplicate", "missing"])
def test_export_requires_one_identity_per_controller(tmp_path: Path, problem: str) -> None:
    """Every network controller needs one distinct Homie name."""
    config = load_stack_config(_write_stack_config(tmp_path, ""))
    export = _core_export()
    export["controllers"]["lights"]["deviceName"] = "panel" if problem == "duplicate" else ""
    with pytest.raises(StackConfigError, match=r"controller|Homie"):
        compose_stack(config, export)


@pytest.mark.parametrize(("size", "limit"), [(128, ""), (160, "EMC_MAX_TOPIC_LENGTH = 160")])
def test_bridge_rx_topic_fits_exactly(tmp_path: Path, size: int, limit: str) -> None:
    """Check incoming MQTT topics against the final client buffer, including overrides."""
    settings = f'[mqtt]\nservice_topic = "{"b" * size}"\n[bridge.defines]\n{limit}'
    stack = compose_stack(
        load_stack_config(_write_stack_config(tmp_path, settings)), _core_export()
    )
    assert len(stack["coordinator"]["options"]["serviceTopic"]) == size
