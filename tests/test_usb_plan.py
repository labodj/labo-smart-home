"""Per-device USB plans require an identified port; profile uploads remain manual."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lsh_stack_config import cli
from lsh_stack_config.composer import compose_stack
from lsh_stack_config.parser import load_stack_config
from lsh_stack_config.render import write_output_tree
from lsh_stack_config.scaffold import write_starter
from test_stack_config import _core_export


@pytest.mark.parametrize("placeholder", ["{}", "{other}", "{device.name}", "{device!r}", "{"])
def test_invalid_usb_port_template_is_reported_at_parse_time(
    tmp_path: Path, placeholder: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """A malformed template has the same useful diagnostic for check and generate."""
    root = tmp_path / "stack"
    write_starter(root, force=False)
    path = root / "lsh_stack.toml"
    template = "/dev/bridge-" + placeholder
    path.write_text(
        path.read_text().replace(
            "[deploy.bridge]", f'[deploy.bridge]\nusb_port_template = "{template}"'
        )
    )
    for command in ("check", "generate"):
        assert cli.main([command, "--config", str(path)]) == 2
        error = capsys.readouterr().err
        assert "deploy.bridge.usb_port_template" in error
        assert repr(template) in error
        assert "{device}" in error


@pytest.mark.parametrize("template", [False, True])
def test_usb_target_uses_only_an_explicit_or_templated_port(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    template: bool,
) -> None:
    """An unconfigured target cannot silently upload to an auto-detected board."""
    root = tmp_path / "stack"
    write_starter(root, force=False)
    path = root / "lsh_stack.toml"
    source = path.read_text().replace('default_method = "usb"', 'default_method = "ota"')
    if template:
        source = source.replace(
            "[deploy.bridge]", '[deploy.bridge]\nusb_port_template = "/dev/{device}"'
        )
    source += """
[[platformio.bridge_profiles]]
name = "usb-only"
extends = "lsh_bridge_littlefs"
ota = false
[deploy.bridge.devices.panel]
profiles = ["usb-only"]
[deploy.bridge.devices.lights]
profiles = ["usb-only"]
usb_port = "/dev/by-id/lights"
[deploy.bridge.ota]
broker_host = "localhost"
"""
    path.write_text(source)
    config = load_stack_config(path)
    stack = compose_stack(config, _core_export())
    monkeypatch.chdir(root)
    monkeypatch.setattr(cli, "_compose", lambda _path: (config, stack))
    output = root / "generated"
    write_output_tree(output, config, stack)
    plan = json.loads((output / "deploy-plan.json").read_text())
    profile = plan["bridgeFirmware"]["profiles"]["usb-only"]
    assert profile["usbUploadCommand"][-4:] == ["-e", "bridge_usb_only", "-t", "upload"]
    panel = plan["bridge"]["panel"]
    assert panel["defaultMethod"] == "usb"
    assert panel["otaCommand"] is None
    assert cli.main(["explain", "panel"]) == 0
    explanation = capsys.readouterr().out
    assert plan["bridge"]["lights"]["usbPort"] == "/dev/by-id/lights"
    assert plan["bridge"]["lights"]["defaultUploadCommand"][-4:] == [
        "-e",
        "bridge_usb_only_usb_lights",
        "-t",
        "upload",
    ]
    if template:
        assert panel["usbPort"] == "/dev/panel"
        assert panel["defaultUploadCommand"] == panel["usbUploadCommand"]
        assert panel["defaultUploadCommand"][-4:] == [
            "-e",
            "bridge_usb_only_usb_panel",
            "-t",
            "upload",
        ]
        assert "PlatformIO Upload on bridge_usb_only_usb_panel" in explanation
    else:
        assert profile["usbTargets"]["panel"] == {"env": None, "uploadPort": None, "command": None}
        assert panel["usbPort"] is panel["usbUploadEnv"] is panel["usbUploadCommand"] is None
        assert panel["defaultUploadCommand"] is None
        assert "--port" in explanation
        assert "--port" in (output / "README.generated.md").read_text()
        assert cli.main(["bridge", "upload", "panel", "--dry-run"]) == 2
        assert cli.main(["bridge", "upload", "panel", "--port", "/dev/manual", "--dry-run"]) == 0
        assert "--upload-port /dev/manual" in capsys.readouterr().out
