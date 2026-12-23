"""Run a pull request diff gate against a real Git change in a throwaway repository."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run_diff_gate(tmp_path: Path, script: str, changed: tuple[str, ...]) -> str:
    """Return what ``scripts/<script>`` prints for a branch that changes only ``changed``.

    The branch sits one commit ahead of an empty ``main`` and carries this
    checkout's own copy of each file, so the gate compares real paths.
    """
    env = {**os.environ, "GITHUB_BASE_REF": "main", "GIT_CONFIG_GLOBAL": os.devnull}

    def run(*args: str) -> str:
        return subprocess.run(args, cwd=tmp_path, env=env, check=True, capture_output=True, text=True).stdout

    run("git", "init", "-b", "main")
    run("git", "config", "user.name", "Dex Test")
    run("git", "config", "user.email", "noreply@example.com")
    # The gates fetch ``origin/<base>``, so the throwaway repository is its own origin.
    run("git", "remote", "add", "origin", ".")
    run("git", "commit", "--allow-empty", "-m", "base")
    run("git", "switch", "-c", "change")
    for path in changed:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, target)
    run("git", "add", ".")
    run("git", "commit", "-m", "change")

    return run("bash", str(ROOT / "scripts" / script))
