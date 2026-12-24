"""Bare ``serve`` starts the Google Workspace connector through npx on every platform.

Bug report: on Windows the wrapper left at once with exit status 1, because npx
is ``npx.cmd`` there and Windows starts it only by its full name.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import IO, Callable, Iterator

import pytest

from core.utils import mcp_session_lifecycle as lifecycle

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE = REPO_ROOT / "core/utils/mcp_session_lifecycle.py"
STAND_IN = REPO_ROOT / "core/tests/fixtures/google_workspace_mcp_stand_in.py"
WAIT_SECONDS = 15.0

pytestmark = [
    pytest.mark.serial_sensitive,
    pytest.mark.xdist_group("mcp_session_lifecycle"),
]

StartThroughNpx = Callable[[str], "subprocess.Popen[bytes]"]


def _alive(pid: int) -> bool:
    if os.name == "posix":
        return lifecycle._pid_is_alive(pid)
    # Signal 0 is Ctrl+C on Windows, so the wrapper's own check cannot be used there.
    listed = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.lower()
    # The program is matched too: Windows hands a finished process's number to a new one quickly.
    return f'"{pid}"' in listed and Path(sys.executable).name.lower() in listed


def _wait_until(predicate: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _first_line(stream: IO[bytes]) -> bytes:
    # A pipe cannot be waited on with select on Windows.
    lines: list[bytes] = []
    reader = threading.Thread(target=lambda: lines.append(stream.readline()), daemon=True)
    reader.start()
    reader.join(WAIT_SECONDS)
    return lines[0] if lines else b""


def _tool_pid(folder: Path) -> int:
    marker = folder / "tool.pid"
    assert _wait_until(marker.exists), "npx never started the connector"
    return int(marker.read_text(encoding="utf-8"))


def _write_npx(folder: Path, vault: Path, behaviour: str) -> None:
    """A stand-in npx: it records its arguments, then runs the connector as its child."""

    tool = f'"{sys.executable}" "{STAND_IN}" "{vault / "tool.pid"}" {behaviour}'
    arguments = vault / "npx-arguments.txt"
    if os.name == "nt":
        (folder / "npx.cmd").write_text(f'@echo off\r\n>"{arguments}" echo %*\r\n{tool}\r\n', encoding="utf-8")
        return
    script = folder / "npx"
    script.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" > "{arguments}"\n{tool}\n', encoding="utf-8")
    script.chmod(0o755)


@pytest.fixture
def start_through_npx(tmp_path: Path) -> Iterator[StartThroughNpx]:
    """Start bare ``serve`` with a stand-in npx first on the path."""

    # Node's Windows installer puts npx in a folder whose name has a space.
    folder = tmp_path / "Program Files" / "nodejs"
    folder.mkdir(parents=True)
    env = os.environ.copy()
    env.pop("DEX_MCP_LIFECYCLE_CHILD", None)
    env["DEX_MCP_LIFECYCLE_DIR"] = str(tmp_path / "lifecycle")
    env["PATH"] = os.pathsep.join([str(folder), env.get("PATH", "")])
    wrappers: list[subprocess.Popen[bytes]] = []

    def _start(behaviour: str) -> subprocess.Popen[bytes]:
        _write_npx(folder, tmp_path, behaviour)
        wrapper = subprocess.Popen(
            [sys.executable, str(MODULE), "serve", "--vault", str(tmp_path), "--session-id", "default-command"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=tmp_path,
        )
        wrappers.append(wrapper)
        return wrapper

    yield _start

    for wrapper in wrappers:
        if wrapper.poll() is None:
            wrapper.kill()
        wrapper.wait(timeout=WAIT_SECONDS)
        for pipe in (wrapper.stdin, wrapper.stdout, wrapper.stderr):
            if pipe is not None:
                pipe.close()
    marker = tmp_path / "tool.pid"
    if marker.exists():
        pid = int(marker.read_text(encoding="utf-8"))
        if not _alive(pid):
            return
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=False)
        else:
            os.kill(pid, signal.SIGKILL)


def test_bare_serve_starts_the_connector_through_npx_and_carries_its_messages(
    tmp_path: Path, start_through_npx: StartThroughNpx
) -> None:
    message = b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'
    wrapper = start_through_npx("echo")
    assert wrapper.stdin is not None and wrapper.stdout is not None and wrapper.stderr is not None
    _tool_pid(tmp_path)

    wrapper.stdin.write(message)
    wrapper.stdin.flush()
    answer = _first_line(wrapper.stdout)
    wrapper.stdin.close()
    status = wrapper.wait(timeout=WAIT_SECONDS)

    assert (answer, wrapper.stderr.read(), status) == (message, b"", 0)
    asked = (tmp_path / "npx-arguments.txt").read_text(encoding="utf-8").split()
    assert asked == list(lifecycle.default_serve_command()[1:])


@pytest.mark.parametrize("host", ["closes its input", "kills the wrapper"])
def test_the_connector_npx_started_leaves_with_its_session(
    tmp_path: Path, start_through_npx: StartThroughNpx, host: str
) -> None:
    # Like the real connector, this one leaves once its input closes. Windows
    # has no process group to stop it by, so its input has to close through
    # npx.cmd for it to leave at all.
    wrapper = start_through_npx("echo")
    tool = _tool_pid(tmp_path)
    assert wrapper.stdin is not None

    if host == "closes its input":
        wrapper.stdin.close()
    else:
        wrapper.kill()

    assert _wait_until(lambda: not _alive(tool)), "the connector outlived its session"
