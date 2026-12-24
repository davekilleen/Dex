"""A tool that ignores its input closing still ends with its session, on every platform.

Reported: on Windows such a tool, started through ``npx.cmd``, kept running after
its session. The wrapper ended only ``npx.cmd`` when the host closed its input,
and nothing at all when the host killed the wrapper.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Iterator

import pytest

from core.gates.safety import process_is_running
from core.utils import mcp_session_lifecycle as lifecycle

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE = REPO_ROOT / "core/utils/mcp_session_lifecycle.py"
STAND_IN = REPO_ROOT / "core/tests/fixtures/google_workspace_mcp_stand_in.py"
WAIT_SECONDS = 15.0

pytestmark = pytest.mark.serial_sensitive

StartBehindLauncher = Callable[[], "tuple[subprocess.Popen[bytes], int]"]


def _running(pid: int) -> bool:
    if os.name == "nt":
        return process_is_running(pid)
    return lifecycle._pid_is_alive(pid)


def _wait_until(predicate: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _write_launcher(folder: Path, marker: Path) -> Path:
    """A stand-in npx: a script that runs the tool as its child and waits for it."""

    # ``idle`` never reads its input, so it never learns that the input closed.
    tool = f'"{sys.executable}" "{STAND_IN}" "{marker}" idle'
    if os.name == "nt":
        launcher = folder / "npx.cmd"
        launcher.write_text(f"@echo off\r\n{tool}\r\n", encoding="utf-8")
        return launcher
    launcher = folder / "npx"
    launcher.write_text(f"#!/bin/sh\n{tool}\n", encoding="utf-8")
    launcher.chmod(0o755)
    return launcher


@pytest.fixture
def start_behind_launcher(tmp_path: Path) -> Iterator[StartBehindLauncher]:
    """Start the wrapper around a launcher script; return the wrapper and the tool's pid."""

    marker = tmp_path / "tool.pid"
    launcher = _write_launcher(tmp_path, marker)
    env = os.environ.copy()
    env.pop("DEX_MCP_LIFECYCLE_CHILD", None)
    env["DEX_MCP_LIFECYCLE_DIR"] = str(tmp_path / "lifecycle")
    wrappers: list[subprocess.Popen[bytes]] = []

    def _start() -> tuple[subprocess.Popen[bytes], int]:
        wrapper = subprocess.Popen(
            [sys.executable, str(MODULE), "serve", "--vault", str(tmp_path), "--session-id", "stubborn"]
            + ["--", str(launcher)],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            env=env,
        )
        wrappers.append(wrapper)
        assert _wait_until(marker.exists), "the launcher never started the tool"
        return wrapper, int(marker.read_text(encoding="utf-8"))

    yield _start

    for wrapper in wrappers:
        if wrapper.poll() is None:
            wrapper.kill()
        wrapper.wait(timeout=WAIT_SECONDS)
        if wrapper.stdin is not None:
            wrapper.stdin.close()
    if marker.exists():
        pid = int(marker.read_text(encoding="utf-8"))
        # It can end between the check and the kill, which Windows reports as access denied.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            if _running(pid):
                os.kill(pid, signal.SIGTERM if os.name == "nt" else signal.SIGKILL)


@pytest.mark.parametrize("host", ["closes its input", "kills the wrapper"])
def test_a_tool_that_ignores_its_input_closing_ends_with_its_session(
    start_behind_launcher: StartBehindLauncher, host: str
) -> None:
    wrapper, tool = start_behind_launcher()
    assert wrapper.stdin is not None

    if host == "closes its input":
        wrapper.stdin.close()
        assert wrapper.wait(timeout=WAIT_SECONDS) == 0
    else:
        wrapper.kill()

    assert _wait_until(lambda: not _running(tool)), "the tool outlived its session"


@pytest.mark.skipif(os.name != "nt", reason="only Windows puts a tool in a job")
def test_a_tool_that_cannot_be_put_in_a_job_still_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    class RefusedJob:
        def __init__(self, **_options: object) -> None:
            pass

        def popen(self, _command: list[str], **_options: object) -> subprocess.Popen[bytes]:
            raise OSError("Windows refused to put the process in a job")

        def close(self) -> None:
            pass

    monkeypatch.setattr(lifecycle, "WindowsJob", RefusedJob)

    tool, job = lifecycle._start_tool([sys.executable, "-c", "print('started')"], "marker")

    with tool:
        assert tool.stdout is not None
        assert (tool.stdout.read().strip(), job) == (b"started", None)
