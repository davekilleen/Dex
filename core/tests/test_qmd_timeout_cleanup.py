"""When Dex stops waiting for qmd, nothing qmd started may keep running.

Intent: end a timed-out qmd search and everything it started. The real ``qmd``
is a launcher that starts a second process to do the work, so the stand-in here
does the same. On Windows it is a ``.cmd`` file, as npm installs ``qmd`` there.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core.gates.safety import process_is_running
from core.utils import doctor, qmd_indexer, qmd_query

# The worker must exist before Dex gives up, even on a busy runner. A shell starts
# in milliseconds; the Windows stand-in starts Python twice.
_TIMEOUT_SECONDS = 3 if os.name == "posix" else 10

_LAUNCHER = """#!/bin/sh
case " {quick} " in *" $1 "*) exit 0 ;; esac
sleep 300 &
echo $$ $! > '{pid_file}'
wait
"""

# The worker inherits the output pipes, as a real search does.
_WINDOWS_LAUNCHER = """\
import os, subprocess, sys
if sys.argv[1] in {quick!r}:
    sys.exit(0)
worker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open({pid_file!r}, "w") as pids:
    pids.write(f"{{os.getppid()}} {{os.getpid()}} {{worker.pid}}")
worker.wait()
"""


def _install_qmd(folder: Path, quick_commands: tuple[str, ...], pid_file: Path) -> Path:
    if os.name == "posix":
        qmd = folder / "qmd"
        qmd.write_text(_LAUNCHER.format(quick=" ".join(quick_commands), pid_file=pid_file))
        qmd.chmod(0o755)
        return qmd
    script = folder / "launcher.py"
    script.write_text(_WINDOWS_LAUNCHER.format(quick=quick_commands, pid_file=str(pid_file)))
    qmd = folder / "qmd.cmd"
    qmd.write_text(f'@"{sys.executable}" "{script}" %*\n')
    return qmd


def _running(pid: str) -> bool:
    if os.name == "nt":
        return process_is_running(int(pid))
    # One read of the process table, the same on Linux and macOS. "Z" is a
    # process that has ended and is only waiting to be collected.
    state = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def _search(qmd: str) -> None:
    assert qmd_query._qmd_search("quarterly widget review") == []


def _availability(qmd: str) -> None:
    assert qmd_query.is_qmd_available() is False


def _model_check(qmd: str) -> None:
    qmd_query._qmd_models_complete = False
    assert qmd_query.missing_qmd_models() == {"embedding", "generation", "reranking"}


def _reindex(qmd: str) -> None:
    qmd_indexer._run_reindex()


def _doctor_status(qmd: str) -> None:
    with pytest.raises(doctor.subprocess.TimeoutExpired):
        doctor._qmd_status(qmd)


@pytest.mark.parametrize(
    ("call", "quick_commands"),
    [
        (_search, ()),
        (_availability, ()),
        (_model_check, ()),
        (_reindex, ()),
        (_reindex, ("update",)),
        (_doctor_status, ()),
    ],
    ids=["search", "availability", "model-check", "reindex-update", "reindex-embed", "doctor-status"],
)
def test_timed_out_qmd_leaves_nothing_running(tmp_path, monkeypatch, call, quick_commands):
    pid_file = tmp_path / "worker.pid"
    qmd = _install_qmd(tmp_path, quick_commands, pid_file)
    monkeypatch.setattr(qmd_query, "_qmd_path", str(qmd))
    monkeypatch.setattr(qmd_query, "_qmd_available", None)
    # Otherwise the model check comes first and the search and embed never start.
    monkeypatch.setattr(qmd_query, "_qmd_models_complete", True)
    monkeypatch.setattr(qmd_indexer, "_qmd_path", str(qmd))
    for module, name in (
        (qmd_query, "QMD_SEARCH_TIMEOUT_SECONDS"),
        (qmd_query, "QMD_AVAILABILITY_TIMEOUT_SECONDS"),
        (qmd_query, "QMD_MODEL_CHECK_TIMEOUT_SECONDS"),
        (qmd_indexer, "QMD_UPDATE_TIMEOUT_SECONDS"),
        (qmd_indexer, "QMD_EMBED_TIMEOUT_SECONDS"),
        (doctor, "QMD_STATUS_TIMEOUT_SECONDS"),
    ):
        monkeypatch.setattr(module, name, _TIMEOUT_SECONDS, raising=False)
    try:
        started = time.monotonic()
        call(str(qmd))
        waited = time.monotonic() - started
        # Without this, a call that hangs until the worker ends by itself would pass.
        assert waited < _TIMEOUT_SECONDS + 20, "Dex kept waiting after the timeout"
        pids = pid_file.read_text().split()
        deadline = time.monotonic() + 10
        while any(map(_running, pids)) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert [pid for pid in pids if _running(pid)] == [], "part of qmd outlived the timeout"
    finally:
        for pid in pid_file.read_text().split() if pid_file.exists() else []:
            # It can end between the check and the kill, which Windows reports as access denied.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                if _running(pid):
                    os.kill(int(pid), signal.SIGTERM)
