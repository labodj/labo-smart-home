"""Python tools for composing the public Labo Smart Home reference stack."""

import sys

# Stop before importing tomllib or any module using newer Python syntax.
if sys.version_info < (3, 11):  # noqa: UP036 - zipapps bypass package metadata.
    raise SystemExit(
        "Labo Smart Home needs Python 3.11 or newer. "
        f"This is Python {sys.version_info.major}.{sys.version_info.minor}. "
        "Install Python from https://www.python.org/downloads/ and try again "
        "with py -3 on Windows or python3 on macOS and Linux."
    )

from .composer import compose_stack
from .parser import load_stack_config

__version__ = "3.0.0"

__all__ = ["__version__", "compose_stack", "load_stack_config"]
