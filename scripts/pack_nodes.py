"""Build uploadable Node-RED previews from sibling checkouts in a temporary directory."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

REPO = Path(__file__).resolve().parents[1]
PAIRS = {
    "logic": ("node-red-contrib-lsh-logic", "labo-smart-home-coordinator"),
    "discovery": (
        "node-red-contrib-homie-home-assistant-discovery",
        "homie-home-assistant-discovery",
    ),
}


def npm(root: Path, *args: str) -> str:
    """Use npm.cmd on Windows without requiring a POSIX shell."""
    executable = shutil.which("npm")
    if not executable:
        raise SystemExit("Install Node.js and npm first.")
    return subprocess.check_output([executable, *args], cwd=root, text=True, encoding="utf-8")


def build(source: Path, work: Path, dependency: Path | None = None) -> Path:
    """Keep local versions, bundles, installs and build outputs outside the checkout."""
    manifest = json.loads((source / "package.json").read_text(encoding="utf-8"))
    project = work / manifest["name"]
    shutil.copytree(
        source, project, ignore=shutil.ignore_patterns(".*", "dist", "node_modules", "coverage")
    )
    sys.stdout.write(f"Building {source.name}\n")
    install = ("--ignore-scripts", "--prefer-offline", "--no-audit", "--no-fund")
    if dependency:
        # Install the candidate immediately. Its version may not exist on npm yet.
        npm(project, "install", *install, "--no-save", str(dependency))
        (name,) = manifest["dependencies"]
        installed = project / "node_modules" / name / "package.json"
        version = json.loads(installed.read_text(encoding="utf-8"))["version"]
        if dependency.name != f"{name}-{version}.tgz":
            raise ValueError(f"{name} did not resolve to the local package.")
        manifest["dependencies"][name] = version
        manifest["bundleDependencies"] = [name]
    else:
        npm(project, "ci", *install)

    npm(project, "run", "build")
    # The palette cannot replace an already loaded version. Derive a distinct
    # preview ID from the package contents, including the bundled dependency.
    manifest["private"] = True
    path = project / "package.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    info = package(project, work, "--dry-run")
    suffix = hashlib.sha256(info["integrity"].encode()).hexdigest()[:12]
    manifest["version"] += f"-local.b{suffix}"
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    result = package(project, work)
    if dependency and name not in result["bundled"]:
        raise ValueError(f"The preview is missing {name}.")
    return work / str(result["filename"])


def package(project: Path, work: Path, *options: str) -> dict[str, Any]:
    """Pack only the files npm would distribute."""
    (info,) = json.loads(
        npm(
            project, "pack", "--json", "--ignore-scripts", "--pack-destination", str(work), *options
        )
    )
    if not isinstance(info, dict):
        raise TypeError(f"Unexpected npm output in {project}.")
    return info


def main() -> None:
    """Build both nodes or only the specified node."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node", nargs="?", choices=PAIRS)
    parser.add_argument("--out", type=Path, default=REPO / "dist")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for key, (node, library) in PAIRS.items():
        if args.node and args.node != key:
            continue
        source = REPO.parent / node
        if key == "discovery" and not source.exists():
            source = REPO.parent / "node-red-contrib-homie-ha-discovery"
        with TemporaryDirectory() as temporary:
            work = Path(temporary)
            dependency = build(REPO.parent / library, work)
            archive = build(source, work, dependency)
            sys.stdout.write(
                f"Palette upload: {shutil.copyfile(archive, args.out / archive.name)}\n"
            )


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f"{error}\n{error.stdout}")
    except (OSError, TypeError, ValueError) as error:
        sys.exit(str(error))
