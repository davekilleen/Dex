"""Tests must not start the qmd installed on the computer they run on.

Source: the work server tests took 430 seconds and up to 32 GB of memory on a
computer with qmd installed, because saving made-up tasks started the real one.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

SAVES_TASKS = "core/tests/test_work_server_production_paths.py"


@pytest.mark.skipif(os.name != "posix", reason="shell stand-in")
def test_saving_tasks_in_tests_never_starts_the_installed_qmd(tmp_path: Path):
    calls = tmp_path / "calls.txt"
    installed = tmp_path / "home" / ".bun" / "bin" / "qmd"
    installed.parent.mkdir(parents=True)
    # The log path is written in, not read from the environment: the server one of
    # these tests starts gets only a few variables.
    installed.write_text(f"#!/bin/sh\necho \"$*\" >> '{calls}'\n[ \"$1\" = status ] || echo '[]'\n")
    installed.chmod(0o755)

    run = subprocess.run(
        [sys.executable, "-m", "pytest", SAVES_TASKS, "-q", "-p", "no:cacheprovider"],
        cwd=REPO_ROOT,
        env={
            **os.environ,
            "HOME": str(tmp_path / "home"),
            "PATH": os.pathsep.join([str(installed.parent), os.environ["PATH"]]),
        },
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert run.returncode == 0, run.stdout + run.stderr
    assert not calls.exists(), f"tests started qmd:\n{calls.read_text()}"
