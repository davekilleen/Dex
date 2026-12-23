"""Regression: the doc-drift advisory reported hook tests as source changed without doc updates."""

from pathlib import Path

import pytest

from core.tests.diff_gate_helpers import run_diff_gate

HOOK = ".claude/hooks/career-evidence-capture.cjs"
HOOK_TEST = ".claude/hooks/tests/career-evidence-capture.test.cjs"
STARTUP_TEST = ".claude/hooks/tests/first-run-directive.test.cjs"


def test_hook_test_alone_raises_no_doc_warning(tmp_path: Path):
    output = run_diff_gate(tmp_path, "check-doc-drift.sh", (STARTUP_TEST,))

    assert output.strip() == "No production-source delta requiring docs review."


@pytest.mark.parametrize("changed", [(HOOK,), (HOOK, HOOK_TEST)])
def test_hook_code_without_docs_is_the_only_source_named(tmp_path: Path, changed: tuple[str, ...]):
    warning, *reported = run_diff_gate(tmp_path, "check-doc-drift.sh", changed).splitlines()

    assert warning.startswith("::warning::Source changed without doc updates")
    assert reported == ["Changed source files:", HOOK]
