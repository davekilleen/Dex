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

# The last lines of a real run with a file the fixture reads taken away: exit
# status 1. pytest names a test whose fixture broke ERROR, not FAILED.
SETUP_ERROR_OUTPUT = (
    "ERROR core/tests/test_skills_create_mcp_setup_passes_startup_check.py::"
    "test_the_registered_tool_passes_the_one_off_startup_check_as_the_skill_runs_it\n"
    "ERROR core/tests/test_skills_create_mcp_setup_passes_startup_check.py::"
    "test_the_registered_tool_can_be_trusted_for_recurring_startup_checks_as_the_skill_runs_it\n"
    "3 errors in 0.11s\n"
)

# The last line of one test shard in the Dex CI run on main of 23 December 2026:
# exit status 0.
ALL_PASSED_OUTPUT = (
    "=========== 2184 passed, 1 skipped, 9 warnings in 237.10s (0:03:57) ============\n"
)


def _detector_tree(tmp_path: Path, *passes: tuple[str, int]) -> None:
    """Copy the detector beside a `pytest` that replays one recorded run per pass."""
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    detector = scripts_dir / "detect-flaky-tests.sh"
    shutil.copy2(SCRIPT, detector)
    detector.chmod(0o755)

    for test_dir in ("core/tests", "core/mcp/tests", "core/migrations/tests"):
        (tmp_path / test_dir).mkdir(parents=True)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for number, (output, exit_status) in enumerate(passes, start=1):
        (bin_dir / f"pass{number}.txt").write_text(output, encoding="utf-8")
        (bin_dir / f"pass{number}.exit").write_text(str(exit_status), encoding="utf-8")
    pytest = bin_dir / "pytest"
    pytest.write_text(
        '#!/bin/sh\n'
        'cd "$(dirname "$0")" || exit 99\n'
        'echo run >>calls\n'
        'pass="pass$(grep -c run calls)"\n'
        'cat "$pass.txt"\n'
        'exit "$(cat "$pass.exit")"\n',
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
    _detector_tree(tmp_path, (NO_TESTS_OUTPUT, 5))

    result = _run_detector(tmp_path)

    assert result.returncode != 0
    assert "collected no tests" in result.stdout


def test_flaky_detector_fails_and_names_tests_that_fail_in_both_passes(tmp_path: Path) -> None:
    """Intent: the nightly turns red when a test fails in both passes, so a steady
    Linux-only failure stands out. Pull request checks run the suite on macOS only.

    Bug: the step compared the passes, found them alike and stayed green.
    """
    _detector_tree(tmp_path, (REPEATABLE_FAILURES_OUTPUT, 1), (REPEATABLE_FAILURES_OUTPUT, 1))

    result = _run_detector(tmp_path)

    assert result.returncode == 1
    assert "Tests failed in both passes" in result.stdout
    assert "Potential flaky tests detected" not in result.stdout
    assert (tmp_path / ".logs/flaky/repeated_failures.txt").read_text(encoding="utf-8") == (
        "core/tests/test_update_rollback_journey.py::"
        "test_v162_skip_to_untrack_v1_stops_before_merge_or_mutation\n"
        "core/tests/test_update_rollback_journey.py::"
        "test_v163_shipped_update_captures_real_untrack_hop_and_rollback_restores_tracking\n"
    )


def test_flaky_detector_fails_when_a_test_cannot_be_set_up_in_both_passes(tmp_path: Path) -> None:
    """Intent: the same rule, for a test whose fixture breaks.

    Bug: reading only FAILED lines leaves the step green while tests never run.
    """
    _detector_tree(tmp_path, (SETUP_ERROR_OUTPUT, 1), (SETUP_ERROR_OUTPUT, 1))

    result = _run_detector(tmp_path)

    assert result.returncode == 1
    assert (tmp_path / ".logs/flaky/repeated_failures.txt").read_text(encoding="utf-8") == (
        "core/tests/test_skills_create_mcp_setup_passes_startup_check.py::"
        "test_the_registered_tool_can_be_trusted_for_recurring_startup_checks_as_the_skill_runs_it\n"
        "core/tests/test_skills_create_mcp_setup_passes_startup_check.py::"
        "test_the_registered_tool_passes_the_one_off_startup_check_as_the_skill_runs_it\n"
    )


def test_flaky_detector_calls_a_failure_in_one_pass_flaky(tmp_path: Path) -> None:
    """Intent: a test that fails in only one pass still fails the step, reported as
    flaky and not as a steady failure."""
    _detector_tree(tmp_path, (REPEATABLE_FAILURES_OUTPUT, 1), (ALL_PASSED_OUTPUT, 0))

    result = _run_detector(tmp_path)

    assert result.returncode == 1
    assert "Potential flaky tests detected" in result.stdout
    assert "Tests failed in both passes" not in result.stdout


def test_flaky_detector_passes_when_every_test_passes(tmp_path: Path) -> None:
    """Intent: the nightly run is green when the suite is, so a new failure stands out."""
    _detector_tree(tmp_path, (ALL_PASSED_OUTPUT, 0), (ALL_PASSED_OUTPUT, 0))

    result = _run_detector(tmp_path)

    assert result.returncode == 0
    assert "No test failed in either pass." in result.stdout
