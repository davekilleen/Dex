"""A setup tool answers with a failure when the onboarding session cannot be saved.

Intent (bug fix): every setup tool that records an answer writes it to
`System/.onboarding-session.json`. When that write failed, for example in a
read-only folder, the tool still answered success, so the person was told the
answer was saved and was later sent back to the same question with no cause.
"""

from __future__ import annotations

import asyncio
import json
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
    pytest.param([], "start_onboarding_session", {"force_new": True}, id="start over"),
    pytest.param([], "save_calendar_selection", {"skipped": True}, id="skip the calendar"),
    pytest.param([], "save_calendar_selection", {"work_calendar": "Work"}, id="choose a calendar"),
    pytest.param(
        [],
        "save_harness_selection",
        {"harnesses": ["claude-code"], "confirmed": True},
        id="confirm where Dex works",
    ),
    *(
        pytest.param(_answered_before(step), *_answer(step), id=f"setup question {step}")
        for step in ANSWERS
    ),
]


def _call(name: str, arguments: dict | None = None) -> dict:
    contents = asyncio.run(onboarding_server.handle_call_tool(name, arguments or {}))
    return json.loads(contents[0].text)


@contextmanager
def _unwritable(path: Path) -> Iterator[None]:
    path.chmod(0o444)
    try:
        yield
    finally:
        path.chmod(0o644)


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


@pytest.mark.parametrize(("already_answered", "tool", "arguments"), SAVING_CALLS)
def test_a_setup_tool_answers_failure_when_the_session_cannot_be_saved(
    session_file: Path,
    already_answered: list[tuple[str, dict]],
    tool: str,
    arguments: dict,
) -> None:
    assert _call("start_onboarding_session")["success"] is True
    for earlier_tool, earlier_arguments in already_answered:
        earlier = _call(earlier_tool, earlier_arguments)
        assert earlier["success"] is True, earlier
    saved_before = session_file.read_bytes()

    with _unwritable(session_file):
        refused = _call(tool, arguments)
        saved_after_refusal = session_file.read_bytes()
    retried = _call(tool, arguments)

    assert refused["success"] is False, refused
    assert "Could not save the onboarding session" in refused["error"]
    assert "Permission denied" in refused["error"]
    assert session_file.name in refused["error"]
    assert "Nothing from this call was saved" in refused["error"]
    assert "call this tool again" in refused["suggestion"]
    assert saved_after_refusal == saved_before
    assert retried["success"] is True, retried
    assert session_file.read_bytes() != saved_before


def test_resuming_an_older_session_answers_failure_when_it_cannot_be_saved(
    session_file: Path,
) -> None:
    older_session = onboarding_server.create_new_session()
    session_file.write_text(json.dumps(older_session), encoding="utf-8")
    saved_before = session_file.read_bytes()

    with _unwritable(session_file):
        refused = _call("start_onboarding_session")

    assert refused["success"] is False, refused
    assert "Could not save the onboarding session" in refused["error"]
    assert "Permission denied" in refused["error"]
    assert session_file.read_bytes() == saved_before


def test_a_reset_says_the_choice_was_recorded_but_not_confirmed_when_the_session_cannot_be_saved(
    session_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    onboarding_server.MARKER_FILE.write_text("{}\n", encoding="utf-8")
    recorded = []

    def record_where_dex_works(selected, detected, *, source, dry_run):
        recorded.append(selected)
        return {"ok": True}

    monkeypatch.setattr(
        onboarding_server, "_run_harness_receipt_provisioner", record_where_dex_works
    )
    assert _call("start_onboarding_session", {"force_new": True})["success"] is True

    with _unwritable(session_file):
        refused = _call(
            "save_harness_selection",
            {"harnesses": ["claude-code", "codex"], "confirmed": True},
        )
    status = _call("get_onboarding_status")

    assert recorded == [["claude-code", "codex"]]
    assert refused["success"] is False, refused
    assert "Where Dex works was recorded" in refused["error"]
    assert "does not have the choice confirmed" in refused["error"]
    assert "Permission denied" in refused["error"]
    assert "Nothing from this call was saved" not in refused["error"]
    assert status["data"]["harness_selection_confirmed"] is False
