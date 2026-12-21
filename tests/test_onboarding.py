"""Exercise the beginner paths without connecting to a board."""

from __future__ import annotations

import json
import re
import shlex
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import Mock

import pytest

from lsh_stack_config import cli, wizard

ROOT = Path(__file__).resolve().parents[1]


def _dialog(home: Path, monkeypatch: pytest.MonkeyPatch, answers: list[str]) -> int:
    stream = iter(answers)

    def answer(_: str) -> str:
        value = next(stream, None)
        if value is None:
            raise EOFError
        return value

    monkeypatch.setattr("builtins.input", answer)
    return cli.main(["new", str(home)])


@pytest.mark.parametrize(
    "answers",
    [
        ["", ":quit"],
        ["", "panel", "", "light"],
        ["", "", "", "light", "R0", "", "wall", "A0", "", "", "", "", "n"],
    ],
)
def test_cancel_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answers: list[str]
) -> None:
    """Reject explicit cancellation, EOF and declined reviews."""
    home = tmp_path / "home"
    assert _dialog(home, monkeypatch, answers) == 2
    assert not home.exists()


def test_other_boards_have_an_independent_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The downloaded launcher can direct users to projects without local docs."""
    home = tmp_path / "home"
    assert _dialog(home, monkeypatch, ["n"]) == 2
    message = capsys.readouterr().err
    assert "Mega 2560, Uno or Nano" in message
    assert "https://github.com/labodj/labo-smart-home/" in message
    assert "GETTING_STARTED.md#other-starting-points" in message
    assert not home.exists()


def test_guided_dialog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Correct mistakes and allocate controller-local pins without storing secrets."""
    home = tmp_path / "home"
    setup = Mock(return_value=0)
    monkeypatch.setattr(cli, "_setup", setup)
    answers = [
        "",
        "bad name",
        "kitchen",
        "y",
        "kitchen",
        "hall",
        "",
        "light",
        "R10",
        "R0",
        "y",
        "light",
        "desk",
        "R0",
        "r1",
        "",
        "lamp",
        "R0",
        "",
        "bad button",
        "wall_button",
        "A0",
        "4",
        "2",
        "y",
        "second",
        "A0",
        "A2",
        ":back",
        "A1",
        "",
        "",
        "entrance",
        "A0",
        "",
        "",
        "y",
        "bad board",
        "esp32-c3-devkitm-1",
        "",
        "7,7",
        "128,1",
        "5,4",
        "mqtt://user:pass@localhost",
        "broker?port=123",
        "invalid::host",
        "192.168.10.999",
        "localhost",
        "70000",
        "1883",
        "alice",
        "n",
        "",
        "y",
    ]
    assert _dialog(home, monkeypatch, answers) == 0
    setup.assert_called_once()
    assert setup.call_args.args[0].config == home / "lsh_stack.toml"
    devices = tomllib.loads((home / "core/lsh_devices.toml").read_text())["devices"]
    assert list(devices) == ["kitchen", "hall"]
    assert devices["kitchen"]["buttons"] == {
        "wall_button": {"pin": "A0", "short": "desk"},
        "second": {"pin": "A1", "short": "light"},
    }
    assert devices["hall"]["buttons"]["entrance"]["short"] == "lamp"
    config = tomllib.loads((home / "lsh_stack.toml").read_text())
    assert config["mqtt"]["codec"] == "json"
    assert config["bridge"] == {}
    local = (home / "bridge/platformio.local.ini").read_text()
    assert "[hardware]\nboard = esp32-c3-devkitm-1\nrx_pin = 5\ntx_pin = 4" in local
    assert config["broker"] == {
        "host": "localhost",
        "port": 1883,
        "username": "alice",
        "password_env": "LSH_OTA_PASSWORD",
    }
    assert "core list" in (home / "README.md").read_text()
    overlay = (home / "core/generated/platformio-core.ini").read_text()
    assert "default_envs = core_kitchen" in overlay
    assert "[env:core_hall_debug]" in overlay
    assert "core_panel" not in overlay
    output = capsys.readouterr().out
    assert "second (A1) -> light (R0)" in output
    assert output.count("Use a-z, 0-9, _ and -") == 1
    assert output.count("Use a-z, 0-9 and _") == 1
    assert output.count("already in use") == 2
    assert output.count("Available pins on this controller: R1, R2") == 1
    assert output.count("Available pins on this controller: A1, A2") == 1
    assert "user:pass" not in output


def test_find_board_without_a_catalog_dependency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Search the installed Arduino boards on request. Typing an ID always works."""
    home = tmp_path / "home"
    lookup = Mock(side_effect=[None, ["pio"], ["pio"]])
    monkeypatch.setattr(wizard, "platformio_invocation", lookup)
    board = {
        "id": "new-module",
        "name": "Custom C3",
        "platform": "espressif32",
        "frameworks": ["arduino"],
    }
    catalog = [board, {**board, "id": "other", "frameworks": ["espidf"]}]
    runner = Mock(side_effect=[OSError(), Mock(stdout=json.dumps(catalog))])
    monkeypatch.setattr(wizard.subprocess, "run", runner)
    answers = [""] * 10 + ["y", "?c3", "?c3", "?c3", "new-module", "5,4", "", "n", "", "n"]
    assert _dialog(home, monkeypatch, answers) == 0
    output = capsys.readouterr().out
    assert "Install PlatformIO to search" in output
    assert "Could not read" in output
    assert "new-module  Custom C3" in output
    assert "other  Custom C3" not in output
    assert "board = new-module" in (home / "bridge/platformio.local.ini").read_text()


def test_command_reference() -> None:
    """Parse every launcher example without executing updates or uploads."""
    commands = re.findall(r"python lsh-stack\.pyz ([^`\n]+)", (ROOT / "COMMANDS.md").read_text())
    assert "bridge verify --all" in commands
    parser = cli._parser()  # noqa: SLF001
    for command in commands:
        parser.parse_args(shlex.split(command))


def _anchors(path: Path) -> set[str]:
    headings = re.findall(r"^#+ (.+)$", path.read_text(), re.MULTILINE)
    return {re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-") for title in headings}


def test_public_images() -> None:
    """Keep vector artwork self-contained and photos free of camera metadata."""
    for path in (ROOT / "assets").rglob("*"):
        if not path.is_file():
            continue
        data = path.read_bytes()
        if path.suffix == ".svg":
            text = data.decode("utf-8")
            assert "<!" not in text, path
            assert "<?" not in text, path
            svg = ET.fromstring(text)  # noqa: S314 - Local artwork, declarations rejected above.
            namespace = "{http://www.w3.org/2000/svg}"
            assert svg.tag == namespace + "svg", path
            assert svg.get("viewBox"), path
            for element in svg.iter():
                assert element.tag.startswith(namespace), path
                tag = element.tag.removeprefix(namespace)
                assert tag not in {"metadata", "script", "image"}, path
                assert not any(key.startswith("{") for key in element.attrib), path
                assert element.get("href", "#").startswith("#"), path
            continue
        assert path.suffix == ".webp", path
        assert data[:4] + data[8:12] == b"RIFFWEBP", path
        assert int.from_bytes(data[4:8], "little") + 8 == len(data), path
        # WebP pads chunks to even lengths. Check their headers, never compressed pixels.
        offset = 12
        while offset < len(data):
            chunk = data[offset : offset + 4]
            assert chunk in {b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF"}, (path, chunk)
            size = int.from_bytes(data[offset + 4 : offset + 8], "little")
            offset += 8 + size + size % 2
        assert offset == len(data) > 12, path


def test_documentation_links() -> None:
    """Validate relative files and GitHub section links across the public guides."""
    files = [*ROOT.glob("*.md"), ROOT / "examples/README.md"]
    for path in files:
        if path.name in {"AGENTS.md", "CLAUDE.md"}:
            continue
        for link in re.findall(r"\]\(([^) ]+)\)", path.read_text()):
            if ":" in link:
                continue
            name, _, anchor = link.partition("#")
            target = path.parent / name if name else path
            assert target.exists(), (path, link)
            if anchor and target.suffix == ".md":
                assert anchor in _anchors(target), (path, link)


def test_tutorial_from_one_button_to_network_click(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Follow just the four TOML edits in the public guide. Never run shell snippets."""
    guide = (ROOT / "examples/README.md").read_text(encoding="utf-8")
    desk, hall, hold, action = re.findall(r"```toml\n(.*?)```", guide, re.DOTALL)
    download = tmp_path / "download.pyz"
    download.write_bytes(b"fixture")
    monkeypatch.setattr("sys.argv", [str(download)])
    monkeypatch.setenv(
        "LSH_CORE_TOOL", str(ROOT.parent / "lsh-core/tools/generate_lsh_static_config.py")
    )
    home = tmp_path / "my home"
    assert _dialog(home, monkeypatch, [""] * 14) == 0
    monkeypatch.chdir(home)
    monkeypatch.setattr("sys.argv", [str(home / "lsh-stack.pyz")])
    source = Path("lsh_devices.toml")
    assert cli.main(["generate"]) == 0
    assert cli.main(["explain", "panel"]) == 0
    for addition in (desk, hall):
        source.write_text(source.read_text() + "\n" + addition)
        assert cli.main(["generate"]) == 0
        assert cli.main(["check", "--generated"]) == 0

    lock = Path("lsh_devices.lock.toml").read_bytes()
    assert cli.main(["bridge", "add", "panel"]) == 0
    assert cli.main(["generate"]) == 0
    assert cli.main(["bridge", "add", "hall"]) == 0
    source.write_text(source.read_text().rstrip() + "\n" + hold)
    stack = Path("lsh_stack.toml")
    stack.write_text(
        stack.read_text()
        .replace('codec = "json"', 'codec = "msgpack"')
        .replace('lsh_base_path = "LSH/"', 'lsh_base_path = "house/"')
        + '\n[coordinator]\nclick_timeout = "250ms"\n\n'
        + action
    )
    assert cli.main(["generate"]) == 0
    assert Path("lsh_devices.lock.toml").read_bytes() == lock
    output = Path("generated")
    data = json.loads((output / "lsh-stack-config.json").read_text())
    assert data["coordinator"]["options"]["clickTimeout"] == 0.25
    assert data["coordinator"]["options"]["protocol"] == "msgpack"
    assert data["coordinator"]["options"]["lshBasePath"] == "house/"
    before = {p: p.stat().st_mtime_ns for p in output.rglob("*") if p.is_file()}
    for path in before:
        assert str(home) not in path.read_text(), path
        assert home.as_posix() not in path.read_text(), path

    monkeypatch.chdir(tmp_path)
    moved = home.rename(tmp_path / "New location")
    monkeypatch.chdir(moved)
    monkeypatch.setattr("sys.argv", [str(moved / "lsh-stack.pyz")])
    assert cli.main(["check", "--generated"]) == 0
    assert cli.main(["doctor"]) == 0
    assert cli.main(["generate"]) == 0
    assert {p: p.stat().st_mtime_ns for p in output.rglob("*") if p.is_file()} == before


def test_open_launcher_in_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty command line offers local defaults. A saved project reopens at status."""
    monkeypatch.chdir(tmp_path)
    archive = tmp_path / "download.pyz"
    archive.write_bytes(b"fixture")
    monkeypatch.setattr("sys.argv", [str(archive)])
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli.main() == 2
    assert not (tmp_path / "my-home").exists()
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter([":quit", "my house", *([""] * 14), "n", "n", "y"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert cli.main() == 2
    assert cli.main() == 0
    home = tmp_path / "my house"
    assert (home / "lsh_devices.toml").exists()
    assert not (home / "lsh_stack.toml").exists()
    monkeypatch.setattr("sys.argv", [str(home / "lsh-stack.pyz")])
    run = Mock(return_value=0)
    monkeypatch.setattr(cli.standalone, "_setup", run)
    assert cli.main() == 0
    run.assert_not_called()
    monkeypatch.chdir(home)
    assert cli.main() == 0
    run.assert_called_once()
    assert run.call_args.args[0].core.devices == home / "lsh_devices.toml"


def test_guided_build_uses_installed_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run setup with the copy that survives when the user removes the download."""
    home = tmp_path / "my home"
    archive = tmp_path / "download.pyz"
    archive.write_bytes(b"fixture")
    monkeypatch.setattr("sys.argv", [str(archive)])
    run = Mock(return_value=0)
    monkeypatch.setattr(cli, "run_or_print", run)
    assert (
        _dialog(
            home,
            monkeypatch,
            ["", "", "", "light", "R0", "", "wall_button", "A0", "", "", "", "n", "", "y"],
        )
        == 0
    )
    run.assert_called_once()
    assert run.call_args.args[0][1:] == [
        str(home / "lsh-stack.pyz"),
        "setup",
        "--config",
        str(home / "lsh_devices.toml"),
    ]
    assert "wall_button" in (home / "lsh_devices.toml").read_text()
    assert not (home / "bridge").exists()


def test_numbered_bridge_selection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An ordinal can select a controller whose key is itself a yes/no answer."""
    home = tmp_path / "home"
    answers = ["", "n", "y", "yes", ""] + [""] * 14
    assert _dialog(home, monkeypatch, [*answers, "1", "", "", "::1", "", "", "n", "", "n"]) == 0
    config = tomllib.loads((home / "lsh_stack.toml").read_text())
    assert config["bridge"]["selected_devices"] == ["n"]
    assert config["broker"]["host"] == "::1"


@pytest.mark.parametrize("with_bridge", [False, True])
def test_guided_controller_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    with_bridge: bool,
) -> None:
    """Keep local keys stable when a network name is required."""
    key = "piano-1_sala"
    home = tmp_path / "home"
    answers = ["", key, "", "luce", "R0", "", "tasto", "A0", "", ""]
    answers += ["y", "bad id", "-piano--1", "", "", ""] if with_bridge else [""]
    assert _dialog(home, monkeypatch, [*answers, "n", "", ""]) == 0
    source = home / "core" if with_bridge else home
    device = tomllib.loads((source / "lsh_devices.toml").read_text())["devices"][key]
    assert device["name"] == ("-piano--1" if with_bridge else key)
    readme = (home / "README.md").read_text()
    assert key not in readme
    assert "core list" in readme
    assert f"custom_lsh_device = {key}" in (source / "generated/platformio-core.ini").read_text()
    monkeypatch.chdir(home)
    capsys.readouterr()
    assert cli.main(["core", "list"]) == 0
    assert f"{key}: core_piano_1_sala" in capsys.readouterr().out
    wiring = source / "lsh_devices.toml"
    wiring.write_text(wiring.read_text().replace(key, "kitchen"))
    assert cli.main(["core", "list"]) == 0
    listed = capsys.readouterr().out
    assert "kitchen: core_kitchen" in listed
    assert key not in listed


@pytest.mark.parametrize(
    "conflict",
    ["core/src", "generated", "core/generated", "bridge/generated", ".lsh-stack/templates.json"],
)
def test_scaffold_conflict(tmp_path: Path, conflict: str) -> None:
    """Discover invalid parent paths and occupied manifests before creating the project."""
    occupied = tmp_path / conflict
    occupied.parent.mkdir(parents=True, exist_ok=True)
    occupied.write_text("custom")
    before = set(tmp_path.rglob("*"))
    assert cli.main(["new", str(tmp_path), "--bridge"]) == 2
    assert set(tmp_path.rglob("*")) == before
    assert occupied.read_text() == "custom"


def test_guided_controller_reprompts_before_scaffolding(capsys: pytest.CaptureFixture[str]) -> None:
    """Reserve the fleet name and avoid duplicate C++ macros before asking about pins."""
    answers = iter(["all", "room__a", "room---a", "k" * 33, "room_b"])
    key = wizard._name(lambda _: next(answers), "Core", {"room_a"}, controller=True)  # noqa: SLF001
    assert key == "room_b"
    output = capsys.readouterr().out
    assert output.count("Overlapping") == 2
    assert "every Bridge" in output
    assert "32 max" in output
    assert wizard._name(lambda _: "all", "relay", set()) == "all"  # noqa: SLF001


def test_partial_bridge_keeps_local_device_names_available() -> None:
    """Only one controller is online today. The second keeps its name for later."""
    answers = iter(["hall", "kitchen"])
    names = wizard._public_names(  # noqa: SLF001
        lambda _: next(answers), ["room_one", "hall", "room_two"], ["room_one"]
    )
    assert names == {"room_one": "kitchen", "hall": "hall"}
