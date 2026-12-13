"""Exercise the beginner paths without connecting to a board."""

from __future__ import annotations

import re
import shlex
import tomllib
from pathlib import Path
from unittest.mock import Mock

import pytest

from lsh_stack_config import cli

ROOT = Path(__file__).resolve().parents[1]


def _dialog(home: Path, monkeypatch: pytest.MonkeyPatch, answers: list[str]) -> int:
    stream = iter(answers)

    def answer(_: str) -> str:
        value = next(stream, None)
        if value is None:
            raise EOFError
        return value

    monkeypatch.setattr("builtins.input", answer)
    return cli.main(["new", str(home), "--guided"])


@pytest.mark.parametrize(
    "answers",
    [
        ["n"],
        ["", ":quit"],
        ["", "panel", "", "light"],
        ["", "", "", "light", "R0", "", "wall", "A0", "", "", "", "n"],
    ],
)
def test_cancel_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answers: list[str]
) -> None:
    """Reject unsupported hardware, explicit cancellation, EOF and declined reviews."""
    home = tmp_path / "home"
    assert _dialog(home, monkeypatch, answers) == 2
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
        "mqtt://user:pass@localhost",
        "localhost",
        "70000",
        "1883",
        "alice",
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
    assert config["deploy"]["bridge"]["ota"] == {
        "broker_host": "localhost",
        "broker_port": 1883,
        "broker_username": "alice",
        "broker_password_env": "LSH_OTA_PASSWORD",
    }
    assert "kitchen, hall" in (home / "README.md").read_text()
    output = capsys.readouterr().out
    assert "second (A1) -> light (R0)" in output
    assert output.count("Use a-z and 0-9") == 1
    assert output.count("Use a-z, 0-9 and _") == 1
    assert output.count("already in use") == 2
    assert output.count("Available pins on this controller: R1, R2") == 1
    assert output.count("Available pins on this controller: A1, A2") == 1
    assert "user:pass" not in output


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
            ["", "", "", "light", "R0", "", "wall_button", "A0", "", "", "", "", "y"],
        )
        == 0
    )
    run.assert_called_once()
    assert run.call_args.args[0][1:] == [
        str(home / "lsh-stack.pyz"),
        "setup",
        "--config",
        str(home / "lsh_stack.toml"),
    ]
    assert "wall_button" in (home / "core/lsh_devices.toml").read_text()
