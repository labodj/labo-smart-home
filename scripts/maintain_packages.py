"""Compare shared npm checks in adjacent checkouts. Each package ships its own copy."""

import argparse
import json
import sys
from pathlib import Path

SOURCE = "labo-smart-home-coordinator"
DISCOVERY = "node-red-contrib-homie-home-assistant-discovery"
SHORT = "node-red-contrib-homie-ha-discovery"
PACKAGES = (SOURCE, "node-red-contrib-lsh-logic", "homie-home-assistant-discovery", DISCOVERY)
SHARED = ("scripts/package-tools.mjs", "scripts/package-manifest.mjs", ".github/workflows/ci.yaml")


def parts(path: Path) -> tuple[str, str]:
    """Keep editor tests and release jobs intact. Refuse an unfamiliar boundary."""
    content = path.read_text(encoding="utf-8")
    if path.suffix == ".mjs":
        return content, ""
    boundary = "      # End of shared package checks\n"
    head, marker, tail = content.partition(boundary)
    if (
        not marker
        or boundary in tail
        or not head.rstrip().endswith("\n        run: *test-consumer")
        or "test-editor.cjs" in head
        or "\n  quality:\n" not in head
        or "\n  publish:\n" not in tail
    ):
        raise ValueError(f"Check the shared boundary after the consumer test in {path}.")
    return head, marker + tail


def find_packages(parent: Path) -> dict[str, Path]:
    """Match checkout names to package identities before comparing or writing files."""
    found: dict[str, Path] = {}
    for folder in (*PACKAGES, SHORT):
        path = parent / folder
        if not path.is_dir():
            continue
        name = DISCOVERY if folder == SHORT else folder
        if name in found:
            if found[name].samefile(path):
                continue
            raise ValueError(f"Two checkouts for {name}: {found[name].name} and {folder}.")
        manifest = json.loads((path / "package.json").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("name") != name:
            raise ValueError(f"Expected {name} in {folder}/package.json.")
        found[name] = path
    return found


def main() -> int:
    """List differing files by default. Write only after checking every boundary."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--sync", action="store_true", help=f"copy shared checks from {SOURCE}")
    parser.add_argument("--require-all", action="store_true", help="require all four packages")
    args = parser.parse_args()
    parent = Path(__file__).resolve().parents[2]
    found = find_packages(parent)
    missing = [name for name in PACKAGES if name not in found]
    scope = "Partial" if missing else "Complete"
    sys.stdout.write(f"{scope} {len(found)}/{len(PACKAGES)}: {', '.join(found) or 'none'}\n")
    if missing:
        sys.stdout.write(f"Missing: {', '.join(missing)}\n")
    if args.require_all and missing:
        parser.error("Incomplete package set. No files changed.")
    targets = [path for name, path in found.items() if name != SOURCE]
    if SOURCE not in found or not targets:
        parser.error(f"Place {SOURCE} and at least one other package beside this repository.")
    changes = {}
    for relative in SHARED:
        shared, _ = parts(found[SOURCE] / relative)
        for folder in targets:
            path = folder / relative
            current, release = parts(path)
            if current != shared:
                changes[path] = shared + release
    for path, content in changes.items():
        sys.stdout.write(f"{'Synced' if args.sync else 'Differs'} {path.relative_to(parent)}\n")
        if args.sync:
            path.write_text(content, encoding="utf-8", newline="\n")
    label = "Files synced" if args.sync else "Files with differences"
    sys.stdout.write(f"{label}: {len(changes)}\n")
    return int(bool(changes) and not args.sync)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(str(error))
