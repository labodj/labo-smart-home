"""Check decisions at the same CLI boundary through which users approve a local operation."""

from __future__ import annotations

import shlex
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from lsh_stack_config import cli, cli_runtime, scaffold
from lsh_stack_config.core_inputs import BUILD_NOTE, build_note, wiring_hashes
from lsh_stack_config.platformio_utils import read_platformio_config
from lsh_stack_config.scaffold_templates import CORE_BASELINE

_TOOL = Path(__file__).parents[2] / "lsh-core/tools/generate_lsh_static_config.py"
_WIRING = """schema_version = 3
preset = "controllino-maxi/fast-msgpack"

[generator]
id_lock_file = "my-assignments.lock.toml"

[devices.kitchen.actuators.light]
pin = "R0"
[devices.kitchen.actuators.desk]
pin = "R1"
[devices.kitchen.buttons.wall]
pin = "A0"
short = "light"

[devices.hall.actuators.lamp]
pin = "R0"
[devices.hall.buttons.wall]
pin = "A0"
short = "lamp"
"""


def _snapshot(root: Path) -> dict[Path, tuple[int, bytes]]:
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("mode", ["core", "bridge"])
@pytest.mark.parametrize("kind", ["file", "link", "dangling"])
def test_new_preserves_orphaned_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, kind: str
) -> None:
    """Even a partial restore is an existing installation. No writes may precede this check."""
    root = tmp_path / "home"
    project = root if mode == "core" else root / "core"
    project.mkdir(parents=True)
    lock = project / "lsh_devices.lock.toml"
    backup = tmp_path / "backup.toml"
    if kind != "dangling":
        backup.write_text(
            "schema_version = 1\n[devices.panel.actuators]\nlight = 23\n"
            "[devices.hall.actuators]\nlamp = 8\n"
        )
    if kind == "file":
        lock.write_bytes(backup.read_bytes())
    else:
        lock.symlink_to(backup)
    monkeypatch.setenv("LSH_CORE_TOOL", str(_TOOL))
    monkeypatch.chdir(root)
    before = _snapshot(tmp_path)
    assert cli.main(["new", ".", f"--{mode}"]) == 2
    assert before == _snapshot(tmp_path)
    assert lock.is_symlink() == (kind != "file")
    assert not (project / "include").exists()


@pytest.mark.parametrize("change", ["redirect", "local", "generated", "lock"])
def test_confirm_generation_for_one_installation_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    """The command can stay 'generate' while its inputs or output paths change."""
    monkeypatch.setenv("LSH_CORE_TOOL", str(_TOOL))
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: None)
    monkeypatch.setattr(sys, "argv", ["lsh-stack"])
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    for folder in ("A", "B"):
        assert cli.main(["new", str(tmp_path / folder), "--bridge"]) == 0
    monkeypatch.chdir(tmp_path / "A")
    config = Path("lsh_stack.toml")
    config.write_text(
        config.read_text().replace("[bridge]", '[bridge]\nbootstrap_request_interval = "2s"')
    )
    after_edit = {}

    def edit(_: str) -> str:
        if change == "redirect":
            config.write_text(
                config.read_text() + '\n[platformio]\nbridge_project = "../B/bridge"\n'
            )
        elif change == "local":
            Path("bridge/platformio.local.experiment.ini").write_text(
                "[local]\nflags = -D DEBUG_TEST\n"
            )
        else:
            path = Path(
                "bridge/generated/platformio-bridge.ini"
                if change == "generated"
                else "core/lsh_devices.lock.toml"
            )
            path.write_text(path.read_text() + "\n")
        after_edit.update(_snapshot(tmp_path))
        return "yes"

    monkeypatch.setattr("builtins.input", edit)
    assert cli.main() == 2
    assert _snapshot(tmp_path) == after_edit
    assert cli.main(["check", "--config", "../B/lsh_stack.toml", "--generated"]) == 0


def test_literal_project_directory_in_extra_configs(tmp_path: Path) -> None:
    """Brackets in a project path must not select a neighbour's hardware."""
    for folder, pin in (("House [1]", "17"), ("House 1", "16")):
        root = tmp_path / folder
        root.mkdir()
        (root / "platformio.ini").write_text(
            "[platformio]\nextra_configs = platformio.local*.ini\n"
        )
        (root / "platformio.local.ini").write_text(f"[hardware]\nrx_pin = {pin}\n")
    ini = read_platformio_config(tmp_path / "House [1]")
    assert ini is not None
    assert ini.get("hardware", "rx_pin") == "17"


def test_failed_initial_build_keeps_wiring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The retained project is useful even when compilation fails."""
    monkeypatch.setenv("LSH_CORE_TOOL", str(_TOOL))
    monkeypatch.setattr("builtins.input", lambda _: "")
    monkeypatch.setattr(cli, "build_now", lambda: True)
    monkeypatch.setattr(cli, "setup_platformio", lambda _: None)
    monkeypatch.setattr(cli.standalone, "setup_platformio", lambda _: None)
    assert cli.main(["new", str(tmp_path / "project")]) == 1
    output = capsys.readouterr().out
    assert "Initial wiring" in output
    assert "wall_button (A0)" in output
    assert "Resume from the saved project" in output
    assert "After a separate USB upload" not in output


@pytest.fixture(params=["core", "bridge"])
def installation(
    tmp_path: Path, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Two built Maxi controllers. Generated files and lock come from the real Core."""
    root = tmp_path / "L'impianto"
    source = scaffold.write_starter(root, mode=request.param).core.devices
    monkeypatch.setenv("LSH_CORE_TOOL", str(_TOOL))
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["pio"])
    monkeypatch.setattr(sys, "argv", ["lsh-stack"])
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.chdir(root)
    source.write_text(_WIRING)
    assert cli.main(["generate"]) == 0
    for key, digest in wiring_hashes(source).items():
        path = source.parent / f".pio/build/core_{key}/firmware.hex"
        path.parent.mkdir(parents=True)
        path.write_text(key)
        path.with_name(BUILD_NOTE).write_text(build_note(digest, path))
    if request.param == "bridge":
        binary = root / "bridge/.pio/build/bridge_release/firmware.bin"
        binary.parent.mkdir(parents=True)
        binary.touch()
    return source


def test_confirm_exact_local_edit(
    installation: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Only 'yes' can run the exact advertised command. The sibling and Bridge stay untouched."""
    run = Mock(return_value=0)
    monkeypatch.setattr(cli, "run_or_print", run)
    prompt = Mock(side_effect=AssertionError("unexpected question"))
    monkeypatch.setattr("builtins.input", prompt)
    assert cli.main() == 0
    prompt.assert_not_called()
    installation.write_text(_WIRING.replace('short = "light"', 'short = "desk"'))
    before = _snapshot(Path.cwd())
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    command = capsys.readouterr().out.split("next action:\n- run ")[1].strip()
    assert shlex.split(command)[-3:] == ["core", "build", "kitchen"]
    assert cli.main(["doctor"]) == 1
    assert command in capsys.readouterr().out
    for answer, expected in (
        ("", 0),
        ("n", 0),
        ("yes please", 0),
        (EOFError(), 0),
        (KeyboardInterrupt(), 130),
    ):
        prompt.side_effect = [answer]
        assert cli.main() == expected
        assert command in capsys.readouterr().out
        run.assert_not_called()
        assert _snapshot(Path.cwd()) == before
    prompt.side_effect = ["yes"]
    assert cli.main() == 0
    output = capsys.readouterr().out
    assert command in output
    assert "targets: core_kitchen\n" in output
    run.assert_called_once_with(
        ["pio", "run", "-d", str(installation.parent), "-e", "core_kitchen"],
        dry_run=False,
    )
    assert _snapshot(Path.cwd()) == before


def test_invalid_wiring_never_offers_a_build(
    installation: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A completed status is distinct from a successful configuration check."""
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("unexpected confirmation"))
    installation.write_text(_WIRING + '[devices.hall.buttons.second]\npin="A0"\nshort="lamp"\n')
    before = _snapshot(Path.cwd())
    capsys.readouterr()
    for args, code in ((["status"], 0), (["doctor"], 1), (None, 0)):
        assert cli.main(args) == code
        out = capsys.readouterr().out
        assert "lsh_devices.toml" in out
        assert "hall.buttons.second.pin" in out
        assert "hall.buttons.wall.pin" in out
        assert " build " not in out
        assert " generate\n" not in out
    assert before == _snapshot(Path.cwd())


def test_custom_lock_recovery(
    installation: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Lost or unreadable automatic wire IDs need the original backup, never a new allocation."""
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("unexpected confirmation"))
    lock = installation.with_name("my-assignments.lock.toml")
    original = lock.read_bytes()
    lock.unlink()
    capsys.readouterr()
    for damaged in (None, b"\xff", b"schema_version = 1\n"):
        if damaged is not None:
            lock.write_bytes(damaged)
        before = _snapshot(Path.cwd())
        assert cli.main() == 0
        out = capsys.readouterr().out
        assert f"restore the ID lock from backup at {lock.relative_to(Path.cwd())}" in out
        assert "--regenerate-ids" not in out
        assert " generate\n" not in out
        assert before == _snapshot(Path.cwd())
    lock.write_bytes(original)
    assert cli.main(["check", "--generated"]) == 0
    assert lock.read_bytes() == original


def test_locked_id_conflict_is_a_wiring_error(
    installation: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Assigning another output's stable ID explicitly cannot be fixed by restoring the lock."""
    installation.write_text(_WIRING.replace('pin = "R1"', 'pin = "R1"\nid = 1'))
    before = _snapshot(Path.cwd())
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    status = capsys.readouterr().out
    assert "conflicts with another ID" in status
    assert "restore the ID lock" not in status
    assert before == _snapshot(Path.cwd())


def test_incomplete_generator_is_not_a_stale_header(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An import failure also exits with 1. It cannot authorize a build."""
    source = scaffold.write_starter(tmp_path / "home", mode="core").core.devices
    tool = tmp_path / "tools/generate_lsh_static_config.py"
    tool.parent.mkdir()
    (tmp_path / "library.json").write_text('{"name":"lsh-core","version":"' + CORE_BASELINE + '"}')
    tool.write_text(
        "import sys\nif '--check' in sys.argv:\n"
        "    import missing_generator_module\nprint('panel')\n"
    )
    monkeypatch.setenv("LSH_CORE_TOOL", str(tool))
    monkeypatch.chdir(source.parent)
    before = _snapshot(Path.cwd())
    assert cli.main(["status"]) == 0
    report = capsys.readouterr().out
    assert "missing_generator_module" in report
    assert "configuration: valid" not in report
    assert "core build" not in report
    assert cli.main(["doctor"]) == 1
    assert before == _snapshot(Path.cwd())


@pytest.mark.parametrize(("key", "profile"), [("panel", "unknown"), ("missing", "release")])
def test_bad_selection_before_install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    key: str,
    profile: str,
) -> None:
    """Status is available offline even when a profile or device has been renamed."""
    monkeypatch.delenv("LSH_CORE_TOOL", raising=False)
    source = scaffold.write_starter(tmp_path / "home", mode="bridge").path
    source.write_text(source.read_text() + f'\n[bridge.devices.{key}]\nprofiles = ["{profile}"]\n')
    monkeypatch.chdir(source.parent)
    assert cli.main(["status"]) == 0
    report = capsys.readouterr().out
    assert "configuration: invalid" in report
    assert "unknown" in report
    assert key in report
    assert " setup\n" not in report


@pytest.mark.parametrize("mode", ["core", "bridge"])
def test_recovery_keeps_explicit_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mode: str,
) -> None:
    """A suggested setup must not select the current working directory's project."""
    monkeypatch.delenv("LSH_CORE_TOOL", raising=False)
    monkeypatch.chdir(tmp_path)
    scaffold.write_starter(tmp_path / "home", mode="core")
    source = scaffold.write_starter(tmp_path / "home/other", mode=mode).path
    monkeypatch.chdir(tmp_path / "home")
    assert cli.main(["check", "--config", str(source), "--generated"]) == 2
    assert f"setup --config other/{source.name}" in capsys.readouterr().err


def test_changed_selection_during_prompt(
    installation: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A confirmation cannot silently change targets."""
    installation.write_text(_WIRING.replace('short = "light"', 'short = "desk"'))
    monkeypatch.setattr(cli, "run_or_print", lambda *_a, **_kw: pytest.fail("unexpected build"))

    def edit(_: str) -> str:
        installation.write_text(_WIRING.replace('pin = "A0"', 'pin = "A1"'))
        return "y"

    monkeypatch.setattr("builtins.input", edit)
    assert cli.main() == 2


def test_confirmation_generates_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A different shared contract requires a new inspection before selecting any firmware."""
    root = tmp_path / "stack"
    monkeypatch.setenv("LSH_CORE_TOOL", str(_TOOL))
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: None)
    monkeypatch.setattr(sys, "argv", ["lsh-stack"])
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr(cli, "run_or_print", lambda *_a, **_kw: pytest.fail("unexpected build"))
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.chdir(root)
    lock = root / "core/lsh_devices.lock.toml"
    original = lock.read_bytes()
    lock.unlink()  # All IDs in this example are explicit, even on a previously generated stack.
    prompt = Mock(side_effect=["y"])
    monkeypatch.setattr("builtins.input", prompt)
    capsys.readouterr()
    assert cli.main() == 0
    assert " generate\n" in capsys.readouterr().out
    assert lock.read_bytes() == original
    prompt.assert_called_once()
    config = root / "lsh_stack.toml"
    config.write_text(
        config.read_text().replace("[bridge]", '[bridge]\nbootstrap_request_interval = "2s"')
    )
    prompt.reset_mock()
    prompt.side_effect = ["yes"]
    assert cli.main() == 0
    prompt.assert_called_once()
    assert " generate\n" in capsys.readouterr().out
    assert cli.main(["check", "--generated"]) == 0
    assert lock.read_bytes() == original
    assert cli.main() == 0
    assert "install PlatformIO" in capsys.readouterr().out
    prompt.assert_called_once()
