"""Verify the boundary between the editable projects and the shared deployment."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from unittest.mock import Mock

import pytest

from lsh_stack_config import cli, scaffold
from lsh_stack_config.scaffold_templates import HOMIE_BASELINE

CORE = Path(__file__).resolve().parents[2] / "lsh-core"
GENERATOR = CORE / "tools/generate_lsh_static_config.py"


def _snapshot(directory: Path) -> dict[Path, tuple[bytes, int]]:
    return {
        path.relative_to(directory): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in directory.rglob("*")
        if path.is_file()
    }


@pytest.fixture
def prepared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An available generator should prepare the entire project even without a build."""
    monkeypatch.setenv("LSH_CORE_TOOL", str(GENERATOR))
    root = tmp_path / "test house"
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.chdir(root)
    return root


def test_prepared_without_build(prepared: Path) -> None:
    """One local copy of each build input and no dependency on the parent launcher."""
    assert (prepared / "core/lsh_devices.lock.toml").is_file()
    assert {p.name for p in (prepared / "generated").iterdir()} == {
        "lsh-stack-config.json",
        "node-red-flow.json",
        "README.generated.md",
    }
    for name in ("core", "bridge"):
        project = prepared / name
        assert not (project / ".pio").exists()
        assert "extra_configs = generated/" in (project / "platformio.ini").read_text()
        ini = (project / f"generated/platformio-{name}.ini").read_text()
        assert "../" not in ini
        if name == "core":
            assert "generated/platformio-core-targets.py" in ini
        else:
            assert "ota_" not in ini
    assert cli.main(["check", "--generated"]) == 0
    before = _snapshot(prepared)
    assert cli.main(["generate"]) == 0
    assert before == _snapshot(prepared)


def test_annotated_covers_core_schema(tmp_path: Path) -> None:
    """Compare every project-level build option against the pinned Core checkout."""
    project = tmp_path / "controller"
    scaffold.write_starter(project, mode="core", annotated=True)
    source = (project / "lsh_devices.toml").read_text()
    schema = json.loads((CORE / "docs/lsh_devices.schema.json").read_text())
    options = tomllib.loads(re.sub(r"^# (\w+ = )", r"\1", source, flags=re.MULTILINE))
    for group in ("controller", "features", "serial", "timing", "generator", "advanced"):
        assert options[group].keys() == schema["properties"][group]["properties"].keys()


def test_annotated_build_equivalence(prepared: Path, tmp_path: Path) -> None:
    """Changing only the amount of explanation must leave all four builds unchanged."""
    other = tmp_path / "profile with notes"
    assert cli.main(["new", str(other), "--bridge", "--annotated"]) == 0
    for directory in ("core/include", "core/generated", "bridge/generated", "generated"):
        files = _snapshot(prepared / directory)
        annotated = _snapshot(other / directory)
        assert files.keys() == annotated.keys()
        assert all(files[path][0] == annotated[path][0] for path in files)
    ini = (other / "bridge/platformio.local.ini").read_text()
    assert f"Homie {HOMIE_BASELINE}." in ini
    assert "HOMIE_RESET erases" in ini
    assert "-D HOMIE_RESET" not in ini
    assert "CONFIG_STATE_REFRESH_TIMEOUT_MS" in (other / "lsh_stack.toml").read_text()
    assert "long_click" in (other / "core/lsh_devices.toml").read_text()
    before = _snapshot(other)
    assert cli.main(["generate", "--config", str(other / "lsh_stack.toml")]) == 0
    assert before == _snapshot(other)


def test_resolved_platformio_profiles(prepared: Path, tmp_path: Path) -> None:
    """Use PlatformIO's own substitution for both release and debug, including a pin edit."""
    pio = shutil.which("platformio")
    if not pio:
        pytest.skip("CI installs PlatformIO for the configuration check")
    other = tmp_path / "annotated"
    assert cli.main(["new", str(other), "--bridge", "--annotated"]) == 0

    def environments(path: Path) -> dict:
        command = [pio, "project", "config", "--json-output"]
        report = subprocess.run(  # noqa: S603 - PlatformIO found above
            command, cwd=path, text=True, capture_output=True, check=True
        )
        return {k: dict(v) for k, v in json.loads(report.stdout) if k.startswith("env:")}

    for component in ("core", "bridge"):
        plain = environments(prepared / component)
        assert len(plain) == 2
        assert plain == environments(other / component)
    local = other / "bridge/platformio.local.ini"
    local.write_text(local.read_text().replace("rx_pin = 16", "rx_pin = 18"))
    changed = environments(other / "bridge")
    for key, options in changed.items():
        assert options["board"] == "esp32-s3-devkitc1-n16r2"
        flags = options["build_flags"]
        assert sum("_RX_PIN=" in flag for flag in flags) == 1
        assert sum("_TX_PIN=" in flag for flag in flags) == 1
        assert flags == [f.replace("RX_PIN=16U", "RX_PIN=18U") for f in plain[key]["build_flags"]]
        assert any("RX_PIN=18U" in flag for flag in flags)


def test_pins_are_local_build_inputs(prepared: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A pin edit requires just the Bridge build. Regeneration must not rewrite anything."""
    for name, firmware in (
        ("core", "core_panel/firmware.hex"),
        ("bridge", "bridge_release/firmware.bin"),
    ):
        path = prepared / name / ".pio/build" / firmware
        path.parent.mkdir(parents=True)
        path.touch()
    hardware = prepared / "bridge/platformio.local.ini"
    hardware.write_text(hardware.read_text().replace("rx_pin = 16", "rx_pin = 18"))
    stamp = path.stat().st_mtime + 1
    os.utime(hardware, (stamp, stamp))
    before = _snapshot(prepared)
    assert cli.main(["generate"]) == 0
    assert cli.main(["check", "--generated"]) == 0
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    report = capsys.readouterr().out
    assert "bridge build" in report
    assert "core build" not in report
    assert "older than configuration" in report
    assert before == _snapshot(prepared)


@pytest.mark.parametrize(
    ("target", "replacement", "message"),
    [
        ("rx_pin = 16", "rx_pin = 17", "different"),
        ("rx_pin = 16", "rx_pin = 09", "rx_pin"),
        ("tx_pin = 17", "tx_pin = 200", "tx_pin"),
        ("tx_pin = 17", "tx_pin = -1", "tx_pin"),
        ("tx_pin = 17", "", "tx_pin"),
        ("board = esp32-s3-devkitc1-n16r2", 'board = "esp32 s3"', "board ID"),
        (
            "[hardware]",
            "[local]\nflags = -DCONFIG_ARDCOM_SERIAL_TX_PIN=22\n[hardware]",
            "duplicate",
        ),
    ],
)
def test_pin_errors(
    prepared: Path,
    capsys: pytest.CaptureFixture[str],
    target: str,
    replacement: str,
    message: str,
) -> None:
    """The launcher checks the INI shape. The firmware checks chip-specific GPIO capability."""
    hardware = prepared / "bridge/platformio.local.ini"
    hardware.write_text(hardware.read_text().replace(target, replacement))
    before = _snapshot(prepared)
    capsys.readouterr()
    assert cli.main(["check", "--generated"]) == 2
    assert message in capsys.readouterr().err
    assert cli.main(["doctor", "--strict"]) == 1
    assert message in capsys.readouterr().out
    assert _snapshot(prepared) == before


def test_modified_target_script_is_never_replaced(prepared: Path) -> None:
    """Even a shared configuration change cannot supersede a hand-edited build task."""
    task = prepared / "core/generated/platformio-core-targets.py"
    task.write_text(task.read_text() + "\n# My local copy\n")
    source = prepared / "lsh_stack.toml"
    source.write_text(source.read_text().replace('codec = "json"', 'codec = "msgpack"'))
    before = _snapshot(prepared)
    assert cli.main(["generate"]) == 2
    assert before == _snapshot(prepared)


def test_core_expansion_establishes_ids_before_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Promote a never-built Core without treating the new export as a lost lock."""
    root = tmp_path / "home"
    scaffold.write_starter(root, mode="core")
    monkeypatch.setenv("LSH_CORE_TOOL", str(GENERATOR))
    monkeypatch.chdir(root)
    assert not (root / "lsh_devices.lock.toml").exists()
    assert cli.main(["bridge", "add"]) == 0
    assert (root / "lsh_devices.lock.toml").is_file()
    assert (root / "bridge/generated/platformio-bridge.ini").is_file()
    assert cli.main(["check", "--generated"]) == 0
    assert cli.main(["core", "build", "--all", "--dry-run"]) == 0


@pytest.mark.parametrize("consent", [False, True])
def test_optional_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, consent: bool
) -> None:
    """A declined generator install leaves real editable files and no pretend network export."""
    root = tmp_path / "new"
    monkeypatch.delenv("LSH_CORE_TOOL", raising=False)
    answers = iter([*([""] * 10), "y", "", "", "", "n", "y", "n", "y" if consent else "n"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(cli, "platformio_invocation", lambda: ["pio"])

    def install(*_args: object) -> int:
        monkeypatch.setenv("LSH_CORE_TOOL", str(GENERATOR))
        return 0

    prepare = Mock(side_effect=install)
    monkeypatch.setattr(cli.standalone, "prepare_generator", prepare)
    assert cli.main(["new", str(root)]) == 0
    assert prepare.call_count == int(consent)
    assert (root / "core/generated/platformio-core.ini").exists()
    assert (root / "bridge/platformio.local.ini").exists()
    assert (root / "bridge/generated/platformio-bridge.ini").exists() is consent
    assert (root / "core/lsh_devices.lock.toml").exists() is consent
    assert (root / "generated/lsh-stack-config.json").exists() is consent
