"""Build the portable launcher using only Python, including on Windows."""

import sys
import zipapp
from pathlib import Path

root = Path(__file__).resolve().parents[1]
archive = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "dist/lsh-stack.pyz"
archive.parent.mkdir(parents=True, exist_ok=True)
zipapp.create_archive(
    root / "src",
    target=archive,
    main="lsh_stack_config.cli:entrypoint",
    interpreter="/usr/bin/env python3",
    filter=lambda path: "__pycache__" not in path.parts and path.suffix not in (".pyc", ".pyo"),
)
