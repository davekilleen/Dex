#!/usr/bin/env python3
"""Reduce the source .gitattributes to the line-ending rules a release ships."""

from __future__ import annotations

import argparse
from pathlib import Path

BEGIN_MARKER = "# >>> release rules"
END_MARKER = "# <<< release rules"


class CompositionError(RuntimeError):
    pass


def release_rules(source: str) -> str:
    """Return the text between the two markers, which is the release's whole file."""
    lines = source.splitlines()
    begins = [index for index, line in enumerate(lines) if line == BEGIN_MARKER]
    ends = [index for index, line in enumerate(lines) if line == END_MARKER]
    if len(begins) != 1 or len(ends) != 1 or ends[0] < begins[0]:
        raise CompositionError(
            "source .gitattributes must hold exactly one release-rules block"
        )
    block = lines[begins[0] + 1 : ends[0]]
    rules = [line for line in block if line.strip() and not line.startswith("#")]
    # A release without these rules installs on no Windows computer that uses
    # Git's default line endings, so an emptied block must stop the build.
    if not any("eol=lf" in rule.split()[1:] for rule in rules):
        raise CompositionError("release-rules block forces no path to LF")
    return "\n".join(block) + "\n"


def compose_file(path: Path) -> None:
    if path.is_symlink() or not path.is_file():
        raise CompositionError(f"release .gitattributes is not a regular file: {path}")
    composed = release_rules(path.read_bytes().decode("utf-8"))
    path.write_bytes(composed.encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    compose_file(args.path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
