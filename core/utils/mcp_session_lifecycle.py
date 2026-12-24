"""Stop the tools a Claude Code session started when that session ends.

A tool started with ``npx`` is several processes: npx itself, sometimes a shell,
and the tool. Closing Claude Code can leave some of them running, and after
enough sessions the machine is unusable until someone runs ``pkill``.

This module is the lifecycle owner:

- ``serve -- <command>`` is the MCP command. It starts the tool in its own
  process group, forwards stdio, and stops the whole group on stdin close,
  signal, or parent death. Bare ``serve`` starts the Google Workspace connector.
- A small guard process does the stopping, so it still happens when the wrapper
  itself is killed. A session lease under a machine temp directory (never the
  vault) covers the case where the guard was killed too.
- Windows has no process groups. There the tool runs in a job that Windows ends
  with the wrapper, so later sessions only need to clear session records left
  by killed wrappers.
- SessionEnd reaps this session's leases and any leftover orphans.
- SessionStart sweeps orphans from sessions that never got a clean close,
  including tools the vault's ``.mcp.json`` starts with ``npx`` directly.

Leases live under ``$TMPDIR/dex-mcp-lifecycle-<uid>/``. That is local
machine state, not a vault write.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence, TextIO

try:
    from .windows_job import WindowsJob
except ImportError:  # run as a file, which is how Claude Code starts the wrapper
    from windows_job import WindowsJob

SERVER_TOKEN = "google-workspace-mcp"
# Path fragment of the wrapper — not the test module name, which also
# contains "mcp_session_lifecycle.py" and would match a pytest command.
WRAPPER_TOKEN = "utils/mcp_session_lifecycle.py"
ONESHOT_TOKENS = (" accounts ", " test-permissions", " setup", " status")
DEFAULT_CHILD = ("npx", "-y", "google-workspace-mcp", "serve")
LEASE_DIRNAME = "leases"
SESSIONS_DIRNAME = "sessions"
LATEST_SESSION_NAME = "latest-session"
ORPHAN_PARENTS = frozenset({0, 1})
TERM_WAIT_SECONDS = 1.0
KILL_WAIT_SECONDS = 1.0
GUARD_WAIT_SECONDS = 5.0
PARENT_POLL_SECONDS = 0.25
LEASE_MARKER_VARIABLE = "DEX_MCP_LEASE"
# Claude Code stays open after these, and so do its tools.
HOST_STAYS_OPEN_REASONS = frozenset({"clear", "resume"})
NPX_FLAGS_WITH_VALUE = frozenset({"-p", "--package", "-c", "--call", "-w", "--workspace"})
NPX_TOOL = re.compile(r"/_npx/([0-9a-f]{16})/node_modules/\.bin/\S+(?: (.*))?$")
_WINDOWS_EPOCH_TICKS = 116_444_736_000_000_000
_WINDOWS_TICKS_PER_SECOND = 10_000_000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_SYNCHRONIZE = 0x00100000
_WAIT_OBJECT_0 = 0
_ERROR_ACCESS_DENIED = 5
_WINDOWS_API: tuple[object, type] | None = None
# Claude Code kills a tool outright about 0.45 s after first asking it to stop,
# which is sooner than a tool that ignores polite stops can be dealt with. This
# runs in a session of its own, so it outlives the wrapper: it learns the group,
# waits for the wrapper to close the pipe or die, then stops the group.
GROUP_GUARD = """
read -r group || exit 0
read -r _
kill -TERM "-$group" 2>/dev/null || exit 0
checks=0
while [ "$checks" -lt 20 ]; do
  kill -0 "-$group" 2>/dev/null || exit 0
  sleep 0.05
  checks=$((checks + 1))
done
kill -KILL "-$group" 2>/dev/null
"""


@dataclass(frozen=True)
class ProcessRecord:
    pid: int
    ppid: int
    pgid: int
    cmdline: str


@dataclass(frozen=True)
class ReapResult:
    reaped_pids: tuple[int, ...]
    skipped_pids: tuple[int, ...]


@dataclass(frozen=True)
class _WindowsProcess:
    birth: int | None
    image: str | None


def runtime_dir(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Return the per-user lease directory (temp, never the vault)."""

    if explicit is not None:
        path = Path(explicit)
    elif os.environ.get("DEX_MCP_LIFECYCLE_DIR"):
        path = Path(os.environ["DEX_MCP_LIFECYCLE_DIR"])
    else:
        path = Path(tempfile.gettempdir()) / f"dex-mcp-lifecycle-{_user_token()}"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def resolve_vault(explicit: str | os.PathLike[str] | None = None) -> Path:
    raw = explicit or os.environ.get("VAULT_PATH") or os.environ.get("CLAUDE_PROJECT_DIR")
    if not raw:
        return Path.cwd()
    return Path(raw)


def resolve_session_id(payload: Mapping[str, object] | None = None) -> str:
    if payload:
        for key in ("session_id", "sessionId"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    for key in ("DEX_MCP_SESSION_ID", "CLAUDE_SESSION_ID"):
        value = os.environ.get(key)
        if value and value.strip():
            return value.strip()
    latest = runtime_dir() / LATEST_SESSION_NAME
    try:
        stored = latest.read_text(encoding="utf-8").strip()
    except OSError:
        stored = ""
    if stored:
        return stored
    return f"wrapper-{os.getpid()}"


def is_managed_cmdline(cmdline: str) -> bool:
    """True for the long-running connector, never one-shot CLI commands."""

    if not cmdline:
        return False
    compact = f" {cmdline} "
    if SERVER_TOKEN not in cmdline and WRAPPER_TOKEN not in cmdline:
        return False
    lowered = compact.replace("\x00", " ")
    if any(token in lowered for token in ONESHOT_TOKENS):
        return False
    if WRAPPER_TOKEN in cmdline:
        return "serve" in cmdline.split() or "serve" in cmdline
    return SERVER_TOKEN in cmdline


def list_processes() -> list[ProcessRecord]:
    proc = Path("/proc")
    if proc.is_dir():
        records = _list_procfs(proc)
        if records is not None:
            return records
    return _list_ps()


def list_managed_processes() -> list[ProcessRecord]:
    return [record for record in list_processes() if is_managed_cmdline(record.cmdline)]


def write_lease(
    session_id: str,
    *,
    wrapper_pid: int,
    child_pid: int,
    pgid: int,
    host_pid: int | None = None,
    marker: str | None = None,
) -> Path:
    directory = runtime_dir() / LEASE_DIRNAME
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / f"{_safe_token(session_id)}--{pgid}.json"
    payload: dict[str, object] = {
        "session_id": session_id,
        "host_pid": host_pid,
        "marker": marker,
        "wrapper_pid": wrapper_pid,
        "child_pid": child_pid,
        "pgid": pgid,
        "created_at": time.time(),
    }
    if os.name == "nt" and wrapper_pid == os.getpid():
        own = _windows_running_process(wrapper_pid)
        if own is not None and own.birth is not None:
            payload["wrapper_birth"] = own.birth
        if own is not None and own.image is not None:
            payload["wrapper_image"] = own.image
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def load_leases() -> list[dict[str, object]]:
    directory = runtime_dir() / LEASE_DIRNAME
    if not directory.is_dir():
        return []
    leases: list[dict[str, object]] = []
    for path in directory.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        payload["_path"] = str(path)
        leases.append(payload)
    return leases


def mark_session_alive(session_id: str) -> None:
    sessions = runtime_dir() / SESSIONS_DIRNAME
    sessions.mkdir(mode=0o700, parents=True, exist_ok=True)
    (sessions / _safe_token(session_id)).write_text(str(time.time()), encoding="utf-8")
    (runtime_dir() / LATEST_SESSION_NAME).write_text(session_id, encoding="utf-8")


def mark_session_closed(session_id: str) -> None:
    path = runtime_dir() / SESSIONS_DIRNAME / _safe_token(session_id)
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def reap_session(session_id: str) -> ReapResult:
    """Kill the process groups recorded for ``session_id`` by this session's host."""

    reaped: list[int] = []
    skipped: list[int] = []
    leases = [lease for lease in load_leases() if lease.get("session_id") == session_id]
    if not leases:
        return ReapResult((), ())
    # Claude Code does not tell a tool which session started it, so the session
    # in a lease is the latest one the machine saw. With two windows open that
    # can be the other window's.
    hosts = {None, *_own_and_ancestor_pids()}
    for lease in leases:
        if _as_int(lease.get("host_pid")) not in hosts:
            continue
        result = _reap_lease(lease)
        reaped.extend(result.reaped_pids)
        skipped.extend(result.skipped_pids)
    return ReapResult(tuple(dict.fromkeys(reaped)), tuple(dict.fromkeys(skipped)))


def reap_orphans(*, living_session_ids: Iterable[str] | None = None) -> ReapResult:
    """Reap leftover tools whose wrapper is gone or parent is init."""

    _ = living_session_ids
    reaped: list[int] = []
    skipped: list[int] = []

    for lease in load_leases():
        # A live wrapper is still its session's tool, even if the
        # session-alive file was never written. Only reap_session() may
        # take down a living wrapper.
        if _lease_wrapper_is_running(lease):
            continue
        if os.name != "posix":
            _unlink_lease(lease)
            continue
        result = _reap_lease(lease)
        reaped.extend(result.reaped_pids)
        skipped.extend(result.skipped_pids)

    if os.name != "posix":
        return ReapResult((), ())

    leased_pgids = {
        _as_int(lease.get("pgid"))
        for lease in load_leases()
        if _as_int(lease.get("pgid")) is not None
    }
    records = list_processes()
    if any(record.pid == 1 and "claude" in record.cmdline for record in records):
        # In a container Claude Code can be process 1 itself, so having it as
        # the parent does not make a tool an orphan.
        return ReapResult(tuple(dict.fromkeys(reaped)), tuple(dict.fromkeys(skipped)))
    by_pid = {record.pid: record for record in records}
    registered = _registered_npx_tools(resolve_vault())
    for record in records:
        if is_managed_cmdline(record.cmdline):
            if record.pid in {os.getpid(), os.getppid()}:
                skipped.append(record.pid)
                continue
            leftover = record if _adopts_orphans(record.ppid) else None
        else:
            leftover = _leftover_of_npx(record, by_pid, registered)
        if leftover is None or leftover.pgid in leased_pgids:
            continue
        # Only the leftover and what it started: its process group belongs to
        # the Claude Code that started it, which can still be open.
        tree = _tree(leftover, records)
        stopped = _stop_processes(tree)
        reaped.extend(stopped)
        skipped.extend(item.pid for item in tree if item.pid not in stopped)

    return ReapResult(tuple(dict.fromkeys(reaped)), tuple(dict.fromkeys(skipped)))


def handle_hook(payload: object, *, mode: str = "auto") -> ReapResult:
    """SessionEnd reaps this session; SessionStart records it and sweeps orphans."""

    data = payload if isinstance(payload, dict) else {}
    event = ""
    if isinstance(data, dict):
        raw_event = data.get("hook_event_name") or data.get("hookEventName") or ""
        event = raw_event if isinstance(raw_event, str) else ""
    session_id = resolve_session_id(data if isinstance(data, dict) else None)

    reaped: list[int] = []
    skipped: list[int] = []
    if mode == "sweep" or event == "SessionStart" or (mode == "auto" and event == "SessionStart"):
        mark_session_alive(session_id)
        result = reap_orphans(living_session_ids=_living_session_ids() | {session_id})
        reaped.extend(result.reaped_pids)
        skipped.extend(result.skipped_pids)
    if mode == "hook" or event == "SessionEnd" or (mode == "auto" and event in {"", "SessionEnd"}):
        if os.name == "posix" and data.get("reason") not in HOST_STAYS_OPEN_REASONS:
            result = reap_session(session_id)
            reaped.extend(result.reaped_pids)
            skipped.extend(result.skipped_pids)
        mark_session_closed(session_id)
        orphans = reap_orphans()
        reaped.extend(orphans.reaped_pids)
        skipped.extend(orphans.skipped_pids)
    return ReapResult(tuple(dict.fromkeys(reaped)), tuple(dict.fromkeys(skipped)))


def serve(
    *,
    session_id: str | None = None,
    child_command: Sequence[str] | None = None,
) -> int:
    """Run a tool in a process group and stop the group on host close."""

    resolved_session = session_id or resolve_session_id()
    host_pid = os.getppid()
    marker = secrets.token_hex(16)
    command = _child_command(child_command)
    stop = threading.Event()
    child: subprocess.Popen[bytes] | None = None
    guard: subprocess.Popen[bytes] | None = None
    job: WindowsJob | None = None
    lease_path: Path | None = None

    def shutdown(_signum: int | None = None, _frame: object | None = None) -> None:
        stop.set()

    previous = {
        signal.SIGTERM: signal.signal(signal.SIGTERM, shutdown),
        signal.SIGINT: signal.signal(signal.SIGINT, shutdown),
    }
    if hasattr(signal, "SIGHUP"):
        previous[signal.SIGHUP] = signal.signal(signal.SIGHUP, shutdown)
    _install_parent_death_signal(shutdown)

    try:
        # Started first, so there is no moment when the tool runs unguarded for
        # as long as a program takes to start.
        guard = _start_guard()
        child, job = _start_tool(command, marker)
        if guard is not None and guard.stdin is not None:
            guard.stdin.write(f"{child.pid}\n".encode())
        if child.stdin is None or child.stdout is None:
            return 1
        mark_session_alive(resolved_session)
        if os.name != "posix":
            # A host on Windows may start wrapped tools without running bash hooks.
            reap_orphans()
        lease_path = write_lease(
            resolved_session,
            wrapper_pid=os.getpid(),
            child_pid=child.pid,
            pgid=_process_group_id(child.pid),
            host_pid=host_pid,
            marker=marker,
        )
        stdin_thread = threading.Thread(
            target=_forward_bytes,
            args=(_unbuffered(sys.stdin, "r"), child.stdin, stop),
            daemon=True,
        )
        stdout_thread = threading.Thread(
            target=_forward_bytes,
            args=(child.stdout, _unbuffered(sys.stdout, "w"), None),
            daemon=True,
        )
        stdin_thread.start()
        stdout_thread.start()
        parent_thread = threading.Thread(
            target=_watch_parent,
            args=(host_pid, stop),
            daemon=True,
        )
        parent_thread.start()

        while not stop.is_set():
            if child.poll() is not None:
                break
            if not stdin_thread.is_alive():
                break
            time.sleep(0.05)
        return 0
    except OSError as error:
        # The host shows this next to the tool. Only the program is named: its
        # arguments can hold keys.
        print(f"Dex could not start {command[0]}: {error.strerror}", file=sys.stderr)
        return 1
    finally:
        _stop_tool(child, guard, job)
        if lease_path is not None:
            try:
                lease_path.unlink()
            except FileNotFoundError:
                pass
        for signum, handler in previous.items():
            try:
                signal.signal(signum, handler)
            except (ValueError, OSError):
                pass


def default_serve_command() -> tuple[str, ...]:
    return DEFAULT_CHILD


def wrapped_program(arguments: object) -> str | None:
    """The program an MCP entry's arguments ask this wrapper to start, if they name one."""

    if not isinstance(arguments, list) or not arguments or WRAPPER_TOKEN not in str(arguments[0]):
        return None
    if "--" not in arguments[:-1]:
        return None
    return str(arguments[arguments.index("--") + 1])


def _child_command(override: Sequence[str] | None) -> list[str]:
    if override:
        return [os.fspath(part) for part in override]
    raw = os.environ.get("DEX_MCP_LIFECYCLE_CHILD")
    if raw:
        return [part for part in raw.split("\n") if part]
    return list(DEFAULT_CHILD)


def _user_token() -> str:
    getuid = getattr(os, "getuid", None)
    if callable(getuid):
        return str(getuid())
    return "user"


def _safe_token(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in value)
    return cleaned or "session"


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _living_session_ids() -> set[str]:
    directory = runtime_dir() / SESSIONS_DIRNAME
    if not directory.is_dir():
        return set()
    living: set[str] = set()
    for path in directory.iterdir():
        if path.is_file():
            living.add(path.name)
    return living


def _list_procfs(proc: Path) -> list[ProcessRecord] | None:
    records: list[ProcessRecord] = []
    try:
        pid_dirs = list(proc.iterdir())
    except OSError:
        return None
    for pid_dir in pid_dirs:
        if not pid_dir.name.isdigit():
            continue
        record = _read_procfs_record(pid_dir)
        if record is not None:
            records.append(record)
    return records


def _adopts_orphans(pid: int) -> bool:
    """True when a process with this parent has lost the one that started it."""

    if pid in ORPHAN_PARENTS:
        return True
    # A Linux login session runs its own systemd, which registers as a child
    # subreaper, so orphans land there and never reach PID 1.
    try:
        raw = (Path("/proc") / str(pid) / "cmdline").read_bytes()
    except OSError:
        return False
    arguments = raw.split(b"\x00")
    return os.path.basename(arguments[0]) == b"systemd" and b"--user" in arguments[1:]


def _read_procfs_record(pid_dir: Path) -> ProcessRecord | None:
    try:
        pid = int(pid_dir.name)
        stat_text = (pid_dir / "stat").read_text(encoding="utf-8", errors="replace")
        cmdline_raw = (pid_dir / "cmdline").read_bytes()
    except (OSError, ValueError):
        return None
    close = stat_text.rfind(")")
    if close == -1:
        return None
    fields = stat_text[close + 2 :].split()
    if len(fields) < 5:
        return None
    try:
        ppid = int(fields[1])
        pgid = int(fields[2])
    except ValueError:
        return None
    cmdline = cmdline_raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip()
    if not cmdline:
        return None
    return ProcessRecord(pid=pid, ppid=ppid, pgid=pgid, cmdline=cmdline)


def _list_ps() -> list[ProcessRecord]:
    try:
        result = subprocess.run(
            ["ps", "-axww", "-o", "pid=,ppid=,pgid=,command="],
            capture_output=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    records: list[ProcessRecord] = []
    stdout = result.stdout.decode("utf-8", "replace") if isinstance(result.stdout, bytes) else result.stdout
    for line in stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 3)
        if len(parts) < 4:
            continue
        try:
            records.append(
                ProcessRecord(
                    pid=int(parts[0]),
                    ppid=int(parts[1]),
                    pgid=int(parts[2]),
                    cmdline=parts[3],
                )
            )
        except ValueError:
            continue
    return records


def _pid_is_zombie(pid: int) -> bool:
    """True when the PID is still in the table but cannot be signaled further."""

    proc = Path("/proc") / str(pid) / "stat"
    try:
        text = proc.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    if text:
        close = text.rfind(")")
        if close != -1:
            fields = text[close + 2 :].split()
            if fields:
                return fields[0] == "Z"
    try:
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "state="],
            capture_output=True,
            timeout=1,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    stdout = result.stdout.decode("utf-8", "replace") if isinstance(result.stdout, bytes) else result.stdout
    return stdout.strip().upper().startswith("Z")


def _windows_api():
    global _WINDOWS_API
    if _WINDOWS_API is None:
        import ctypes
        from ctypes import wintypes

        class FileTime(ctypes.Structure):
            _fields_ = (
                ("dwLowDateTime", wintypes.DWORD),
                ("dwHighDateTime", wintypes.DWORD),
            )

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        kernel32.GetProcessTimes.argtypes = (
            wintypes.HANDLE,
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
        )
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.QueryFullProcessImageNameW.argtypes = (
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        )
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        _WINDOWS_API = (kernel32, FileTime)
    return _WINDOWS_API


def _windows_running_process(pid: int) -> _WindowsProcess | None:
    """Query-only Windows liveness and identity; never signals or terminates ``pid``."""

    if pid <= 0 or pid > 0xFFFFFFFF:
        return None
    import ctypes
    from ctypes import wintypes

    try:
        kernel32, file_time_cls = _windows_api()
    except OSError:
        return None
    can_wait = True
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION | _SYNCHRONIZE, False, pid)
    if not handle:
        if ctypes.get_last_error() != _ERROR_ACCESS_DENIED:
            return None
        can_wait = False
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            if ctypes.get_last_error() == _ERROR_ACCESS_DENIED:
                return _WindowsProcess(birth=None, image=None)
            return None
    try:
        # An open parent handle keeps an exited PID in the table until waited on.
        if can_wait and kernel32.WaitForSingleObject(handle, 0) == _WAIT_OBJECT_0:
            return None
        creation = file_time_cls()
        exited = file_time_cls()
        kernel_time = file_time_cls()
        user_time = file_time_cls()
        birth: int | None = None
        if kernel32.GetProcessTimes(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exited),
            ctypes.byref(kernel_time),
            ctypes.byref(user_time),
        ):
            if not can_wait and ((exited.dwHighDateTime << 32) | exited.dwLowDateTime):
                return None
            birth = (creation.dwHighDateTime << 32) | creation.dwLowDateTime
        image: str | None = None
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            image = os.path.basename(buffer.value).lower()
        return _WindowsProcess(birth=birth, image=image)
    finally:
        kernel32.CloseHandle(handle)


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        # os.kill(pid, 0) sends CTRL_C_EVENT on Windows instead of probing liveness.
        return _windows_running_process(pid) is not None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return not _pid_is_zombie(pid)
    except OSError:
        return False
    if _pid_is_zombie(pid):
        return False
    # A zombie can be collected after the first signal check, which leaves the
    # state lookup nothing to read. Only asking again tells gone from running.
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def _process_group_id(pid: int) -> int:
    getpgid = getattr(os, "getpgid", None)
    if callable(getpgid):
        try:
            return int(getpgid(pid))
        except OSError:
            pass
    record = _refresh_record(pid)
    return record.pgid if record is not None else pid


def _refresh_record(pid: int) -> ProcessRecord | None:
    return next((item for item in list_processes() if item.pid == pid), None)


def _own_and_ancestor_pids() -> set[int]:
    parents = {record.pid: record.ppid for record in list_processes()}
    found = {os.getpid()}
    pid = os.getppid()
    while pid and pid not in found:
        found.add(pid)
        pid = parents.get(pid, 0)
    return found


def _wrapper_is_running(pid: int | None) -> bool:
    if pid is None:
        return False
    if os.name == "nt":
        running = _windows_running_process(pid)
        if running is None:
            return False
        return running.image is None or "python" in running.image or running.image == "py.exe"
    if not _pid_is_alive(pid):
        return False
    record = _refresh_record(pid)
    return record is None or WRAPPER_TOKEN in record.cmdline


def _lease_wrapper_is_running(lease: Mapping[str, object]) -> bool:
    pid = _as_int(lease.get("wrapper_pid"))
    if os.name != "nt":
        return _wrapper_is_running(pid)
    if pid is None:
        return False
    running = _windows_running_process(pid)
    if running is None:
        return False
    expected_birth = _as_int(lease.get("wrapper_birth"))
    if expected_birth is not None and running.birth is not None and running.birth != expected_birth:
        return False
    expected_image = lease.get("wrapper_image")
    if isinstance(expected_image, str) and expected_image and running.image is not None:
        if running.image != expected_image.lower():
            return False
    elif expected_birth is None:
        # Windows recycles process IDs quickly; reject processes born after an older record.
        created_at = lease.get("created_at")
        if isinstance(created_at, (int, float)) and not isinstance(created_at, bool) and running.birth is not None:
            started_at = (running.birth - _WINDOWS_EPOCH_TICKS) / _WINDOWS_TICKS_PER_SECOND
            if started_at > float(created_at) + 2.0:
                return False
        if running.image is not None and "python" not in running.image and running.image != "py.exe":
            return False
    return True


def _unlink_lease(lease: Mapping[str, object]) -> None:
    path = lease.get("_path")
    if isinstance(path, str):
        try:
            Path(path).unlink()
        except OSError:
            pass


def _tree(root: ProcessRecord, records: Sequence[ProcessRecord]) -> list[ProcessRecord]:
    """``root`` followed by every process it started, directly or not."""

    tree = [root]
    for parent in tree:
        tree.extend(record for record in records if record.ppid == parent.pid and record not in tree)
    return tree


def _registered_npx_tools(vault: Path) -> frozenset[tuple[str, str]]:
    """The tools ``.mcp.json`` starts with npx directly, as their processes show them."""

    try:
        config = json.loads((vault / ".mcp.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    servers = config.get("mcpServers") if isinstance(config, dict) else None
    tools: set[tuple[str, str]] = set()
    for entry in servers.values() if isinstance(servers, dict) else ():
        if not isinstance(entry, dict) or os.path.basename(str(entry.get("command"))) != "npx":
            continue
        arguments = entry.get("args")
        if not isinstance(arguments, list) or not all(isinstance(part, str) for part in arguments):
            continue
        packages, tool_arguments = _npx_packages(arguments)
        if packages:
            # npx runs a tool from a folder named after the packages it was given.
            folder = hashlib.sha512("\n".join(sorted(packages)).encode()).hexdigest()[:16]
            tools.add((folder, " ".join(tool_arguments).strip()))
    return frozenset(tools)


def _npx_packages(arguments: Sequence[str]) -> tuple[list[str], list[str]]:
    """Split npx's arguments into the packages it installs and what the tool receives."""

    packages: list[str] = []
    rest = list(arguments)
    while rest and rest[0].startswith("-"):
        flag = rest.pop(0)
        if flag == "--":
            break
        name, separator, value = flag.partition("=")
        if not separator and name in NPX_FLAGS_WITH_VALUE:
            value = rest.pop(0) if rest else ""
        if name in {"-p", "--package"} and value:
            packages.append(value)
    return packages or rest[:1], rest[1:]


def _leftover_of_npx(
    tool: ProcessRecord,
    by_pid: Mapping[int, ProcessRecord],
    registered: frozenset[tuple[str, str]],
) -> ProcessRecord | None:
    """What npx left behind for a registered ``tool``: its topmost process, or None."""

    found = NPX_TOOL.search(tool.cmdline)
    if not found or (found[1], (found[2] or "").strip()) not in registered:
        return None
    # A tool shares the process group of the Claude Code that started it. While
    # that group's leader runs, the session is open; and a program someone put in
    # the background on purpose leads its own group.
    if tool.pgid in by_pid:
        return None
    top = tool
    while not _adopts_orphans(top.ppid):
        parent = by_pid.get(top.ppid)
        # npx is "npm exec", sometimes with a shell in between. Anything else up
        # there is a program that is still using the tool.
        if parent is None or not (parent.cmdline.startswith("npm exec ") or " -c " in parent.cmdline):
            return None
        top = parent
    return top


def _carries_marker(pid: int, marker: str) -> bool:
    """True when the process was started, at any remove, by the wrapper that made ``marker``."""

    wanted = f"{LEASE_MARKER_VARIABLE}={marker}".encode()
    try:
        return wanted in (Path("/proc") / str(pid) / "environ").read_bytes()
    except OSError:
        pass
    try:
        result = subprocess.run(
            ["ps", "-Eww", "-p", str(pid), "-o", "command="],
            capture_output=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return wanted in result.stdout


def _reap_lease(lease: Mapping[str, object]) -> ReapResult:
    pgid = _as_int(lease.get("pgid"))
    marker = lease.get("marker")
    members = [record for record in list_processes() if pgid is not None and record.pgid == pgid]
    # The number can belong to an unrelated group by now. A lease without a
    # marker is from a release that only ever wrapped the Google connector.
    if isinstance(marker, str) and marker:
        ours = any(_carries_marker(record.pid, marker) for record in members)
    else:
        ours = any(is_managed_cmdline(record.cmdline) for record in members)
    reaped = _stop_processes(members, group=pgid) if ours else ()
    path = lease.get("_path")
    if isinstance(path, str):
        try:
            Path(path).unlink()
        except FileNotFoundError:
            pass
    return ReapResult(reaped, tuple(record.pid for record in members if record.pid not in reaped))


def _stop_processes(records: Sequence[ProcessRecord], *, group: int | None = None) -> tuple[int, ...]:
    """Stop these processes, by force if asking is not enough; return those that are gone."""

    for signum, patience in ((signal.SIGTERM, TERM_WAIT_SECONDS), (signal.SIGKILL, KILL_WAIT_SECONDS)):
        # Looked up again each time: a number is free for reuse once its process is gone.
        current = {(record.pid, record.pgid) for record in list_processes()}
        running = [record.pid for record in records if (record.pid, record.pgid) in current]
        if not running:
            break
        if group is not None:
            _signal_group(group, signum)
        else:
            for pid in running:
                try:
                    os.kill(pid, signum)
                except OSError:
                    continue
        deadline = time.time() + patience
        while time.time() < deadline and any(_pid_is_alive(pid) for pid in running):
            time.sleep(0.05)
    return tuple(record.pid for record in records if not _pid_is_alive(record.pid))


def _signal_group(pgid: int, signum: int) -> None:
    try:
        os.killpg(pgid, signum)
    except OSError:
        return


def _start_guard() -> subprocess.Popen[bytes] | None:
    if os.name != "posix":
        return None
    return subprocess.Popen(
        ["/bin/sh", "-c", GROUP_GUARD, "dex-mcp-guard"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        bufsize=0,
    )


def _start_tool(command: Sequence[str], marker: str) -> tuple[subprocess.Popen[bytes], WindowsJob | None]:
    """Start the tool so that everything it starts can be stopped with it."""

    # Windows starts npx.cmd only when given its full name.
    arguments = [shutil.which(command[0]) or command[0], *command[1:]]
    options = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": None,
        "env": {**os.environ, LEASE_MARKER_VARIABLE: marker},
        # Lock-free pipes, for the reason given on _unbuffered.
        "bufsize": 0,
    }
    if os.name == "nt":
        job: WindowsJob | None = None
        try:
            job = WindowsJob(ends_with_owner=True)
            return job.popen(arguments, **options), job
        except OSError:
            # A tool that cannot be put in a job is started without one: it
            # works, and is stopped only as far as ending its first process
            # goes. A program that is missing fails again below and is reported.
            if job is not None:
                job.close()
    return subprocess.Popen(arguments, start_new_session=True, **options), None


def _stop_tool(
    tool: subprocess.Popen[bytes] | None,
    guard: subprocess.Popen[bytes] | None,
    job: WindowsJob | None,
) -> None:
    for process in (tool, guard):
        if process is not None and process.stdin is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
    if guard is not None:
        try:
            guard.wait(timeout=GUARD_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            pass
    if tool is None:
        return
    if os.name == "posix":
        # Finds nothing left unless the guard itself was killed.
        _signal_group(tool.pid, signal.SIGKILL)
    elif job is not None:
        # Its input closing is the only polite stop Windows offers a tool, so
        # one that heeds it gets the time a polite stop gets elsewhere.
        try:
            tool.wait(timeout=TERM_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            pass
        # Ends whatever the tool started that is still running.
        job.close()
    elif tool.poll() is None:
        tool.terminate()
    _wait_briefly(tool)


def _wait_briefly(process: subprocess.Popen[bytes]) -> None:
    try:
        process.wait(timeout=KILL_WAIT_SECONDS)
    except subprocess.TimeoutExpired:
        pass


def _unbuffered(stream: TextIO, mode: str) -> io.FileIO:
    """Open a standard stream's descriptor without a buffer; closing it leaves the descriptor open."""

    # A buffered stream holds a lock for as long as a read or write on it
    # blocks, and a forwarding thread blocks for as long as the host keeps its
    # pipe open. Stopping needs those same locks: to close the connector's
    # input, to flush output, and to close stdin as Python shuts down. The
    # wrapper then hung with the connector still running, hung after stopping
    # it, or was aborted by Python after a one-second wait. An unbuffered
    # stream has no lock.
    return io.FileIO(stream.fileno(), mode, closefd=False)


def _forward_bytes(source: object, dest: object, stop: threading.Event | None) -> None:
    # BufferedReader.read(n) waits for n bytes or EOF. MCP greetings are a
    # few hundred bytes and the host keeps the pipe open, so that wait never
    # ends. read1 returns as soon as any bytes arrive, and so does read on an
    # unbuffered stream, which has no read1.
    read = getattr(source, "read1", None) or getattr(source, "read", None)
    write = getattr(dest, "write", None)
    flush = getattr(dest, "flush", None)
    if not callable(read) or not callable(write):
        return
    try:
        while stop is None or not stop.is_set():
            chunk = read(4096)
            if not chunk:
                break
            _write_all(write, chunk)
            if callable(flush):
                flush()
    except (BrokenPipeError, ValueError, OSError):
        return
    finally:
        if stop is not None:
            stop.set()
        close = getattr(dest, "close", None)
        if callable(close):
            try:
                close()
            except OSError:
                pass


def _write_all(write: Callable[[memoryview], int | None], chunk: bytes) -> None:
    # An unbuffered write can take only part of a chunk, for instance when a
    # signal interrupts it, and returns None when a non-blocking pipe is full.
    remaining = memoryview(chunk)
    while remaining:
        written = write(remaining)
        if not written:
            raise BlockingIOError("the destination accepted no bytes")
        remaining = remaining[written:]


def _watch_parent(original_ppid: int, stop: threading.Event) -> None:
    while not stop.is_set():
        if os.getppid() != original_ppid:
            stop.set()
            return
        time.sleep(PARENT_POLL_SECONDS)


def _install_parent_death_signal(shutdown) -> None:
    if not sys.platform.startswith("linux"):
        return
    try:
        import ctypes

        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        if libc.prctl(1, signal.SIGTERM) != 0:
            return
        if os.getppid() == 1:
            shutdown()
    except (AttributeError, OSError):
        return


def _read_hook_payload(raw: str) -> object:
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stop a session's MCP tools when the session ends")
    parser.add_argument(
        "command",
        nargs="?",
        default="",
        help="serve [-- <command that starts the tool>] | (empty with --hook/--sweep)",
    )
    parser.add_argument("--vault", default=None)
    parser.add_argument("--hook", action="store_true")
    parser.add_argument("--sweep", action="store_true")
    parser.add_argument("--session-id", default=None)
    given = list(argv if argv is not None else sys.argv[1:])
    tool_command: list[str] = []
    if "--" in given:
        split = given.index("--")
        given, tool_command = given[:split], given[split + 1 :]
        if not tool_command:
            parser.error("name the command that starts the tool after --")
    args = parser.parse_args(given)

    if args.vault:
        os.environ["VAULT_PATH"] = str(Path(args.vault))
    if args.session_id:
        os.environ["DEX_MCP_SESSION_ID"] = args.session_id

    try:
        if args.hook or args.sweep or args.command in {"hook", "sweep"}:
            mode = "sweep" if args.sweep or args.command == "sweep" else "hook"
            payload = _read_hook_payload(sys.stdin.read())
            if args.command == "sweep":
                mode = "sweep"
            if isinstance(payload, dict) and not payload.get("hook_event_name") and not payload.get("hookEventName"):
                payload = {
                    **payload,
                    "hook_event_name": "SessionStart" if mode == "sweep" else "SessionEnd",
                }
            handle_hook(payload, mode=mode)
            return 0
        if args.command == "serve":
            return serve(session_id=args.session_id, child_command=tool_command)
    except Exception:
        if args.hook or args.sweep or args.command in {"hook", "sweep"}:
            return 0
        raise
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
