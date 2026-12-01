"""Small PlatformIO parsing and path helpers shared by renderers and doctor."""

from __future__ import annotations

import configparser
import glob
import os
from pathlib import Path

PLATFORMIO_CONFIG_ERRORS = (configparser.Error, OSError, UnicodeDecodeError)


def load_platformio_config(path: Path) -> configparser.ConfigParser:
    """Parse one PlatformIO INI file without interpolation."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    with path.open(encoding="utf-8") as handle:
        parser.read_file(handle)
    return parser


def read_platformio_config(
    project_dir: Path | None, *, include_fragments: bool = False
) -> configparser.ConfigParser | None:
    """Best-effort PlatformIO config read for optional introspection."""
    if project_dir is None:
        return None
    try:
        main = project_dir / "platformio.ini"
        parser = load_platformio_config(main)
        if include_fragments:
            _read_fragments(parser, project_dir, {main.resolve()})
    except PLATFORMIO_CONFIG_ERRORS:
        return None
    return parser


def _read_fragments(parser: configparser.ConfigParser, project: Path, seen: set[Path]) -> None:
    """Load extra configs in declaration order, resolving paths from the project root."""
    includes = parser.get("platformio", "extra_configs", fallback="")
    for pattern in section_refs(includes):
        for name in glob.iglob(str(project / Path(pattern).expanduser()), recursive=True):  # noqa: PTH207 (absolute patterns)
            path = Path(name).resolve()
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            parser.read(path, encoding="utf-8")
            if parser.get("platformio", "extra_configs", fallback="") != includes:
                _read_fragments(parser, project, seen)


def inherited_extra_scripts(
    parser: configparser.ConfigParser | None, section: str
) -> tuple[str, list[str]]:
    """Resolve the winning extra_scripts option as PlatformIO would for a child env."""
    if parser is None:
        return section, []
    # The last parent wins; [env] supplies defaults only after all explicit bases.
    pending = [section]
    visited: set[str] = set()
    while pending:
        parent = pending.pop()
        if parent in visited:
            continue
        visited.add(parent)
        if parser.has_option(parent, "extra_scripts"):
            return section, option_values(parser.get(parent, "extra_scripts"))
        pending.extend(section_refs(parser.get(parent, "extends", fallback="")))
    return "env", option_values(parser.get("env", "extra_scripts", fallback=""))


def option_values(raw: str) -> list[str]:
    """Parse a multiline PlatformIO option into trimmed entries."""
    return [line.strip() for line in raw.splitlines() if line.strip()]


def section_refs(raw: str) -> list[str]:
    """Parse PlatformIO `extends` references from comma or newline lists."""
    return [item.strip() for line in raw.splitlines() for item in line.split(",") if item.strip()]


def script_with_phase(entry: str) -> str:
    """PlatformIO runs an unprefixed extra script in the post phase."""
    return entry if entry.startswith(("pre:", "post:")) else f"post:{entry}"


def path_for_platformio(path: Path, project_dir: Path | None) -> str:
    """Return a path as it should be written inside a PlatformIO project."""
    if project_dir is None:
        return str(path)
    return os.path.relpath(path, project_dir)


def project_command_path(path: Path | None) -> str:
    """Return a PlatformIO project path suitable for generated CLI commands."""
    return str(path) if path is not None else "<platformio-project>"


def extra_configs_include(project: Path, fragment: Path, extra_configs: list[str]) -> bool:
    """Check whether `[platformio].extra_configs` already references a generated file."""
    expected = fragment.resolve()
    expected_text = path_for_platformio(fragment, project)
    for raw_entry in extra_configs:
        entry = raw_entry.strip()
        if not entry:
            continue
        if entry == expected_text:
            return True
        candidate = Path(entry)
        if not candidate.is_absolute():
            candidate = project / candidate
        if candidate.resolve() == expected:
            return True
    return False
