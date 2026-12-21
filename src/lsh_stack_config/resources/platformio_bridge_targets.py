"""Register IDE OTA actions only while this Bridge belongs to a complete stack."""

import glob
import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # The generator embeds the shared implementation before this script.
    from lsh_stack_config.ota_batch import file_digest, firmware_image, ota_revision

Import("env")


def _option(name: str) -> str:
    return str(env.GetProjectOption(name, "")).strip()


def _devices() -> dict[str, str]:
    targets = {}
    for entry in _option("custom_lsh_stack_ota_devices").replace(",", " ").split():
        key, separator, mqtt_id = entry.partition("=")
        if not key or key == "all" or key in targets or (separator and not mqtt_id):
            return {}
        targets[key] = mqtt_id or key
    return targets


def _matches_source(settings: dict, export: dict) -> bool:
    """Check the same inputs used to generate this exact set of OTA targets."""
    import tomllib

    stack = tomllib.loads(source.read_text(encoding="utf-8"))
    platform = stack.get("platformio", {})
    owner = source.parent / Path(platform.get("bridge_project", "bridge").strip()).expanduser()
    if not owner.samefile(project) or not stack.get("broker"):
        return False
    devices = stack.get("core", {}).get("devices", "lsh_devices.toml")
    core = source.parent / Path(devices.strip()).expanduser()
    if not core.samefile(project / _option("custom_lsh_stack_core")):
        return False
    revision = ota_revision(
        source, core, settings, export,
        profile=_option("custom_lsh_stack_profile"), targets=ota_devices,
    )
    return revision == _option("custom_lsh_stack_ota_revision")


def _build_inputs() -> dict:
    """Re-expand includes to catch overrides added while the nested build runs."""
    files = {project / "platformio.ini", project / "generated/platformio-bridge.ini"}
    files.update(folder / name for name in ("bridge-ota.py", "bridge-verify.py"))
    for pattern in env.GetProjectConfig().get("platformio", "extra_configs", []):
        files.update(
            project / path for path in glob.iglob(pattern, root_dir=project, recursive=True)
        )
    return {path: (path.resolve(), file_digest(path)) for path in files if path.is_file()}


def _stack_settings() -> dict | None:
    """A missing or inconsistent parent stack must never prevent an ordinary USB build."""
    if not ota_devices or not source.is_file():
        return None
    try:
        for helper in ("bridge-ota.py", "bridge-verify.py"):
            if not (folder / helper).is_file() or not (folder / helper).stat().st_size:
                return None
        export = json.loads((folder / "lsh-stack-config.json").read_text(encoding="utf-8"))
        settings = json.loads((folder / "bridge-ota.json").read_text(encoding="utf-8"))
        if _matches_source(settings, export):
            return _build_inputs()
    except (ImportError, OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        return None
    return None


def _run_ota(devices: list[str]) -> int:
    if settings is None or settings != _stack_settings():
        raise RuntimeError("The OTA deployment changed. Regenerate the stack and reopen the project.")
    python = env.subst("$PYTHONEXE")
    build = [python, "-m", "platformio", "run", "-e", env.subst("$PIOENV")]
    result = subprocess.call(build, cwd=project)
    if result:
        return result
    if settings != _stack_settings():
        raise RuntimeError("OTA deployment changed during the build. Upload cancelled.")
    outcomes = dict.fromkeys(devices, "not sent")
    try:
        with firmware_image(Path(env.subst("$BUILD_DIR/${PROGNAME}.bin"))) as image:
            for device in devices:
                if settings != _stack_settings() or not image.current():
                    raise RuntimeError("OTA deployment or firmware changed. Upload cancelled.")
                outcomes[device] = "upload interrupted, check device"
                result = subprocess.call(
                    [
                        python,
                        str(folder / "bridge-ota.py"),
                        "--config",
                        str(folder / "bridge-ota.json"),
                        f"--device-id={device}",
                        str(image.path),
                    ],
                    cwd=project,
                )
                outcomes[device] = f"FAILED ({result})" if result else "OK"
                if result:
                    return result
    finally:
        print("OTA summary:")
        for device, state in outcomes.items():
            print(f"- {device}: {state}")
    return 0


def _make_ota_target(devices: list[str]):
    def lsh_ota_target(*_args, **_kwargs) -> int:
        return _run_ota(devices)

    return lsh_ota_target


project = Path(env.subst("$PROJECT_DIR"))
folder = project / _option("custom_lsh_stack_ota_dir")
source = project / _option("custom_lsh_stack_source")
ota_devices = _devices()
settings = _stack_settings()
if settings is not None:
    for device_id, mqtt_id in ota_devices.items():
        env.AddCustomTarget(
            f"lsh_ota_{device_id}",
            None,
            _make_ota_target([mqtt_id]),
            title=f"LSH OTA {device_id}",
            description=f"Build this Bridge firmware and OTA-upload it to {device_id}.",
        )
    env.AddCustomTarget(
        "lsh_ota_all",
        None,
        _make_ota_target(list(ota_devices.values())),
        title="LSH OTA All",
        description="Build and OTA-upload to the devices assigned to this profile.",
    )
