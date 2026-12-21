"""Test the distributed archive in a movable project using the host OS paths."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_moved_project(tmp_path: Path) -> None:
    """Keep local builds and subsequent expansion portable across folders and drives."""
    folder = tmp_path / "L'impianto in città"
    archive = tmp_path / "download" / "My tool's copy (1).pyz"
    tool = ROOT.parent / "lsh-core/tools/generate_lsh_static_config.py"

    def run(cwd: Path, *args: str | Path, answers: str = "") -> str:
        result = subprocess.run(  # noqa: S603 - Python, local launcher and a temporary project
            [sys.executable, *args],
            cwd=cwd,
            check=True,
            input=answers,
            stdout=subprocess.PIPE,
            # Exercise a common redirected Windows console without forcing UTF-8.
            encoding="cp850",
            env={**os.environ, "LSH_CORE_TOOL": str(tool), "PYTHONIOENCODING": "cp850"},
        )
        return result.stdout

    run(tmp_path, ROOT / "scripts/build_launcher.py", archive)
    report = run(tmp_path, archive, "new", folder, answers="\n" * 13 + "n\n")
    assert "Initial wiring" in report
    assert "wall_button (A0)" in report
    assert report.rstrip().endswith(" lsh-stack.pyz")
    assert archive.name not in report.splitlines()[-1]
    readme = folder / "README.md"
    assert str(tmp_path) not in readme.read_text(encoding="utf-8")
    readme.write_text("Personal guide\n", encoding="utf-8")
    archive.unlink()
    launcher = "lsh-stack.pyz"
    run(folder, launcher, "status")
    run(folder, launcher, "generate")
    run(folder, launcher, "explain", "panel")
    assert not (folder / "lsh_stack.toml").exists()
    lock = (folder / "lsh_devices.lock.toml").read_bytes()
    moved = folder.rename(tmp_path / "Casa nuova 南")
    run(moved, launcher, "check")
    wiring = moved / "lsh_devices.toml"
    edited = wiring.read_text(encoding="utf-8").replace(
        'short = "light"',
        'short = "light"  # wall switch\nlong = { after = "900ms", targets = "light" }',
    )
    assert "900ms" in edited
    wiring.write_text(edited, encoding="utf-8")
    # Rebuild from the portable inputs alone, independently of generated C++.
    for header in (moved / "include").rglob("*.hpp"):
        header.unlink()
    run(moved, launcher, "generate")
    assert wiring.read_text(encoding="utf-8") == edited
    assert (moved / "lsh_devices.lock.toml").read_bytes() == lock
    run(moved, launcher, "core", "build", "panel", "--dry-run")
    run(moved, launcher, "bridge", "add", "panel")
    run(moved, launcher, "generate")
    run(moved / "bridge", moved / launcher, "check", "--generated")
    assert (moved / "lsh_devices.lock.toml").read_bytes() == lock
    assert folder.name not in (moved / "generated/README.generated.md").read_text(encoding="utf-8")
    restored = shutil.copytree(
        moved, tmp_path / "Restored home", ignore=shutil.ignore_patterns(".pio", ".build_cache")
    )
    shutil.rmtree(moved)
    run(restored, launcher, "check", "--generated")
    run(restored, launcher, "generate")
    assert (restored / "README.md").read_text(encoding="utf-8") == "Personal guide\n"
    assert "900" in run(restored, launcher, "explain", "panel")
    assert (restored / "lsh_devices.lock.toml").read_bytes() == lock
    assert (restored / "lsh_devices.toml").read_text(encoding="utf-8") == edited
