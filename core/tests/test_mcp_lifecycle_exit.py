"""The session wrapper exits cleanly and removes its session record on every platform.

Bug report: on Windows the wrapper ended with "module 'signal' has no attribute
'SIGKILL'" once its connector had left, and its session record stayed behind.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE = REPO_ROOT / "core/utils/mcp_session_lifecycle.py"
STAND_IN = REPO_ROOT / "core/tests/fixtures/google_workspace_mcp_stand_in.py"
WAIT_SECONDS = 15.0

pytestmark = pytest.mark.serial_sensitive


@pytest.mark.parametrize(
    ("behaviour", "host_input"),
    [
        pytest.param("quit", subprocess.PIPE, id="connector-leaves-first"),
        pytest.param("idle", subprocess.DEVNULL, id="host-closes-input"),
    ],
)
def test_wrapper_exits_cleanly_and_removes_its_session_record(
    tmp_path: Path, behaviour: str, host_input: int
) -> None:
    runtime = tmp_path / "lifecycle"
    env = os.environ.copy()
    env["DEX_MCP_LIFECYCLE_DIR"] = str(runtime)
    env["DEX_MCP_LIFECYCLE_CHILD"] = "\n".join(
        [sys.executable, str(STAND_IN), str(tmp_path / "connector.pid"), behaviour]
    )
    errors = tmp_path / "stderr.txt"
    with errors.open("wb") as stderr:
        wrapper = subprocess.Popen(
            [sys.executable, str(MODULE), "serve", "--vault", str(tmp_path), "--session-id", "exit"],
            stdin=host_input,
            stdout=subprocess.DEVNULL,
            stderr=stderr,
            env=env,
        )
        try:
            status = wrapper.wait(timeout=WAIT_SECONDS)
        finally:
            if wrapper.poll() is None:
                wrapper.kill()
                wrapper.wait(timeout=WAIT_SECONDS)
            if wrapper.stdin is not None:
                wrapper.stdin.close()

    assert (status, errors.read_text(encoding="utf-8", errors="replace")) == (0, "")
    records = runtime / "leases"
    assert records.is_dir(), "the wrapper never recorded its session"
    assert list(records.iterdir()) == []
