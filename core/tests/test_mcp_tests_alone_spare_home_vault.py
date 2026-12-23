"""A test folder run by itself must not reach a developer's real vault.

Source: the setup tests, run without ``core/tests`` and with ``VAULT_PATH``
unset, recorded their analytics receipts in ``~/Dex``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.tests.vault_observed_writes import changed_vault_paths, snapshot_vault

REPO_ROOT = Path(__file__).resolve().parents[2]

FINISHES_SETUP = (
    "core/mcp/tests/test_onboarding_server.py"
    "::TestCapabilityStep::test_finalize_provisions_only_selected_room_assets"
)


@pytest.mark.skipif(os.name != "posix", reason="the home folder is read from HOME")
def test_setup_tests_run_alone_leave_the_home_vault_untouched(tmp_path: Path):
    home_vault = tmp_path / "home" / "Dex"
    tasks = home_vault / "03-Tasks" / "Tasks.md"
    tasks.parent.mkdir(parents=True)
    tasks.write_text("# Tasks\n\n- [ ] Made-up task\n")
    before = snapshot_vault(home_vault)
    # Not the checkout: without VAULT_PATH, Dex also falls back to the current folder.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    temp = tmp_path / "temp"
    temp.mkdir()

    env = {name: value for name, value in os.environ.items() if name != "VAULT_PATH"}
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(REPO_ROOT / FINISHES_SETUP),
            "-q",
            "-p",
            "no:cacheprovider",
            f"--basetemp={tmp_path / 'child'}",
        ],
        cwd=elsewhere,
        env={**env, "HOME": str(tmp_path / "home"), "TMPDIR": str(temp)},
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert run.returncode == 0, run.stdout + run.stderr
    assert changed_vault_paths(before, snapshot_vault(home_vault)) == frozenset()
