"""Project diagnostics for generated LSH stack files."""

from __future__ import annotations

from pathlib import Path

from .commands import stack_command
from .models import StackConfig
from .paths import display_path
from .platformio_utils import (
    PLATFORMIO_CONFIG_ERRORS,
    extra_configs_include,
    load_platformio_config,
    option_values,
    path_for_platformio,
    read_platformio_config,
    section_refs,
)


def doctor_fix(message: str, config_path: Path) -> str:
    """Return a short remediation hint for a known validation error."""
    if "cannot find lsh-core generator" in message:
        return f"run `{stack_command('setup', config_path)}` to install the generator and build."
    if "not declared as network=true" in message:
        return "edit lsh_devices.toml and mark that long or super-long click as network=true."
    if "unknown actuator" in message or "unknown LSH actor device" in message:
        return "check the device and actuator names against lsh_devices.toml."
    if "contains unknown keys" in message:
        return "check the spelling of the reported TOML keys against the configuration reference."
    if "must end with '/'" in message or "must not end with '/'" in message:
        return "check MQTT base paths versus concrete publish topics."
    return "run the check command after editing the source TOML files."


def profile_problems(config: StackConfig, *, bridge_only: bool = False) -> list[str]:
    """Catch missing personal profile sections before building the other controllers."""
    settings = config.platformio
    projects: dict[Path, set[str]] = {}
    if not bridge_only and not settings.uses_project_envs:
        core = settings.core_project or config.core.devices.parent
        projects[core] = {profile.base_env for profile in settings.core_profiles}
    if config.path != config.core.devices:
        bridge = settings.bridge_project or config.path.parent / "bridge"
        projects.setdefault(bridge, set()).update(p.base_env for p in settings.bridge_profiles)

    problems = []
    for project, bases in projects.items():
        if not (project / "platformio.ini").is_file():
            continue  # setup creates missing project shells
        ini = read_platformio_config(project)
        if ini is None:
            problems.append(
                f"Cannot read {display_path(project / 'platformio.ini')} or its extra_configs."
            )
            continue
        missing = {s for base in bases for s in section_refs(base) if not ini.has_section(s)}
        if missing:
            sections = ", ".join(f"[{s}]" for s in sorted(missing))
            problems.append(
                f"Missing PlatformIO section {sections} in {display_path(project)}. "
                "Check the profile's extends setting and platformio.local.ini."
            )
    return problems


def project_warnings(config: StackConfig, output_dir: Path) -> list[str]:
    """Return non-fatal warnings about missing generated files and stale includes."""
    warnings: list[str] = []
    project_dir = config.path.parent
    generated_dir = output_dir if output_dir.is_absolute() else project_dir / output_dir

    if (
        not config.platformio.uses_project_envs
        and not (generated_dir / "platformio-core.ini").exists()
    ):
        missing = generated_dir / "platformio-core.ini"
        warnings.append(f"run generate before opening PlatformIO: missing {display_path(missing)}.")
    standalone = config.path == config.core.devices
    if not standalone and not (generated_dir / "platformio-bridge.ini").exists():
        missing = generated_dir / "platformio-bridge.ini"
        warnings.append(f"run generate before opening PlatformIO: missing {display_path(missing)}.")

    if not config.platformio.uses_project_envs:
        warnings.extend(
            _platformio_fragment_warnings(
                label="core",
                project=config.platformio.core_project or config.core.devices.parent,
                fragment=generated_dir / "platformio-core.ini",
            )
        )
    if standalone:
        return warnings
    warnings.extend(
        _platformio_fragment_warnings(
            label="bridge",
            project=config.platformio.bridge_project or project_dir / "bridge",
            fragment=generated_dir / "platformio-bridge.ini",
        )
    )
    return warnings


def _platformio_fragment_warnings(
    *,
    label: str,
    project: Path,
    fragment: Path,
) -> list[str]:
    platformio_ini = project / "platformio.ini"
    if not platformio_ini.exists():
        return [f"{label} PlatformIO project is missing {display_path(platformio_ini)}."]

    try:
        parser = load_platformio_config(platformio_ini)
    except PLATFORMIO_CONFIG_ERRORS as exc:
        return [f"{label} PlatformIO project has an unreadable platformio.ini: {exc}."]

    warnings: list[str] = []
    extra_configs = option_values(parser.get("platformio", "extra_configs", fallback=""))
    if not extra_configs_include(project, fragment, extra_configs):
        expected = path_for_platformio(fragment, project)
        warnings.append(
            f"{label} platformio.ini should include `{expected}` in [platformio].extra_configs."
        )
    return warnings
