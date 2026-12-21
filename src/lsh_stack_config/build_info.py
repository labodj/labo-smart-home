"""A portable inventory of successful setup builds. Never feed this back into a build."""

from __future__ import annotations

import platform
import re
import subprocess
import sys
from pathlib import Path

from . import __version__
from .errors import StackConfigError
from .models import StackConfig
from .platformio_utils import firmware_project
from .template_updates import _atomic_write, _safe_path

_HEADER = "Labo Smart Home | Last successful setup"
_VERSION = r"[0-9]+(?:\.[0-9]+)+(?:[+-][a-zA-Z0-9.-]+)?"
_PACKAGE = re.compile(
    rf"[ │├└─+|\x60-]*(?:Platform )?([a-zA-Z0-9][a-zA-Z0-9 ._-]*) @ ({_VERSION})(?: .*)?"
)


def _query(command: list[str]) -> str:
    result = subprocess.run(  # noqa: S603 - same executable used for the successful build
        command, check=True, capture_output=True, encoding="utf-8", errors="replace", timeout=15
    )
    return result.stdout


def _packages(output: str) -> list[str]:
    # PlatformIO prints absolute paths and sometimes private URLs after the
    # version. Keep only the package name and resolved numeric version.
    return sorted(
        {f"{m[1]} {m[2]}" for line in output.splitlines() if (m := _PACKAGE.fullmatch(line))}
    )


def record_setup(config: StackConfig, pio: list[str], binaries: list[Path]) -> None:
    """This optional note must never turn a working build into a failed setup."""
    if not binaries or not all(path.is_file() for path in binaries):
        return
    root = config.path.parent
    target = root / ".lsh-stack/build.txt"
    try:
        _safe_path(root, target)
        if target.exists() and not target.read_text(encoding="utf-8").startswith(_HEADER + "\n"):
            sys.stderr.write("Kept custom .lsh-stack/build.txt. No version note written.\n")
            return
        version = re.search(_VERSION, _query([*pio, "--version"]))
        lines = [
            _HEADER,
            f"Launcher {__version__}",
            f"Python {platform.python_version()}",
            f"PlatformIO {version[0] if version else 'unknown'}",
            "Rebuild with the saved project files. Package downloads may be required.",
        ]
        for binary in binaries:
            env = binary.parent.name
            folder = firmware_project(config, binary)
            packages = _packages(_query([*pio, "pkg", "list", "-d", str(folder), "-e", env]))
            lines.extend(("", f"[{env}]", *(packages or ["Package versions unavailable"])))
        target.parent.mkdir(exist_ok=True)
        _atomic_write(target, "\n".join(lines) + "\n")
    except (OSError, UnicodeError, subprocess.SubprocessError, StackConfigError):
        sys.stderr.write("Build succeeded. Could not record versions in .lsh-stack/build.txt.\n")
