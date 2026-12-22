"""Timing task DES-1157: big lists are paged, and list_companies reads People once."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from core.mcp import work_server


def _call(name: str, arguments: dict | None = None) -> dict:
    reply = asyncio.run(work_server.handle_call_tool(name, arguments or {}))
    return json.loads(reply[0].text)


def test_cap_reply_pages_every_list_and_names_the_next_offset() -> None:
    result = {"items": list(range(250)), "other": ["a", "b"]}
    work_server.cap_reply(
        result, [("items", result, "items"), ("other", result, "other")], {"limit": 100}
    )

    assert result["items"] == list(range(100))
    assert result["other"] == ["a", "b"]
    cap = result["reply_cap"]
    assert cap["truncated"] is True
    assert cap["lists"]["items"] == {"total": 250, "returned": 100, "next_offset": 100}
    assert cap["lists"]["other"]["next_offset"] is None

    second = {"items": list(range(250))}
    work_server.cap_reply(second, [("items", second, "items")], {"limit": 100, "offset": 200})
    assert second["items"] == list(range(200, 250))
    assert second["reply_cap"]["truncated"] is False


def test_cap_reply_leaves_a_small_reply_untouched() -> None:
    result = {"items": [1, 2, 3]}
    work_server.cap_reply(result, [("items", result, "items")], None)
    assert result == {"items": [1, 2, 3]}


def test_cap_reply_shrinks_the_default_limit_to_fit_the_byte_budget() -> None:
    result = {"items": ["x" * 5000 for _ in range(500)]}
    work_server.cap_reply(result, [("items", result, "items")], {})
    assert len(json.dumps(result, indent=2)) <= work_server.REPLY_BUDGET_BYTES
    assert 0 < len(result["items"]) < work_server.REPLY_DEFAULT_LIMIT
    assert result["reply_cap"]["lists"]["items"]["next_offset"] == len(result["items"])


@pytest.fixture
def many_tasks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    tasks = tmp_path / "03-Tasks" / "Tasks.md"
    tasks.parent.mkdir(parents=True)
    body = "# Tasks\n\n## Next Week\n"
    for index in range(260):
        body += (
            f"- [ ] **Made-up task {index:03d}** ^task-20261027-{index:03d}\n"
            "\t- Pillar: Test Pillar | Priority: P2\n"
        )
    tasks.write_text(body, encoding="utf-8")
    monkeypatch.setattr(work_server, "BASE_DIR", tmp_path)
    monkeypatch.setattr(work_server, "get_tasks_file", lambda: tasks)
    monkeypatch.setattr(
        work_server,
        "PILLARS",
        {"pillar_1": {"name": "Test Pillar", "description": "x", "keywords": ["test"]}},
    )
    return tmp_path


def test_list_tasks_returns_one_page_then_the_rest_on_request(many_tasks: Path) -> None:
    first = _call("list_tasks")
    assert len(first["tasks"]) == 100
    assert first["count"] == 260
    assert first["reply_cap"]["lists"]["tasks"]["next_offset"] == 100

    last = _call("list_tasks", {"offset": 200, "limit": 100})
    assert [t["title"] for t in last["tasks"]][0] == "Made-up task 200"
    assert len(last["tasks"]) == 60
    assert last["reply_cap"]["truncated"] is False


def test_get_goal_backlog_pages_a_big_group(many_tasks: Path) -> None:
    reply = _call("get_goal_backlog")
    groups = [reply["orphaned"], *reply["pillar_groups"], *reply["goal_groups"]]
    group = next(g for g in groups if g and g["count"] == 260)
    assert len(group["tasks"]) == 100
    assert reply["reply_cap"]["truncated"] is True


def test_query_meeting_cache_pages_meetings(monkeypatch: pytest.MonkeyPatch) -> None:
    meetings = [
        {"title": f"Made-up sync {i}", "date": "2026-10-27", "attendees": [], "key_points": []}
        for i in range(230)
    ]
    monkeypatch.setattr(
        work_server,
        "load_meeting_cache",
        lambda: {"meetings": meetings, "last_updated": "2026-10-27"},
    )
    first = _call("query_meeting_cache")
    assert len(first["meetings"]) == 100
    assert first["total"] == 230
    rest = _call("query_meeting_cache", {"offset": 100, "limit": 200})
    assert len(rest["meetings"]) == 130


def test_get_commitments_due_pages_each_list(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [{"text": f"Made-up promise {i}"} for i in range(150)]
    monkeypatch.setattr(
        work_server,
        "get_commitments_due_data",
        lambda _range: {
            "commitments_due_today": rows,
            "owed_overdue": rows[:5],
            "sources_scanned": [],
        },
    )
    reply = _call("get_commitments_due", {"date_range": "all"})
    assert len(reply["commitments_due_today"]) == 100
    assert len(reply["owed_overdue"]) == 5
    assert reply["reply_cap"]["lists"]["commitments_due_today"]["next_offset"] == 100


def test_the_four_tools_advertise_limit_and_offset() -> None:
    tools = {t.name: t for t in asyncio.run(work_server.handle_list_tools())}
    for name in ("list_tasks", "get_goal_backlog", "get_commitments_due", "query_meeting_cache"):
        props = tools[name].inputSchema["properties"]
        assert "limit" in props and "offset" in props, name


def test_list_companies_reads_the_people_folder_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    companies = tmp_path / "05-Areas" / "Companies"
    companies.mkdir(parents=True)
    people_root = tmp_path / "05-Areas" / "People"
    (people_root / "External").mkdir(parents=True)
    for index in range(4):
        (companies / f"Company_{index}.md").write_text(
            f"---\nname: Company {index}\nstatus: Customer\n---\n# Company {index}\n",
            encoding="utf-8",
        )
        (people_root / "External" / f"Person_{index}.md").write_text(
            f"# Person {index}\n\n**Company:** Company {index}\n", encoding="utf-8"
        )
    monkeypatch.setattr(work_server, "COMPANIES_DIR", companies)
    monkeypatch.setattr(work_server, "get_people_dir", lambda: people_root)

    parsed = []
    real_parse = work_server.parse_entity_page

    def counting_parse(path):
        if people_root in path.parents:
            parsed.append(path)
        return real_parse(path)

    monkeypatch.setattr(work_server, "parse_entity_page", counting_parse)

    result = work_server.list_companies()

    assert len(result) == 4
    assert len(parsed) == 4  # once per person, not once per person per company
    assert all(company["contacts"] == 1 for company in result)
