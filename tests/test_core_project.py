"""Exercise standalone projects and in-place expansion through the public CLI."""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path

import pytest

from lsh_stack_config import cli, cli_runtime
from lsh_stack_config.core_inputs import BUILD_NOTE, build_note, wiring_hashes
from lsh_stack_config.platformio_utils import CORE_INI, target_script

TOOL = Path(__file__).resolve().parents[2] / "lsh-core/tools/generate_lsh_static_config.py"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Start with two local controllers using the same inputs on different boards."""
    monkeypatch.delenv("LSH_CORE_TOOL", raising=False)
    answers = iter(
        [
            "",
            "kitchen",
            "y",
            "hall",
            "",
            "light",
            "R0",
            "",
            "lamp",
            "R1",
            "",
            "wall",
            "A0",
            "",
            "",
            "entrance",
            "A0",
            "",
            "",
            "",
            "",
            "",
            "",
            "n",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    root = tmp_path / "my home"
    assert cli.main(["new", str(root)]) == 0
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    monkeypatch.chdir(root)
    return root


def _snapshot(path: Path) -> dict[Path, tuple[bytes, int]]:
    return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in path.rglob("*") if p.is_file()}


def test_one_bridge_two_local_controllers(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Network membership never filters local build targets or reallocates IDs."""
    devices = home / "lsh_devices.toml"
    devices.write_text(devices.read_text().replace('name = "hall"', 'name = "Hall_only"'))
    assert cli.main(["generate"]) == 0
    lock = home / "lsh_devices.lock.toml"
    ids = lock.read_bytes()
    before = _snapshot(home)
    assert cli.main(["bridge", "add", "missing"]) == 2
    assert cli.main(["bridge", "add", "kitchen", "--dry-run"]) == 0
    assert _snapshot(home) == before
    assert cli.main(["bridge", "add", "kitchen"]) == 0
    assert cli.main(["generate"]) == 0
    output = home / "generated"
    ini = (output / "platformio-core.ini").read_text()
    assert "[env:core_hall]" in ini
    assert "[env:core_kitchen]" in ini
    assert json.loads((output / "lsh-stack-config.json").read_text())["coordinator"][
        "systemConfig"
    ]["devices"] == [{"name": "kitchen"}]
    assert "Hall_only" not in (output / "node-red-flow.json").read_text()
    capsys.readouterr()
    assert cli.main(["core", "build", "--all", "--dry-run"]) == 0
    assert "-e core_kitchen -e core_hall" in capsys.readouterr().out
    assert cli.main(["bridge", "verify", "hall", "--dry-run"]) == 2
    assert cli.main(["explain", "hall"]) == 0
    local = capsys.readouterr().out
    assert "entrance" in local
    assert "lamp" in local
    assert "MQTT topics" not in local
    source = home / "lsh_stack.toml"
    source.write_text(source.read_text() + "\n# My notes\n")
    before = _snapshot(home)
    assert cli.main(["bridge", "add", "kitchen"]) == 0
    assert cli.main(["bridge", "add", "hall"]) == 2
    assert before == _snapshot(home)
    devices.write_text(devices.read_text().replace("Hall_only", "hall"))
    assert cli.main(["bridge", "add", "hall"]) == 0
    assert source.read_text().endswith("# My notes\n")
    assert cli.main(["generate"]) == 0
    assert (
        len(
            json.loads((output / "lsh-stack-config.json").read_text())["coordinator"][
                "systemConfig"
            ]["devices"]
        )
        == 2
    )
    assert lock.read_bytes() == ids


def test_only_network_controllers_need_matching_serial_flags(home: Path) -> None:
    """A selected Bridge must agree with the Core serial settings."""
    source = home / "lsh_devices.toml"
    original = source.read_text()
    raw = '\nbuild_flags = ["-D", "CONFIG_COM_SERIAL_BAUD=115200"]\n'
    source.write_text(original + "\n[advanced]" + raw)
    before = _snapshot(home)
    assert cli.main(["generate"]) == 2
    assert cli.main(["bridge", "add", "kitchen"]) == 2
    assert _snapshot(home) == before
    source.write_text(original + "\n[devices.hall.serial]\nbridge_baud = 115200\n")
    assert cli.main(["bridge", "add", "kitchen"]) == 0
    assert cli.main(["generate"]) == 0
    before = _snapshot(home)
    assert cli.main(["bridge", "add", "KITCHEN"]) == 0
    assert cli.main(["bridge", "add", "hall"]) == 2
    assert _snapshot(home) == before
    source.write_text(original + "\n[serial]\nbridge_baud = 115200\n")
    assert cli.main(["bridge", "add", "hall"]) == 0
    assert cli.main(["generate"]) == 0
    flags = home / "bridge/generated/platformio-bridge.ini"
    assert "CONFIG_ARDCOM_SERIAL_BAUD=115200U" in flags.read_text()


def test_only_local_keys_select_network_devices(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The Homie name of the sender is also the local key of the recipient."""
    devices = home / "lsh_devices.toml"
    devices.write_text(
        devices.read_text()
        .replace("devices.kitchen", "devices.Quadro")
        .replace("devices.hall", "devices.Cucina")
        .replace('name = "kitchen"', 'name = "cucina"')
        .replace('name = "hall"', 'name = "piano1"')
        .replace(
            'short = "light"', 'short = "light"\nlong = { network = true, fallback = "do_nothing" }'
        )
        + '\n[devices."floor.side"]\nname = "others"\n'
        + '[devices."floor.side".buttons.spare]\npin = "A4"\n'
        + 'super_long = { network = true, fallback = "do_nothing" }\n'
    )
    assert cli.main(["generate"]) == 0
    assert cli.main(["bridge", "add", "quadro", "CUCINA", "floor.side"]) == 0
    source = home / "lsh_stack.toml"
    source.write_text(
        source.read_text()
        + '\n[bridge.devices.CUCINA]\nusb_port = "COM4"\n'
        + '[broker]\nhost = "localhost"\ntimeout = "3000ms"\n'
        + '[[network_clicks]]\nsource = "Quadro.wall"\ntype = "long"\n'
        + 'actors = [{ device = "CUCINA", actuators = ["lamp"] }]\n'
        + '[[network_clicks]]\nsource = "floor.side.spare"\ntype = "super_long"\n'
        + 'other_actors = ["external"]\n'
    )
    assert cli.main(["generate"]) == 0
    output = home / "generated"
    stack = json.loads((output / "lsh-stack-config.json").read_text())
    entries = {item["name"]: item for item in stack["coordinator"]["systemConfig"]["devices"]}
    assert entries["cucina"]["longClickButtons"] == [
        {"id": 1, "actors": [{"name": "piano1", "actuators": [1]}]}
    ]
    assert entries["piano1"] == {"name": "piano1"}
    assert entries["others"]["superLongClickButtons"] == [{"id": 1, "otherActors": ["external"]}]
    before = _snapshot(home)
    capsys.readouterr()
    assert cli.main(["explain", "Quadro"]) == 0
    report = capsys.readouterr().out
    assert "Homie Device ID: cucina" in report
    assert "wall.long -> cucina (Homie piano1).lamp" in report
    assert cli.main(["explain", "cucina"]) == 0
    report = capsys.readouterr().out
    assert "Homie Device ID: piano1" in report
    assert "wall.long" not in report
    assert cli.main(["bridge", "upload", "Cucina", "--dry-run"]) == 0
    assert "COM4" in capsys.readouterr().out
    assert cli.main(["ota", "cucina", "--dry-run"]) == 0
    preview = capsys.readouterr().out
    assert "cucina (Homie piano1)" in preview
    assert "--device-id=piano1" in preview
    for command in (
        ["explain"],
        ["core", "build", "--dry-run"],
        ["ota", "--dry-run"],
        ["bridge", "upload", "--dry-run"],
    ):
        assert cli.main([*command, "piano1"]) == 2
    assert _snapshot(home) == before


def test_independent_serial_receivers(
    home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Receiver limits and boot retries are local on both sides of the link."""
    devices = home / "lsh_devices.toml"
    devices.write_text(
        devices.read_text()
        + "\n[devices.kitchen.serial]\nmax_rx_bytes_per_loop = 32\n"
        + 'msgpack_frame_idle_timeout = "0ms"\n'
        + "[devices.hall.serial]\nmax_rx_bytes_per_loop = 64\n"
        + '[devices.hall.timing]\nbridge_boot_retry = "350ms"\n'
    )
    assert cli.main(["bridge", "add"]) == 0
    assert cli.main(["generate"]) == 0
    output = home / "generated"
    flags = home / "bridge/generated/platformio-bridge.ini"
    for macro in (
        "MAX_RX_BYTES_PER_LOOP",
        "MSGPACK_FRAME_IDLE_TIMEOUT_MS",
        "BOOTSTRAP_REQUEST_INTERVAL_MS",
    ):
        assert macro not in flags.read_text()
    before = _snapshot(output)
    monkeypatch.setattr("lsh_stack_config.cli_runtime.platformio_invocation", lambda: ["pio"])
    devices.write_text(devices.read_text().replace("= 32", "= 16"))
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    report = capsys.readouterr().out
    assert "core build kitchen" in report
    assert "core build hall" not in report
    assert "bridge build" not in report
    assert "Import Stack Config" not in report
    assert cli.main(["generate"]) == 0
    assert _snapshot(output) == before
    stack = home / "lsh_stack.toml"
    stack.write_text(
        stack.read_text().replace(
            "[bridge]",
            '[bridge]\nmax_rx_bytes_per_loop = 128\nmsgpack_frame_idle_timeout = "25ms"\n'
            'bootstrap_request_interval = "2s"',
        )
    )
    assert cli.main(["generate"]) == 0
    assert "CONFIG_ARDCOM_SERIAL_MAX_RX_BYTES_PER_LOOP=128U" in flags.read_text()
    assert "CONFIG_ARDCOM_SERIAL_MSGPACK_FRAME_IDLE_TIMEOUT_MS=25U" in flags.read_text()
    assert "CONFIG_BOOTSTRAP_REQUEST_INTERVAL_MS=2000U" in flags.read_text()


def test_local_operation_with_invalid_mqtt(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A network typo must not prevent a local wiring change."""
    assert cli.main(["bridge", "add"]) == 0
    assert cli.main(["generate"]) == 0
    source = home / "lsh_stack.toml"
    source.write_text(source.read_text().replace('"LSH/"', '"LSH/+/"'))
    before = _snapshot(home)
    assert cli.main(["core", "list"]) == 0
    assert cli.main(["core", "build", "hall", "--dry-run"]) == 0
    assert cli.main(["explain", "hall"]) == 0
    out = capsys.readouterr().out
    assert "core_hall" in out
    assert "entrance" in out
    assert "lamp" in out
    assert cli.main(["check"]) == 2
    assert cli.main(["generate"]) == 2
    assert before == _snapshot(home)


def test_core_header_freshness_after_expansion(home: Path) -> None:
    """The network JSON does not change when moving a wire."""
    assert cli.main(["generate"]) == 0
    assert cli.main(["bridge", "add"]) == 0
    assert cli.main(["generate"]) == 0
    assert cli.main(["check", "--generated"]) == 0
    devices = home / "lsh_devices.toml"
    devices.write_text(devices.read_text().replace('"R0"', '"R2"'))
    before = _snapshot(home)
    assert cli.main(["check"]) == 0
    assert cli.main(["check", "--generated"]) == 2
    assert cli.main(["doctor", "--strict"]) == 1
    assert _snapshot(home) == before
    assert cli.main(["generate"]) == 0
    assert cli.main(["doctor", "--strict"]) == 0
    (home / "bridge/generated/platformio-bridge.ini").unlink()
    assert cli.main(["check", "--generated"]) == 2


def test_bridge_does_not_hide_local_button_advice(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Timing advice stays visible, and informational findings alone pass strict checks."""
    devices = home / "lsh_devices.toml"
    devices.write_text(
        devices.read_text().replace(
            'short = "light"',
            'short = "light"\nlong = { after = "900ms", targets = "light" }\n'
            'super_long = { action = "all_off" }',
        )
    )
    assert cli.main(["generate"]) == 0
    assert cli.main(["bridge", "add"]) == 0
    assert cli.main(["generate"]) == 0
    capsys.readouterr()
    assert cli.main(["doctor", "--strict"]) == 0
    advice = capsys.readouterr().out
    assert "kitchen.buttons.wall.super_long" in advice
    assert "100 ms" in advice


@pytest.mark.parametrize(
    "fields",
    [
        ("expose_state", "expose_config"),
        ("export_topics", "expose_config"),
        ("expose_state", "export_topics"),
        ("expose_state", "export_topics", "expose_config"),
    ],
)
def test_context_destinations(home: Path, fields: tuple[str, ...]) -> None:
    """Trim keys before comparing all active writers in the same context."""
    assert cli.main(["bridge", "add"]) == 0
    source = home / "lsh_stack.toml"
    base = source.read_text() + "\n[node_red]\n"
    for context in ("global", "flow", "none"):
        lines = []
        for i, field in enumerate(fields):
            scope = field if field == "export_topics" else field + "_context"
            target = "global" if i == 0 else context
            lines.append(f'{scope} = "{target}"')
            key = "live" if i == 0 else " live "
            lines.append(f'{field}_key = "{key}"')
        source.write_text(base + "\n".join(lines))
        conflict = context == "global" or (len(fields) == 3 and context == "flow")
        assert cli.main(["check"]) == (2 if conflict else 0)


def test_local_lifecycle(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """List, generate and verify local artifacts without an MQTT deployment."""
    assert not (home / "lsh_stack.toml").exists()
    assert not (home / "bridge").exists()
    assert "panel" not in (home / "platformio.ini").read_text()
    assert cli.main(["status"]) == 0
    assert cli.main(["commands"]) == 0
    assert cli.main(["core", "list"]) == 0
    assert cli.main(["explain", "hall"]) == 0
    assert cli.main(["core", "build", "--all", "--debug", "--dry-run"]) == 0
    assert cli.main(["core", "clean", "kitchen", "--dry-run"]) == 0
    assert cli.main(["core", "upload", "hall", "--port", "PORT", "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "core_hall" in output
    assert "core_kitchen" in output
    assert "-e core_kitchen_debug -e core_hall_debug" in output
    assert "short=" in output
    assert "lamp (R1)" in output
    assert "--upload-port PORT" in output
    assert "OTA" not in output
    assert "bridge verify" not in output
    assert cli.main(["core", "upload", "--all", "--dry-run"]) == 2
    assert cli.main(["bridge", "list"]) == 2
    assert "bridge add" in capsys.readouterr().err
    before = _snapshot(home)
    assert cli.main(["check"]) == 0
    assert cli.main(["check", "--generated"]) == 2
    assert before == _snapshot(home)
    assert cli.main(["generate"]) == 0
    assert cli.main(["check", "--generated"]) == 0
    assert cli.main(["doctor", "--strict"]) == 0
    assert (home / "lsh_devices.lock.toml").exists()
    assert set((home / "generated").iterdir()) == {home / CORE_INI, home / target_script(CORE_INI)}
    before = _snapshot(home)
    assert cli.main(["generate"]) == 0
    assert before == _snapshot(home)


def test_cached_build_advice(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """PlatformIO may preserve the original firmware date on a cache hit."""
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["platformio"])
    assert cli.main(["generate"]) == 0
    for key in ("hall", "kitchen"):
        path = home / f".pio/build/core_{key}/firmware.hex"
        path.parent.mkdir(parents=True)
        path.touch()
        os.utime(path, (1, 1))
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    stale = capsys.readouterr().out
    assert "core build kitchen hall" in stale
    assert "cache" in stale
    assert " setup" not in stale
    for path in (home / ".pio/build").glob("*/firmware.hex"):
        path.touch()
    assert cli.main(["status"]) == 0
    assert "explain kitchen" in capsys.readouterr().out
    # Only the kitchen was rebuilt after editing its switch in the shared file.
    edited = (home / ".pio/build/core_hall/firmware.hex").stat().st_mtime + 10
    os.utime(home / "lsh_devices.toml", (edited, edited))
    os.utime(home / ".pio/build/core_kitchen/firmware.hex", (edited + 10, edited + 10))
    assert cli.main(["status"]) == 0
    report = capsys.readouterr().out
    assert "hall: older than shared Core TOML" in report
    assert "core build --all" not in report
    assert "Only build controllers affected" in report


@pytest.mark.parametrize("connected", [False, True])
def test_status_tracks_each_built_core(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    connected: bool,
) -> None:
    """Regeneration is not compilation. Only a built HEX satisfies a local edit."""
    monkeypatch.setattr(
        "lsh_stack_config.cli_runtime.platformio_invocation", lambda: ["platformio"]
    )
    if connected:
        assert cli.main(["bridge", "add"]) == 0
    assert cli.main(["generate"]) == 0
    source = home / "lsh_devices.toml"
    original = source.read_text()
    binaries = home / ".pio/build"

    def build(key: str) -> Path:
        path = binaries / f"core_{key}/firmware.hex"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(key)
        os.utime(path, (1, 1))  # Cached file restored with the original date.
        path.with_name(BUILD_NOTE).write_text(build_note(wiring_hashes(source)[key], path))
        return path

    def report() -> str:
        capsys.readouterr()
        assert cli.main(["status"]) == 0
        return capsys.readouterr().out

    build("hall")
    build("kitchen")
    source.write_text(original + "\n# A note for the next owner.\n")
    assert "core build" not in report()
    source.write_text(original.replace('"R0"', '"R2"'))
    assert "core build kitchen\n" in report()
    assert cli.main(["generate"]) == 0
    assert "core build kitchen\n" in report()
    ready = build("kitchen")
    assert "core build" not in report()
    ready.write_text("a different HEX")
    assert "core build kitchen\n" in report()
    build("kitchen")
    source.write_text(source.read_text() + '\n[timing]\nlong_click = "800ms"\n')
    assert cli.main(["generate"]) == 0
    result = report()
    assert "core build kitchen hall" in result or "core build hall kitchen" in result


def test_promotion(home: Path) -> None:
    """Preflight is read-only. Adding twice preserves customizations and locked IDs."""
    # Non-sequential IDs expose accidental reallocation even with a single relay and button.
    lock = home / "lsh_devices.lock.toml"
    lock.write_text(
        "schema_version = 1\n[devices.kitchen.actuators]\nlight = 37\n"
        "[devices.kitchen.buttons]\nwall = 91\n"
    )
    assert cli.main(["generate"]) == 0
    main = home / "src/main.cpp"
    main.write_text(main.read_text() + "// custom\n")
    before = _snapshot(home)
    assert cli.main(["bridge", "add", "--dry-run"]) == 0
    assert before == _snapshot(home)
    assert cli.main(["bridge", "add"]) == 0
    manifest = home / ".lsh-stack/templates.json"
    previous = json.loads(before.pop(manifest)[0])
    assert previous["files"].items() <= json.loads(manifest.read_text())["files"].items()
    assert before.items() <= _snapshot(home).items()
    after = _snapshot(home)
    assert cli.main(["bridge", "add"]) == 0
    assert after == _snapshot(home)
    config = tomllib.loads((home / "lsh_stack.toml").read_text())
    assert config["core"]["devices"] == "lsh_devices.toml"
    assert "platformio" not in config
    assert cli.main(["generate"]) == 0
    assert cli.main(["doctor", "--strict"]) == 0
    assert (home / "generated/node-red-flow.json").is_file()
    assert main.read_text().endswith("// custom\n")
    assert lock.read_bytes() == before[lock][0]
    stack = json.loads((home / "generated/lsh-stack-config.json").read_text())
    kitchen = stack["controllers"]["kitchen"]
    assert kitchen["actuators"][0]["id"] == 37
    assert kitchen["buttons"][0]["id"] == 91


def test_lost_ids(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The launcher must not turn a missing lock into a new installation."""
    assert cli.main(["generate"]) == 0
    lock = home / "lsh_devices.lock.toml"
    original = lock.read_bytes()
    lock.unlink()
    before = _snapshot(home)
    capsys.readouterr()
    for command in (["check"], ["generate"], ["core", "build", "hall"]):
        assert cli.main(command) == 2
        assert "Restore" in capsys.readouterr().err
        assert before == _snapshot(home)
    lock.write_bytes(original)
    assert cli.main(["check", "--generated"]) == 0


def test_stale_local_files(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A valid configuration and a missing output are two independent results."""
    assert cli.main(["generate"]) == 0
    path = home / CORE_INI
    path.write_text(path.read_text() + "\n[env:stale]\n")
    before = _snapshot(home)
    capsys.readouterr()
    assert cli.main(["check"]) == 0
    for args, result in [
        (["doctor", "--strict"], 1),
        (["status"], 0),
        (["check", "--generated"], 2),
    ]:
        assert cli.main(args) == result
        output = capsys.readouterr()
        assert path.name in output.out + output.err
    assert before == _snapshot(home)
    assert cli.main(["generate"]) == 0
    assert cli.main(["doctor", "--strict"]) == 0


def test_local_check_invalid_pin(home: Path) -> None:
    """Configuration checks must go through the Core parser even without outputs."""
    source = home / "lsh_devices.toml"
    source.write_text(source.read_text().replace('pin = "A0"', 'pin = "R0"'))
    before = _snapshot(home)
    assert cli.main(["check"]) == 2
    assert before == _snapshot(home)


@pytest.mark.parametrize(
    "filename",
    [
        "bridge/src/main.cpp",
        "generated/node-red-flow.json",
        "generated/platformio-core.ini",
        "generated/platformio-core-targets.py",
        "bridge/generated/platformio-bridge-targets.py",
        "generated/bridge-verify.py",
        "bridge",
        ".lsh-stack/templates.json",
    ],
)
def test_conflict_prevents_partial_expansion(home: Path, filename: str) -> None:
    """Preflight all paths before creating any files."""
    path = home / filename
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text("custom")
    before = _snapshot(home)
    assert cli.main(["bridge", "add"]) == 2
    assert before == _snapshot(home)


@pytest.mark.parametrize(
    "extra", [{"note": "custom"}, {"files": {"platformio.ini": "user edited"}}]
)
def test_preserve_unknown_manifest(home: Path, extra: dict[str, object]) -> None:
    """Never discard hand-written metadata while recording the new Bridge templates."""
    path = home / ".lsh-stack/templates.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **extra}))
    before = _snapshot(home)
    assert cli.main(["bridge", "add", "--dry-run"]) == 2
    assert cli.main(["bridge", "add"]) == 2
    assert _snapshot(home) == before


def test_local_names_and_profile_collisions(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """MQTT naming starts at expansion. Local environment aliases still need unique names."""
    source = home / "lsh_devices.toml"
    source.write_text(source.read_text().replace("kitchen", "kitchen_local"))
    assert cli.main(["generate"]) == 0
    assert cli.main(["core", "list"]) == 0
    assert "core_kitchen_local" in capsys.readouterr().out
    assert cli.main(["bridge", "add"]) == 2
    assert not (home / "lsh_stack.toml").exists()
    source.write_text(source.read_text().replace("hall", "kitchen_local_debug"))
    assert cli.main(["core", "build", "--all", "--dry-run"]) == 2
    assert "both select" in capsys.readouterr().err


def test_resolution(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A nested independent controller can coexist with a parent installation."""
    parent = home.parent
    assert cli.main(["new", str(parent), "--bridge"]) == 0
    monkeypatch.chdir(home / "src")
    assert cli.main(["core", "list"]) == 0
    assert "core_hall" in capsys.readouterr().out
    assert cli.main(["bridge", "list", "--config", str(parent / "lsh_stack.toml")]) == 0
    monkeypatch.chdir(parent / "core/src")
    assert cli.main(["bridge", "list"]) == 0
    assert cli.main(["core", "list", "--config", str(home / "lsh_devices.toml")]) == 0
    assert "core_hall" in capsys.readouterr().out


def test_status_without_tools(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Read-only hints work offline. Setup does not claim success without PlatformIO."""
    monkeypatch.setenv("LSH_CORE_TOOL", str(home / "missing.py"))
    monkeypatch.setattr("lsh_stack_config.cli_runtime.platformio_invocation", lambda: None)
    before = _snapshot(home)
    assert cli.main(["status"]) == 0
    output = capsys.readouterr().out
    assert "PlatformIO" in output
    assert "missing.py" in output
    assert "setup" in output
    assert cli.main(["setup"]) == 1
    error = capsys.readouterr().err
    assert "https://docs.platformio.org" in error
    assert "setup" in error
    assert "core/ota" not in error.lower()
    assert _snapshot(home) == before


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        ("[coordinator]\nclick_timeout = nan", "integer with a unit"),
        ("[coordinator]\nping_timeout = inf", "integer with a unit"),
        ('[coordinator]\nwatchdog_interval = "600h"', "timer"),
        ('[coordinator]\nclick_cleanup_interval = "0.5ms"', "integer with a unit"),
        (
            '[coordinator]\ninitial_state_timeout = "2147483s"\nping_timeout = "200ms"',
            "startup timer",
        ),
        ('[coordinator]\ninitial_state_timeout = "0ms"', "1.."),
        ('[broker]\nhost="localhost"\nport = 65536', "65535"),
        ('[broker]\nbase_topic = "/home/"', "unknown keys"),
        ('[coordinator]\nother_actors_topic = "/actors"', "empty topic segments"),
        ('[coordinator]\nother_actors_topic = "LSH/kitchen/IN"', "overlaps"),
        ('[coordinator]\nother_actors_topic = "LSH/Node-RED/SRV"', "overlaps"),
        ("[bridge.defines]\nEMC_MAX_TOPIC_LENGTH = 127", "128..65535"),
        ('[bridge.defines]\nCONFIG_MQTT_TOPIC_BASE = "wrong"', "conflicts"),
        ("[bridge.defines]\nCONFIG_MAX_NAME_LENGTH = 1", "at least"),
        ("[bridge.defines]\nCONFIG_MAX_BUTTONS = 256", "0..255"),
        ("[bridge.defines]\nCONFIG_PING_INTERVAL_CONTROLLINO_MS = 0", "lsh_devices.toml"),
        ("[bridge.defines]\nCONFIG_CONNECTION_TIMEOUT_CONTROLLINO_MS = 42", "lsh_devices.toml"),
        ("[bridge.defines]\nCONFIG_ARDCOM_SERIAL_TIMEOUT_MS = false", "boolean"),
        ('[bridge.defines]\nCONFIG_ARDCOM_SERIAL_TIMEOUT_MS = "0U"', "conflicts"),
        ("[bridge.defines]\nCONFIG_MQTT_COMMAND_QUEUE_CAPACITY = 256", "1..255"),
        ("[bridge.defines]\nCONFIG_ARDCOM_SERIAL_TX_PIN = 16", "platformio.local.ini"),
        ("[bridge.defines]\nCONFIG_ARDCOM_SERIAL_RX_PIN = -1", "platformio.local.ini"),
        ('[broker]\nhost = "localhost:1883"', "port"),
        (
            '[bridge]\nbuild_flags = ["-D", "CONFIG_ARDCOM_SERIAL_TIMEOUT_MS=0"]',
            "build_flags",
        ),
        ('[bridge]\nbuild_flags = ["-D CONFIG_MQTT_TOPIC_STATE=bad"]', "build_flags"),
        ('[bridge]\nbuild_flags = ["-DCONFIG_MAX_BUTTONS=0"]', "build_flags"),
    ],
)
def test_bad_deployment_rejected_before_output(
    home: Path, setting: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reject invalid network settings and overrides without touching a working Core."""
    assert cli.main(["bridge", "add"]) == 0
    source = home / "lsh_stack.toml"
    table = setting.splitlines()[0]
    content = source.read_text()
    source.write_text(
        content.replace(table, setting)
        if table in content.splitlines()
        else content + "\n" + setting + "\n"
    )
    before = _snapshot(home)
    assert cli.main(["generate"]) == 2
    assert message in capsys.readouterr().err
    assert _snapshot(home) == before


@pytest.mark.parametrize(
    "hardware",
    ['board = "esp32-s3-devkitc-1"', "rx_pin = 4", "tx_pin = 5", "rx_pin = 4\ntx_pin = 5"],
)
def test_manual_bridge_hardware(
    tmp_path: Path, hardware: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refuse legacy TOML hardware until it has been moved explicitly."""
    assert cli.main(["new", str(tmp_path), "--bridge"]) == 0
    source = tmp_path / "lsh_stack.toml"
    source.write_text(
        f'schema_version = 3\n[core]\ndevices = "core/lsh_devices.toml"\n[bridge]\n{hardware}\n'
    )
    assert cli.main(["check", "--config", str(source)]) == 2
    error = capsys.readouterr().err
    assert "platformio.local.ini" in error
    assert "[hardware]" in error
    assert "board without quotes" in error


def test_explicit_topology_of_expanded_project(home: Path, tmp_path: Path) -> None:
    """An explicit topology should never detach its expanded PlatformIO profiles."""
    assert cli.main(["bridge", "add"]) == 0
    assert cli.main(["generate"]) == 0
    other = tmp_path / "other"
    assert cli.main(["new", str(other), "--bridge"]) == 0
    before = _snapshot(home)
    source = str(home / "lsh_devices.toml")
    assert cli.main(["generate", "--config", source]) == 0
    assert cli.main(["bridge", "add", "--config", source]) == 0
    assert before == _snapshot(home)
    nested = str(other / "core/lsh_devices.toml")
    assert cli.main(["bridge", "list", "--config", nested]) == 0
    assert (other / "core" / CORE_INI).is_file()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("lsh_base_path", "room name/", "build flag"),
        ("lsh_base_path", "ä" * 120 + "/", "Shorten"),
        ("service_topic", "LSH/kitchen/bridge", "overlaps"),
        ("service_topic", "homie/5/kitchen/$state", "overlaps"),
        ("service_topic", "b" * 129, "EMC_MAX_TOPIC_LENGTH"),
        ("lsh_base_path", "à" * 59 + "/", "EMC_MAX_TOPIC_LENGTH"),
        ("homie_base_path", "a" * 49 + "/5/", "Homie 5"),
        ("service_topic", "house;room", "build flag"),
        ("homie_base_path", "homie//5/", "empty topic"),
        ("homie_base_path", "a" * 65535 + "/", "UTF-8"),
    ],
    ids=[
        "space",
        "bytes",
        "collision",
        "homie-collision",
        "service",
        "input",
        "generated",
        "semicolon",
        "empty",
        "overlong",
    ],
)
def test_invalid_topic_preserves_outputs(
    home: Path, field: str, value: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Never start rendering a malformed deployment over the last good build."""
    assert cli.main(["bridge", "add"]) == 0
    assert cli.main(["generate"]) == 0
    source = home / "lsh_stack.toml"
    content = source.read_text()
    old = tomllib.loads(content)["mqtt"][field]
    source.write_text(content.replace(f'{field} = "{old}"', f'{field} = "{value}"'))
    before = _snapshot(home)
    assert cli.main(["generate"]) == 2
    assert message in capsys.readouterr().err
    assert _snapshot(home) == before


def test_local_templates_leave_no_stack_metadata(home: Path) -> None:
    """Preview and apply in Core-only mode without blocking a future expansion."""
    before = _snapshot(home)
    for action in ("check", "diff", "apply"):
        assert cli.main(["templates", action]) == 0
    assert _snapshot(home) == before
    customized = home / "scripts/lsh_core_bootstrap.py"
    customized.write_text(customized.read_text() + "# custom\n")
    assert cli.main(["templates", "apply"]) == 1
    assert customized.read_text().endswith("# custom\n")
    assert cli.main(["bridge", "add"]) == 0
    assert cli.main(["templates", "apply"]) == 1
    assert customized.read_text().endswith("# custom\n")


def test_existing_platformio_environments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An independent project keeps its actual environment names even after expansion."""
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "lsh_devices.toml"
    source.write_text(
        'schema_version = 3\npreset = "controllino-maxi/fast-msgpack"\n'
        '[devices.kitchen]\nname = "kitchen"\n[devices.hall]\nname = "hall"\n'
    )
    ini = tmp_path / "platformio.ini"
    original = (
        "[local]\ncustom_lsh_config = lsh_devices.toml\n"
        "[env:kitchen_release]\nextends = local\ncustom_lsh_device = kitchen\n"
        "[env:otherRoom]\nextends = local\ncustom_lsh_device = hall\n"
    )
    for invalid in (
        original + "[env:duplicate]\nextends = local\ncustom_lsh_device = kitchen\n",
        original.replace("lsh_devices.toml", "older.toml"),
        original.replace("custom_lsh_device", "some_other_setting"),
        original.partition("[env:otherRoom]")[0],
        "broken ini",
    ):
        ini.write_text(invalid)
        before = _snapshot(tmp_path)
        assert cli.main(["bridge", "add"]) == 2
        assert "platformio.ini" in capsys.readouterr().err
        assert _snapshot(tmp_path) == before

    # The Core build hook defaults to lsh_devices.toml. Older projects can also
    # put their device key in a shared base inherited by release and debug.
    ini.write_text(
        "[kitchen]\ncustom_lsh_device = kitchen\n"
        "[env:KitchenAVR]\nextends = kitchen\n"
        "[env:otherRoom]\ncustom_lsh_device = hall\n"
    )
    assert cli.main(["core", "build", "--all", "--dry-run"]) == 0
    assert "-e KitchenAVR -e otherRoom" in capsys.readouterr().out

    ini.write_text(original)
    assert cli.main(["generate"]) == 0
    assert not (tmp_path / "generated").exists()
    assert cli.main(["core", "build", "--all", "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "-e kitchen_release" in output
    assert "-e otherRoom" in output
    assert cli.main(["core", "build", "kitchen", "--debug", "--dry-run"]) == 2
    before = _snapshot(tmp_path)
    assert cli.main(["bridge", "add", "kitchen", "--dry-run"]) == 0
    assert _snapshot(tmp_path) == before
    assert cli.main(["bridge", "add", "kitchen"]) == 0
    assert cli.main(["generate"]) == 0
    assert cli.main(["check", "--generated"]) == 0
    assert cli.main(["doctor", "--strict"]) == 0
    assert cli.main(["templates", "check"]) == 0
    assert cli.main(["core", "build", "--all", "--dry-run"]) == 0
    assert "-e kitchen_release" in capsys.readouterr().out
    assert ini.read_text() == original
    assert all(path.read_bytes() == data for path, (data, _) in before.items())
    generated = tmp_path / "generated"
    stack = json.loads((generated / "lsh-stack-config.json").read_text())
    assert "platformio" not in stack
    assert "deploy" not in stack
    assert not (generated / "platformio-core.ini").exists()
    instructions = (generated / "README.generated.md").read_text()
    assert "kitchen_release/firmware.hex" in instructions
    assert "otherRoom/firmware.hex" in instructions
    assert "core_prefer_system_tools" not in instructions
    assert "platformio-core.ini" not in instructions


@pytest.mark.parametrize(
    ("state", "settings"),
    [
        ("lsh", 'expose_config_key = "lsh.config"'),
        ("lsh.state", 'expose_config_key = "lsh"'),
        ("lsh[0]", ""),
        ("lsh..state", ""),
    ],
)
def test_invalid_context_paths_stop_generation(home: Path, state: str, settings: str) -> None:
    """A context export would replace its parent or create an unusable key."""
    assert cli.main(["bridge", "add"]) == 0
    source = home / "lsh_stack.toml"
    base = source.read_text() + "\n[node_red]\n"
    source.write_text(base + f'expose_state_key = "{state}"\n' + settings)
    assert cli.main(["generate"]) == 2
    source.write_text(base + 'expose_state_key = "lsh.state"\nexpose_config_key = "lsh.config"\n')
    assert cli.main(["check"]) == 0


@pytest.mark.parametrize("name", ["living room", "relay.a", "lamp[0]", "-lamp", "constructor"])
def test_external_context_requires_a_single_actor_id(
    home: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """Show the TOML location before any invalid Node-RED flow can be written."""
    assert cli.main(["bridge", "add"]) == 0
    settings = home / "lsh_stack.toml"
    settings.write_text(
        settings.read_text()
        + '\n[[network_clicks]]\nsource="kitchen.wall"\ntype="long"\n'
        + f'other_actors=["{name}"]\n'
    )
    assert cli.main(["generate"]) == 2
    assert "other_actors[0] must be a simple ID" in capsys.readouterr().err
