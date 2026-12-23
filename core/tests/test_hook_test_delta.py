"""Regression: the test-delta advisory reported the startup hook test as untested source."""

from pathlib import Path

import pytest

from core.tests.diff_gate_helpers import run_diff_gate

HOOK = ".claude/hooks/career-evidence-capture.cjs"
HOOK_TEST = ".claude/hooks/tests/career-evidence-capture.test.cjs"
STARTUP_TEST = ".claude/hooks/tests/first-run-directive.test.cjs"


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        ((STARTUP_TEST,), "No production-source delta requiring test changes."),
        ((HOOK, HOOK_TEST), "Test delta check passed."),
        ((HOOK,), None),
    ],
)
def test_hook_test_delta(tmp_path: Path, changed: tuple[str, ...], expected: str | None):
    output = run_diff_gate(tmp_path, "check-test-delta.sh", changed)
    if expected is None:
        assert "::warning::Source changed without test updates" in output
        assert HOOK in output.splitlines()
    else:
        assert output.strip() == expected
