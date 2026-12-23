"""Run the MCP server tests against the same disposable vault as ``core/tests``."""

import sys
from pathlib import Path

import pytest

# This folder is not a package, so pytest puts only the folder itself on
# sys.path. The shared bootstrap, and the tests' own ``core.`` imports, need the
# repository root there when this folder is run without ``core/tests``.
_REPO_ROOT = str(Path(__file__).resolve().parents[3])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core.tests.session_vault import remove_session_vault  # noqa: E402


def pytest_unconfigure(config: pytest.Config) -> None:
    remove_session_vault()
