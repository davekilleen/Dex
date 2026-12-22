"""DEX-156: google-workspace-mcp must not outlive the Claude Code session."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core.utils import mcp_session_lifecycle as lifecycle

REPO_ROOT = Path(__file__).resolve().parents[2]
PAIR_FIXTURE = REPO_ROOT / "core/tests/fixtures/google_workspace_mcp_pair.py"
MODULE = REPO_ROOT / "core/utils/mcp_session_lifecycle.py"
SETTINGS = REPO_ROOT / ".claude/settings.json"

pytestmark = [
    pytest.mark.skipif(os.name != "posix", reason="process groups are POSIX"),
    pytest.mark.serial_sensitive,
    # These tests scan and reap real connector pairs. CI's --dist loadgroup
    # otherwise runs them on different workers, so one SessionEnd sweep can
    # take down another test's pair.
    pytest.mark.xdist_group("mcp_session_lifecycle"),
]


def _wait_until(predicate, *, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _read_pair(marker: Path) -> tuple[int, int]:
    assert _wait_until(lambda: marker.exists() and len(marker.read_text().split()) == 2)
    parent_text, child_text = marker.read_text(encoding="utf-8").split()
    return int(parent_text), int(child_text)


def _alive(pid: int) -> bool:
    return lifecycle._pid_is_alive(pid)


def _pair_has_exited(reader: int) -> bool:
    # A nonblocking FIFO read distinguishes a live writer (EAGAIN) from
    # EOF, without relying on POLLHUP-only registration (which failed on Darwin).
    try:
        data = os.read(reader, 1)
    except BlockingIOError:
        return False
    assert data == b"", "the lifetime FIFO must not carry data"
    return True


def _child_command(marker: Path) -> str:
    return "\n".join([sys.executable, str(PAIR_FIXTURE), str(marker), "google-workspace-mcp", "serve"])


def _serve_env(tmp_path: Path, marker: Path, session_id: str) -> dict[str, str]:
    env = os.environ.copy()
    env["DEX_MCP_LIFECYCLE_DIR"] = str(tmp_path / "lifecycle")
    env["DEX_MCP_LIFECYCLE_CHILD"] = _child_command(marker)
    env["DEX_MCP_SESSION_ID"] = session_id
    env["VAULT_PATH"] = str(tmp_path)
    env["PYTHONPATH"] = str(REPO_ROOT)
    return env


def _start_wrapper(tmp_path: Path, session_id: str) -> tuple[subprocess.Popen[bytes], Path, int, int]:
    marker = tmp_path / f"{session_id}.pair"
    process = subprocess.Popen(
        [sys.executable, str(MODULE), "serve", "--vault", str(tmp_path), "--session-id", session_id],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=_serve_env(tmp_path, marker, session_id),
    )
    parent_pid, child_pid = _read_pair(marker)
    assert _alive(parent_pid), "connector parent never started"
    assert _alive(child_pid), "connector child never started"
    return process, marker, parent_pid, child_pid


def _stop_wrapper(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        try:
            process.terminate()
        except OSError:
            pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)


@pytest.fixture
def isolated_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEX_MCP_LIFECYCLE_DIR", str(tmp_path / "lifecycle"))
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    yield tmp_path
    own_pgid = os.getpgrp()
    for record in lifecycle.list_managed_processes():
        # Only this test's vault/marker paths — matching the shared pair
        # fixture path would SIGKILL another worker's connector pair.
        if str(tmp_path) not in record.cmdline:
            continue
        try:
            if record.pgid == own_pgid:
                os.kill(record.pid, signal.SIGKILL)
            else:
                os.killpg(record.pgid, signal.SIGKILL)
        except OSError:
            try:
                os.kill(record.pid, signal.SIGKILL)
            except OSError:
                pass


def test_stdin_close_reaps_the_process_pair(isolated_lifecycle: Path) -> None:
    wrapper, _marker, parent_pid, child_pid = _start_wrapper(isolated_lifecycle, "tab-one")
    assert wrapper.stdin is not None
    wrapper.stdin.close()
    wrapper.wait(timeout=5)
    assert _wait_until(lambda: not _alive(parent_pid) and not _alive(child_pid))
    assert not _alive(parent_pid)
    assert not _alive(child_pid)
    assert not _alive(wrapper.pid)


def test_sigterm_on_wrapper_reaps_the_process_pair(isolated_lifecycle: Path) -> None:
    wrapper, _marker, parent_pid, child_pid = _start_wrapper(isolated_lifecycle, "tab-term")
    wrapper.send_signal(signal.SIGTERM)
    wrapper.wait(timeout=5)
    assert _wait_until(lambda: not _alive(parent_pid) and not _alive(child_pid))
    assert not _alive(parent_pid)
    assert not _alive(child_pid)


def test_parent_death_reaps_the_process_pair(isolated_lifecycle: Path) -> None:
    marker = isolated_lifecycle / "dying.pair"
    exit_fifo = isolated_lifecycle / "pair-exit"
    os.mkfifo(exit_fifo)
    env = _serve_env(isolated_lifecycle, marker, "dying-parent")
    env["DEX_TEST_PAIR_EXIT_FIFO"] = str(exit_fifo)
    reader = os.open(exit_fifo, os.O_RDONLY | os.O_NONBLOCK)
    grandparent = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import os, subprocess, sys\n"
                "subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE)\n"
                "sys.stdin.buffer.read(1)\n"
                "os._exit(0)\n"
            ),
            sys.executable,
            str(MODULE),
            "serve",
            "--vault",
            str(isolated_lifecycle),
            "--session-id",
            "dying-parent",
        ],
        stdin=subprocess.PIPE,
        env=env,
    )
    try:
        parent_pid, child_pid = _read_pair(marker)
        assert parent_pid != child_pid
        assert not _pair_has_exited(reader), "the process pair exited before parent death"
        assert grandparent.stdin is not None
        grandparent.stdin.write(b"1")
        grandparent.stdin.close()
        assert grandparent.wait(timeout=5) == 0
        assert _wait_until(lambda: _pair_has_exited(reader), timeout=8)
    finally:
        os.close(reader)
        if grandparent.stdin is not None:
            grandparent.stdin.close()
        _stop_wrapper(grandparent)


def test_pair_exit_event_requires_both_processes_to_exit(isolated_lifecycle: Path) -> None:
    marker = isolated_lifecycle / "event-control.pair"
    exit_fifo = isolated_lifecycle / "event-control-exit"
    os.mkfifo(exit_fifo)
    env = {**os.environ, "DEX_TEST_PAIR_EXIT_FIFO": str(exit_fifo)}
    reader = os.open(exit_fifo, os.O_RDONLY | os.O_NONBLOCK)
    process = subprocess.Popen(
        [sys.executable, str(PAIR_FIXTURE), str(marker)],
        env=env,
        start_new_session=True,
    )
    try:
        parent_pid, child_pid = _read_pair(marker)
        assert process.pid == parent_pid
        os.kill(parent_pid, signal.SIGKILL)
        process.wait(timeout=5)
        assert not _pair_has_exited(reader), "the surviving child still owns the writer"
        os.kill(child_pid, signal.SIGKILL)
        assert _wait_until(lambda: _pair_has_exited(reader), timeout=8)
    finally:
        os.close(reader)
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)


def test_process_collected_during_the_check_is_not_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    """The orphan sweep's result must not flip back to alive once a process is gone."""
    process = subprocess.Popen([sys.executable, "-c", ""])
    process.wait(timeout=5)
    real_kill = os.kill
    checks: list[int] = []

    def zombie_then_collected(pid: int, signum: int) -> None:
        # A zombie still accepts signal 0; by the next look it has been collected.
        checks.append(pid)
        if len(checks) > 1:
            real_kill(pid, signum)

    monkeypatch.setattr(lifecycle.os, "kill", zombie_then_collected)

    assert not lifecycle._pid_is_alive(process.pid)


def test_session_end_reaps_only_that_session_pair(isolated_lifecycle: Path) -> None:
    first, _first_marker, first_parent, first_child = _start_wrapper(isolated_lifecycle, "session-a")
    second, _second_marker, second_parent, second_child = _start_wrapper(isolated_lifecycle, "session-b")
    try:
        result = lifecycle.handle_hook(
            {"hook_event_name": "SessionEnd", "session_id": "session-a"},
            mode="hook",
        )
        assert _wait_until(lambda: not _alive(first_parent) and not _alive(first_child))
        assert first_parent in result.reaped_pids or not _alive(first_parent)
        assert not _alive(first_parent)
        assert not _alive(first_child)
        assert _alive(second_parent)
        assert _alive(second_child)
    finally:
        _stop_wrapper(first)
        _stop_wrapper(second)
        lifecycle.reap_session("session-b")


def test_orphan_sweep_reaps_reparented_pair_and_leaves_live_session(
    isolated_lifecycle: Path,
) -> None:
    live, _live_marker, live_parent, live_child = _start_wrapper(isolated_lifecycle, "live-tab")
    leaked = subprocess.Popen(
        [sys.executable, str(PAIR_FIXTURE), str(isolated_lifecycle / "leaked.pair"), "google-workspace-mcp", "serve"],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    leaked_parent, leaked_child = _read_pair(isolated_lifecycle / "leaked.pair")
    os.kill(leaked.pid, signal.SIGKILL)
    leaked.wait(timeout=3)
    assert _wait_until(lambda: not _alive(leaked_parent) and _alive(leaked_child))
    try:
        lifecycle.mark_session_alive("live-tab")
        result = lifecycle.reap_orphans(living_session_ids={"live-tab"})
        assert _wait_until(lambda: not _alive(leaked_child))
        assert not _alive(leaked_child)
        assert _alive(live_parent)
        assert _alive(live_child)
        assert leaked_child in result.reaped_pids
    finally:
        _stop_wrapper(live)
        lifecycle.reap_session("live-tab")
        for pid in (leaked_parent, leaked_child, leaked.pid):
            if _alive(pid):
                try:
                    os.killpg(os.getpgid(pid), signal.SIGKILL)
                except OSError:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass


def test_zombie_pid_is_not_treated_as_alive() -> None:
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import os, time\n"
                "pid = os.fork()\n"
                "if pid == 0:\n"
                "    os._exit(0)\n"
                "print(pid, flush=True)\n"
                "time.sleep(30)\n"
            ),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout is not None
    zombie = int(holder.stdout.readline())
    try:
        assert _wait_until(lambda: not lifecycle._pid_is_alive(zombie))
        assert not lifecycle._pid_is_alive(zombie)
        assert lifecycle._pid_is_zombie(zombie) or not _alive(zombie)
    finally:
        holder.kill()
        holder.wait(timeout=3)


def test_pid_reuse_does_not_kill_unrelated_process(isolated_lifecycle: Path) -> None:
    # Own process group: a victim that shares the pytest worker's group is not
    # unrelated. If reap_session ever killpg'd that shared group, the CI step
    # died with "operation was canceled" instead of a failed assertion.
    victim = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        lifecycle.write_lease(
            "stale",
            wrapper_pid=victim.pid,
            child_pid=victim.pid,
            pgid=os.getpgid(victim.pid),
        )
        result = lifecycle.reap_session("stale")
        assert _alive(victim.pid)
        assert victim.pid in result.skipped_pids or victim.pid not in result.reaped_pids
    finally:
        victim.terminate()
        victim.wait(timeout=3)


def test_oneshot_cli_is_not_managed() -> None:
    assert not lifecycle.is_managed_cmdline("npx -y google-workspace-mcp accounts add main")
    assert not lifecycle.is_managed_cmdline("npx -y google-workspace-mcp status")
    assert not lifecycle.is_managed_cmdline("npx -y google-workspace-mcp setup")
    assert lifecycle.is_managed_cmdline("npx -y google-workspace-mcp serve")
    assert lifecycle.is_managed_cmdline(f"{sys.executable} {MODULE} serve")


def test_hook_empty_payload_is_silent_success(isolated_lifecycle: Path) -> None:
    completed = subprocess.run(
        [sys.executable, str(MODULE), "--hook", "--vault", str(isolated_lifecycle)],
        input=b"",
        capture_output=True,
        env={**os.environ, "DEX_MCP_LIFECYCLE_DIR": str(isolated_lifecycle / "lifecycle")},
        check=False,
    )
    assert completed.returncode == 0
    assert completed.stdout == b""


def test_settings_wire_lifecycle_on_session_start_and_end() -> None:
    settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    start_commands = [hook["command"] for hook in settings["hooks"]["SessionStart"][0]["hooks"]]
    end_commands = [hook["command"] for hook in settings["hooks"]["SessionEnd"][0]["hooks"]]
    assert any("mcp_session_lifecycle.py" in command and "--sweep" in command for command in start_commands)
    assert any("mcp_session_lifecycle.py" in command and "--hook" in command for command in end_commands)
    assert end_commands[0].index("mcp_session_lifecycle.py") >= 0
