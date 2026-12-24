"""A tool started with npx must not stay running after its Claude Code session.

Reported: npx and the tool it started were left behind when Claude Code closed.
Measured with real Claude Code: it asks a tool to stop, then kills it outright
about 0.45 s later, so clean-up that depends on the wrapper finishing is cut off.
"""

from __future__ import annotations

import json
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
TOOL_TREE = REPO_ROOT / "core/tests/fixtures/npx_tool_tree.py"
STAND_IN = REPO_ROOT / "core/tests/fixtures/google_workspace_mcp_stand_in.py"
WAIT_SECONDS = 8.0
HOST_KILLS_AFTER_SECONDS = 0.45
# The folder real npx (npm 11) runs slack-mcp from.
SLACK_FOLDER = "2dff3d4241262a39"

pytestmark = [
    pytest.mark.skipif(os.name != "posix", reason="process groups are POSIX"),
    pytest.mark.serial_sensitive,
    # The sweep looks at every process of this user, so these share a worker
    # with the other tests that leave orphans on purpose.
    pytest.mark.xdist_group("mcp_session_lifecycle"),
]

StartWrapped = Callable[..., "tuple[subprocess.Popen[bytes], int, int]"]
LeaveBehind = Callable[..., int]


def _wait_until(predicate: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _alive(pid: int) -> bool:
    return lifecycle._pid_is_alive(pid)


def _pids(marker: Path) -> tuple[int, ...]:
    assert _wait_until(marker.exists), "the tool never started"
    return tuple(int(pid) for pid in marker.read_text(encoding="utf-8").split())


@pytest.fixture
def vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A Dex folder, its machine state kept apart, and nothing left running after."""

    monkeypatch.setenv("DEX_MCP_LIFECYCLE_DIR", str(tmp_path / "lifecycle"))
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    monkeypatch.delenv("DEX_MCP_LIFECYCLE_CHILD", raising=False)
    yield tmp_path
    for record in lifecycle.list_processes():
        if str(tmp_path) in record.cmdline and record.pid != os.getpid():
            try:
                os.kill(record.pid, signal.SIGKILL)
            except OSError:
                pass


@pytest.fixture
def start_wrapped(vault: Path) -> Iterator[StartWrapped]:
    """Start the wrapper around npx and a tool that ignores polite stops."""

    wrappers: list[subprocess.Popen[bytes]] = []

    def _start(session_id: str = "this-window") -> tuple[subprocess.Popen[bytes], int, int]:
        marker = vault / f"tool-{len(wrappers)}.pids"
        wrapper = subprocess.Popen(
            [sys.executable, str(MODULE), "serve", "--session-id", session_id]
            + ["--", sys.executable, str(TOOL_TREE), str(marker), "--session-id", "for-the-tool"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        wrappers.append(wrapper)
        npx, tool = _pids(marker)
        assert _wait_until(lambda: bool(lifecycle.load_leases()))
        return wrapper, npx, tool

    yield _start

    for wrapper in wrappers:
        if wrapper.poll() is None:
            wrapper.kill()
        wrapper.wait(timeout=WAIT_SECONDS)
        for pipe in (wrapper.stdin, wrapper.stdout):
            if pipe is not None:
                pipe.close()


def test_the_wrapper_carries_messages_to_the_command_it_is_given(vault: Path) -> None:
    message = b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'
    wrapper = subprocess.Popen(
        [sys.executable, str(MODULE), "serve", "--", sys.executable, str(STAND_IN), str(vault / "echo"), "echo"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    assert wrapper.stdin is not None and wrapper.stdout is not None
    try:
        wrapper.stdin.write(message)
        wrapper.stdin.flush()
        assert select.select([wrapper.stdout], [], [], WAIT_SECONDS)[0], "nothing came back"
        assert os.read(wrapper.stdout.fileno(), 4096) == message
    finally:
        wrapper.communicate(timeout=WAIT_SECONDS)


def test_a_command_that_cannot_start_is_named_without_its_arguments(vault: Path) -> None:
    ran = subprocess.run(
        [sys.executable, str(MODULE), "serve", "--", "no-such-program", "--token", "synthetic-secret"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=WAIT_SECONDS,
    )

    assert ran.returncode == 1
    assert "could not start no-such-program" in ran.stderr
    assert "synthetic-secret" not in ran.stderr + ran.stdout


def test_closing_the_session_stops_a_tool_that_outlives_npx(start_wrapped: StartWrapped) -> None:
    wrapper, npx, tool = start_wrapped()
    assert wrapper.stdin is not None

    wrapper.stdin.close()

    assert _wait_until(lambda: not _alive(npx) and not _alive(tool))


@pytest.mark.parametrize("asked_first", [True, False], ids=["asked to stop, then killed", "killed outright"])
def test_the_tool_stops_when_the_host_kills_the_wrapper(start_wrapped: StartWrapped, asked_first: bool) -> None:
    wrapper, npx, tool = start_wrapped()

    if asked_first:
        wrapper.send_signal(signal.SIGINT)
        time.sleep(HOST_KILLS_AFTER_SECONDS)
    wrapper.kill()

    assert _wait_until(lambda: not _alive(npx) and not _alive(tool))


def test_the_next_session_stops_a_tool_whose_wrapper_and_guard_were_both_killed(
    start_wrapped: StartWrapped,
) -> None:
    wrapper, npx, tool = start_wrapped()
    (guard,) = [
        record.pid
        for record in lifecycle.list_processes()
        if record.ppid == wrapper.pid and "dex-mcp-guard" in record.cmdline
    ]
    os.kill(guard, signal.SIGKILL)
    wrapper.kill()
    wrapper.wait(timeout=WAIT_SECONDS)
    assert _alive(tool), "the tool must still be running for the sweep to matter"

    lifecycle.handle_hook({"hook_event_name": "SessionStart", "session_id": "next"}, mode="sweep")

    assert _wait_until(lambda: not _alive(npx) and not _alive(tool))
    assert lifecycle.load_leases() == []


@pytest.mark.parametrize("reason", ["clear", "resume"])
def test_a_tool_keeps_running_while_claude_code_stays_open(start_wrapped: StartWrapped, reason: str) -> None:
    _wrapper, _npx, tool = start_wrapped("this-window")

    lifecycle.handle_hook(
        {"hook_event_name": "SessionEnd", "session_id": "this-window", "reason": reason}, mode="hook"
    )

    assert _alive(tool)


@pytest.mark.parametrize("whose", ["this window", "another window"])
def test_closing_a_window_stops_only_its_own_tool(
    start_wrapped: StartWrapped, whose: str
) -> None:
    """A tool can be recorded under the session of a window that opened after its own."""

    _wrapper, _npx, tool = start_wrapped("this-window")
    another = subprocess.Popen(["sleep", "60"])
    try:
        if whose == "another window":
            lease = Path(str(lifecycle.load_leases()[0]["_path"]))
            recorded = json.loads(lease.read_text(encoding="utf-8"))
            assert recorded["host_pid"] == os.getpid()
            lease.write_text(json.dumps({**recorded, "host_pid": another.pid}), encoding="utf-8")

        lifecycle.handle_hook({"hook_event_name": "SessionEnd", "session_id": "this-window"}, mode="hook")

        if whose == "this window":
            assert _wait_until(lambda: not _alive(tool))
        else:
            assert _alive(tool)
    finally:
        another.kill()
        another.wait(timeout=WAIT_SECONDS)


@pytest.fixture
def leave_behind(vault: Path) -> Iterator[LeaveBehind]:
    """Start a tool the way npx does and end what started it; return the tool's pid."""

    holders: list[subprocess.Popen[bytes]] = []

    def _leave(folder: str = SLACK_FOLDER, *arguments: str, session: str = "closed") -> int:
        program = vault / "npm-cache/_npx" / folder / "node_modules/.bin/slack-mcp"
        program.parent.mkdir(parents=True, exist_ok=True)
        marker = vault / f"left-{len(holders)}.pid"
        program.write_text(
            "import os, pathlib, signal, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            f"path = pathlib.Path({str(marker)!r})\n"
            "path.with_suffix('.draft').write_text(str(os.getpid()))\n"
            "os.replace(path.with_suffix('.draft'), path)\n"
            "time.sleep(60)\n",
            encoding="utf-8",
        )
        # "closed": Claude Code, which led the group, has gone. "open": it still
        # runs, and only npx went. "detached": someone put it in the background.
        holder = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import subprocess, sys, time\n"
                "session, *command = sys.argv[1:]\n"
                "if session == 'open':\n"
                "    subprocess.run([sys.executable, '-c', 'import subprocess, sys; "
                "subprocess.Popen(sys.argv[1:])', *command])\n"
                "    time.sleep(60)\n"
                "subprocess.Popen(command, start_new_session=session == 'detached')\n",
                session,
                sys.executable,
                str(program),
                *arguments,
            ],
            start_new_session=True,
        )
        holders.append(holder)
        if session != "open":
            holder.wait(timeout=WAIT_SECONDS)
        (tool,) = _pids(marker)
        orphan = lambda: any(  # noqa: E731
            record.pid == tool and lifecycle._adopts_orphans(record.ppid) for record in lifecycle.list_processes()
        )
        assert _wait_until(orphan), "the tool still has the parent that started it"
        return tool

    yield _leave

    for holder in holders:
        if holder.poll() is None:
            holder.kill()
        holder.wait(timeout=WAIT_SECONDS)


def _register(vault: Path, *arguments: str) -> None:
    entry = {"command": "npx", "args": list(arguments), "env": {"SLACK_TOKEN": "synthetic-secret"}}
    (vault / ".mcp.json").write_text(json.dumps({"mcpServers": {"slack-mcp": entry}}), encoding="utf-8")


def _start_next_session() -> None:
    lifecycle.handle_hook({"hook_event_name": "SessionStart", "session_id": "next"}, mode="sweep")


def test_the_next_session_stops_what_a_directly_registered_npx_tool_left(
    vault: Path, leave_behind: LeaveBehind
) -> None:
    _register(vault, "-y", "slack-mcp", "--stdio")
    tool = leave_behind(SLACK_FOLDER, "--stdio")

    _start_next_session()

    assert _wait_until(lambda: not _alive(tool))


@pytest.mark.parametrize(
    ("registered", "left"),
    [
        (("-y", "slack-mcp"), {"session": "open"}),
        (("-y", "slack-mcp"), {"session": "detached"}),
        (("-y", "slack-mcp", "--other-account"), {}),
        (("-y", "another-tool"), {}),
    ],
    ids=["its session is open", "someone detached it", "other arguments", "not registered"],
)
def test_the_sweep_leaves_a_tool_that_is_not_a_leftover_of_this_folder(
    vault: Path, leave_behind: LeaveBehind, registered: tuple[str, ...], left: dict[str, str]
) -> None:
    _register(vault, *registered)
    tool = leave_behind(SLACK_FOLDER, **left)

    _start_next_session()

    assert _alive(tool)


def test_the_sweep_stops_a_leftover_but_not_the_open_session_whose_group_it_shares(
    vault: Path, leave_behind: LeaveBehind
) -> None:
    """npx can be gone while the Claude Code that started it is still open."""

    tool = leave_behind(SLACK_FOLDER, "google-workspace-mcp", "serve", session="open")
    group_leader = os.getpgid(tool)
    assert group_leader != tool and _alive(group_leader)

    _start_next_session()

    assert _wait_until(lambda: not _alive(tool))
    assert _alive(group_leader)


def test_the_sweep_stops_nothing_when_claude_code_is_process_one(
    vault: Path, leave_behind: LeaveBehind, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In a container every live tool then has process 1 as its parent."""

    _register(vault, "-y", "slack-mcp")
    tool = leave_behind(SLACK_FOLDER)
    real = lifecycle.list_processes()
    claude = lifecycle.ProcessRecord(pid=1, ppid=0, pgid=1, cmdline="claude")
    monkeypatch.setattr(
        lifecycle, "list_processes", lambda: [claude, *(record for record in real if record.pid != 1)]
    )

    _start_next_session()

    assert _alive(tool)


@pytest.mark.parametrize(
    ("arguments", "received"),
    [
        (["-y", "slack-mcp"], ""),
        (["-y", "slack-mcp", "-p", "8080"], "-p 8080"),
        (["-y", "--package", "slack-mcp", "slack", "--stdio"], "--stdio"),
        (["--package=slack-mcp", "--", "slack", "--stdio"], "--stdio"),
        (["-p", "slack-mcp", "-y", "slack"], ""),
    ],
)
def test_npx_arguments_give_the_folder_npx_runs_the_tool_from(
    vault: Path, arguments: list[str], received: str
) -> None:
    _register(vault, *arguments)

    assert lifecycle._registered_npx_tools(vault) == {(SLACK_FOLDER, received)}
