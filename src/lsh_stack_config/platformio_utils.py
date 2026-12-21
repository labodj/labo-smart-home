"""Small PlatformIO parsing and path helpers shared by renderers and doctor."""

from __future__ import annotations

import configparser
import glob
import os
import re
from pathlib import Path

from .errors import StackConfigError
from .models import CoreProfileSettings, StackConfig
from .paths import DEFAULT_OUTPUT_DIR, expand_home, path_from

PLATFORMIO_CONFIG_ERRORS = (configparser.Error, OSError, UnicodeDecodeError)
CORE_INI = DEFAULT_OUTPUT_DIR / "platformio-core.ini"
BRIDGE_INI = DEFAULT_OUTPUT_DIR / "platformio-bridge.ini"
_GENERATED_PROFILES = {CORE_INI.name, BRIDGE_INI.name}


def core_fragment(config: StackConfig) -> Path:
    """Keep the profiles with the PlatformIO project even when the TOML lives elsewhere."""
    project = config.platformio.core_project or config.core.devices.parent
    return project / CORE_INI


def bridge_fragment(config: StackConfig) -> Path:
    """A detached Bridge needs its last shared limits and serial configuration."""
    project = config.platformio.bridge_project or config.path.parent / "bridge"
    return project / BRIDGE_INI


def target_script(fragment: Path) -> Path:
    """Each project's IDE tasks travel with its own environments."""
    return fragment.with_name(f"{fragment.stem}-targets.py")


def firmware_project(config: StackConfig, binary: Path) -> Path:
    """Build outputs can live outside their projects, even on a different drive."""
    if binary.suffix == ".hex":
        return config.platformio.core_project or config.core.devices.parent
    return config.platformio.bridge_project or config.path.parent / "bridge"


def build_directory(project: Path) -> Path:
    """Use PlatformIO's directory precedence. Never fall back to a stale default image."""
    ini = read_platformio_config(project)
    if ini is None:
        if (project / "platformio.ini").is_file():
            raise StackConfigError(f"Cannot resolve the PlatformIO build directory in {project}.")
        ini = configparser.ConfigParser(interpolation=None)
    if not ini.has_section("platformio"):
        ini.add_section("platformio")
    for key, default in (
        ("workspace_dir", ".pio"),
        ("build_dir", "${platformio.workspace_dir}/build"),
    ):
        value = os.getenv(f"PLATFORMIO_{key.upper()}") or ini.get(
            "platformio", key, fallback=default
        )
        ini.set("platformio", key, value)
        value = expanded_option(ini, "platformio", key).replace("${PROJECT_DIR}", str(project))
        if not value or "$" in value:
            raise StackConfigError(
                f"Cannot resolve platformio.{key} in {project}. Use a literal directory."
            )
        directory = project / expand_home(Path(value), key)
        ini.set("platformio", key, str(directory))
    return directory


def load_platformio_config(path: Path, *, content: str | None = None) -> configparser.ConfigParser:
    """Parse one PlatformIO INI file without interpolation."""
    parser = configparser.ConfigParser(
        interpolation=None, strict=False, inline_comment_prefixes=("#", ";")
    )
    if content is None:
        with path.open(encoding="utf-8") as handle:
            parser.read_file(handle)
    else:
        parser.read_string(content, source=str(path))
    return parser


def template_config(project: Path, content: str) -> configparser.ConfigParser:
    """Preview a replacement main INI with all persistent local overrides in place."""
    main = project / "platformio.ini"
    try:
        parser = load_platformio_config(main, content=content)
        _read_fragments(parser, project, {main.resolve()})
    except PLATFORMIO_CONFIG_ERRORS as exc:
        raise StackConfigError(f"Cannot preview PlatformIO settings for {project}: {exc}") from exc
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
    preview: tuple[Path, str] | None = None,
) -> None:
    """Load extra configs in declaration order, resolving paths from the project root."""
    includes = parser.get("platformio", "extra_configs", fallback="")
    for pattern in section_refs(includes):
        search = expand_home(Path(pattern), "extra_configs")
        # Only the configured pattern is a glob. A project named House [1]
        # must never borrow the local hardware settings from House 1.
        matches = glob.iglob(str(search), root_dir=project, recursive=True)  # noqa: PTH207
        paths = [(project / name).resolve() for name in matches]
        if (
            preview
            and preview[0] not in paths
            and (
                (project / search).resolve() == preview[0]
                or (
                    not search.is_absolute()
                    and preview[0].is_relative_to(project)
                    and preview[0].relative_to(project).match(str(search))
                )
            )
        ):
            paths.append(preview[0])
        for path in paths:
            if preview and path == preview[0] and path not in seen:
                # Insert proposed profiles at their declared position. A later
                # local INI can replace the entire build_flags list.
                parser.read_string(preview[1])
                seen.add(path)
                continue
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
                _read_fragments(
                    parser, project, seen, include_generated=include_generated, preview=preview
                )


def profile_config(fragment: Path, content: str) -> configparser.ConfigParser | None:
    """Resolve the candidate build in memory, even with missing or damaged old output."""
    project = fragment.parent.parent
    main = project / "platformio.ini"
    if not main.is_file():
        return None
    try:
        parser = load_platformio_config(main)
        seen = {main.resolve()}
        candidate = fragment.resolve()
        _read_fragments(parser, project, seen, preview=(candidate, content))
        if candidate not in seen:
            # A user can still be preparing a manual project. Doctor reports
            # a missing include separately.
            parser.read_string(content)
    except PLATFORMIO_CONFIG_ERRORS as exc:
        raise StackConfigError(f"Cannot read PlatformIO settings for {project}: {exc}") from exc
    return parser


_REFERENCE = re.compile(r"\$\{([^{}]+)\.([\w-]+)\}")


def expanded_option(
    ini: configparser.ConfigParser,
    section: str,
    option: str,
    parents: tuple[tuple[str, str], ...] = (),
) -> str:
    """Resolve static INI references and inheritance without running build scripts."""
    pair = (section, option)
    if pair in parents:
        raise StackConfigError(f"Circular PlatformIO reference to [{section}] {option}.")
    _, raw = _inherited_option(ini, section, option, env_fallback=section.startswith("env:"))

    def expand(match: re.Match[str]) -> str:
        owner, key = match.groups()
        if owner == "sysenv":
            return os.getenv(key, "")
        if owner == "this":
            if key == "__env__":
                return section.removeprefix("env:")
            owner = section
        return expanded_option(ini, owner, key, (*parents, pair))

    return _REFERENCE.sub(expand, raw)


def platformio_inputs(project: Path) -> set[Path]:
    """Include new matches of extra_configs as well as edited or removed files."""
    main = project / "platformio.ini"
    seen = {main.resolve()}
    if main.is_file():
        try:
            # Generated paths are tracked separately and may need repairing.
            _read_fragments(load_platformio_config(main), project, seen)
        except PLATFORMIO_CONFIG_ERRORS as exc:
            raise StackConfigError(f"Cannot read PlatformIO settings for {project}: {exc}") from exc
    return {main, *seen}


def inherited_extra_scripts(
    parser: configparser.ConfigParser | None, section: str
) -> tuple[str, list[str]]:
    """Resolve the winning extra_scripts option as PlatformIO would for a child env."""
    if parser is None:
        return section, []
    owner, value = _inherited_option(parser, section, "extra_scripts")
    return owner, option_values(value)


def _inherited_option(
    parser: configparser.ConfigParser,
    section: str,
    option: str,
    default: str = "",
    *,
    env_fallback: bool = True,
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
    if env_fallback:
        return "env", parser.get("env", option, fallback=default)
    return section, default


def project_core_profiles(project: Path, source: Path) -> tuple[CoreProfileSettings, ...]:
    """Use literal device bindings from an independent project. Never guess from env names."""
    path = project / "platformio.ini"
    if not path.exists():
        return ()
    try:
        ini = load_platformio_config(path)
        includes = section_refs(ini.get("platformio", "extra_configs", fallback=""))
        if any(Path(item).name == CORE_INI.name for item in includes):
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
