#!/usr/bin/env bash
# Linux CI only. Each test suite owns its interpreter, caches and temporary projects.
set -euo pipefail

# The first-use test would otherwise skip the PlatformIO configuration check.
platformio --version
root=$(mktemp -d "${RUNNER_TEMP:-/tmp}/launcher.XXXXXXXX")
declare -A running=()

cleanup() {
  local pid
  for pid in "${!running[@]}"; do
    # A failed command can leave children behind in its own session.
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
  done
  if (( ${#running[@]} )); then
    # Bound cancellation even when a test process ignores SIGTERM.
    sleep 0.5
    for pid in "${!running[@]}"; do
      kill -KILL -- "-$pid" 2>/dev/null || true
    done
  fi
  wait || true
  rm -rf -- "$root"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

start_suite() {
  local version=$1 environment=$2
  local dir="$root/$version"
  shift 2
  mkdir -p "$dir/tmp"
  setsid env UV_PYTHON="$version" UV_PROJECT_ENVIRONMENT="$environment" \
    TMPDIR="$dir/tmp" PLATFORMIO_CORE_DIR="$dir/platformio" \
    PYTEST_ADDOPTS="-ra -o cache_dir=.pytest_cache/ci-$version" \
    "$@" > "$dir/log" 2>&1 &
  running[$!]=$version
}

start_suite 3.12 "$PWD/.venv" npm run check
start_suite 3.11 "$root/venv311" uv run --locked --python 3.11 pytest
while (( ${#running[@]} )); do
  status=0
  wait -n -p finished "${!running[@]}" || status=$?
  version=${running[$finished]}
  echo "::group::Python $version (exit $status)"
  cat "$root/$version/log"
  echo "::endgroup::"
  if (( status )); then
    echo "::error::Python $version checks failed"
    exit "$status"
  fi
  unset 'running[$finished]'
done
