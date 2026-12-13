"""Generate the Markdown guides shipped alongside each stack configuration."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from .commands import device_arguments, stack_command
from .deploy import (
    BridgeOtaArtifacts,
    StackBuildPlan,
    bridge_ota_command,
    pio_command,
    stack_build_plan,
    uses_generated_bridge_ota_script,
)
from .models import JsonObject, StackConfig
from .paths import path_from
from .platformio_utils import path_for_platformio
from .render_common import (
    bridge_build_env,
    bridge_profiles_for_device,
    bridge_usb_upload_env,
    core_build_env,
    json_object,
    mqtt_device_name,
    profile_key,
)


def render_node_red_setup_guide(stack: JsonObject) -> str:
    """Render GUI-oriented Node-RED setup steps from the stable node config."""
    node_red_config = json_object(json_object(stack["nodeRed"])["lshLogic"])

    lines = [
        "# Node-RED LSH Logic Setup",
        "",
        "This file is generated from `lsh_stack.toml`. Regenerate it after changing the",
        "stack TOML. Import the generated flow, or use the fields below for an existing node.",
        "",
        "## Steps",
        "",
        "1. Install `node-red-contrib-lsh-logic` from the Node-RED palette.",
        "2. Restart Node-RED if the editor asks for it.",
        "3. Import `node-red-flow.json` using Menu > Import > select a file.",
        "4. Keep the imported tab disabled until you have reviewed it.",
        "5. Select the same MQTT broker in both MQTT nodes; set host, credentials and TLS there.",
        "6. Connect the Other actors output to your integrations when needed.",
        "7. Disable any previous coordinator flow, enable this tab, then deploy manually.",
        "",
        "Import once. After TOML edits, update the existing logic node using the raw fields below",
        "or replace the old flow. Running two coordinators for the same devices is not supported.",
        "",
        "## lsh-logic Fields",
        "",
        "| GUI field | Raw field | Value |",
        "| --- | --- | --- |",
        *_node_red_setting_rows(node_red_config),
        "",
        "## System Config JSON",
        "",
        "Paste this into the `System Config JSON` field:",
        "",
        "```json",
        _node_red_system_config_json(node_red_config),
        "```",
        "",
        "## Wiring Reference",
        "",
        "- MQTT input goes into `lsh-logic`.",
        "- `lsh-logic` command output goes to MQTT output.",
        "- `lsh-logic` configuration output updates the dynamic MQTT input subscription.",
        "- Other outputs can go to debug nodes or to your Home Assistant, Zigbee, Tasmota",
        "  or custom integration flow.",
        "",
        "Use `node-red-lsh-logic.json` next to this file as the raw machine-readable",
        "source of truth for scripts or for checking every generated value.",
    ]
    return "\n".join(lines) + "\n"


def _node_red_setting_rows(node_red_config: JsonObject) -> list[str]:
    rows: list[str] = []
    for raw_key in sorted(node_red_config):
        key = str(raw_key)
        if key == "systemConfigJson":
            continue
        rows.append(
            "| "
            f"{_markdown_table_cell(_human_label(key))} | "
            f"`{_markdown_table_cell(key)}` | "
            f"{_markdown_inline_code(node_red_config[key])} |"
        )
    return rows


def _node_red_system_config_json(node_red_config: JsonObject) -> str:
    raw_system_config = str(node_red_config.get("systemConfigJson", "{}"))
    try:
        return json.dumps(json.loads(raw_system_config), indent=2)
    except json.JSONDecodeError:
        return raw_system_config


def _human_label(key: str) -> str:
    if key == "lshBasePath":
        return "LSH Base Path"
    label = re.sub(r"(?<!^)([A-Z])", r" \1", key).replace("_", " ")
    return label[:1].upper() + label[1:]


def _markdown_inline_code(value: object) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return f"`{_markdown_table_cell(text)}`"


def _markdown_table_cell(value: str) -> str:
    return value.replace("|", r"\|").replace("`", r"\`").replace("\n", "<br>")


@dataclass(frozen=True)
class _GeneratedReadmeContext:
    config: StackConfig
    stack: JsonObject
    output_dir: Path
    stack_root: Path
    plan: StackBuildPlan
    core_project: str
    bridge_project: str
    core_extra_config: str
    bridge_extra_config: str
    bridge_profile_names: str
    bridge_ota: BridgeOtaArtifacts
    sample_ota_device: str
    default_ota_command: str | None
    stack_cli_ota_available: bool


def render_generated_readme(config: StackConfig, stack: JsonObject, output_dir: Path) -> str:
    """Render a friendly guide beside generated deployment artifacts."""
    ctx = _generated_readme_context(config, stack, output_dir)
    lines: list[str] = []
    for section in (
        _readme_intro_section,
        _readme_platformio_include_section,
        _readme_platformio_cli_section,
        _readme_bridge_ota_section,
        _readme_platformio_ide_section,
        _readme_runtime_section,
        _readme_generated_outputs_section,
        _readme_overrides_section,
    ):
        lines.extend(section(ctx))
    return "\n".join(lines) + "\n"


def _generated_readme_context(
    config: StackConfig,
    stack: JsonObject,
    output_dir: Path,
) -> _GeneratedReadmeContext:
    stack_root = config.path.parent
    plan = stack_build_plan(config, stack)
    core_dir = config.platformio.core_project or config.core.devices.parent
    bridge_dir = config.platformio.bridge_project or stack_root / "bridge"
    core_extra_config = path_for_platformio(output_dir / "platformio-core.ini", core_dir)
    bridge_extra_config = path_for_platformio(output_dir / "platformio-bridge.ini", bridge_dir)
    bridge_ota_script_path = (
        output_dir / "bridge-ota.py" if uses_generated_bridge_ota_script(config) else None
    )
    bridge_ota_config_path = (
        output_dir / "bridge-ota.json" if uses_generated_bridge_ota_script(config) else None
    )
    bridge_ota = BridgeOtaArtifacts(script=bridge_ota_script_path, config=bridge_ota_config_path)
    ota_profiles = {
        key: profiles[0]
        for key in plan.bridge_devices
        if (profiles := bridge_profiles_for_device(config, key))[0].ota
    }
    sample_ota_device = next(iter(ota_profiles), "")
    return _GeneratedReadmeContext(
        config=config,
        stack=stack,
        output_dir=output_dir,
        stack_root=stack_root,
        plan=plan,
        core_project=path_from(stack_root, core_dir),
        bridge_project=path_from(stack_root, bridge_dir),
        core_extra_config=core_extra_config,
        bridge_extra_config=bridge_extra_config,
        bridge_profile_names=", ".join(profile_key(profile) for profile in plan.bridge_profiles),
        bridge_ota=bridge_ota,
        sample_ota_device=sample_ota_device,
        default_ota_command=bridge_ota_command(
            config,
            mqtt_device_name(stack, sample_ota_device),
            f".pio/build/{bridge_build_env(config, ota_profiles[sample_ota_device])}/firmware.bin",
            bridge_ota,
        )
        if sample_ota_device
        else None,
        stack_cli_ota_available=uses_generated_bridge_ota_script(config),
    )


def _daily_guide(ctx: _GeneratedReadmeContext) -> list[str]:
    def command(action: str, *args: str) -> str:
        return stack_command(action, ctx.config, *args, config_base_dir=ctx.stack_root)

    lines = [
        "## Resume this installation",
        "",
        "Run these from the installation root.",
        "",
        "```bash",
        command("status"),
        command("commands"),
        command("setup"),
        "```",
        "",
        "Default build outputs (check setup for success):",
        "",
    ]
    for key in ctx.plan.core_devices:
        env = core_build_env(ctx.config, key, ctx.plan.default_core_profile)
        lines.append(
            f"- Controller `{key}` ({ctx.plan.default_core_profile.name}): "
            f"`{ctx.core_project}/.pio/build/{env}/firmware.hex`. "
            f"Inspect with `{command('explain', *device_arguments(key))}`."
        )
    for key in ctx.plan.bridge_devices:
        profile = bridge_profiles_for_device(ctx.config, key)[0]
        env = bridge_build_env(ctx.config, profile)
        lines.append(
            f"- Bridge `{key}` ({profile.name}): "
            f"`{ctx.bridge_project}/.pio/build/{env}/firmware.bin`."
        )
    lines.extend(
        [
            "",
            "After USB provisioning, press a configured local button and check its relay. "
            "Check the bridge Device ID and UART connection if the live state fails to follow.",
            "",
        ]
    )
    if ctx.stack_cli_ota_available:
        lines.extend(
            [
                "Check all bridges via MQTT (requires uv, sends service pings only):",
                "",
                "```bash",
                command("bridge", "verify", "--all"),
                "```",
                "",
            ]
        )
    return lines


def _readme_intro_section(ctx: _GeneratedReadmeContext) -> list[str]:
    devices_path = path_from(ctx.stack_root, ctx.config.core.devices)
    return [
        "# Generated LSH Stack Files",
        "",
        "These files are generated from the stack and controller TOML files. "
        "Edit those sources, then regenerate.",
        "Commands below are intended to be run from the stack project root.",
        "",
        *_daily_guide(ctx),
        "## Regenerate",
        "",
        f"After editing `lsh_stack.toml` or `{devices_path}`:",
        "",
        "```bash",
        stack_command("generate", ctx.config, config_base_dir=ctx.stack_root),
        stack_command("doctor", ctx.config, config_base_dir=ctx.stack_root),
        stack_command("status", ctx.config, config_base_dir=ctx.stack_root),
        "```",
        "",
    ]


def _readme_platformio_include_section(ctx: _GeneratedReadmeContext) -> list[str]:
    return [
        "## PlatformIO Includes",
        "",
        "Controller project:",
        "",
        "```ini",
        "[platformio]",
        f"extra_configs = {ctx.core_extra_config}",
        "```",
        "",
        "Bridge project:",
        "",
        "```ini",
        "[platformio]",
        f"extra_configs = {ctx.bridge_extra_config}",
        "```",
        "",
    ]


def _readme_platformio_cli_section(ctx: _GeneratedReadmeContext) -> list[str]:
    lines = [
        "## PlatformIO CLI",
        "",
        "If `platformio` is available in your shell, these commands are the direct CLI "
        "equivalent of the generated IDE tasks.",
        "",
        "Build one controller firmware:",
        "",
        "```bash",
        shlex.join(pio_command(ctx.core_project, [ctx.plan.default_core_env], target=None)),
        "```",
        "",
        "Build every controller firmware profile:",
        "",
        "```bash",
        shlex.join(pio_command(ctx.core_project, list(ctx.plan.all_core_envs), target=None)),
        "```",
        "",
        "Build the default wide bridge firmware:",
        "",
        "```bash",
        shlex.join(pio_command(ctx.bridge_project, [ctx.plan.default_bridge_env], target=None)),
        "```",
        "",
    ]
    if len(ctx.plan.bridge_profiles) > 1:
        lines.extend(
            [
                "Build every bridge firmware profile:",
                "",
                "```bash",
                shlex.join(pio_command(ctx.bridge_project, list(ctx.plan.all_bridge_envs), None)),
                "```",
                "",
            ]
        )
    lines.extend(
        [
            "## First USB upload",
            "",
            "From the stack project root, run `platformio device list` before and after "
            "connecting one board. Replace `PORT` with the port that appeared "
            "(for example `/dev/ttyUSB0` or `COM3`). Choose the command for the "
            "connected board and device. Insert `--dry-run` before `upload` to preview it.",
            "",
        ]
    )
    for target, devices in (("core", ctx.plan.core_devices), ("bridge", ctx.plan.bridge_devices)):
        if not devices:
            continue
        for device in devices:
            cmd = stack_command(
                target,
                ctx.config,
                "upload",
                *device_arguments(device, "--port", "PORT"),
                config_base_dir=ctx.stack_root,
            )
            lines.extend([f"Upload {target} `{device}` only:", "", "```bash", cmd, "```", ""])
    lines.extend(
        [
            "Wait for PlatformIO to report `SUCCESS` for each upload. After first boot, "
            "provision the bridge's Wi-Fi and MQTT connection and "
            "[check the live controller link]"
            "(https://github.com/labodj/labo-smart-home/blob/main/GETTING_STARTED.md"
            "#connect-one-controller-and-bridge).",
            "",
        ]
    )
    for device in ctx.plan.usb_devices:
        profile = bridge_profiles_for_device(ctx.config, device)[0]
        env = bridge_usb_upload_env(ctx.config, profile, device)
        lines.extend(
            [
                f"Upload to the configured port for `{device}`:",
                "",
                "```bash",
                shlex.join(pio_command(ctx.bridge_project, [env], target="upload")),
                "```",
                "",
            ]
        )
    lines.extend(
        [
            "The bridge firmware is intentionally wide: every bridge device uses the same "
            "binary for a selected profile.",
            "",
        ]
    )
    return lines


def _readme_bridge_ota_section(ctx: _GeneratedReadmeContext) -> list[str]:
    if ctx.default_ota_command is None:
        return []

    lines: list[str] = []
    if ctx.stack_cli_ota_available:
        lines.extend(
            [
                "Preview the update without contacting the bridge:",
                "",
                "```bash",
                stack_command(
                    "ota",
                    ctx.config,
                    *device_arguments(ctx.sample_ota_device, "--dry-run"),
                    config_base_dir=ctx.stack_root,
                ),
                "```",
                "",
                "Build and OTA-upload one bridge:",
                "",
                "```bash",
                stack_command(
                    "ota",
                    ctx.config,
                    *device_arguments(ctx.sample_ota_device),
                    config_base_dir=ctx.stack_root,
                ),
                *(
                    [
                        "```",
                        "",
                        "Update every bridge (optional):",
                        "",
                        "```bash",
                        stack_command("ota", ctx.config, "--all", config_base_dir=ctx.stack_root),
                    ]
                    if all(
                        bridge_profiles_for_device(ctx.config, key)[0].ota
                        for key in ctx.plan.bridge_devices
                    )
                    else []
                ),
                "```",
                "",
                "`--all` requires an OTA-enabled primary profile for every bridge. "
                "Pass multiple device ids for a subset.",
                "Add `--verify` to wait for each controller to synchronize before continuing, "
                "or `--verify-mirror` to also compare published actuator states. Both require uv.",
                "If a prerequisite is missing, the command exits with the install command to run.",
                "",
            ]
        )
    lines.extend(
        [
            "OTA the example device with its assigned firmware from the bridge project directory:",
            "",
            "```bash",
            ctx.default_ota_command,
            "```",
            "",
            "The command names its OTA config file with `--config`; edit "
            "`lsh_stack.toml` and regenerate instead of editing that JSON by hand.",
            "The wrapper finds the Homie OTA updater in a sibling checkout or "
            "PlatformIO `libdeps`.",
            "Pass `--updater` or set `LSH_HOMIE_OTA_UPDATER` when you want to pin "
            "the updater path.",
            "",
        ]
    )
    return lines


def _readme_platformio_ide_section(ctx: _GeneratedReadmeContext) -> list[str]:
    lines = [
        "Use `deploy-plan.json` when another tool or script needs the same commands as data.",
        "",
        "## PlatformIO IDE",
        "",
        "Open the core or bridge project in VSCode with the PlatformIO extension. Refresh "
        "Project Tasks after regenerating this directory.",
        "",
        "- Core: choose a controller environment, then Custom -> "
        "`LSH Build All Controllers` or `LSH Clean All Controllers`. "
        "These tasks use that environment's profile for every controller and never upload.",
        f"- Default bridge profile: `{profile_key(ctx.plan.default_bridge_profile)}`.",
        f"- Available bridge profiles: {ctx.bridge_profile_names}.",
        "- Build one default bridge firmware: Project Tasks -> "
        f"`{ctx.plan.default_bridge_env}` -> Build.",
        "Select the environment assigned to the connected bridge before USB upload. "
        "If no device port is configured, set `usb_port` or pass `--port` to "
        "`bridge upload`.",
        "- Build or USB-upload one explicit profile: use `bridge_<profile>`.",
    ]
    lines.extend(
        "- USB-upload configured device port: Project Tasks -> "
        f"`{bridge_usb_upload_env(ctx.config, profile, device)}` -> Upload."
        for device in ctx.plan.usb_devices
        for profile in bridge_profiles_for_device(ctx.config, device)[:1]
    )
    if ctx.default_ota_command is not None:
        lines.extend(
            [
                "",
                "If newly generated custom targets do not appear, run `Developer: Reload "
                "Window`; VSCode can keep a stale PlatformIO task tree after files under "
                "`../generated` change.",
                "",
                "Generated OTA targets use the active PlatformIO Core through "
                "`$PYTHONEXE -m platformio`; inside VSCode this is the extension-managed "
                "PlatformIO, while CLI users can run the commands above directly.",
                "",
                "- OTA one device: Project Tasks -> `bridge_<profile>` -> Custom -> "
                "`LSH OTA <device>`.",
                "- OTA all compatible devices with one firmware: Project Tasks -> "
                "`bridge_<profile>` -> Custom -> `LSH OTA All`.",
            ]
        )
    elif ctx.config.deploy.bridge.ota is not None:
        lines.extend(["", "Use USB for the assigned primary bridge profiles."])
    else:
        lines.extend(
            [
                "",
                "OTA custom targets are not generated until "
                "`[deploy.bridge.ota]` is set in `lsh_stack.toml`.",
            ]
        )
    return lines


def _readme_runtime_section(ctx: _GeneratedReadmeContext) -> list[str]:
    command = _coordinator_cli_command(
        ctx.stack, path_from(ctx.stack_root, ctx.output_dir / "system-config.json")
    )
    return [
        "",
        "## Coordinator CLI",
        "",
        "Validate offline before connecting to MQTT (install the coordinator first):",
        "",
        "```bash",
        f"{command} --validate-config",
        "```",
        "",
        "To start the standalone coordinator with the same runtime options as Node-RED:",
        "",
        "```bash",
        command,
        "```",
        "",
        "## Node-RED",
        "",
        "For the Node-RED option, install `node-red-contrib-lsh-logic` and import "
        "[node-red-flow.json](./node-red-flow.json). Select the same broker in both MQTT nodes. "
        "Review the disabled tab, stop any previous coordinator for these devices, then enable "
        "and deploy. Follow [node-red-setup.md](./node-red-setup.md) for the exact settings.",
        "",
    ]


def _readme_generated_outputs_section(ctx: _GeneratedReadmeContext) -> list[str]:
    return [
        "## Generated Outputs",
        "",
        "- `lsh-stack-config.json`: complete stack export, including external actor metadata.",
        "- `system-config.json`: coordinator `systemConfig`; use the Coordinator CLI "
        "command above for matching runtime options.",
        "- `node-red-flow.json`: importable flow with a disabled tab and linked MQTT nodes.",
        "- `node-red-setup.md`: Node-RED GUI setup steps and copy-paste values.",
        "- `node-red-lsh-logic.json`: raw Node-RED `lsh-logic` node fields for scripts.",
        "- `bridge-platformio-flags/bridge.txt`: bridge `build_flags` as a plain list.",
        "- `platformio-core.ini`: controller build environments.",
        "- `platformio-core-targets.py`: build/clean all controllers from PlatformIO IDE.",
        *(
            [
                "- `platformio-core-system-tools.py`: optional PlatformIO PATH helper "
                "for controller builds."
            ]
            if ctx.config.platformio.core_prefer_system_tools
            else []
        ),
        "- `platformio-bridge.ini`: bridge build and upload environments.",
        *(
            ["- `platformio-bridge-targets.py`: PlatformIO IDE OTA helper targets."]
            if uses_generated_bridge_ota_script(ctx.config)
            else []
        ),
        *(
            [
                "- `bridge-ota.py`: wrapper around the `homie-esp8266` OTA updater.",
                "- `bridge-ota.json`: broker and Homie defaults passed explicitly "
                "to bridge MQTT OTA.",
            ]
            if uses_generated_bridge_ota_script(ctx.config)
            else []
        ),
        "- `deploy-plan.json`: build and upload commands as JSON.",
        "- `README.generated.md`: this guide.",
        "",
    ]


def _readme_overrides_section(_ctx: _GeneratedReadmeContext) -> list[str]:
    return [
        "## Persistent Overrides",
        "",
        "Keep hand-written PlatformIO extensions and local notes outside `generated/`, "
        "usually in `overrides/`, `core/platformio.ini` or `bridge/platformio.ini`.",
        "Deep compiler, linker, board, package and local toolchain choices stay in "
        "those PlatformIO files. Use `platformio.core_prefer_system_tools = true` "
        "only when generated core environments must prepend system compiler "
        "directories before PlatformIO packages.",
        "Bridge `defines` in `lsh_stack.toml` replace generated `-D` flags with the "
        "same name before raw appended flags are added.",
    ]


def _coordinator_cli_command(stack: JsonObject, system_config_path: str) -> str:
    coordinator = json_object(stack["coordinator"])
    options = json_object(coordinator["options"])
    command = [
        "npx",
        "labo-smart-home-coordinator",
        "--broker",
        "mqtt://localhost:1883",
        "--config",
        system_config_path,
        *_coordinator_cli_options(options),
    ]
    return shlex.join(command)


def _coordinator_cli_options(options: JsonObject) -> list[str]:
    pairs: list[tuple[str, object | None]] = [
        ("--protocol", options.get("protocol")),
        ("--homie-base-path", options.get("homieBasePath")),
        ("--lsh-base-path", options.get("lshBasePath")),
        ("--service-topic", options.get("serviceTopic")),
        ("--other-devices-prefix", options.get("otherDevicesPrefix")),
        ("--click-timeout", options.get("clickTimeout")),
        ("--click-cleanup", options.get("clickCleanupInterval")),
        ("--watchdog-interval", options.get("watchdogInterval")),
        ("--ping-threshold", options.get("interrogateThreshold")),
        ("--ping-timeout", options.get("pingTimeout")),
        ("--initial-state-timeout", options.get("initialStateTimeout")),
        ("--other-actors-topic", options.get("otherActorsTopic")),
    ]
    qos = json_object(options.get("subscriptionQos", {}), "coordinator.options.subscriptionQos")
    pairs.extend(
        [
            ("--qos-conf", qos.get("conf")),
            ("--qos-state", qos.get("state")),
            ("--qos-events", qos.get("events")),
            ("--qos-bridge", qos.get("bridge")),
            ("--qos-homie-state", qos.get("homieState")),
        ]
    )
    cli_options: list[str] = []
    for name, value in pairs:
        if value is None:
            continue
        cli_options.extend([name, str(value)])
    return cli_options
