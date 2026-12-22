"""When Dex stops waiting for qmd, nothing qmd started may keep running.

Intent: end a timed-out qmd search and everything it started. The real ``qmd``
is a launcher that starts a second process to do the work, so the stand-in here
does the same.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from core.utils import doctor, qmd_indexer, qmd_query

pytestmark = pytest.mark.skipif(os.name != "posix", reason="process groups are POSIX")

# A shell starts in milliseconds, so the worker exists before Dex gives up even on a busy runner.
_LAUNCHER = """#!/bin/sh
case " {quick} " in *" $1 "*) exit 0 ;; esac
sleep 300 &
echo $$ $! > '{pid_file}'
wait
"""


def _running(pid: str) -> bool:
    # One read of the process table, the same on Linux and macOS. "Z" is a
    # process that has ended and is only waiting to be collected.
    state = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def _search(qmd: str) -> None:
    assert qmd_query._qmd_search("quarterly widget review") == []


def _availability(qmd: str) -> None:
    assert qmd_query.is_qmd_available() is False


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
        (_reindex, ()),
        (_reindex, ("update",)),
        (_doctor_status, ()),
    ],
    ids=["search", "availability", "reindex-update", "reindex-embed", "doctor-status"],
)
def test_timed_out_qmd_leaves_nothing_running(tmp_path, monkeypatch, call, quick_commands):
    pid_file = tmp_path / "worker.pid"
    qmd = tmp_path / "qmd"
    qmd.write_text(_LAUNCHER.format(quick=" ".join(quick_commands), pid_file=pid_file))
    qmd.chmod(0o755)
    monkeypatch.setattr(qmd_query, "_qmd_path", str(qmd))
    monkeypatch.setattr(qmd_query, "_qmd_available", None)
    monkeypatch.setattr(qmd_indexer, "_qmd_path", str(qmd))
    for module, name in (
        (qmd_query, "QMD_SEARCH_TIMEOUT_SECONDS"),
        (qmd_query, "QMD_AVAILABILITY_TIMEOUT_SECONDS"),
        (qmd_indexer, "QMD_UPDATE_TIMEOUT_SECONDS"),
        (qmd_indexer, "QMD_EMBED_TIMEOUT_SECONDS"),
        (doctor, "QMD_STATUS_TIMEOUT_SECONDS"),
    ):
        monkeypatch.setattr(module, name, 3, raising=False)
    try:
        call(str(qmd))
        launcher, worker = pid_file.read_text().split()
        deadline = time.monotonic() + 10
        while (_running(launcher) or _running(worker)) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not _running(launcher), "qmd's launcher outlived the timeout"
        assert not _running(worker), "qmd's worker outlived the timeout"
    finally:
        for pid in pid_file.read_text().split() if pid_file.exists() else []:
            if _running(pid):
                os.kill(int(pid), signal.SIGKILL)
