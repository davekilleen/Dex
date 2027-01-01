#!/usr/bin/env python3
"""Decide whether the optional Windows install workflow should run.

Runs in full for push, workflow_dispatch, any unknown event, or any uncertain
or non-allowlisted pull request diff. Skips only when a pull request changes
exclusively files from the short proven list of unrelated tests.
"""

from __future__ import annotations

import argparse
import posixpath
from pathlib import Path

SKIPPABLE_TEST_FILES = frozenset(
    {
        "core/tests/test_apple_mail_health.py",
        "core/tests/test_apple_mail_runtime_macos.py",
        "core/tests/test_architecture_inventory.py",
        "core/tests/test_ci_concurrency_never_cancels_main.py",
        "core/tests/test_ci_shard_durations.py",
        "core/tests/test_detect_flaky_tests_gate.py",
        "core/tests/test_distribution_artifacts.py",
        "core/tests/test_lens_catalog_ci_trigger.py",
        "core/tests/test_release_workflows_draft_first.py",
    }
)


def _is_canonical_path(value: str) -> bool:
    return (
        bool(value)
        and "\\" not in value
        and not value.startswith("/")
        and posixpath.normpath(value) == value
        and not value.startswith("../")
        and value != ".."
    )


def should_run(event_name: str, changed_paths: tuple[str, ...]) -> bool:
    if event_name != "pull_request":
        return True
    if not changed_paths:
        return True
    if any(not _is_canonical_path(path) for path in changed_paths):
        return True
    return not all(path in SKIPPABLE_TEST_FILES for path in changed_paths)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event-name", required=True)
    parser.add_argument("--changed-files", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        raw = args.changed_files.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        # Fail open to running the Windows install journey when the diff list cannot be read.
        print("should_run=true")
        return 0
    changed_paths = tuple(line for line in raw.splitlines() if line)
    decision = should_run(args.event_name, changed_paths)
    print(f"should_run={'true' if decision else 'false'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
