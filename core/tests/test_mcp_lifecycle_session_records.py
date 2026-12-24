"""A session record left behind when a wrapper is killed is removed by a later session.

Reported: on Windows, killing the session wrapper stopped its tool through the
Windows job object, but left its JSON session record in the lifecycle folder
forever because session clean-up returned early on Windows.
"""

from __future__ import annotations

import contextlib
import json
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
GREETING = b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'
WAIT_SECONDS = 15.0

pytestmark = pytest.mark.serial_sensitive

StartWrapper = Callable[[str, str], "tuple[subprocess.Popen[bytes], int, Path]"]


def _wait_until(predicate: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _first_line(stream: IO[bytes]) -> bytes:
    # Pipes on Windows cannot be polled with select.select.
    lines: list[bytes] = []
    reader = threading.Thread(target=lambda: lines.append(stream.readline()), daemon=True)
    reader.start()
    reader.join(WAIT_SECONDS)
    return lines[0] if lines else b""


def _record_files(runtime: Path) -> set[Path]:
    leases = runtime / "leases"
    if not leases.is_dir():
        return set()
    return set(leases.glob("*.json"))


def _spawn_unrelated_sleeper() -> subprocess.Popen[bytes]:
    options: dict[str, object] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "posix":
        options["start_new_session"] = True
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], **options)


@pytest.fixture
def start_wrapper(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[StartWrapper]:
    """Start wrappers sharing one isolated lifecycle folder and clean up on teardown."""

    runtime = tmp_path / "lifecycle"
    monkeypatch.setenv("DEX_MCP_LIFECYCLE_DIR", str(runtime))
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    wrappers: list[subprocess.Popen[bytes]] = []
    markers: list[Path] = []

    def _start(session_id: str, behaviour: str) -> tuple[subprocess.Popen[bytes], int, Path]:
        before = _record_files(runtime)
        marker = tmp_path / f"tool-{len(wrappers)}.pid"
        markers.append(marker)
        env = os.environ.copy()
        env["DEX_MCP_LIFECYCLE_DIR"] = str(runtime)
        env["DEX_MCP_LIFECYCLE_CHILD"] = "\n".join([sys.executable, str(STAND_IN), str(marker), behaviour])
        wrapper = subprocess.Popen(
            [sys.executable, str(MODULE), "serve", "--vault", str(tmp_path), "--session-id", session_id],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        wrappers.append(wrapper)
        assert _wait_until(marker.exists), "the wrapper never started its tool"
        tool_pid = int(marker.read_text(encoding="utf-8"))
        assert _wait_until(lambda: bool(_record_files(runtime) - before)), "the wrapper never wrote its session record"
        (record_path,) = _record_files(runtime) - before
        return wrapper, tool_pid, record_path

    yield _start

    for wrapper in wrappers:
        if wrapper.poll() is None:
            if wrapper.stdin is not None:
                with contextlib.suppress(OSError):
                    wrapper.stdin.close()
            try:
                wrapper.wait(timeout=3)
            except subprocess.TimeoutExpired:
                wrapper.kill()
                wrapper.wait(timeout=WAIT_SECONDS)
        for pipe in (wrapper.stdin, wrapper.stdout, wrapper.stderr):
            if pipe is not None:
                with contextlib.suppress(OSError):
                    pipe.close()
    for marker in markers:
        if marker.exists():
            pid = int(marker.read_text(encoding="utf-8"))
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                if lifecycle._pid_is_alive(pid):
                    os.kill(pid, signal.SIGTERM if os.name == "nt" else signal.SIGKILL)


@pytest.mark.parametrize("hook_flag", ["--sweep", "--hook"], ids=["session-start-sweep", "session-end-hook"])
def test_a_later_session_removes_a_killed_wrappers_record_and_keeps_a_live_one(
    tmp_path: Path, start_wrapper: StartWrapper, hook_flag: str
) -> None:
    runtime = tmp_path / "lifecycle"
    live, _live_tool, live_record = start_wrapper("open-window", "echo")
    killed, killed_tool, killed_record = start_wrapper("killed-window", "idle")

    killed.kill()
    killed.wait(timeout=WAIT_SECONDS)
    assert _wait_until(lambda: not lifecycle._pid_is_alive(killed_tool)), "the killed wrapper's tool stayed running"
    assert _record_files(runtime) == {live_record, killed_record}

    completed = subprocess.run(
        [sys.executable, str(MODULE), hook_flag, "--vault", str(tmp_path), "--session-id", "later-window"],
        input=b"",
        capture_output=True,
        env={**os.environ, "DEX_MCP_LIFECYCLE_DIR": str(runtime)},
        timeout=WAIT_SECONDS,
        check=False,
    )

    assert (completed.returncode, completed.stdout, completed.stderr) == (0, b"", b"")
    assert _record_files(runtime) == {live_record}

    # Probing live's PID during the sweep must not have interrupted or signaled it.
    assert live.stdin is not None and live.stdout is not None
    live.stdin.write(GREETING)
    live.stdin.flush()
    assert _first_line(live.stdout) == GREETING


@pytest.mark.skipif(os.name != "nt", reason="POSIX keeps orphan records until the process-group sweep runs")
def test_starting_a_new_wrapper_on_windows_removes_a_killed_wrappers_record(
    tmp_path: Path, start_wrapper: StartWrapper
) -> None:
    runtime = tmp_path / "lifecycle"
    live, _live_tool, live_record = start_wrapper("open-window", "echo")
    killed, killed_tool, killed_record = start_wrapper("killed-window", "idle")

    killed.kill()
    killed.wait(timeout=WAIT_SECONDS)
    assert _wait_until(lambda: not lifecycle._pid_is_alive(killed_tool))
    assert _record_files(runtime) == {live_record, killed_record}

    later, _later_tool, later_record = start_wrapper("later-window", "echo")

    assert not killed_record.exists()
    assert _record_files(runtime) == {live_record, later_record}

    assert later.stdin is not None
    later.stdin.close()
    assert later.wait(timeout=WAIT_SECONDS) == 0
    assert _record_files(runtime) == {live_record}


def test_pid_reuse_does_not_keep_a_killed_wrappers_record_or_harm_the_new_process(
    tmp_path: Path, start_wrapper: StartWrapper
) -> None:
    runtime = tmp_path / "lifecycle"
    killed, killed_tool, killed_record = start_wrapper("killed-window", "idle")
    killed.kill()
    killed.wait(timeout=WAIT_SECONDS)
    assert _wait_until(lambda: not lifecycle._pid_is_alive(killed_tool))
    recorded = json.loads(killed_record.read_text(encoding="utf-8"))

    reused = _spawn_unrelated_sleeper()
    try:
        killed_record.write_text(json.dumps({**recorded, "wrapper_pid": reused.pid}), encoding="utf-8")

        completed = subprocess.run(
            [sys.executable, str(MODULE), "--sweep", "--vault", str(tmp_path), "--session-id", "later-window"],
            input=b"",
            capture_output=True,
            env={**os.environ, "DEX_MCP_LIFECYCLE_DIR": str(runtime)},
            timeout=WAIT_SECONDS,
            check=False,
        )

        assert completed.returncode == 0
        assert _record_files(runtime) == set()
        assert reused.poll() is None
        assert lifecycle._pid_is_alive(reused.pid)
    finally:
        reused.terminate()
        reused.wait(timeout=WAIT_SECONDS)


def test_legacy_record_without_birth_is_removed_when_a_newer_process_reuses_its_pid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = tmp_path / "lifecycle"
    monkeypatch.setenv("DEX_MCP_LIFECYCLE_DIR", str(runtime))
    reused = _spawn_unrelated_sleeper()
    try:
        legacy_record = lifecycle.write_lease(
            "older-release",
            wrapper_pid=reused.pid,
            child_pid=reused.pid,
            pgid=reused.pid,
        )
        recorded = json.loads(legacy_record.read_text(encoding="utf-8"))
        recorded.pop("wrapper_birth", None)
        recorded.pop("wrapper_image", None)
        recorded["created_at"] = time.time() - 10.0
        legacy_record.write_text(json.dumps(recorded), encoding="utf-8")

        completed = subprocess.run(
            [sys.executable, str(MODULE), "--sweep", "--vault", str(tmp_path), "--session-id", "later-window"],
            input=b"",
            capture_output=True,
            env={**os.environ, "DEX_MCP_LIFECYCLE_DIR": str(runtime)},
            timeout=WAIT_SECONDS,
            check=False,
        )

        assert completed.returncode == 0
        assert _record_files(runtime) == set()
        assert reused.poll() is None
    finally:
        reused.terminate()
        reused.wait(timeout=WAIT_SECONDS)
