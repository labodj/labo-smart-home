"""Operational CLI safety and generated PlatformIO tasks, without real hardware."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from lsh_stack_config import cli, cli_runtime, development, scaffold
from lsh_stack_config.development import switch_dependencies
from lsh_stack_config.errors import StackConfigError
from lsh_stack_config.parser import load_stack_config
from lsh_stack_config.render import _helper
from lsh_stack_config.scaffold_templates import BRIDGE_BASELINE, CORE_BASELINE, HOMIE_BASELINE


def _local_repositories(root: Path) -> Path:
    for name, version in (
        ("lsh-core", CORE_BASELINE),
        ("lsh-bridge", BRIDGE_BASELINE),
        ("homie-esp8266", HOMIE_BASELINE),
    ):
        path = root / name
        path.mkdir(parents=True)
        (path / "library.json").write_text(
            json.dumps(
                {"version": version, "name": "homie-v5" if name == "homie-esp8266" else name}
            )
        )
    tool = root / "lsh-core" / "tools" / "generate_lsh_static_config.py"
    tool.parent.mkdir()
    tool.touch()
    return tool


@pytest.mark.parametrize("mode", ["core", "bridge"])
def test_dev_can_detach_an_incompatible_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """A checkout can change branches after it was linked."""
    root = tmp_path / "home"
    scaffold.write_starter(root, mode=mode)
    repo = tmp_path / "repos"
    _local_repositories(repo)
    monkeypatch.chdir(root)
    monkeypatch.delenv("LSH_CORE_TOOL", raising=False)
    select = ["dev", "local", "core", "--repositories-root", str(repo), "--no-build"]
    assert cli.main(select) == 0
    (repo / "lsh-core/library.json").write_text('{"name":"lsh-core","version":"6.0.0"}')
    link = (root if mode == "core" else root / "core") / "platformio.local.lsh.ini"
    assert cli.main(["dev", "status"]) == 0
    assert cli.main(["dev", "release", "core", "--no-build"]) == 0
    assert not link.exists()
    assert cli.main(select) == 2
    assert not link.exists()


def test_dev_selects_libraries_independently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Changing one source preserves the other selections, custom settings and build cache."""
    root = tmp_path / "home"
    scaffold.write_starter(root, mode="bridge")
    config = load_stack_config(root / "lsh_stack.toml")
    repo = tmp_path / "local repos"
    generator = _local_repositories(repo)
    personal = root / "bridge/platformio.local.ini"
    personal.write_text("[env]\nmonitor_speed = 115200\n")
    firmware = root / "core/.pio/build/example/firmware.hex"
    firmware.parent.mkdir(parents=True)
    firmware.touch()
    user_files = {
        p: p.read_bytes()
        for p in (personal, firmware, root / "core/platformio.ini", root / "bridge/platformio.ini")
    }
    monkeypatch.chdir(root)
    local = ["--repositories-root", str(repo), "--no-build"]
    assert cli.main(["dev", "local", "core", *local]) == 0
    assert development.project_tools(root / "core", "core", Path("tools") / generator.name) == (
        generator,
    )
    assert cli.main(["dev", "local", "homie", *local]) == 0
    assert development.dependency_modes(config) == {
        "core": repo / "lsh-core",
        "bridge": None,
        "homie": repo / "homie-esp8266",
    }
    assert cli.main(["dev", "local", *local]) == 0
    assert cli.main(["dev", "release", "homie", "--no-build"]) == 0
    assert development.dependency_modes(config) == {
        "core": repo / "lsh-core",
        "bridge": repo / "lsh-bridge",
        "homie": None,
    }
    assert cli.main(["dev", "status"]) == 0
    status = capsys.readouterr().out
    assert f"bridge: local {repo / 'lsh-bridge'}" in status
    assert "homie: release" in status
    (repo / "lsh-bridge").rename(repo / "moved")
    assert cli.main(["dev", "status"]) == 1
    assert "checkout missing" in capsys.readouterr().out
    assert cli.main(["dev", "release", "--no-build"]) == 0
    assert not any(development.dependency_modes(config).values())
    assert development.project_tools(root / "core", "core", Path("tools") / generator.name) == ()
    assert {p: p.read_bytes() for p in user_files} == user_files


def test_standalone_dev_keeps_explicit_generator_and_local_edits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Protect the generator override and edits to a managed library list."""
    root = tmp_path / "home"
    scaffold.write_starter(root, mode="core")
    generator = _local_repositories(tmp_path)
    monkeypatch.chdir(root)
    override = root / "platformio.local.lsh.ini"
    monkeypatch.setenv("LSH_CORE_TOOL", str(generator))
    assert cli.main(["dev", "local", "--no-build"]) == 2
    assert os.environ["LSH_CORE_TOOL"] == str(generator)
    monkeypatch.delenv("LSH_CORE_TOOL")
    assert cli.main(["dev", "local", "bridge", "--no-build"]) == 2
    assert not override.exists()
    assert cli.main(["dev", "local", "--no-build"]) == 0
    edited = override.read_text() + "monitor_speed = 9600\n"
    override.write_text(edited)
    assert cli.main(["dev", "release", "--no-build"]) == 2
    assert override.read_text() == edited


@pytest.mark.parametrize(
    ("targets", "built"), [([], "all"), (["core"], "core"), (["bridge", "homie"], "bridge")]
)
def test_dev_build_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, targets: list[str], built: str
) -> None:
    """Rebuild only the affected firmware and propagate a failed build."""
    root = tmp_path / "home"
    scaffold.write_starter(root, mode="bridge")
    _local_repositories(tmp_path)
    monkeypatch.chdir(root)
    calls = []

    def setup(_args: object, *, bridge_only: bool = False) -> int:
        calls.append("bridge" if bridge_only else "all")
        return 9

    monkeypatch.setattr(cli, "_setup", setup)
    main = cli.main

    def nested(args: list[str]) -> int:
        assert args[:3] == ["core", "build", "--all"]
        calls.append("core")
        return 9

    monkeypatch.setattr(cli, "main", nested)
    assert main(["dev", "local", *targets]) == 9
    assert main(["dev", "release", *targets]) == 9
    assert calls == [built, built]


def test_switch_rolls_back_both_files_on_write_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed second write leaves neither project in an unintended dependency mode."""
    installation = tmp_path / "home"
    scaffold.write_starter(installation, mode="bridge")
    _local_repositories(tmp_path / "repos")
    config = load_stack_config(installation / "lsh_stack.toml")
    original_write = development._atomic_write  # noqa: SLF001 - inject a disk failure
    blocked = installation / "bridge" / "platformio.local.lsh.ini"

    def write(
        path: Path,
        text: str,
    ) -> None:
        if path == blocked:
            raise OSError("simulated full disk")
        original_write(path, text)

    monkeypatch.setattr(development, "_atomic_write", write)
    with pytest.raises(OSError, match="simulated full disk"):
        switch_dependencies(config, tmp_path / "repos", local=True)
    assert not (installation / "core" / "platformio.local.lsh.ini").exists()
    assert not blocked.exists()


@pytest.mark.parametrize("problem", ["invalid-ini", "missing-library", "invalid-override"])
def test_dev_rejects_invalid_input_without_switching(tmp_path: Path, problem: str) -> None:
    """Broken or incomplete custom configs fail before either project's overrides change."""
    installation = tmp_path / "home"
    scaffold.write_starter(installation, mode="bridge")
    _local_repositories(tmp_path / "repos")
    config = load_stack_config(installation / "lsh_stack.toml")
    ini = installation / "bridge" / "platformio.ini"
    override = ini.with_name("platformio.local.ini")
    previous = override.read_bytes()
    if problem == "invalid-ini":
        ini.write_text("missing section header\n")
    elif problem == "missing-library":
        ini.write_text(
            "\n".join(line for line in ini.read_text().splitlines() if "homie-v5" not in line)
        )
    else:
        override.write_bytes(b"\xff")
    with pytest.raises(StackConfigError, match=r"Cannot read|Declare lib_deps"):
        switch_dependencies(config, tmp_path / "repos", local=True)
    assert not (installation / "core" / "platformio.local.lsh.ini").exists()
    if problem == "invalid-override":
        assert override.read_bytes() == b"\xff"
    else:
        assert override.read_bytes() == previous


def test_core_batch_tasks_use_same_profile_without_shell_or_upload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Execute the generated SCons actions, verifying actual argv and failure propagation."""
    tasks = {}
    names = "core_panel_debug core_lights_debug"
    environment = SimpleNamespace(
        GetProjectOption=lambda *_args: names,
        subst=lambda _arg: str(tmp_path / "project with spaces"),
        AddCustomTarget=lambda **kwargs: tasks.update({kwargs["name"]: kwargs}),
    )
    namespace = {"env": environment, "Import": lambda _name: None}
    exec(_helper("platformio_core_targets.py"), namespace)  # noqa: S102 - generated source under test.
    calls = []

    def call(argv: list[str], **kwargs: object) -> int:
        calls.append((argv, kwargs))
        return 8

    monkeypatch.setattr(subprocess, "call", call)
    for name in ("lsh_core_build_all", "lsh_core_clean_all"):
        assert tasks[name]["actions"]([name], [], environment) == 8
    base = [
        sys.executable,
        "-m",
        "platformio",
        "run",
        "-e",
        "core_panel_debug",
        "-e",
        "core_lights_debug",
    ]
    assert calls == [
        (base, {"cwd": str(tmp_path / "project with spaces")}),
        ([*base, "-t", "clean"], {"cwd": str(tmp_path / "project with spaces")}),
    ]
    names = ""
    with pytest.raises(RuntimeError, match="Missing controller environments"):
        tasks["lsh_core_build_all"]["actions"](["lsh_core_build_all"], [], environment)
    assert len(calls) == 2


def test_platformio_short_alias_and_dry_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pio alias works; preview never starts a subprocess or requires an installation."""
    monkeypatch.setattr(
        cli_runtime.shutil, "which", lambda name: "/bin/pio" if name == "pio" else None
    )
    assert cli_runtime.platformio_invocation() == ["/bin/pio"]
    monkeypatch.setattr(
        cli_runtime, "platformio_invocation", lambda: pytest.fail("unexpected probe")
    )
    assert cli_runtime.required_platformio_invocation(dry_run=True) == ["platformio"]
