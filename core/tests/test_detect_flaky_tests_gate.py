"""The nightly flaky-test detector, run against output pytest really printed.

Each case replays a recorded pytest run instead of an invented one. An invented
summary ("1 failed, 2 passed in 0.01s") is what let the detector ship reading
every real nightly run as "collected no tests": real summaries carry a comma
after each count and usually end in a count the detector does not total.
"""

import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "detect-flaky-tests.sh"

# pytest 9.2.0 on a tree with no test files: exit status 5.
NO_TESTS_OUTPUT = "\nno tests ran in 0.00s\n"

# The last lines of the first pass of the nightly run of 23 December 2026:
# exit status 1.
REPEATABLE_FAILURES_OUTPUT = (
    "FAILED core/tests/test_update_rollback_journey.py::"
    "test_v162_skip_to_untrack_v1_stops_before_merge_or_mutation"
    " - subprocess.CalledProcessError: Command '['git', 'show', 'v1.62.0:.gitignore']'"
    " returned non-zero exit status 128.\n"
    "FAILED core/tests/test_update_rollback_journey.py::"
    "test_v163_shipped_update_captures_real_untrack_hop_and_rollback_restores_tracking"
    " - subprocess.CalledProcessError: Command '['git', 'show', 'v1.63.0:.gitignore']'"
    " returned non-zero exit status 128.\n"
    "87 failed, 6964 passed, 15 skipped, 2 deselected, 1 xfailed, 1 warning in 628.93s (0:10:28)\n"
)

# The last line of one test shard in the Dex CI run on main of 23 December 2026:
# exit status 0.
ALL_PASSED_OUTPUT = (
    "=========== 2184 passed, 1 skipped, 9 warnings in 237.10s (0:03:57) ============\n"
)


def _detector_tree(tmp_path: Path, *, pytest_output: str, pytest_exit: int) -> None:
    """Copy the detector beside a `pytest` that replays one recorded run."""
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    detector = scripts_dir / "detect-flaky-tests.sh"
    shutil.copy2(SCRIPT, detector)
    detector.chmod(0o755)

    for test_dir in ("core/tests", "core/mcp/tests", "core/migrations/tests"):
        (tmp_path / test_dir).mkdir(parents=True)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "recorded-output.txt").write_text(pytest_output, encoding="utf-8")
    pytest = bin_dir / "pytest"
    pytest.write_text(
        '#!/bin/sh\ncat "$(dirname "$0")/recorded-output.txt"\n' f"exit {pytest_exit}\n",
        encoding="utf-8",
    )
    pytest.chmod(0o755)


def _run_detector(tmp_path: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PATH"] = f"{tmp_path / 'bin'}:{env['PATH']}"
    return subprocess.run(
        ["/bin/bash", "scripts/detect-flaky-tests.sh", ".logs/flaky"],
        cwd=tmp_path,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )


def test_flaky_detector_fails_when_pytest_collects_no_tests(tmp_path: Path) -> None:
    """Intent: docs/gate-omission-audit-2026-08-11.md, finding F2."""
    _detector_tree(tmp_path, pytest_output=NO_TESTS_OUTPUT, pytest_exit=5)

    result = _run_detector(tmp_path)

    assert result.returncode != 0
    assert "collected no tests" in result.stdout


def test_flaky_detector_allows_repeatable_test_failures(tmp_path: Path) -> None:
    """Intent: the same finding keeps failures that repeat in both passes allowed.

    Bug: this real output failed the nightly step as "collected no tests".
    """
    _detector_tree(tmp_path, pytest_output=REPEATABLE_FAILURES_OUTPUT, pytest_exit=1)

    result = _run_detector(tmp_path)

    assert result.returncode == 0
    assert "No flaky test signature detected" in result.stdout
    assert (tmp_path / ".logs/flaky/run2_failed.txt").read_text(encoding="utf-8") == (
        "core/tests/test_update_rollback_journey.py::"
        "test_v162_skip_to_untrack_v1_stops_before_merge_or_mutation\n"
        "core/tests/test_update_rollback_journey.py::"
        "test_v163_shipped_update_captures_real_untrack_hop_and_rollback_restores_tracking\n"
    )


def test_flaky_detector_passes_when_every_test_passes(tmp_path: Path) -> None:
    """Intent: the nightly run is green when the suite is, so a new failure stands out."""
    _detector_tree(tmp_path, pytest_output=ALL_PASSED_OUTPUT, pytest_exit=0)

    result = _run_detector(tmp_path)

    assert result.returncode == 0
    assert "No flaky test signature detected" in result.stdout
