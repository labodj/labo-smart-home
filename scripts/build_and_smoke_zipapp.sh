#!/usr/bin/env bash
set -euo pipefail

phase_start=$SECONDS
report_phase() {
  local elapsed=$((SECONDS - phase_start))
  printf 'Smoke | %s | %ds\n' "$1" "$elapsed"
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    printf -- '- %s (%ds)\n' "$1" "$elapsed" >> "$GITHUB_STEP_SUMMARY"
  fi
  phase_start=$SECONDS
}

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
archive="${1:-$repo_root/dist/lsh-stack.pyz}"
cd "$repo_root"

python scripts/build_launcher.py "$archive"
chmod +x "$archive"

python "$archive" --version
python "$archive" --help
tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT
# Local checkout testing is explicit. CI uses the dependencies declared by the starter.
prepare_project() {
  if [[ "${LSH_DOCS_ONLY:-false}" == true ]]; then
    export LSH_CORE_TOOL="$repo_root/../lsh-core/tools/generate_lsh_static_config.py"
  elif [[ -n "${LSH_LOCAL_REPOSITORIES_ROOT:-}" ]]; then
    python lsh-stack.pyz dev local --repositories-root "$LSH_LOCAL_REPOSITORIES_ROOT" --no-build
  fi
}

# Run the README path using the archive built from this checkout.
cp "$archive" "$tmpdir/lsh-stack.pyz"
(
  cd "$tmpdir"
  python lsh-stack.pyz new my-lsh-installation --bridge --annotated
  cd my-lsh-installation
  mv ../lsh-stack.pyz ../download-moved.pyz
  prepare_project
  python lsh-stack.pyz status
  if [[ "${LSH_DOCS_ONLY:-false}" == true ]]; then
    python lsh-stack.pyz generate
  else
    python lsh-stack.pyz setup
    test -s core/.pio/build/core_panel/firmware.hex
    test -s core/.pio/build/core_panel/.lsh-core.sha256
    test -s bridge/.pio/build/bridge_release/firmware.bin
    python "$repo_root/scripts/check_bridge_options.py" "${LSH_LOCAL_REPOSITORIES_ROOT:-$PWD/bridge/.pio/libdeps/bridge_release}/lsh-bridge"
    report_phase "Core and Bridge setup (pinned)"
    # CI compares release digests. Avoid a duplicate build for identical archives.
    if [[ "${LSH_TEST_STABLE:-false}" == true ]]; then
      printf '%s\n' '[env]' 'platform = https://github.com/pioarduino/platform-espressif32/releases/download/stable/platform-espressif32.zip' > bridge/platformio.local-stable.ini
      # Never replace the pinned platform, tools or binary during a compatibility check.
      PLATFORMIO_CORE_DIR="${LSH_STABLE_CORE_DIR:-$tmpdir/pio-stable}" \
        PLATFORMIO_BUILD_DIR="$tmpdir/build-stable" \
        platformio run -d bridge -e bridge_release
      test -s "$tmpdir/build-stable/bridge_release/firmware.bin"
      rm bridge/platformio.local-stable.ini
      report_phase "Bridge on stable"
    fi
    python - <<'PYMETA'
import json
import os
from pathlib import Path

# Report the archives actually selected by PlatformIO. A library version alone
# cannot distinguish different revisions of the same upstream client.
lines = []
for env in ("core/.pio/libdeps/core_panel", "bridge/.pio/libdeps/bridge_release"):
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
  python lsh-stack.pyz core upload panel --port PORT --dry-run
  python lsh-stack.pyz bridge upload panel --port PORT --dry-run
  test -s generated/node-red-flow.json
  test -s generated/lsh-stack-config.json
  if [[ "${LSH_DOCS_ONLY:-false}" != true && -z "${LSH_LOCAL_REPOSITORIES_ROOT:-}" ]]; then
    export LSH_CORE_TOOL="$PWD/core/.pio/libdeps/core_panel/lsh-core/tools/generate_lsh_static_config.py"
  fi
  printf '%s\n' \
    y panel y hall n \
    light R0 y desk R1 n lamp R0 n \
    wall_button A0 1 y reading A1 2 n entrance A0 1 n \
    y '' 16,17 localhost 1883 '' n y n n |
    python lsh-stack.pyz new "$tmpdir/guided"
  cd "$tmpdir/guided"
  prepare_project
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
  report_phase "Archive, starter and guided network flow"
)
phase_start=$SECONDS

python "$archive" new "$tmpdir/core-only" --core
(
  cd "$tmpdir/core-only"
  prepare_project
  python lsh-stack.pyz core list
  # This is the same panel and release profile as the first build. Exercise the
  # layout without compiling it again. The two-board wizard below builds standalone.
  if [[ "${LSH_DOCS_ONLY:-false}" != true && -z "${LSH_LOCAL_REPOSITORIES_ROOT:-}" ]]; then
    export LSH_CORE_TOOL="$tmpdir/my-lsh-installation/core/.pio/libdeps/core_panel/lsh-core/tools/generate_lsh_static_config.py"
  fi
  python lsh-stack.pyz generate
  python lsh-stack.pyz check --generated
  python lsh-stack.pyz doctor --strict
  python lsh-stack.pyz status
  test ! -e lsh_stack.toml
  test ! -e bridge
  test ! -e generated/lsh-stack-config.json
)

report_phase "Standalone Core"

# Accept the default (no Bridge) in the main wizard. Both renamed boards must
# compile from the copied launcher before promoting this exact project in place.
printf '%s\n' \
  y kitchen y hall n \
  light R0 n lamp R1 n \
  wall A0 1 n entrance A2 1 n \
  '' n y n n |
  python "$archive" new "$tmpdir/local-guided"
(
  cd "$tmpdir/local-guided"
  prepare_project
  if [[ "${LSH_DOCS_ONLY:-false}" == true ]]; then
    python lsh-stack.pyz generate
  else
    python lsh-stack.pyz setup
    test -s .pio/build/core_kitchen/firmware.hex
    test -s .pio/build/core_hall/firmware.hex
    # Build the IDE default after changing just the kitchen button.
    cp .pio/build/core_hall/firmware.hex "$tmpdir/hall.hex"
    cp .pio/build/core_kitchen/firmware.hex "$tmpdir/kitchen.hex"
    cp lsh_devices.lock.toml "$tmpdir/initial.lock"
    sed 's/^pin = "A0"$/pin = "A1"/' lsh_devices.toml > "$tmpdir/edited.toml"
    mv "$tmpdir/edited.toml" lsh_devices.toml
    platformio run
    cmp "$tmpdir/initial.lock" lsh_devices.lock.toml
    cmp "$tmpdir/hall.hex" .pio/build/core_hall/firmware.hex
    if cmp -s "$tmpdir/kitchen.hex" .pio/build/core_kitchen/firmware.hex; then
      echo "Moving the kitchen button did not change its firmware" >&2
      exit 1
    fi
  fi
  test ! -e lsh_stack.toml
  test ! -e bridge
  python lsh-stack.pyz check --generated
  cp lsh_devices.lock.toml "$tmpdir/locked-ids"
  python lsh-stack.pyz bridge add kitchen --dry-run
  test ! -e lsh_stack.toml
  python lsh-stack.pyz bridge add kitchen
  prepare_project
  python lsh-stack.pyz generate
  python lsh-stack.pyz check --generated
  python lsh-stack.pyz bridge add hall
  python lsh-stack.pyz bridge add hall
  python lsh-stack.pyz generate
  python lsh-stack.pyz doctor --strict
  python lsh-stack.pyz templates check
  cmp "$tmpdir/locked-ids" lsh_devices.lock.toml
)
report_phase "Guided standalone, mixed installation and expansion"
