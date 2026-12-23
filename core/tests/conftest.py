"""Pytest bootstrap for deterministic vault-path tests."""

import subprocess
from pathlib import Path

import pytest

from core.tests.session_vault import (
    REPO_ROOT,
    SOURCE_FIXTURE_VAULT,
    remove_session_vault,
)


@pytest.fixture
def fixture_vault() -> Path:
    """Return the pristine tracked fixture for read-only checks and per-test copies."""
    return SOURCE_FIXTURE_VAULT


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Fail the suite if any test touched the tracked fixture vault."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--", "core/tests/fixtures/vault"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    if not result.stdout:
        return

    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_sep("=", "tracked fixture vault was mutated")
        reporter.write_line(result.stdout.rstrip())
    session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_unconfigure(config: pytest.Config) -> None:
    """Remove the disposable session vault after all plugins finish."""
    remove_session_vault()
