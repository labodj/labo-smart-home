"""Compare the annotated starter with the Bridge sources actually used by the smoke build."""

import re
import sys
from pathlib import Path

source = Path(sys.argv[1]) / "src"
if not (source / "lsh_bridge.hpp").is_file():
    sys.exit(f"Missing Bridge headers in {source}")

options = {
    name
    for path in source.rglob("*")
    if path.suffix in {".hpp", ".cpp", ".h"}
    for name in re.findall(
        r"^#\s*ifn?def\s+((?:CONFIG|HOMIE|LSH)_[A-Z0-9_]+)\b",
        path.read_text(encoding="utf-8"),
        flags=re.MULTILINE,
    )
    if not name.endswith(("_H", "_HPP"))
}
# The retired timeout is guarded by #error in the firmware.
options.discard("CONFIG_ARDCOM_SERIAL_TIMEOUT_MS")
starter = "\n".join(
    Path(name).read_text(encoding="utf-8")
    for name in ("lsh_stack.toml", "bridge/platformio.ini", "bridge/platformio.local.ini")
)
if missing := options.difference(re.findall(r"\b[A-Z][A-Z_0-9]+\b", starter)):
    sys.exit(f"Missing Bridge options in the annotated project: {sorted(missing)}")
sys.stdout.write(f"Annotated project covers {len(options)} Bridge compile-time options.\n")
