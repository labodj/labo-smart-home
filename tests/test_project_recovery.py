"""Recovery, generator choice and rebuild hints at the public project boundary."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from lsh_stack_config import build_info, cli, cli_runtime, operations
from lsh_stack_config.core_export import installed_lsh_core_tools
from lsh_stack_config.core_inputs import BUILD_NOTE, build_note, wiring_hashes
from lsh_stack_config.errors import StackConfigError
from lsh_stack_config.models import CoreSettings, StackConfig
from lsh_stack_config.scaffold_templates import CORE_BASELINE

TOOL = Path(__file__).parents[2] / "lsh-core/tools/generate_lsh_static_config.py"


@pytest.mark.parametrize("version", ["", "2", '"3"', "3.0", "true"])
@pytest.mark.parametrize("source", ["lsh_devices.toml", "core/lsh_devices.toml", "lsh_stack.toml"])
def test_schema_checked_before_any_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    source: str,
    version: str,
) -> None:
    """Version errors leave the installation intact, including timestamps."""
    root = tmp_path / "home"
    mode = "--core" if source == "lsh_devices.toml" else "--bridge"
    assert cli.main(["new", str(root), mode]) == 0
    monkeypatch.chdir(root)
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    file = root / source
    field = f"schema_version = {version}" if version else ""
    file.write_text(file.read_text().replace("schema_version = 3", field))
    before = _files(root)
    for command in (
        ["core", "build", "panel"],
        ["generate"],
        ["templates", "apply"],
        ["setup"],
        ["bridge", "add", "panel"],
        ["dev", "release", "--no-build"],
    ):
        assert cli.main(command) == 2
        error = capsys.readouterr().err
        assert file.name in error
        assert "schema_version = 3" in error
        assert _files(root) == before


def _files(root: Path) -> dict[Path, tuple[bytes, int]]:
    return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("mode", ["--core", "--bridge"])
@pytest.mark.parametrize("source", ["cache", "explicit", "override", "rejected"])
def test_template_upgrade_checks_the_pending_core(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, source: str
) -> None:
    """Only a pristine recorded template can migrate an obsolete release pin."""
    root = tmp_path / "home"
    monkeypatch.delenv("LSH_CORE_TOOL", raising=False)
    assert cli.main(["new", str(root), mode]) == 0
    monkeypatch.chdir(root)
    project = root if mode == "--core" else root / "core"
    ini = project / "platformio.ini"
    current = ini.read_text()
    old = current.replace(CORE_BASELINE, "6.0.0")
    ini.write_text(old)
    manifest = root / ".lsh-stack/templates.json"
    data = json.loads(manifest.read_text())
    relative = ini.relative_to(root).as_posix()
    data["files"][relative] = hashlib.sha256(old.encode()).hexdigest()
    manifest.write_text(json.dumps(data))
    stale = project / ".pio/libdeps/test/lsh-core"
    tool = stale / "tools/generate_lsh_static_config.py"
    tool.parent.mkdir(parents=True)
    tool.write_text("raise SystemExit('must not run')")
    (stale / "library.json").write_text('{"name":"lsh-core","version":"6.0.0"}')
    if source == "explicit":
        monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    elif source == "rejected":
        monkeypatch.setenv("LSH_CORE_TOOL", str(tool))
    elif source == "override":
        (project / "platformio.local.old.ini").write_text(
            "[common_base]\nlib_deps = labodj/lsh-core @ 6.0.0\n"
        )
    before = _files(root)
    assert cli.main(["templates", "diff"]) == 1
    assert _files(root) == before
    if source in {"override", "rejected"}:
        assert cli.main(["templates", "apply"]) == 2
        assert _files(root) == before
        return
    assert cli.main(["templates", "apply"]) == 0
    assert ini.read_text() == current
    backups = list((root / ".lsh-stack/backups").glob(f"*/{relative}"))
    assert len(backups) == 1
    assert backups[0].read_text() == old
    assert cli.main(["templates", "check"]) == 0
    assert cli.main(["templates", "apply"]) == 0
    assert all(
        (path.read_bytes(), path.stat().st_mtime_ns) == content
        for path, content in before.items()
        if path not in {ini, manifest}
    )


@pytest.mark.parametrize(
    "selection",
    ["pin", "configured", "environment", "linked", "installed", "package", "unversioned", "patch"],
)
def test_incompatible_generator_cannot_run_or_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    selection: str,
) -> None:
    """Check the generator regardless of how its path was selected."""
    root = tmp_path / "home"
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.chdir(root)
    monkeypatch.delenv("LSH_CORE_TOOL", raising=False)
    library = (
        root / "core/.pio/libdeps/test/lsh-core" if selection == "installed" else tmp_path / "local"
    )
    tool = library / "tools/generate_lsh_static_config.py"
    tool.parent.mkdir(parents=True)
    tool.write_text("raise SystemExit('wrong generator executed')")
    version = "5.0.0"
    package = "lsh-core"
    if selection == "package":
        package, version = "unrelated", CORE_BASELINE
    elif selection == "patch":
        version = CORE_BASELINE.rpartition(".")[0] + ".99"
    if selection != "unversioned":
        (library / "library.json").write_text(json.dumps({"name": package, "version": version}))
    ini = root / "core/platformio.ini"
    if selection == "pin":
        ini.write_text(ini.read_text().replace(CORE_BASELINE, "5.0.0"))
    if selection == "configured":
        stack = root / "lsh_stack.toml"
        stack.write_text(stack.read_text().replace("[core]", f'[core]\ntool = "{tool.as_posix()}"'))
    if selection in {"environment", "package", "unversioned", "patch"}:
        monkeypatch.setenv("LSH_CORE_TOOL", str(tool))
    if selection == "linked":
        ini.write_text(
            ini.read_text().replace(
                f"labodj/lsh-core @ {CORE_BASELINE}", "lsh-core=symlink://../../local"
            )
        )
    if selection == "installed":
        ini.write_text(
            ini.read_text().replace(f"labodj/lsh-core @ {CORE_BASELINE}", "labodj/lsh-core")
        )
    before = _files(root)
    for args in (["templates", "apply"], ["setup"], ["generate"], ["core", "build", "panel"]):
        assert cli.main(args) == 2
        error = capsys.readouterr().err
        expected = (
            f"project requires {CORE_BASELINE}" if selection == "patch" else "requires lsh-core"
        )
        assert expected in error
        assert "wrong generator executed" not in error
        assert before == _files(root)


@pytest.mark.parametrize(
    "lock_text",
    [
        "schema_version = 1\n",
        "schema_version = 1\n[devices.panel.actuators]\n",
        "schema_version = 1\n[devices.Panel.actuators]\nlight=7\n"
        "[devices.panel.actuators]\nlight=1\n",
    ],
)
def test_core_refuses_incomplete_or_ambiguous_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    lock_text: str,
) -> None:
    """Propagate lock errors from the selected Core without replacing any files."""
    root = tmp_path / "home"
    assert cli.main(["new", str(root), "--core"]) == 0
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    monkeypatch.chdir(root)
    source = root / "lsh_devices.toml"
    source.write_text(source.read_text().replace("id = 1\n", "", 1))
    (root / "lsh_devices.lock.toml").write_text(lock_text)
    before = _files(root)
    assert cli.main(["generate"]) == 2
    assert "Restore the ID lock" in capsys.readouterr().err
    assert _files(root) == before


@pytest.mark.parametrize(
    "artifact", [".lsh-stack/build.txt", "core/.pio/build/core_panel/firmware.hex"]
)
def test_partial_restore_with_separate_wiring_folder(
    tmp_path: Path,
    artifact: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Pass the build path to the Core even when the wiring is stored elsewhere."""
    root = tmp_path / "home"
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    monkeypatch.chdir(root)
    plans = root / "plans"
    plans.mkdir()
    source = (root / "core/lsh_devices.toml").rename(plans / "lsh_devices.toml")
    stack = root / "lsh_stack.toml"
    stack.write_text(
        stack.read_text().replace("core/lsh_devices.toml", "plans/lsh_devices.toml")
        + '\n[platformio]\ncore_project = "core"\n'
    )
    marker = root / artifact
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    command = ["core", "build", "panel", "--dry-run"]
    assert cli.main(command) == 0  # Fully explicit IDs can reconstruct the lock.
    source.write_text(source.read_text().replace("id = 1\n", "", 1))
    before = _files(root)
    for args in (command, ["generate"]):
        assert cli.main(args) == 2
        assert "Restore the ID lock" in capsys.readouterr().err
        assert _files(root) == before


def test_select_pinned_version(tmp_path: Path) -> None:
    """Neither alphabetical order nor a stale package can select a generator."""

    def install(env: str, version: str) -> Path:
        root = tmp_path / ".pio/libdeps" / env / "lsh-core"
        tool = root / "tools/generate_lsh_static_config.py"
        tool.parent.mkdir(parents=True)
        tool.write_text("pass")
        (root / "library.json").write_text(json.dumps({"name": "lsh-core", "version": version}))
        return tool

    install("aaa", "4.0.7")
    ini = tmp_path / "platformio.ini"
    ini.write_text(f"[env]\nlib_deps = other@1.2.3, labodj/lsh-core @ {CORE_BASELINE} ; pinned\n")
    assert not installed_lsh_core_tools(tmp_path)
    selected = install("zzz", CORE_BASELINE)
    assert installed_lsh_core_tools(tmp_path) == (selected,)
    ini.unlink()
    with pytest.raises(StackConfigError, match="Different lsh-core"):
        installed_lsh_core_tools(tmp_path)
    ini.write_text("[env]\nlib_deps = lsh-core = symlink://../local # active project\n")
    tool = tmp_path.parent / "local/tools/generate_lsh_static_config.py"
    assert installed_lsh_core_tools(tmp_path) == (tool,)
    ini.write_text(f"[env]\nlib_deps = labodj/lsh-core @ {CORE_BASELINE}\n")
    fork = install("bbb", CORE_BASELINE)
    (fork.parent / "parser.py").write_text("different = True")
    with pytest.raises(StackConfigError, match="Different lsh-core"):
        installed_lsh_core_tools(tmp_path)


def test_separate_project_never_runs_a_generator_from_the_wiring_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without the selected package, listing is offline and generation waits for setup."""
    project = tmp_path / "home"
    assert cli.main(["new", str(project), "--bridge"]) == 0
    monkeypatch.delenv("LSH_CORE_TOOL", raising=False)
    monkeypatch.chdir(project)
    source = project / "lsh_stack.toml"
    plans = project / "plans"
    plans.mkdir()
    (project / "core/lsh_devices.toml").rename(plans / "lsh_devices.toml")
    source.write_text(
        source.read_text().replace("core/lsh_devices.toml", "plans/lsh_devices.toml")
        + '\n[platformio]\ncore_project = "core"\n'
    )
    stale = plans / ".pio/libdeps/old/lsh-core/tools/generate_lsh_static_config.py"
    stale.parent.mkdir(parents=True)
    stale.write_text("raise SystemExit('wrong project')")
    assert cli.main(["core", "list"]) == 0
    assert "panel" in capsys.readouterr().out
    assert cli.main(["generate"]) == 2
    assert "cannot find lsh-core generator" in capsys.readouterr().err


def test_build_receipt_excludes_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only numeric versions and names belong in the portable setup inventory."""

    def query(command: list[str]) -> str:
        if "--version" in command:
            return "PlatformIO Core, version 6.2.0"
        return (
            "Platform atmelavr @ 5.3.0 (required: https://user:token@private.invalid/)\n"
            f"└── lsh-core @ {CORE_BASELINE} (required: symlink:///private/folder)\n"
            "Do not copy this arbitrary line or password=secret"
        )

    monkeypatch.setattr(build_info, "_query", query)
    source = tmp_path / "lsh_devices.toml"
    config = StackConfig(path=source, core=CoreSettings(source))
    firmware = tmp_path / "custom/core_panel/firmware.hex"
    firmware.parent.mkdir(parents=True)
    firmware.touch()
    build_info.record_setup(config, ["pio"], [firmware])
    receipt = tmp_path / ".lsh-stack/build.txt"
    contents = receipt.read_text()
    for entry in ("PlatformIO 6.2.0", "atmelavr 5.3.0", f"lsh-core {CORE_BASELINE}"):
        assert entry in contents
    for secret in ("user", "token", "private", "password", "secret"):
        assert secret not in contents
    receipt.write_text("keep my notes")
    build_info.record_setup(config, ["pio"], [firmware])
    assert receipt.read_text() == "keep my notes"


def test_changes_have_separate_destinations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A local threshold, a network rule and a Bridge setting need different work."""
    root = tmp_path / "home"
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["pio"])
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.chdir(root)
    source = root / "core/lsh_devices.toml"
    source.write_text(
        source.read_text()
        + 'long = { after = "850ms", targets = "light", network = true }\n'
        + '[devices.hall.actuators.lamp]\npin = "R1"\n'
        + '[devices.hall.buttons.door]\npin = "A0"\nshort = "lamp"\n'
    )
    assert cli.main(["generate"]) == 0
    for command in (["status"], ["check"], ["explain", "panel"], ["doctor"]):
        capsys.readouterr()
        assert cli.main(command) == 0
        assert "panel.wall_button long has no destination" in capsys.readouterr().out
    assert cli.main(["doctor", "--strict"]) == 1
    source.write_text(source.read_text().replace("850ms", "900ms"))
    assert cli.main(["status"]) == 0
    local = capsys.readouterr().out
    assert "core build panel" in local
    assert " generate\n" not in local
    assert "core build hall" not in local
    assert "bridge build" not in local
    assert "Import Stack Config" not in local
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: None)
    assert cli.main(["status"]) == 0
    offline = capsys.readouterr().out
    assert "install PlatformIO" in offline
    assert "core build" not in offline
    assert cli.main(["generate"]) == 0
    deployment = root / "lsh_stack.toml"
    deployment.write_text(
        deployment.read_text()
        + '\n[[network_clicks]]\nsource="panel.wall_button"\ntype="long"\n'
        + 'actors=[{device="hall", actuators=["lamp"]}]\n'
    )
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    remote = capsys.readouterr().out
    assert "has no destination" not in remote
    assert "Import Stack Config" in remote
    assert "standalone Coordinator" in remote
    assert "install PlatformIO" not in remote
    assert "bridge build" not in remote
    assert "core build" not in remote
    assert cli.main(["generate"]) == 0
    deployment.write_text(
        deployment.read_text().replace("[bridge]", '[bridge]\nbootstrap_request_interval = "2s"')
    )
    assert cli.main(["status"]) == 0
    bridge = capsys.readouterr().out
    assert " generate" in bridge
    assert "bridge build" not in bridge
    assert "install PlatformIO" not in bridge
    assert "core build" not in bridge
    assert "standalone Coordinator" not in bridge
    assert "Import Stack Config" not in bridge


@pytest.mark.parametrize(
    ("setting", "coordinator"),
    [
        ('[coordinator]\nother_actors_topic = "actors/demand"', True),
        ('[node_red]\nexpose_state_context = "flow"', False),
    ],
)
def test_status_distinguishes_adapter_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setting: str,
    *,
    coordinator: bool,
) -> None:
    """Only one adapter needs to reload its own topic or context options."""
    root = tmp_path / "home"
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.chdir(root)
    assert cli.main(["generate"]) == 0
    deployment = root / "lsh_stack.toml"
    deployment.write_text(deployment.read_text() + f"\n{setting}\n")
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    report = capsys.readouterr().out
    assert ("standalone coordinator" in report.lower()) is coordinator
    assert ("Import Stack Config" in report) is not coordinator
    assert "bridge build" not in report
    assert "core build" not in report


@pytest.mark.parametrize("mode", ["core", "bridge"])
def test_shared_lock_does_not_make_a_local_edit_global(
    tmp_path: Path,
    mode: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Local-only devices can change their ID list or send an unrouted press."""
    root = tmp_path / "home"
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["pio"])
    assert cli.main(["new", str(root), f"--{mode}"]) == 0
    monkeypatch.chdir(root)
    if mode == "bridge":
        deployment = root / "lsh_stack.toml"
        deployment.write_text(
            deployment.read_text().replace("[bridge]", '[bridge]\nselected_devices = ["panel"]')
        )
    source = root / ("core/lsh_devices.toml" if mode == "bridge" else "lsh_devices.toml")
    source.write_text(source.read_text() + '[devices.hall.actuators.light]\npin="R0"\n')
    assert cli.main(["generate"]) == 0
    # A shared router alone carries no evidence of any device-specific change.
    router = source.parent / "include/lsh_user_config.hpp"
    router.write_text(router.read_text() + "// stale\n")
    before = _files(root)
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    report = capsys.readouterr().out
    assert " generate" in report
    assert "core build" not in report
    assert "bridge build" not in report
    assert _files(root) == before
    assert cli.main(["generate"]) == 0
    for key, digest in wiring_hashes(source).items():
        binary = source.parent / f".pio/build/core_{key}/firmware.hex"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"compiled")
        binary.with_name(BUILD_NOTE).write_text(build_note(digest, binary))
    source.write_text(
        source.read_text() + '[devices.hall.actuators.desk]\npin="R1"\n'
        '[devices.hall.buttons.wall]\npin="A0"\n'
        'super_long={network=true, fallback="do_nothing"}\n'
    )
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    report = capsys.readouterr().out
    assert "core build hall" in report
    assert "core build panel" not in report
    assert "bridge build" not in report
    assert "hall.wall super_long has no Bridge" in report
    for args in (["explain", "hall"], ["generate"], ["check"], ["doctor"]):
        assert cli.main(args) == 0
        assert "hall.wall super_long has no Bridge" in capsys.readouterr().out
    assert cli.main(["doctor", "--strict"]) == 1
    capsys.readouterr()
    assert cli.main(["explain", "panel"]) == 0
    assert "has no Bridge" not in capsys.readouterr().out


def test_export_preserves_ids_after_partial_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A surviving deployment map still identifies an existing installation."""
    root = tmp_path / "home"
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    monkeypatch.chdir(root)
    source = root / "core/lsh_devices.toml"
    desk = '[devices.panel.actuators.desk]\npin="R1"\n'
    source.write_text(source.read_text() + desk + '[devices.panel.actuators.spare]\npin="R2"\n')
    assert cli.main(["generate"]) == 0
    (root / "core/lsh_devices.lock.toml").unlink()
    shutil.rmtree(root / "core/include")
    source.write_text(source.read_text().replace(desk, ""))
    before = _files(root)
    for command in ("check", "generate"):
        assert cli.main([command]) == 2
        assert "Restore the ID lock" in capsys.readouterr().err
        assert _files(root) == before


def test_status_builds_only_assigned_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing or stale debug binary cannot be repaired with a release build."""
    root = tmp_path / "home"
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["pio"])
    monkeypatch.chdir(root)
    config = root / "lsh_stack.toml"
    config.write_text(config.read_text() + '\n[bridge.devices.panel]\nprofiles = ["debug"]\n')
    assert cli.main(["generate"]) == 0
    firmware = root / "core/.pio/build/core_panel/firmware.hex"
    firmware.parent.mkdir(parents=True)
    firmware.touch()
    initial = config.read_text()
    for header in ("[bridge]", '[bridge]\nbootstrap_request_interval = "350ms"'):
        config.write_text(initial.replace("[bridge]", header))
        capsys.readouterr()
        assert cli.main(["status"]) == 0
        output = capsys.readouterr().out
        if header != "[bridge]":
            assert " generate" in output
            assert "bridge build" not in output
            assert cli.main(["generate"]) == 0
            capsys.readouterr()
            assert cli.main(["status"]) == 0
            output = capsys.readouterr().out
        assert "bridge build --profile=debug" in output
        assert "--profile=release" not in output


def test_network_all_is_distinct_from_a_relay_and_needs_an_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An input-only controller can issue a command but cannot be its destination."""
    root = tmp_path / "home"
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    monkeypatch.chdir(root)
    source = root / "core/lsh_devices.toml"
    source.write_text(
        source.read_text()
        + 'long = { targets = "light", network = true }\n'
        + '[devices.panel.actuators.all]\npin="R1"\n'
        + '[devices.hall.buttons.door]\npin="A0"\nlong={network=true, fallback="do_nothing"}\n'
    )
    config = root / "lsh_stack.toml"
    prefix = config.read_text() + '\n[[network_clicks]]\nsource="panel.wall_button"\ntype="long"\n'
    for ref, label in (('["all"]', "panel.all"), ('"all"', "panel.* (all actuators")):
        config.write_text(prefix + f'actors=[{{device="panel", actuators={ref}}}]\n')
        capsys.readouterr()
        assert cli.main(["explain", "panel"]) == 0
        assert label in capsys.readouterr().out
    config.write_text(prefix + 'actors=[{device="hall", actuators="all"}]\n')
    assert cli.main(["generate"]) == 2
    assert "hall has no actuators" in capsys.readouterr().err


def test_bridge_first_locks_ids_only_on_a_real_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A first Bridge build must avoid creating a deployment with no matching lock."""
    root = tmp_path / "home"
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.setenv("LSH_CORE_TOOL", str(TOOL))
    monkeypatch.setattr(cli_runtime, "platformio_invocation", lambda: ["pio"])
    monkeypatch.setattr(operations, "run_or_print", lambda *_args, **_kw: 0)
    monkeypatch.chdir(root)
    source = root / "core/lsh_devices.toml"
    source.write_text(source.read_text().replace("id = 1\n", "", 1))
    before = _files(root)
    assert cli.main(["bridge", "build", "--dry-run"]) == 0
    assert _files(root) == before
    assert cli.main(["bridge", "build"]) == 0
    assert (root / "core/lsh_devices.lock.toml").is_file()
    assert cli.main(["check"]) == 0


def test_bad_home_path_is_a_configuration_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A home directory from a different machine may not exist here."""
    root = tmp_path / "home"
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.chdir(root)
    config = root / "lsh_stack.toml"
    config.write_text(
        config.read_text().replace("core/lsh_devices.toml", "~missing-lsh-user/wiring.toml")
    )
    assert cli.main(["status"]) == 2
    assert "core.devices: cannot expand" in capsys.readouterr().err
