"""Verify the optional maintainer command without checking out any npm projects."""

import shutil
import subprocess
import sys
from pathlib import Path


def test_sync_preserves_editor_checks_and_publish_jobs(tmp_path: Path) -> None:
    """Keep package-local steps and stop before any writes if a boundary is lost."""
    script = Path("scripts/maintain_packages.py")
    tool = tmp_path / "hub" / script
    tool.parent.mkdir(parents=True)
    shutil.copyfile(Path(__file__).parents[1] / script, tool)
    source = tmp_path / "labo-smart-home-coordinator"
    node = tmp_path / "node-red-contrib-lsh-logic"
    other = tmp_path / "homie-home-assistant-discovery"
    workflow = Path(".github/workflows/ci.yaml")
    marker = "      # End of shared package checks\n"
    last_shared = "        run: *test-consumer\n\n"
    for root in (source, node, other):
        (root / "scripts").mkdir(parents=True)
        for helper in ("package-tools.mjs", "package-manifest.mjs"):
            (root / "scripts" / helper).touch()
        (root / workflow).parent.mkdir(parents=True)
        (root / workflow).write_text(
            f"jobs:\n  quality:\n    # {root.name}\n{last_shared}{marker}"
            f"      # local check for {root.name}\n  publish:\n    # release {root.name}\n"
        )
    target = node / workflow
    before = target.read_bytes()
    broken = other / workflow
    original = broken.read_text()
    command = [sys.executable, str(tool), "--sync"]
    for misplaced in (
        "",
        marker * 2,
        marker + last_shared,
        last_shared + "        run: node test-editor.cjs\n" + marker,
    ):
        broken.write_text(original.replace(last_shared + marker, misplaced))
        assert subprocess.run(command, check=False).returncode == 1  # noqa: S603
        assert target.read_bytes() == before
    broken.write_text(original)
    subprocess.run(command, check=True)  # noqa: S603 - local copy, isolated package tree
    assert target.read_bytes() == before.replace(node.name.encode(), source.name.encode(), 1)
