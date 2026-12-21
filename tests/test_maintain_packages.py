"""Verify the optional maintainer command without checking out any npm projects."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SOURCE = "labo-smart-home-coordinator"
NODE = "node-red-contrib-lsh-logic"
LIBRARY = "homie-home-assistant-discovery"
DISCOVERY = "node-red-contrib-homie-home-assistant-discovery"
SHORT = "node-red-contrib-homie-ha-discovery"
WORKFLOW = Path(".github/workflows/ci.yaml")
MARKER = "      # End of shared package checks\n"
LAST_SHARED = "        run: *test-consumer\n\n"


def _checkout(root: Path) -> None:
    (root / "scripts").mkdir(parents=True)
    name = DISCOVERY if root.name == SHORT else root.name
    (root / "package.json").write_text(json.dumps({"name": name}))
    for helper in ("package-tools.mjs", "package-manifest.mjs"):
        (root / "scripts" / helper).touch()
    (root / WORKFLOW).parent.mkdir(parents=True)
    (root / WORKFLOW).write_text(
        f"jobs:\n  quality:\n    # {root.name}\n{LAST_SHARED}{MARKER}"
        f"      # local check for {root.name}\n  publish:\n    # release {root.name}\n"
    )


@pytest.fixture
def command(tmp_path: Path) -> list[str]:
    """Run the standalone tool next to two independent checkouts."""
    script = Path("scripts/maintain_packages.py")
    tool = tmp_path / "hub" / script
    tool.parent.mkdir(parents=True)
    shutil.copyfile(Path(__file__).parents[1] / script, tool)
    _checkout(tmp_path / SOURCE)
    _checkout(tmp_path / NODE)
    return [sys.executable, str(tool)]


def _run(command: list[str], *args: str, code: int = 0) -> str:
    result = subprocess.run(  # noqa: S603 - isolated copy of the maintainer script
        [*command, *args], check=False, capture_output=True, text=True
    )
    assert result.returncode == code, result.stdout + result.stderr
    return result.stdout + result.stderr


def test_sync_preserves_editor_checks_and_publish_jobs(tmp_path: Path, command: list[str]) -> None:
    """Keep package-local steps and stop before any writes if a boundary is lost."""
    _checkout(tmp_path / LIBRARY)
    target = tmp_path / NODE / WORKFLOW
    before = target.read_bytes()
    broken = tmp_path / LIBRARY / WORKFLOW
    original = broken.read_text()
    for misplaced in (
        "",
        MARKER * 2,
        MARKER + LAST_SHARED,
        LAST_SHARED + "        run: node test-editor.cjs\n" + MARKER,
    ):
        broken.write_text(original.replace(LAST_SHARED + MARKER, misplaced))
        assert "boundary" in _run(command, "--sync", code=1)
        assert target.read_bytes() == before
    broken.write_text(original)
    _run(command, "--sync")
    assert target.read_text() == before.decode().replace("\r\n", "\n").replace(NODE, SOURCE, 1)


def test_partial_is_read_only_until_explicit_sync(tmp_path: Path, command: list[str]) -> None:
    """A missing package is visible even if every available file matches."""
    target = tmp_path / NODE / "scripts/package-tools.mjs"
    target.write_text("local")
    report = _run(command, code=1)
    assert f"Partial 2/4: {SOURCE}, {NODE}" in report
    assert f"Missing: {LIBRARY}, {DISCOVERY}" in report
    assert "unrecognized arguments" in _run(command, "--s", code=2)
    assert "Incomplete" in _run(command, "--sync", "--require-all", code=2)
    assert target.read_text() == "local"
    _run(command, "--sync")
    assert target.read_text() == ""
    assert "Partial 2/4" in _run(command)
    assert "Incomplete" in _run(command, "--require-all", code=2)


@pytest.mark.parametrize("checkout", [DISCOVERY, SHORT])
def test_check_discovery_identity(tmp_path: Path, command: list[str], checkout: str) -> None:
    """Accept both directory names and refuse to update a different package."""
    _checkout(tmp_path / LIBRARY)
    _checkout(tmp_path / checkout)
    assert "Complete 4/4" in _run(command, "--require-all", code=1)
    (tmp_path / checkout / "package.json").write_text(json.dumps({"name": NODE}))
    target = tmp_path / NODE / WORKFLOW
    before = target.read_bytes()
    assert f"Expected {DISCOVERY}" in _run(command, "--sync", code=1)
    assert target.read_bytes() == before


def test_distinct_checkouts_are_ambiguous(tmp_path: Path, command: list[str]) -> None:
    """Two copies must never compensate for a missing package."""
    _checkout(tmp_path / DISCOVERY)
    _checkout(tmp_path / SHORT)
    target = tmp_path / NODE / WORKFLOW
    before = target.read_bytes()
    assert "Two checkouts" in _run(command, "--sync", code=1)
    assert target.read_bytes() == before


def test_symlink_counts_once(tmp_path: Path, command: list[str]) -> None:
    """Count one checkout reached through two paths once."""
    _checkout(tmp_path / SHORT)
    try:
        (tmp_path / DISCOVERY).symlink_to(tmp_path / SHORT, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Cannot create directory symlink on this system: {exc}")
    assert "Partial 3/4" in _run(command, "--sync")
    assert f"Missing: {LIBRARY}" in _run(command, "--require-all", code=2)
