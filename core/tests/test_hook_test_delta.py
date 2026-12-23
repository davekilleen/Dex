"""Regression: the test-delta advisory reported the startup hook test as untested source."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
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
    env = {**os.environ, "GITHUB_BASE_REF": "main", "GIT_CONFIG_GLOBAL": os.devnull}

    def run(*args: str) -> str:
        return subprocess.run(args, cwd=tmp_path, env=env, check=True, capture_output=True, text=True).stdout

    run("git", "init", "-b", "main")
    run("git", "config", "user.name", "Dex Test")
    run("git", "config", "user.email", "noreply@example.com")
    run("git", "remote", "add", "origin", ".")
    run("git", "commit", "--allow-empty", "-m", "base")
    run("git", "switch", "-c", "change")
    for path in changed:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, target)
    run("git", "add", ".")
    run("git", "commit", "-m", "hook change")

    output = run("bash", str(ROOT / "scripts/check-test-delta.sh"))
    if expected is None:
        assert "::warning::Source changed without test updates" in output
        assert HOOK in output.splitlines()
    else:
        assert output.strip() == expected
