"""Generate one short guide specific to the hardware and integrations in this project."""

from __future__ import annotations

import shlex
from pathlib import Path

from .commands import device_arguments, stack_command
from .models import JsonObject, StackConfig
from .paths import path_from
from .platformio_utils import build_directory
from .render_common import (
    bridge_build_env,
    bridge_devices,
    bridge_profiles_for_device,
    core_build_env,
    core_build_keys,
    default_core_profile,
    mqtt_device_name,
)


def render_generated_readme(config: StackConfig, stack: JsonObject, output_dir: Path) -> str:
    """Keep live commands discoverable without copying the entire CLI reference."""
    root = config.path.parent
    core = build_directory(config.platformio.core_project or config.core.devices.parent)
    bridge = build_directory(config.platformio.bridge_project or root / "bridge")
    profile = default_core_profile(config.platformio.core_profiles)

    def command(action: str, *args: str) -> str:
        return stack_command(action, config, *args, config_base_dir=root)

    lines = [
        "# Labo Smart Home · Your installation",
        "",
        f"Edit local actions in `{path_from(root, config.core.devices)}` and network settings in "
        f"`{config.path.name}`. Keep the ID lock. The launcher regenerates this guide.",
        "",
        "From the project directory, use the Python command in [the project README]"
        "(../README.md). The examples below use `python3`.",
        "",
        "```bash",
        command("status"),
        command("setup"),
        command("commands"),
        "```",
        "",
        "## Check local operation first",
        "",
        "Build locally with `setup`. Use the matching `explain` command below to check "
        "the current button, input pin, action, relay and output pin. After a separate "
        "USB upload to that controller, test the local action before setting up MQTT.",
        "",
    ]
    for key in core_build_keys(stack):
        env = core_build_env(config, key, profile)
        path = core / env / "firmware.hex"
        explain = command("explain", *device_arguments(key))
        lines.append(f"- **{key}** · `{path_from(root, path)}` · `{explain}`")
    lines += [
        "",
        "## Connect each Bridge",
        "",
        "Check the board, RX and TX against your wiring. Configure Wi-Fi and MQTT on each "
        "ESP32 and use the exact Homie Device ID below.",
        "",
    ]
    for key in bridge_devices(stack):
        env = bridge_build_env(config, bridge_profiles_for_device(config, key)[0])
        path = bridge / env / "firmware.bin"
        lines.append(
            f"- **{key}** · Device ID `{mqtt_device_name(stack, key)}` · `{path_from(root, path)}`"
        )
    if config.broker:
        lines += [
            "",
            f"Check live states with `{command('bridge', 'verify', '--all')}` (requires uv).",
        ]

    lines += [
        "",
        "## Optional distributed actions",
        "",
        "Choose one coordinator per group. Skip for local controls and MQTT alone.",
        "",
        "### Node-RED",
        "",
        "**New flow**",
        "",
        "1. Install `node-red-contrib-lsh-logic` in Manage palette.",
        "2. Import [node-red-flow.json](./node-red-flow.json). Leave the tab disabled.",
        "3. Select the same broker in both MQTT nodes. Configure credentials and TLS there.",
        "4. Review the flow, stop any previous coordinator for this group, then enable and deploy.",
        "",
        "**Existing flow**",
        "",
        "Open the LSH Logic node. Use **Import Stack Config** with "
        "[lsh-stack-config.json](./lsh-stack-config.json), review the preview, "
        "then select **Apply import** and **Done**. Keep the existing wiring. "
        "Deploy the edited node without importing another flow.",
    ]
    actors = sorted({name for click in config.network_clicks for name in click.other_actors})
    if actors:
        prefix = f"{config.node_red.other_actors_context}.{config.coordinator.other_devices_prefix}"
        lines += [
            "",
            "Connect the Other actors output to your integrations. Publish their states at",
            "",
        ]
        lines.extend(f"- `{prefix}.{actor}.state`" for actor in actors)

    stack_file = shlex.quote(path_from(root, output_dir / "lsh-stack-config.json"))
    coordinator = f"npx labo-smart-home-coordinator --stack {stack_file}"
    lines += [
        "",
        "### Standalone Coordinator",
        "",
        "With the package installed, validate offline from the project directory.",
        "",
        "```bash",
        f"{coordinator} --validate-config",
        "```",
        "",
        "Set `LSH_COORDINATOR_MQTT_URL` to the broker URL. Start when ready to enable actions.",
        "",
        "```bash",
        coordinator,
        "```",
        "",
    ]
    return "\n".join(lines)
