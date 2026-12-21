"""Helpers for rendering the current lsh-stack launcher command."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path


def lsh_stack_command() -> str:
    """Return the command users should run for this lsh-stack invocation."""
    zipapp = _zipapp_command()
    if zipapp is not None:
        return zipapp
    project = source_checkout_root()
    if project is None:
        return "lsh-stack"
    launcher = project / "lsh-stack.py"
    if launcher.is_file():
        return f"{python_command()} {command_arg(launcher)}"
    return f"{python_command()} -m lsh_stack_config"


def _same_environment(executable: Path, candidate: Path) -> bool:
    # Resolving the executable alone would equate two distinct virtual environments.
    try:
        return executable.parent.samefile(candidate.parent) and executable.samefile(candidate)
    except OSError:
        return False


@lru_cache(maxsize=1)
def _windows_launcher(executable: Path) -> bool:
    launcher = shutil.which("py")
    if not launcher:
        return False
    try:
        found = subprocess.run(  # noqa: S603 - inspect the installed Python launcher
            [launcher, "-3", "-I", "-X", "utf8", "-c", "import sys; print(sys.executable)"],
            check=True,
            capture_output=True,
            encoding="utf-8",
            timeout=5,
        )
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return False
    return _same_environment(executable, Path(found.stdout.strip()))


def python_command() -> str:
    """Prefer a short name only when it selects the interpreter that actually worked."""
    executable = Path(sys.executable).absolute()
    for name in ("python3", "python"):
        candidate = shutil.which(name)
        if candidate and _same_environment(executable, Path(candidate)):
            return name
    if os.name == "nt" and _windows_launcher(executable):
        return "py -3"
    argument = command_arg(executable)
    return f"& {argument}" if os.name == "nt" and argument.startswith("'") else argument


def starter_command() -> str:
    """After entering a newly created project, use its local archive when available."""
    archive = Path(sys.argv[0])
    if archive.suffix == ".pyz" and archive.is_file():
        return f"{python_command()} lsh-stack.pyz"
    return lsh_stack_command()


def source_checkout_root() -> Path | None:
    """Return the source checkout root when running from an editable checkout."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file() and (parent / "src" / "lsh_stack_config").is_dir():
            return parent
    return None


def _zipapp_command() -> str | None:
    archive = Path(sys.argv[0])
    if archive.suffix != ".pyz" or not archive.is_file():
        return None
    if archive.absolute().parent == Path.cwd():
        name = f"./{archive.name}" if archive.name.startswith("-") else archive.name
        return f"{python_command()} {command_arg(name)}"
    return f"{python_command()} {command_arg(archive.absolute())}"


def command_arg(value: str | Path) -> str:
    """Quote one argument for a POSIX shell or Windows PowerShell."""
    text = str(value)
    if os.name != "nt":
        return shlex.quote(text)
    if re.fullmatch(r"[a-zA-Z0-9_./:=\\-]+", text):
        return text
    return "'" + text.replace("'", "''") + "'"
