"""Helpers for rendering lsh-stack commands in user-facing output."""

from __future__ import annotations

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
    # A saved guide must survive moving the project between machines.
    launcher = "python lsh-stack.pyz" if config_base_dir is not None else lsh_stack_command()
    parts = [launcher, command_arg(command)]
    if config is not None:
        path = absolute_path(config if isinstance(config, Path) else config.path)
        # Generated guides are executed from the installation root. Interactive
        # hints must account for another installation nearer the caller's cwd.
        if nearest_stack_config(config_base_dir or Path.cwd()) != path:
            argument = (
                display_path(path) if config_base_dir is None else path_from(config_base_dir, path)
            )
            if argument.startswith("-"):
                argument = f"./{argument}"
            parts.extend(["--config", command_arg(argument)])
    parts.extend(command_arg(arg) for arg in args)
    return " ".join(parts)
