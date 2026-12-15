"""Contract tests for feature availability responses."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from core.mcp import (
    analytics_server,
    calendar_server,
    career_server,
    granola_server,
    resume_server,
)
from core.utils import feature_status as feature_status_module
from core.utils.reminders_host import (
    CLAUDE_DESKTOP_REMINDERS_UNAVAILABLE_MESSAGE,
    VSCODE_REMINDERS_UNAVAILABLE_MESSAGE,
)


@pytest.mark.parametrize(
    ("state", "expected_success"),
    [
        ("ok", True),
        ("off", False),
        ("not_installed", False),
        ("broken", False),
        ("unknown", False),
    ],
)
def test_feature_status_derives_success_from_state(state, expected_success):
    result = feature_status_module.feature_status(
        "Example feature",
        state,
        "Example status",
    )

    assert result["success"] is expected_success
    assert result["feature"] == "Example feature"
    assert result["feature_status"] == state
    assert result["user_message"] == "Example status"


def test_feature_status_rejects_invalid_state():
    with pytest.raises(ValueError):
        feature_status_module.feature_status(
            "Example feature",
            "disabled",
            "Example status",
        )


def test_feature_status_passes_through_extra_keys():
    result = feature_status_module.feature_status(
        "Example feature",
        "off",
        "Example status",
        connected=False,
        message="Legacy message",
    )

    assert result["connected"] is False
    assert result["message"] == "Legacy message"


def test_feature_status_includes_detail_only_when_given():
    without_detail = feature_status_module.feature_status(
        "Example feature",
        "off",
        "Example status",
    )
    with_detail = feature_status_module.feature_status(
        "Example feature",
        "broken",
        "Example status",
        detail="Diagnostic detail",
    )

    assert "detail" not in without_detail
    assert with_detail["detail"] == "Diagnostic detail"


def _decode_tool_result(result):
    return json.loads(result[0].text)


CAREER_TRACKING_OFF_MESSAGE = (
    "Career tracking isn't set up yet — run /career-setup when you want it."
)


def test_granola_without_api_key_reports_off_and_preserves_legacy_keys(monkeypatch):
    monkeypatch.setattr(granola_server, "get_api_key", lambda: None)

    payload = _decode_tool_result(
        asyncio.run(granola_server.handle_call_tool("granola_check_available", {}))
    )

    assert payload["feature"] == "Granola meeting sync"
    assert payload["feature_status"] == "off"
    assert payload["user_message"] == granola_server.NOT_CONNECTED_MESSAGE
    assert payload["success"] is False
    assert payload["connected"] is False
    assert payload["message"] == granola_server.NOT_CONNECTED_MESSAGE


def test_calendar_eventkit_permission_failure_reports_broken_and_preserves_error(
    monkeypatch,
):
    error = "Calendar permission denied"

    def deny_calendar(script_name, operation, *args):
        assert script_name == "calendar_eventkit.py"
        assert operation == "list"
        return False, error

    monkeypatch.setattr(calendar_server, "run_shell_script", deny_calendar)

    payload = _decode_tool_result(
        asyncio.run(
            calendar_server._handle_call_tool_inner("calendar_list_calendars", {})
        )
    )

    assert payload["feature"] == "Calendar access"
    assert payload["feature_status"] == "broken"
    assert payload["user_message"] == error
    assert payload["success"] is False
    assert payload["error"] == error


@pytest.mark.parametrize(
    ("success", "output", "expected_message"),
    [
        (False, "Reminders permission denied", "Reminders permission denied"),
        (True, "not valid JSON", "JSON parse error:"),
    ],
)
def test_reminders_failures_report_broken_and_preserve_error(
    monkeypatch,
    success,
    output,
    expected_message,
):
    monkeypatch.setattr(calendar_server, "reminders_blocked_without_helper", lambda: None)
    monkeypatch.setattr(
        calendar_server,
        "run_shell_script",
        lambda *_args: (success, output),
    )

    payload = _decode_tool_result(
        asyncio.run(
            calendar_server._handle_call_tool_inner("reminders_list_items", {})
        )
    )

    assert payload["feature"] == "Reminders access"
    assert payload["feature_status"] == "broken"
    assert expected_message in payload["user_message"]
    assert payload["success"] is False
    assert payload["error"] == payload["user_message"]


REMINDERS_TOOLS = (
    "reminders_list_items",
    "reminders_complete_item",
    "reminders_create_item",
    "reminders_ensure_lists",
    "reminders_list_completed",
    "reminders_find_and_complete",
    "reminders_clear_completed",
)


@pytest.mark.parametrize("tool_name", REMINDERS_TOOLS)
def test_vscode_host_reports_reminders_off_without_running_the_script(
    monkeypatch,
    tool_name,
):
    called = []

    def fail_if_called(*_args):
        called.append(_args)
        raise AssertionError("Reminders must not be requested from VS Code")

    monkeypatch.setattr(
        calendar_server,
        "reminders_blocked_without_helper",
        lambda: VSCODE_REMINDERS_UNAVAILABLE_MESSAGE,
    )
    monkeypatch.setattr(calendar_server, "helper_is_available", lambda: False)
    monkeypatch.setattr(calendar_server, "run_shell_script", fail_if_called)

    arguments = {
        "reminders_complete_item": {"reminder_id": "reminder-1"},
        "reminders_create_item": {"title": "Follow up"},
        "reminders_find_and_complete": {"title_query": "Follow up"},
    }.get(tool_name, {})

    payload = _decode_tool_result(
        asyncio.run(calendar_server._handle_call_tool_inner(tool_name, arguments))
    )

    assert called == []
    assert payload == {
        "success": False,
        "feature": "Reminders access",
        "feature_status": "off",
        "user_message": VSCODE_REMINDERS_UNAVAILABLE_MESSAGE,
    }
    assert "error" not in payload


@pytest.mark.parametrize("tool_name", REMINDERS_TOOLS)
def test_vscode_host_uses_reminders_when_helper_is_available(monkeypatch, tool_name):
    called = []

    def fake_run(script_name, *args):
        called.append((script_name, args))
        if tool_name in {"reminders_list_items", "reminders_list_completed"}:
            return True, "[]"
        return True, '{"success": true}'

    monkeypatch.setattr(
        calendar_server,
        "reminders_blocked_without_helper",
        lambda: VSCODE_REMINDERS_UNAVAILABLE_MESSAGE,
    )
    monkeypatch.setattr(calendar_server, "helper_is_available", lambda: True)
    monkeypatch.setattr(calendar_server, "run_shell_script", fake_run)

    arguments = {
        "reminders_complete_item": {"reminder_id": "reminder-1"},
        "reminders_create_item": {"title": "Follow up"},
        "reminders_find_and_complete": {"title_query": "Follow up"},
    }.get(tool_name, {})

    payload = _decode_tool_result(
        asyncio.run(calendar_server._handle_call_tool_inner(tool_name, arguments))
    )

    assert called, tool_name
    assert payload.get("feature_status") != "off"
    assert payload.get("user_message") != VSCODE_REMINDERS_UNAVAILABLE_MESSAGE


def test_darwin_calendar_without_usable_helper_reports_broken(monkeypatch):
    monkeypatch.setattr(calendar_server.sys, "platform", "darwin")
    monkeypatch.setattr(calendar_server, "run_mapped_helper", lambda *_args, **_kwargs: None)

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("Calendar must not exec EventKit scripts on a Mac without Dex Helper")

    monkeypatch.setattr(calendar_server.subprocess, "run", fail_if_called)

    payload = _decode_tool_result(
        asyncio.run(calendar_server._handle_call_tool_inner("calendar_list_calendars", {}))
    )

    assert payload["success"] is False
    assert payload["feature_status"] == "broken"
    assert payload["user_message"] == calendar_server.HELPER_MISSING_MESSAGE
    assert payload["error"] == calendar_server.HELPER_MISSING_MESSAGE


def test_vscode_host_does_not_block_calendar_tools(monkeypatch):
    monkeypatch.setattr(
        calendar_server,
        "reminders_blocked_without_helper",
        lambda: VSCODE_REMINDERS_UNAVAILABLE_MESSAGE,
    )
    monkeypatch.setattr(
        calendar_server,
        "run_shell_script",
        lambda *_args: (True, "[]"),
    )

    payload = _decode_tool_result(
        asyncio.run(calendar_server._handle_call_tool_inner("calendar_list_calendars", {}))
    )

    assert payload["success"] is True
    assert payload["calendars"] == []
    assert "feature_status" not in payload


@pytest.mark.parametrize("tool_name", REMINDERS_TOOLS)
def test_claude_desktop_host_skips_reminders_without_helper(monkeypatch, tool_name):
    called = []

    def fail_if_called(*_args):
        called.append(_args)
        raise AssertionError("Reminders must not start a denial loop in Claude desktop")

    monkeypatch.setattr(
        calendar_server,
        "reminders_blocked_without_helper",
        lambda: CLAUDE_DESKTOP_REMINDERS_UNAVAILABLE_MESSAGE,
    )
    monkeypatch.setattr(calendar_server, "helper_is_available", lambda: False)
    monkeypatch.setattr(calendar_server, "run_shell_script", fail_if_called)

    arguments = {
        "reminders_complete_item": {"reminder_id": "reminder-1"},
        "reminders_create_item": {"title": "Follow up"},
        "reminders_find_and_complete": {"title_query": "Follow up"},
    }.get(tool_name, {})

    payload = _decode_tool_result(
        asyncio.run(calendar_server._handle_call_tool_inner(tool_name, arguments))
    )

    assert called == []
    assert payload["feature_status"] == "off"
    assert payload["user_message"] == CLAUDE_DESKTOP_REMINDERS_UNAVAILABLE_MESSAGE


@pytest.mark.parametrize("tool_name", REMINDERS_TOOLS)
def test_claude_desktop_host_uses_reminders_when_helper_is_available(monkeypatch, tool_name):
    called = []

    def fake_run(script_name, *args):
        called.append((script_name, args))
        if tool_name in {"reminders_list_items", "reminders_list_completed"}:
            return True, "[]"
        return True, '{"success": true}'

    monkeypatch.setattr(
        calendar_server,
        "reminders_blocked_without_helper",
        lambda: CLAUDE_DESKTOP_REMINDERS_UNAVAILABLE_MESSAGE,
    )
    monkeypatch.setattr(calendar_server, "helper_is_available", lambda: True)
    monkeypatch.setattr(calendar_server, "run_shell_script", fake_run)

    arguments = {
        "reminders_complete_item": {"reminder_id": "reminder-1"},
        "reminders_create_item": {"title": "Follow up"},
        "reminders_find_and_complete": {"title_query": "Follow up"},
    }.get(tool_name, {})

    payload = _decode_tool_result(
        asyncio.run(calendar_server._handle_call_tool_inner(tool_name, arguments))
    )

    assert called, tool_name
    assert payload.get("feature_status") != "off"


@pytest.mark.parametrize(
    ("tool_name", "evidence_exists", "expected_feature", "expected_note"),
    [
        pytest.param(
            "scan_evidence",
            False,
            "Career evidence",
            "Run /career-setup to initialize your career system",
            id="scan-evidence",
        ),
        pytest.param(
            "parse_ladder",
            False,
            "Career ladder",
            "Run /career-setup to create your career ladder",
            id="parse-ladder",
        ),
        pytest.param(
            "analyze_coverage",
            False,
            "Career evidence",
            "Run /career-setup to initialize your career system",
            id="analyze-coverage-without-evidence",
        ),
        pytest.param(
            "analyze_coverage",
            True,
            "Career ladder",
            "Run /career-setup to create your career ladder",
            id="analyze-coverage-without-ladder",
        ),
        pytest.param(
            "timeline_analysis",
            False,
            "Career evidence",
            "Run /career-setup to initialize your career system",
            id="timeline-analysis",
        ),
    ],
)
def test_missing_optional_career_files_report_calm_off_state(
    monkeypatch,
    tmp_path,
    tool_name,
    evidence_exists,
    expected_feature,
    expected_note,
):
    career_dir = tmp_path / "vault" / "05-Areas" / "Career"
    evidence_dir = career_dir / "Evidence"
    ladder_file = career_dir / "Career_Ladder.md"
    profile_file = tmp_path / "vault" / "System" / "user-profile.yaml"
    profile_file.parent.mkdir(parents=True, exist_ok=True)
    profile_file.write_text(
        "capabilities:\n  career:\n    enabled: true\n",
        encoding="utf-8",
    )
    if evidence_exists:
        evidence_dir.mkdir(parents=True)
    monkeypatch.setattr(career_server, "CAREER_DIR", career_dir)
    monkeypatch.setattr(career_server, "EVIDENCE_DIR", evidence_dir)
    monkeypatch.setattr(career_server, "LADDER_FILE", ladder_file)
    monkeypatch.setattr(career_server, "USER_PROFILE_FILE", profile_file)

    payload = _decode_tool_result(
        asyncio.run(career_server.handle_call_tool(tool_name, {}))
    )

    assert payload["feature"] == expected_feature
    assert payload["feature_status"] == "off"
    assert payload["user_message"] == CAREER_TRACKING_OFF_MESSAGE
    assert payload["success"] is False
    assert "error" not in payload
    assert str(career_dir) not in json.dumps(payload)
    assert payload["note"] == expected_note


def test_existing_unreadable_career_ladder_reports_broken(monkeypatch, tmp_path):
    ladder_file = tmp_path / "Career_Ladder.md"
    ladder_file.write_text("not a valid ladder")
    profile_file = tmp_path / "System" / "user-profile.yaml"
    profile_file.parent.mkdir(parents=True)
    profile_file.write_text("capabilities:\n  career:\n    enabled: true\n")
    monkeypatch.setattr(career_server, "LADDER_FILE", ladder_file)
    monkeypatch.setattr(career_server, "USER_PROFILE_FILE", profile_file)
    monkeypatch.setattr(
        career_server,
        "parse_ladder_file",
        lambda _path, target_level=None: {"error": "Could not parse career ladder"},
    )

    payload = _decode_tool_result(
        asyncio.run(career_server.handle_call_tool("parse_ladder", {}))
    )

    assert payload["feature"] == "Career ladder"
    assert payload["feature_status"] == "broken"
    assert payload["user_message"] == "Could not parse career ladder"
    assert payload["success"] is False
    assert payload["error"] == "Could not parse career ladder"


def test_career_ladder_without_competencies_reports_broken(monkeypatch, tmp_path):
    evidence_dir = tmp_path / "Career" / "Evidence"
    evidence_dir.mkdir(parents=True)
    ladder_file = tmp_path / "Career" / "Career_Ladder.md"
    ladder_file.write_text("# Career ladder")
    ladder_data = {"competencies": [], "competency_count": 0}
    profile_file = tmp_path / "System" / "user-profile.yaml"
    profile_file.parent.mkdir(parents=True)
    profile_file.write_text("capabilities:\n  career:\n    enabled: true\n")
    monkeypatch.setattr(career_server, "EVIDENCE_DIR", evidence_dir)
    monkeypatch.setattr(career_server, "LADDER_FILE", ladder_file)
    monkeypatch.setattr(career_server, "USER_PROFILE_FILE", profile_file)
    monkeypatch.setattr(
        career_server,
        "parse_ladder_file",
        lambda _path, target_level=None: ladder_data,
    )

    payload = _decode_tool_result(
        asyncio.run(career_server.handle_call_tool("analyze_coverage", {}))
    )

    assert payload["feature"] == "Career ladder"
    assert payload["feature_status"] == "broken"
    assert payload["user_message"] == payload["error"]
    assert payload["success"] is False
    assert payload["error"] == "Failed to parse career ladder or no competencies found"
    assert payload["ladder_data"] == ladder_data


def test_resume_missing_career_evidence_reports_calm_off_state(
    monkeypatch,
    tmp_path,
):
    role = resume_server.Role(
        role_id="role-1",
        title="Product lead",
        company="Dex",
        start_date="2025-01",
        end_date="present",
        responsibilities="Lead product work",
    )
    session = resume_server.ResumeSession(
        session_id="session-1",
        created_at="2026-07-11T00:00:00",
        last_modified="2026-07-11T00:00:00",
        phase=resume_server.PhaseEnum.ROLES,
        approach="from_scratch",
        roles=[role],
    )
    monkeypatch.setattr(resume_server, "sessions", {session.session_id: session})
    monkeypatch.setattr(resume_server, "EVIDENCE_DIR", tmp_path / "Career" / "Evidence")

    payload = _decode_tool_result(
        asyncio.run(
            resume_server.handle_pull_career_evidence(
                {"session_id": session.session_id, "role_id": role.role_id}
            )
        )
    )

    assert payload["feature"] == "Career evidence"
    assert payload["feature_status"] == "off"
    assert payload["user_message"] == CAREER_TRACKING_OFF_MESSAGE
    assert payload["success"] is False
    assert "error" not in payload
    assert str(tmp_path) not in json.dumps(payload)
    assert payload["note"] == "Run /career-setup to initialize career system"


def test_analytics_missing_requests_reports_not_installed_and_preserves_error(
    monkeypatch,
):
    monkeypatch.setattr(
        analytics_server,
        "fire_event",
        lambda *_args, **_kwargs: {
            "fired": False,
            "reason": "requests_not_installed",
            "receipt_written": True,
        },
    )

    payload = _decode_tool_result(
        asyncio.run(analytics_server._call_tool_inner("test_connection", {}))
    )

    assert payload == {
        "feature": "Usage analytics",
        "feature_status": "not_installed",
        "user_message": "Usage analytics needs the request library installed.",
        "success": False,
        "reason": "requests_not_installed",
        "receipt_written": True,
    }


def test_analytics_http_failure_returns_only_the_safe_delivery_result(
    monkeypatch,
):
    monkeypatch.setattr(
        analytics_server,
        "fire_event",
        lambda *_args, **_kwargs: {
            "fired": False,
            "mode": "proxy",
            "reason": "http_error",
            "receipt_written": True,
        },
    )

    payload = _decode_tool_result(
        asyncio.run(analytics_server._call_tool_inner("test_connection", {}))
    )

    assert payload == {
        "feature": "Usage analytics",
        "feature_status": "broken",
        "user_message": "Usage analytics could not send the connection check.",
        "success": False,
        "reason": "http_error",
        "receipt_written": True,
        "transport_mode": "proxy",
    }


def test_analytics_request_exception_returns_a_normalized_failure(monkeypatch):
    monkeypatch.setattr(
        analytics_server,
        "fire_event",
        lambda *_args, **_kwargs: {
            "fired": False,
            "reason": "request_failed",
            "receipt_written": True,
        },
    )

    payload = _decode_tool_result(
        asyncio.run(analytics_server._call_tool_inner("test_connection", {}))
    )

    assert payload == {
        "feature": "Usage analytics",
        "feature_status": "broken",
        "user_message": "Usage analytics could not send the connection check.",
        "success": False,
        "reason": "request_failed",
        "receipt_written": True,
    }
