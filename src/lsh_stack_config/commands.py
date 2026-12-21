"""Helpers for rendering lsh-stack commands in user-facing output."""

from __future__ import annotations

import shlex
from pathlib import Path

from .launcher import command_arg, lsh_stack_command
from .models import StackConfig
from .paths import absolute_path, display_path, nearest_stack_config, path_from


def device_arguments(device: str, *options: str) -> tuple[str, ...]:
    """Place option-like device keys after argparse's end-of-options marker."""
    return (*options, "--", device) if device.startswith("-") else (device, *options)


def stack_command(
    command: str,
    config: StackConfig | Path | None = None,
    *args: str,
    config_base_dir: Path | None = None,
) -> str:
    """Return a command line for the current lsh-stack launcher."""
    parts = command_arguments(command, config, *args, config_base_dir=config_base_dir)
    if config_base_dir is not None:
        # A saved example must survive moving the project between machines.
        return shlex.join(("python3", "lsh-stack.pyz", *parts))
    return display_command(parts)


def display_command(args: tuple[str, ...]) -> str:
    """Render the arguments selected for the CLI without shell evaluation."""
    return " ".join((lsh_stack_command(), *(command_arg(arg) for arg in args)))


def command_arguments(
    command: str,
    config: StackConfig | Path | None,
    *args: str,
    config_base_dir: Path | None = None,
) -> tuple[str, ...]:
    """Keep arguments suitable for direct dispatch, including an alternate installation."""
    parts = [command]
    if config is not None:
        path = absolute_path(config if isinstance(config, Path) else config.path)
        # Generated guides are executed from the installation root. Interactive
        # hints must account for another installation nearer the caller's cwd.
        # A saved guide may be rendered before bridge add creates the TOML.
        # Its default is defined by the final layout, independent of the cwd.
        default = (
            config_base_dir / "lsh_stack.toml"
            if config_base_dir is not None
            else nearest_stack_config(Path.cwd())
        )
        if default != path:
            argument = (
                display_path(path) if config_base_dir is None else path_from(config_base_dir, path)
            )
            if argument.startswith("-"):
                argument = f"./{argument}"
            parts.extend(["--config", argument])
    return (*parts, *args)
