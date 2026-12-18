"""Small PlatformIO parsing and path helpers shared by renderers and doctor."""

from __future__ import annotations

import configparser
import glob
from pathlib import Path

from .errors import StackConfigError
from .models import CoreProfileSettings
from .paths import DEFAULT_OUTPUT_DIR, expand_home, path_from

PLATFORMIO_CONFIG_ERRORS = (configparser.Error, OSError, UnicodeDecodeError)
_GENERATED_PROFILES = {"platformio-core.ini", "platformio-bridge.ini"}


def load_platformio_config(path: Path) -> configparser.ConfigParser:
    """Parse one PlatformIO INI file without interpolation."""
    parser = configparser.ConfigParser(
        interpolation=None, strict=False, inline_comment_prefixes=("#", ";")
    )
    with path.open(encoding="utf-8") as handle:
        parser.read_file(handle)
    return parser


def read_platformio_config(
    project_dir: Path | None, *, include_generated: bool = False
) -> configparser.ConfigParser | None:
    """Read project settings and local overrides, including build outputs only on request."""
    if project_dir is None:
        return None
    try:
        main = project_dir / "platformio.ini"
        parser = load_platformio_config(main)
        _read_fragments(parser, project_dir, {main.resolve()}, include_generated=include_generated)
    except PLATFORMIO_CONFIG_ERRORS:
        return None
    return parser


def _read_fragments(
    parser: configparser.ConfigParser,
    project: Path,
    seen: set[Path],
    *,
    include_generated: bool = False,
) -> None:
    """Load extra configs in declaration order, resolving paths from the project root."""
    includes = parser.get("platformio", "extra_configs", fallback="")
    for pattern in section_refs(includes):
        search = project / expand_home(Path(pattern), "extra_configs")
        for name in glob.iglob(str(search), recursive=True):  # noqa: PTH207 (absolute patterns)
            path = Path(name).resolve()
            if path in seen or not path.is_file():
                continue
            # A damaged or stale generated environment must not hide the user's
            # later extra_scripts or local libraries while we regenerate it.
            if (
                not include_generated
                and path.parent.name == DEFAULT_OUTPUT_DIR.name
                and path.name in _GENERATED_PROFILES
            ):
                continue
            seen.add(path)
            parser.read(path, encoding="utf-8")
            if parser.get("platformio", "extra_configs", fallback="") != includes:
                _read_fragments(parser, project, seen, include_generated=include_generated)


def inherited_extra_scripts(
    parser: configparser.ConfigParser | None, section: str
) -> tuple[str, list[str]]:
    """Resolve the winning extra_scripts option as PlatformIO would for a child env."""
    if parser is None:
        return section, []
    owner, value = _inherited_option(parser, section, "extra_scripts")
    return owner, option_values(value)


def _inherited_option(
    parser: configparser.ConfigParser, section: str, option: str, default: str = ""
) -> tuple[str, str]:
    # The last parent wins; [env] supplies defaults only after all explicit bases.
    pending = [section]
    visited: set[str] = set()
    while pending:
        parent = pending.pop()
        if parent in visited:
            continue
        visited.add(parent)
        if parser.has_option(parent, option):
            return section, parser.get(parent, option)
        pending.extend(section_refs(parser.get(parent, "extends", fallback="")))
    return "env", parser.get("env", option, fallback=default)


def project_core_profiles(project: Path, source: Path) -> tuple[CoreProfileSettings, ...]:
    """Use literal device bindings from an independent project. Never guess from env names."""
    path = project / "platformio.ini"
    if not path.exists():
        return ()
    try:
        ini = load_platformio_config(path)
        includes = section_refs(ini.get("platformio", "extra_configs", fallback=""))
        if any(Path(item).name == "platformio-core.ini" for item in includes):
            return ()
        if includes:
            _read_fragments(ini, project, {path.resolve()})
    except PLATFORMIO_CONFIG_ERRORS as exc:
        raise StackConfigError(f"Cannot read {path}: {exc}") from exc

    bindings: dict[str, dict[str, str]] = {}
    for section in ini.sections():
        if not section.startswith("env:"):
            continue
        _, device = _inherited_option(ini, section, "custom_lsh_device")
        _, config = _inherited_option(ini, section, "custom_lsh_config", "lsh_devices.toml")
        if not device or (project / config).resolve() != source.resolve():
            continue
        key = device.strip().lower()
        _, build_type = _inherited_option(ini, section, "build_type")
        profile = build_type or "release"
        env = section.removeprefix("env:")
        by_device = bindings.setdefault(profile, {})
        if key in by_device:
            raise StackConfigError(
                f"Both {by_device[key]} and {env} select {key} for {profile} in "
                f"{project / 'platformio.ini'}. Give each build type one environment per device."
            )
        by_device[key] = env
    # Extra debug profiles for a subset are still usable directly in PlatformIO.
    if not bindings:
        raise StackConfigError(
            f"No Core bindings for {source.name} in {path}. Check custom_lsh_device "
            "and the TOML path (custom_lsh_config), or build directly with PlatformIO."
        )
    default = "release" if "release" in bindings else next(iter(bindings))
    return tuple(
        CoreProfileSettings(name, "env", name == default, bindings[name])
        for name in sorted(bindings, key=lambda name: name != default)
        if bindings[name].keys() >= bindings[default].keys()
    )


def option_values(raw: str) -> list[str]:
    """PlatformIO splits single-line lists on comma-space, multiline lists on newlines."""
    entries = raw.split("\n" if "\n" in raw else ", ")
    return [entry.strip() for entry in entries if entry.strip()]


def section_refs(raw: str) -> list[str]:
    """Parse PlatformIO `extends` references from comma or newline lists."""
    return [item.strip() for line in raw.splitlines() for item in line.split(",") if item.strip()]


def script_with_phase(entry: str) -> str:
    """PlatformIO runs an unprefixed extra script in the post phase."""
    return entry if entry.startswith(("pre:", "post:")) else f"post:{entry}"


def path_for_platformio(path: Path, project_dir: Path | None) -> str:
    """Return a path as it should be written inside a PlatformIO project."""
    return path.as_posix() if project_dir is None else path_from(project_dir, path)


def project_command_path(path: Path | None, root: Path) -> str:
    """Resolve generated PlatformIO commands from the movable installation root."""
    if path is None:
        return "<platformio-project>"
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else path.as_posix()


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
