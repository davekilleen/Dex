"""The session wrapper must end cleanly while its host keeps the connection open.

Bug report: told to stop with its input still open, the wrapper was aborted by
Python ("Fatal Python error ... at interpreter shutdown") instead of exiting.
The same held locks could also keep it from exiting at all.
"""

from __future__ import annotations

import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Iterator

import pytest

from core.utils import mcp_session_lifecycle as lifecycle

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE = REPO_ROOT / "core/utils/mcp_session_lifecycle.py"
STAND_IN = REPO_ROOT / "core/tests/fixtures/google_workspace_mcp_stand_in.py"
GREETING = b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'
WAIT_SECONDS = 5.0
STALLED_SECONDS = 0.5
# Several times what the pipes between host and connector hold (64 KiB each by
# default); input still being taken past this is being thrown away.
FILL_LIMIT_BYTES = 1024 * 1024

pytestmark = [
    pytest.mark.skipif(os.name != "posix", reason="signals and pipe select are POSIX"),
    pytest.mark.serial_sensitive,
]

Start = Callable[..., "tuple[subprocess.Popen[bytes], int]"]


def _wait_until(predicate: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def _fill(fd: int) -> bool:
    """Write until the pipe has taken nothing for half a second; False if it never fills."""

    os.set_blocking(fd, False)
    block = GREETING * (4096 // len(GREETING))
    sent = 0
    while sent < FILL_LIMIT_BYTES:
        try:
            sent += os.write(fd, block)
        except BlockingIOError:
            if not select.select([], [fd], [], STALLED_SECONDS)[1]:
                return True
    return False


def _stderr_so_far(wrapper: subprocess.Popen[bytes]) -> str:
    # The connector inherits this pipe, so reading to its end would wait on a
    # connector the wrapper failed to stop.
    assert wrapper.stderr is not None
    os.set_blocking(wrapper.stderr.fileno(), False)
    return (wrapper.stderr.read() or b"").decode("utf-8", "replace")


@pytest.fixture
def start(tmp_path: Path) -> Iterator[Start]:
    """Start the wrapper around a stand-in connector; return it and the connector's pid."""

    wrappers: list[subprocess.Popen[bytes]] = []

    def _start(behaviour: str, *, stdout: int = subprocess.PIPE) -> tuple[subprocess.Popen[bytes], int]:
        marker = tmp_path / f"connector-{len(wrappers)}.pid"
        env = os.environ.copy()
        env["DEX_MCP_LIFECYCLE_DIR"] = str(tmp_path / "lifecycle")
        env["DEX_MCP_LIFECYCLE_CHILD"] = "\n".join([sys.executable, str(STAND_IN), str(marker), behaviour])
        wrapper = subprocess.Popen(
            [sys.executable, str(MODULE), "serve", "--vault", str(tmp_path), "--session-id", "stop"],
            stdin=subprocess.PIPE,
            stdout=stdout,
            stderr=subprocess.PIPE,
            env=env,
        )
        wrappers.append(wrapper)
        assert _wait_until(marker.exists), f"the connector never started: {_stderr_so_far(wrapper)}"
        return wrapper, int(marker.read_text(encoding="utf-8"))

    yield _start

    for wrapper in wrappers:
        if wrapper.poll() is None:
            wrapper.kill()
        wrapper.wait(timeout=WAIT_SECONDS)
        for pipe in (wrapper.stdin, wrapper.stdout, wrapper.stderr):
            if pipe is not None:
                pipe.close()
    for record in lifecycle.list_processes():
        # The marker path in its command line makes a leftover connector this test's own.
        if str(tmp_path) in record.cmdline:
            try:
                os.kill(record.pid, signal.SIGKILL)
            except OSError:
                pass


@pytest.mark.parametrize("stop_signal", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP], ids=lambda stop: stop.name)
def test_stop_signal_with_the_connection_open_exits_cleanly(start: Start, stop_signal: signal.Signals) -> None:
    wrapper, _connector = start("idle")

    wrapper.send_signal(stop_signal)

    assert wrapper.wait(timeout=WAIT_SECONDS) == 0, _stderr_so_far(wrapper)


def test_connector_leaving_with_the_connection_open_exits_cleanly(start: Start) -> None:
    """Dex's session-end step stops the connector, not the wrapper, so this is the wrapper's usual way out."""

    wrapper, _connector = start("quit")

    assert wrapper.wait(timeout=WAIT_SECONDS) == 0, _stderr_so_far(wrapper)


def test_stop_while_the_host_reads_no_output_exits(start: Start) -> None:
    """A host that has stopped reading must not hold the wrapper open."""

    unread, host_output = os.pipe()
    try:
        assert _fill(host_output)
        # The wrapper inherits this end with its mode; left non-blocking, its
        # write would fail at once where a real host's pipe makes it wait.
        os.set_blocking(host_output, True)
        # "talk" sends its message before it reports in, so once started the
        # wrapper has output for a host pipe that can take none.
        wrapper, _connector = start("talk", stdout=host_output)

        wrapper.send_signal(signal.SIGTERM)

        assert wrapper.wait(timeout=WAIT_SECONDS) == 0, _stderr_so_far(wrapper)
    finally:
        os.close(unread)
        os.close(host_output)


def test_stop_while_the_connector_reads_no_input_stops_the_connector(start: Start) -> None:
    """Input the connector never took must not keep the wrapper from stopping it."""

    wrapper, connector = start("idle")
    assert wrapper.stdin is not None
    assert _fill(wrapper.stdin.fileno()), "the wrapper took input its connector never read"

    wrapper.send_signal(signal.SIGTERM)

    assert wrapper.wait(timeout=WAIT_SECONDS) == 0, _stderr_so_far(wrapper)
    assert _wait_until(lambda: not lifecycle._pid_is_alive(connector))


def test_a_message_crosses_the_wrapper_each_way_while_the_connection_stays_open(start: Start) -> None:
    """The lock-free streams that let the wrapper stop must still carry the conversation."""

    wrapper, _connector = start("echo")
    assert wrapper.stdin is not None and wrapper.stdout is not None
    reply = wrapper.stdout.fileno()

    wrapper.stdin.write(GREETING)
    wrapper.stdin.flush()

    received = b""
    while len(received) < len(GREETING) and select.select([reply], [], [], WAIT_SECONDS)[0]:
        chunk = os.read(reply, 4096)
        if not chunk:
            break
        received += chunk
    assert received == GREETING
