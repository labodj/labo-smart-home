#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
archive="${1:-$repo_root/dist/lsh-stack.pyz}"
cd "$repo_root"

mkdir -p "$(dirname "$archive")"
python - "$archive" <<'PY'
import sys
import zipapp

zipapp.create_archive(
    "src",
    target=sys.argv[1],
    main="lsh_stack_config.cli:entrypoint",
    interpreter="/usr/bin/env python3",
    filter=lambda path: "__pycache__" not in path.parts and path.suffix not in (".pyc", ".pyo"),
)
PY
chmod +x "$archive"

python "$archive" --version
python "$archive" --help
tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT
# Run the README path using the archive built from this checkout.
cp "$archive" "$tmpdir/lsh-stack.pyz"
(
  cd "$tmpdir"
  python lsh-stack.pyz new my-lsh-installation
  cd my-lsh-installation
  mv ../lsh-stack.pyz ../download-moved.pyz
  python lsh-stack.pyz status
  if [[ "${LSH_DOCS_ONLY:-false}" == true ]]; then
    export LSH_CORE_TOOL="$repo_root/../lsh-core/tools/generate_lsh_static_config.py"
    python lsh-stack.pyz generate
  else
    python lsh-stack.pyz setup
    test -s core/.pio/build/core_panel/firmware.hex
    test -s bridge/.pio/build/bridge_littlefs/firmware.bin
    python - <<'PYMETA'
import json
import os
from pathlib import Path

# Report the archives actually selected by PlatformIO. A library version alone
# cannot distinguish different revisions of the same upstream client.
lines = []
for env in ("core/.pio/libdeps/core_panel", "bridge/.pio/libdeps/bridge_littlefs"):
    for path in sorted(Path(env).glob("*/.piopm")):
        pkg = json.loads(path.read_text(encoding="utf-8"))
        if pkg["name"] in {"lsh-core", "lsh-bridge", "homie-v5", "espMqttClient"}:
            url = pkg["spec"].get("uri") or ""
            lines.append(f"- {pkg['name']} {pkg['version']} {url}".rstrip())
report = "\n".join(lines)
print(report)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
        print(report, file=summary)
PYMETA
  fi
  python lsh-stack.pyz explain panel
  python - <<'PY'
import json
import shlex
import subprocess
from pathlib import Path

# Exercise the exact USB commands printed for a starter with no configured ports.
guide = Path("generated/README.generated.md").read_text()
commands = [shlex.split(line) for line in guide.splitlines() if " upload panel --port PORT" in line]
assert len(commands) == 2, commands
for args, target in zip(commands, ("core", "bridge"), strict=True):
    assert args[-5:] == [target, "upload", "panel", "--port", "PORT"], args
    args.insert(args.index("upload"), "--dry-run")
    subprocess.run(args, check=True)

export = json.loads(Path("generated/lsh-stack-config.json").read_text())
topics = export["coordinator"]["subscriptions"]
assert {"homie/5/panel/$state", "LSH/panel/bridge", "LSH/panel/conf", "LSH/panel/state"} <= topics.keys()
PY

  # Reuse the starter's generator for the multi-controller lab. No extra builds.
  if [[ "${LSH_DOCS_ONLY:-false}" != true ]]; then
    export LSH_CORE_TOOL="$PWD/core/.pio/libdeps/core_panel/lsh-core/tools/generate_lsh_static_config.py"
  fi
  printf '%s\n' \
    y panel y hall n \
    light R0 y desk R1 n lamp R0 n \
    wall_button A0 1 y reading A1 2 n entrance A0 1 n \
    y localhost 1883 '' y n |
    python lsh-stack.pyz new "$tmpdir/guided" --guided
  cd "$tmpdir/guided"
  python lsh-stack.pyz generate
  python lsh-stack.pyz check
  python lsh-stack.pyz commands
  python lsh-stack.pyz bridge verify --all --dry-run
  python lsh-stack.pyz ota panel --dry-run --verify-mirror
  echo 'long = { network = true, fallback = "do_nothing" }' >>core/lsh_devices.toml
  cat >>lsh_stack.toml <<'RULE'
[[network_clicks]]
source = "hall.entrance"
type = "long"
actors = [{ device = "panel", actuators = ["light"] }]
RULE
  python lsh-stack.pyz generate
  python lsh-stack.pyz doctor
)

printf 'y\nsalotto,cucina\njson\n\n' | python "$archive" new "$tmpdir/installation" --interactive
grep -F "lsh-stack.pyz setup" "$tmpdir/installation/README.md"
if python "$archive" new "$tmpdir/legacy.toml"; then
  echo "legacy single-file new target unexpectedly succeeded"
  exit 1
fi
# Use the copied launcher: moving/deleting the downloaded archive must not break setup.
launcher="$tmpdir/installation/lsh-stack.pyz"
if [[ "${LSH_DOCS_ONLY:-false}" == true ]]; then
  export LSH_CORE_TOOL="$repo_root/../lsh-core/tools/generate_lsh_static_config.py"
  python "$launcher" generate --config "$tmpdir/installation/lsh_stack.toml"
else
  python "$launcher" setup --config "$tmpdir/installation/lsh_stack.toml"
  test -s "$tmpdir/installation/core/.pio/build/core_salotto/firmware.hex"
  test -s "$tmpdir/installation/core/.pio/build/core_cucina/firmware.hex"
  test -s "$tmpdir/installation/bridge/.pio/build/bridge_littlefs/firmware.bin"
fi
test -s "$tmpdir/installation/generated/node-red-flow.json"
python "$launcher" check --config "$tmpdir/installation/lsh_stack.toml"
python "$launcher" doctor --strict --config "$tmpdir/installation/lsh_stack.toml"
if [[ "${LSH_DOCS_ONLY:-false}" != true ]]; then
  # The IDE/default CLI build must follow renamed devices too, not the bootstrap panel.
  # PlatformIO may clean other build artifacts after the first generated headers appear.
  platformio run -d "$tmpdir/installation/core"
  test -s "$tmpdir/installation/core/.pio/build/core_salotto/firmware.hex"
fi
(
  cd "$tmpdir/installation/core"
  python ../lsh-stack.pyz status
  python ../lsh-stack.pyz core build --all --debug --dry-run
  python ../lsh-stack.pyz bridge build --debug --dry-run
)
python "$launcher" templates check --config "$tmpdir/installation/lsh_stack.toml"
python "$archive" new-core "$tmpdir/core-only"
test -s "$tmpdir/core-only/lsh_devices.toml"
test -s "$tmpdir/core-only/platformio.ini"
grep -F "platformio run -e core_panel" "$tmpdir/core-only/README.md"
