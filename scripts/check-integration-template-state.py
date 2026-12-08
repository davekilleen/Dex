#!/usr/bin/env python3
"""Report tracked integration templates that enable integrations or hooks."""

import re
import subprocess
from pathlib import Path

tracked = subprocess.run(
    ["git", "ls-files", "--", "System/integrations/*.yaml"],
    check=True,
    capture_output=True,
    text=True,
).stdout.splitlines()

violations = False
for filename in tracked:
    enabled_block_indent = None
    hooks_block_indent = None
    for line_number, raw_line in enumerate(
        Path(filename).read_text(encoding="utf-8").splitlines(), start=1
    ):
        content = raw_line.split("#", 1)[0].rstrip()
        if not content.strip() or ":" not in content:
            continue

        indent = len(content) - len(content.lstrip())
        key, value = content.lstrip().split(":", 1)
        key = key.strip()
        value = value.strip()

        if enabled_block_indent is not None and indent <= enabled_block_indent:
            enabled_block_indent = None
        if hooks_block_indent is not None and indent <= hooks_block_indent:
            hooks_block_indent = None

        normalized = value.strip("'\"").lower()
        is_true = normalized == "true"
        inline_true = bool(re.search(r"(?i)(?<![A-Za-z0-9_])true(?![A-Za-z0-9_])", value))
        enabled_true = bool(
            re.search(
                r"(?i)(?:^|[,{\s])['\"]?enabled['\"]?\s*:\s*true(?![A-Za-z0-9_])",
                content,
            )
        )
        violation = enabled_true or (
            is_true
            and (
                key == "enabled"
                or enabled_block_indent is not None
                or hooks_block_indent is not None
            )
        )
        if key in {"enabled", "hooks"} and value and inline_true:
            violation = True

        if violation:
            violations = True
            print(f"{filename}:{line_number}:{raw_line}")

        if not value and key == "enabled":
            enabled_block_indent = indent
        if not value and key == "hooks":
            hooks_block_indent = indent

raise SystemExit(1 if violations else 0)
