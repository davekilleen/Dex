"""A setup save that fails part-way leaves the answers already saved readable.

Intent (bug fix): every setup tool that records an answer rewrites
`System/.onboarding-session.json`. The file was emptied before the new save was
written, so a write that stopped part-way, as on a full disk, left a cut-off
file. The next call found no session and the person had to start setup again.
"""

from __future__ import annotations

import asyncio
import builtins
import errno
import io
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from core.mcp import calendar_server, onboarding_server

ANSWERS = {
    1: {"name": "Mara Okafor"},
    2: {"role_number": 1},
    3: {"company": "Lanternworks", "company_size": "startup"},
    4: {"email_domain": "lanternworks.example"},
    5: {"pillars": ["Customers", "Product"]},
    6: {"communication": {"formality": "casual", "directness": "balanced"}},
    7: {"working_week": {"days": ["monday", "tuesday", "wednesday", "thursday", "friday"]}},
    8: {"capabilities": {}},
}


def _answer(step: int) -> tuple[str, dict]:
    return "validate_and_save_step", {"step_number": step, "step_data": ANSWERS[step]}


def _answered_before(step: int) -> list[tuple[str, dict]]:
    return [("save_calendar_selection", {"skipped": True})] + [
        _answer(earlier) for earlier in range(1, step)
    ]


# (calls already answered, tool, arguments) for each call that saves the session
# during a first-time setup.
SAVING_CALLS = [
    pytest.param(_answered_before(4), "start_onboarding_session", {"force_new": True}, id="start over"),
    pytest.param([], "save_calendar_selection", {"skipped": True}, id="skip the calendar"),
    pytest.param([], "save_calendar_selection", {"work_calendar": "Work"}, id="choose a calendar"),
    pytest.param(
        _answered_before(4),
        "save_harness_selection",
        {"harnesses": ["claude-code", "codex"], "confirmed": True},
        id="confirm where Dex works",
    ),
    *(
        pytest.param(_answered_before(step), *_answer(step), id=f"setup question {step}")
        for step in ANSWERS
    ),
]


async def _answer_from(name: str, arguments: dict | None = None) -> dict:
    contents = await onboarding_server.handle_call_tool(name, arguments or {})
    return json.loads(contents[0].text)


def _call(name: str, arguments: dict | None = None) -> dict:
    return asyncio.run(_answer_from(name, arguments))


class _Disk:
    def __init__(self, room: int) -> None:
        self.room = room
        self.refused_a_write = False


class _FileOnTheDisk(io.FileIO):
    disk: _Disk

    def write(self, data) -> int:
        fits = bytes(data)[: self.disk.room]
        self.disk.room -= len(fits)
        if fits:
            super().write(fits)
        if len(fits) < len(data):
            self.disk.refused_a_write = True
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return len(fits)


@contextmanager
def _disk_with_room_for(room: int) -> Iterator[_Disk]:
    """Every file opened for writing shares `room` more bytes, as files on one disk do.

    A write that needs more lands the bytes that still fit and then fails with
    "No space left on device", which is how a full disk cuts a file off.
    """
    disk = _Disk(room)
    real_open = io.open

    def open_on_the_disk(
        file,
        mode="r",
        buffering=-1,
        encoding=None,
        errors=None,
        newline=None,
        closefd=True,
        opener=None,
    ):
        if not set(mode) & set("wxa+"):
            return real_open(file, mode, buffering, encoding, errors, newline, closefd, opener)
        raw = _FileOnTheDisk(file, mode.replace("b", "").replace("t", ""), closefd, opener)
        raw.disk = disk
        if "b" in mode and buffering == 0:
            return raw
        buffered = io.BufferedRandom(raw) if "+" in mode else io.BufferedWriter(raw)
        if "b" in mode:
            return buffered
        return io.TextIOWrapper(buffered, encoding, errors, newline)

    # `open()` resolves through builtins; `os.fdopen`, `tempfile` and
    # `Path.open` look `io.open` up when called. Both names are one function.
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(builtins, "open", open_on_the_disk)
        patched.setattr(io, "open", open_on_the_disk)
        yield disk


def _files_beside(session_file: Path) -> list[str]:
    return sorted(entry.name for entry in session_file.parent.iterdir())


@pytest.fixture
def session_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    system = tmp_path / "System"
    system.mkdir()
    path = system / ".onboarding-session.json"
    monkeypatch.setattr(onboarding_server, "BASE_DIR", tmp_path)
    monkeypatch.setattr(onboarding_server, "MARKER_FILE", system / ".onboarding-complete")
    monkeypatch.setattr(onboarding_server, "SESSION_FILE", path)
    monkeypatch.setattr(
        calendar_server,
        "_get_calendar_list_result",
        lambda: {"success": True, "calendars": ["Work"], "count": 1},
    )
    return path


def _begin_setup(already_answered: list[tuple[str, dict]]) -> None:
    assert _call("start_onboarding_session")["success"] is True
    for earlier_tool, earlier_arguments in already_answered:
        earlier = _call(earlier_tool, earlier_arguments)
        assert earlier["success"] is True, earlier


# Room left on the disk when the save starts: none, so the write fails before a
# byte lands, and 64 bytes, so it fails after it has started.
ROOM_LEFT = [pytest.param(0, id="no room left"), pytest.param(64, id="room for 64 bytes")]


@pytest.mark.parametrize("room", ROOM_LEFT)
@pytest.mark.parametrize(("already_answered", "tool", "arguments"), SAVING_CALLS)
def test_a_save_cut_off_part_way_leaves_the_earlier_answers_readable(
    session_file: Path,
    already_answered: list[tuple[str, dict]],
    tool: str,
    arguments: dict,
    room: int,
) -> None:
    _begin_setup(already_answered)
    saved_before = session_file.read_bytes()
    status_before = _call("get_onboarding_status")
    assert status_before["success"] is True, status_before

    with _disk_with_room_for(room) as disk:
        cut_off = _call(tool, arguments)
    saved_after_the_cut = session_file.read_bytes()
    beside_after_the_cut = _files_beside(session_file)
    status_after_the_cut = _call("get_onboarding_status")
    retried = _call(tool, arguments)

    assert disk.refused_a_write
    assert cut_off["success"] is False, cut_off
    assert saved_after_the_cut == saved_before
    assert beside_after_the_cut == [session_file.name]
    assert status_after_the_cut == status_before
    assert retried["success"] is True, retried
    assert session_file.read_bytes() != saved_before


@pytest.mark.parametrize("room", ROOM_LEFT)
def test_resuming_an_older_session_keeps_it_when_the_save_is_cut_off(
    session_file: Path,
    room: int,
) -> None:
    older_session = onboarding_server.create_new_session()
    older_session["completed_steps"] = [1]
    older_session["data"]["name"] = "Mara Okafor"
    session_file.write_text(json.dumps(older_session), encoding="utf-8")
    saved_before = session_file.read_bytes()

    with _disk_with_room_for(room) as disk:
        cut_off = _call("start_onboarding_session")
    saved_after_the_cut = session_file.read_bytes()
    beside_after_the_cut = _files_beside(session_file)
    resumed = _call("start_onboarding_session")

    assert disk.refused_a_write
    assert cut_off["success"] is False, cut_off
    assert saved_after_the_cut == saved_before
    assert beside_after_the_cut == [session_file.name]
    assert resumed["success"] is True, resumed
    assert resumed["data"]["completed_steps"] == [1]
    assert resumed["data"]["data"]["name"] == "Mara Okafor"


@pytest.mark.parametrize("room", ROOM_LEFT)
def test_a_reset_keeps_its_session_when_confirming_where_dex_works_is_cut_off(
    session_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    room: int,
) -> None:
    onboarding_server.MARKER_FILE.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(
        onboarding_server,
        "_run_harness_receipt_provisioner",
        lambda selected, detected, *, source, dry_run: {"ok": True},
    )
    assert _call("start_onboarding_session", {"force_new": True})["success"] is True
    for earlier_tool, earlier_arguments in _answered_before(2):
        assert _call(earlier_tool, earlier_arguments)["success"] is True
    saved_before = session_file.read_bytes()
    beside_before = _files_beside(session_file)
    status_before = _call("get_onboarding_status")
    confirm = ("save_harness_selection", {"harnesses": ["claude-code", "codex"], "confirmed": True})

    with _disk_with_room_for(room) as disk:
        cut_off = _call(*confirm)
    saved_after_the_cut = session_file.read_bytes()
    beside_after_the_cut = _files_beside(session_file)
    status_after_the_cut = _call("get_onboarding_status")
    retried = _call(*confirm)

    assert disk.refused_a_write
    assert cut_off["success"] is False, cut_off
    assert saved_after_the_cut == saved_before
    assert beside_after_the_cut == beside_before
    assert status_after_the_cut == status_before
    assert status_before["data"]["completed_steps"] == [1]
    assert retried["success"] is True, retried
    assert _call("get_onboarding_status")["data"]["harness_selection_confirmed"] is True


def test_wherever_a_save_is_cut_off_the_session_reads_back_as_it_was(
    session_file: Path,
) -> None:
    """Bounded check: every cut-off point from no bytes to one short of the whole save."""
    _begin_setup(_answered_before(4))
    tool, arguments = _answer(4)
    saved_before = session_file.read_bytes()
    status_before = _call("get_onboarding_status")

    async def cut_the_save_off_at_every_point() -> int:
        room = 0
        while True:
            with _disk_with_room_for(room) as disk:
                await _answer_from(tool, arguments)
            if not disk.refused_a_write:
                return room
            cut = f"cut off after {room} bytes"
            assert session_file.read_bytes() == saved_before, cut
            assert _files_beside(session_file) == [session_file.name], cut
            assert await _answer_from("get_onboarding_status") == status_before, cut
            room += 1

    room_for_the_whole_save = asyncio.run(cut_the_save_off_at_every_point())

    assert len(saved_before) < session_file.stat().st_size <= room_for_the_whole_save
    assert _call("get_onboarding_status")["data"]["completed_steps"] == [1, 2, 3, 4]
