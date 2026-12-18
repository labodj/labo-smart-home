"""Compare shared npm checks in adjacent checkouts. Each package ships its own copy."""

import argparse
import sys
from pathlib import Path

SOURCE = "labo-smart-home-coordinator"
PACKAGES = (
    "node-red-contrib-lsh-logic",
    "homie-home-assistant-discovery",
    "node-red-contrib-homie-home-assistant-discovery",
    "node-red-contrib-homie-ha-discovery",  # Short checkout name.
)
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


def main() -> int:
    """List differing files by default. Write only after checking every boundary."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sync", action="store_true", help=f"copy shared checks from {SOURCE}")
    args = parser.parse_args()
    parent = Path(__file__).resolve().parents[2]
    targets = [parent / name for name in PACKAGES if (parent / name).is_dir()]
    if not targets or not (parent / SOURCE).is_dir():
        parser.error(f"Place {SOURCE} and at least one other package beside this repository.")
    changes = {}
    for relative in SHARED:
        shared, _ = parts(parent / SOURCE / relative)
        for folder in targets:
            path = folder / relative
            current, release = parts(path)
            if current != shared:
                changes[path] = shared + release
    for path, content in changes.items():
        sys.stdout.write(f"{'Synced' if args.sync else 'Differs'} {path.relative_to(parent)}\n")
        if args.sync:
            path.write_text(content, encoding="utf-8", newline="\n")
    sys.stdout.write(f"Compared {1 + len(targets)} packages. Differences found: {len(changes)}\n")
    return int(bool(changes) and not args.sync)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(str(error))
