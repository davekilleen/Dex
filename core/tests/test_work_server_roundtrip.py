"""Regression coverage for honest task metadata and user-data-safe writes."""

from __future__ import annotations

import asyncio
import io
import json
import os
from datetime import date, datetime
from pathlib import Path

import pytest

from core.mcp import work_server
from core.utils import qmd_query

TEST_PILLARS = {
    "pillar_1": {
        "name": "Test Pillar",
        "description": "Neutral test work",
        "keywords": ["test"],
    },
    "pillar_2": {
        "name": "Customer Growth",
        "description": "Customer work",
        "keywords": ["customer"],
    },
}


def _decode_tool_result(result) -> dict:
    return json.loads(result[0].text)


def _call_tool(name: str, arguments: dict | None = None) -> dict:
    return _decode_tool_result(
        asyncio.run(work_server.handle_call_tool(name, arguments or {}))
    )


def _force_windows_cp1252(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make locale-default text opens behave like Windows cp1252."""
    original_open = io.open

    def windows_default_open(
        file,
        mode="r",
        buffering=-1,
        encoding=None,
        errors=None,
        newline=None,
        closefd=True,
        opener=None,
    ):
        if "b" not in mode and encoding in (None, "locale"):
            encoding = "cp1252"
        return original_open(
            file, mode, buffering, encoding, errors, newline, closefd, opener
        )

    monkeypatch.setattr(io, "open", windows_default_open)


@pytest.fixture
def task_vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    tasks_file = tmp_path / "03-Tasks" / "Tasks.md"
    priorities_file = tmp_path / "02-Week_Priorities" / "Week_Priorities.md"
    goals_file = tmp_path / "01-Quarter_Goals" / "Quarter_Goals.md"
    cache_file = tmp_path / "System" / "Memory" / "meeting-cache.json"
    tasks_file.parent.mkdir(parents=True)
    priorities_file.parent.mkdir(parents=True)
    goals_file.parent.mkdir(parents=True)
    tasks_file.write_text("# Tasks\n\n## Next Week\n", encoding="utf-8")

    monkeypatch.setattr(work_server, "BASE_DIR", tmp_path)
    monkeypatch.setattr(work_server, "get_tasks_file", lambda: tasks_file)
    monkeypatch.setattr(work_server, "get_week_priorities_file", lambda: priorities_file)
    monkeypatch.setattr(work_server, "QUARTER_GOALS_FILE", goals_file)
    monkeypatch.setattr(work_server, "MEETING_CACHE_FILE", cache_file)
    monkeypatch.setattr(work_server, "PILLARS", TEST_PILLARS)
    monkeypatch.setattr(
        work_server,
        "PRIORITY_LIMITS",
        {"P0": 20, "P1": 20, "P2": 20},
    )
    monkeypatch.setattr(work_server, "_fire_analytics_event", lambda *args, **kwargs: None)
    monkeypatch.setattr(work_server, "refresh_search_index", lambda: None)

    next_id = 40

    def generate_task_id() -> str:
        nonlocal next_id
        next_id += 1
        return f"task-20260711-{next_id:03d}"

    monkeypatch.setattr(work_server, "generate_task_id", generate_task_id)

    return {
        "root": tmp_path,
        "tasks": tasks_file,
        "priorities": priorities_file,
        "goals": goals_file,
        "cache": cache_file,
    }


def test_created_task_lists_exact_pillar_key_and_explicit_p0(task_vault):
    created = _call_tool(
        "create_task",
        {
            "title": "Draft neutral launch briefing document",
            "pillar": "pillar_1",
            "priority": "P0",
        },
    )

    assert created["success"] is True
    listed = _call_tool("list_tasks")
    task = next(
        item
        for item in listed["tasks"]
        if item["task_id"] == created["task"]["task_id"]
    )
    assert task["pillar"] == "pillar_1"
    assert task["priority"] == "P0"
    assert "urgent" not in task["title"].lower()


def test_parse_tasks_reads_all_metadata_fields_and_reverse_maps_pillar_case_insensitively(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(work_server, "PILLARS", TEST_PILLARS)
    tasks_file = tmp_path / "Tasks.md"
    tasks_file.write_text(
        "# Tasks\n\n"
        "## P2 - Normal\n"
        "- [ ] Prepare quarterly account brief ^task-20260711-042\n"
        "\t- Pillar: test pillar | Priority: P1 | Weekly priority: "
        "[week-2026-W28-p1] | Due: 2026-07-18 | Source: "
        "00-Inbox/Meetings/2026-07-11/customer.md | Project: "
        "04-Projects/Customer_Renewal.md | Goal: Q3-2026-goal-2\n",
        encoding="utf-8",
    )

    [task] = work_server.parse_tasks_file(tasks_file)

    assert task["pillar"] == "pillar_1"
    assert task["priority"] == "P1"
    assert task["weekly_priority_id"] == "week-2026-W28-p1"
    assert task["due"] == "2026-07-18"
    assert task["source"] == "00-Inbox/Meetings/2026-07-11/customer.md"
    assert task["project"] == "04-Projects/Customer_Renewal.md"
    assert task["goal"] == "Q3-2026-goal-2"


def test_task_listing_preserves_provenance_and_exposes_future_source_metadata(task_vault):
    task_vault["tasks"].write_text(
        "# Tasks\n\n## Next Week\n"
        "- [ ] Prepare meeting follow-up ^task-20260711-049\n"
        "\t- Pillar: Test Pillar | Priority: P2 | Source: "
        "00-Inbox/Meetings/2026-07-11/customer.md\n",
        encoding="utf-8",
    )

    task = next(
        item
        for item in work_server.get_all_tasks()
        if item["task_id"] == "task-20260711-049"
    )

    assert task["source"] == "tasks"
    assert task["metadata_source"] == "00-Inbox/Meetings/2026-07-11/customer.md"


def test_legacy_task_without_metadata_keeps_keyword_guesses(tmp_path, monkeypatch):
    monkeypatch.setattr(work_server, "PILLARS", TEST_PILLARS)
    tasks_file = tmp_path / "Tasks.md"
    tasks_file.write_text(
        "# Tasks\n\n## Later\n"
        "- [ ] Urgent customer renewal response ^task-20260711-043\n",
        encoding="utf-8",
    )

    [task] = work_server.parse_tasks_file(tasks_file)

    assert task["pillar"] == "pillar_2"
    assert task["priority"] == "P0"
    assert task.get("weekly_priority_id") is None


def test_malformed_metadata_falls_back_silently_with_section_before_keyword(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(work_server, "PILLARS", TEST_PILLARS)
    tasks_file = tmp_path / "Tasks.md"
    tasks_file.write_text(
        "# Tasks\n\n## P1 - Important\n"
        "- [ ] Urgent customer renewal response ^task-20260711-044\n"
        "\t- Pillar: Unknown Pillar | Priority: PX | Weekly priority: nope | "
        "Due: next Friday | Goal: quarterly-two\n",
        encoding="utf-8",
    )

    [task] = work_server.parse_tasks_file(tasks_file)

    assert task["pillar"] == "pillar_2"
    assert task["priority"] == "P1"
    assert task.get("weekly_priority_id") is None
    assert task.get("due") is None
    assert task.get("goal") is None


def test_valid_weekly_priority_link_round_trips_into_week_progress(task_vault):
    priority_id = "week-2026-W28-p1"
    task_vault["priorities"].write_text(
        "# Week Priorities\n\n"
        f"1. Ship customer launch — **Test Pillar** ^{priority_id}\n",
        encoding="utf-8",
    )

    created = _call_tool(
        "create_task",
        {
            "title": "Prepare launch evidence package",
            "pillar": "pillar_1",
            "priority": "P1",
            "weekly_priority_id": priority_id,
        },
    )

    assert created["success"] is True
    progress = work_server.get_week_progress_data()
    linked = next(item for item in progress["priorities"] if item["priority_id"] == priority_id)
    assert linked["tasks_total"] == 1
    assert linked["tasks_done"] == 0


def test_week_progress_reads_utf8_priority_with_windows_default(
    task_vault, monkeypatch
):
    task_vault["priorities"].write_text(
        "# Week Priorities\n\n"
        "1. Ship customer launch — **Test Pillar** ^week-2026-W36-p1\n\n"
        "## 📝 Notes\n",
        encoding="utf-8",
    )
    _force_windows_cp1252(monkeypatch)

    progress = _call_tool("get_week_progress")

    assert [priority["title"] for priority in progress["priorities"]] == [
        "Ship customer launch"
    ]


def test_create_task_reads_utf8_vault_files_with_windows_default(
    task_vault, monkeypatch
):
    task_vault["tasks"].write_text(
        "# Tasks\n\n## 📝 Notes\n\n## Next Week\n",
        encoding="utf-8",
    )
    task_vault["goals"].write_text(
        "# Quarter Goals\n\n## 📊 Pillar Alignment\n",
        encoding="utf-8",
    )
    _force_windows_cp1252(monkeypatch)

    created = _call_tool(
        "create_task",
        {
            "title": "Draft customer launch briefing document",
            "pillar": "pillar_1",
        },
    )

    assert created["success"] is True
    written = task_vault["tasks"].read_text(encoding="utf-8")
    assert "Draft customer launch briefing document" in written
    assert "📝" in written
    assert "📊" in task_vault["goals"].read_text(encoding="utf-8")


def test_write_vault_text_failed_encode_does_not_truncate(task_vault):
    original = "# Tasks\n\n## 📝 Notes\nKeep this.\n"
    task_vault["tasks"].write_text(original, encoding="utf-8")

    with pytest.raises(UnicodeEncodeError):
        work_server.write_vault_text(
            task_vault["tasks"],
            "# Tasks\n\n## 📝 Notes\n",
            encoding="ascii",
        )

    assert task_vault["tasks"].read_text(encoding="utf-8") == original


def test_work_server_vault_text_io_never_uses_locale_codec():
    source = Path(work_server.__file__).read_text(encoding="utf-8")
    leftover = []
    in_helper = False
    for lineno, line in enumerate(source.splitlines(), 1):
        if line.startswith("def read_vault_text(") or line.startswith(
            "def write_vault_text("
        ) or line.startswith("def open_vault_text("):
            in_helper = True
            continue
        if in_helper:
            if line and not line[0].isspace():
                in_helper = False
            else:
                continue
        if (
            ".read_text(" in line
            or ".write_text(" in line
            or ".open(" in line
            or ("open(" in line and "open_vault_text(" not in line)
        ):
            leftover.append(f"{lineno}:{line.strip()}")
    assert leftover == []


def test_public_week_progress_counts_completed_task_named_in_success_criteria(
    task_vault,
):
    priority_id = "week-2026-W28-p3"
    task_id = "task-20260711-062"
    task_vault["priorities"].write_text(
        "# Week Priorities\n\n"
        f"3. Restore customer confidence — **Test Pillar** ^{priority_id}\n"
        f"   - Success criteria: Complete {task_id} and share the result\n",
        encoding="utf-8",
    )
    task_vault["tasks"].write_text(
        "# Tasks\n\n## Done\n"
        f"- [x] Share customer recovery result ^{task_id} ✅ 2026-07-11 16:30\n"
        "   - Pillar: Test Pillar | Priority: P1\n",
        encoding="utf-8",
    )

    progress = _call_tool("get_week_progress")
    priority = next(
        item for item in progress["priorities"]
        if item["priority_id"] == priority_id
    )

    assert priority == {
        "priority_id": priority_id,
        "title": "Restore customer confidence",
        "pillar": "Test Pillar",
        "linked_goal_id": None,
        "status": "complete",
        "tasks_done": 1,
        "tasks_total": 1,
        "warning": None,
    }


def test_comma_form_priority_is_visible_in_week_tools(task_vault):
    priority_id = "week-2026-W36-p1"
    task_vault["priorities"].write_text(
        "# Week Priorities\n\n"
        f"1. **Finish customer evidence**, **Test Pillar** ^{priority_id}\n",
        encoding="utf-8",
    )

    priorities = _call_tool(
        "get_week_priorities",
        {"week_date": "2026-08-31"},
    )
    progress = _call_tool("get_week_progress")

    assert priorities["count"] == 1
    assert [item["priority_id"] for item in priorities["priorities"]] == [priority_id]
    assert progress["summary"]["total"] == 1
    assert [item["priority_id"] for item in progress["priorities"]] == [priority_id]


def test_invalid_weekly_priority_lists_available_ids_without_writing(task_vault):
    available_id = "week-2026-W28-p1"
    task_vault["priorities"].write_text(
        "# Week Priorities\n\n"
        f"1. Ship customer launch — **Test Pillar** ^{available_id}\n",
        encoding="utf-8",
    )
    before = task_vault["tasks"].read_text(encoding="utf-8")

    result = _call_tool(
        "create_task",
        {
            "title": "Prepare launch proof bundle",
            "pillar": "pillar_1",
            "weekly_priority_id": "week-2026-W28-p999",
        },
    )

    assert result["success"] is False
    assert "week-2026-W28-p999" in result["error"]
    assert available_id in result["error"]
    assert task_vault["tasks"].read_text(encoding="utf-8") == before


@pytest.mark.parametrize(
    "leaked_context",
    [
        "Use the customer call notes.</context>",
        '<parameter name="account">05-Areas/Accounts/Acme_Corp.md</parameter>',
    ],
)
def test_create_task_rejects_each_leaked_tool_call_delimiter_without_writing(
    task_vault, leaked_context
):
    before = task_vault["tasks"].read_text(encoding="utf-8")

    result = _call_tool(
        "create_task",
        {
            "title": "Prepare the Acme Corp account follow-up",
            "pillar": "pillar_2",
            "context": leaked_context,
        },
    )

    assert result.get("success") is False
    assert "malformed" in result["error"].lower()
    assert "structured account and source fields" in result["suggestion"]
    assert task_vault["tasks"].read_text(encoding="utf-8") == before


def test_create_task_preserves_ordinary_angle_bracket_context(task_vault):
    context = "Document the <draft> state and compare 2 < 3 before publishing."

    result = _call_tool(
        "create_task",
        {
            "title": "Document the example state",
            "pillar": "pillar_1",
            "context": context,
        },
    )

    assert result["success"] is True
    assert context in task_vault["tasks"].read_text(encoding="utf-8")


def test_find_linked_tasks_keeps_old_same_line_links(task_vault):
    priority_id = "week-2026-W28-p1"
    task_vault["tasks"].write_text(
        "# Tasks\n\n## Next Week\n"
        f"- [ ] Legacy linked task [{priority_id}] ^task-20260711-045\n",
        encoding="utf-8",
    )

    [task] = work_server.find_linked_tasks(priority_id)

    assert task["task_id"] == "task-20260711-045"
    assert "Legacy linked task" in task["title"]


def test_find_linked_tasks_does_not_match_priority_id_prefix(task_vault):
    task_vault["tasks"].write_text(
        "# Tasks\n\n## Next Week\n"
        "- [ ] Linked only to priority ten ^task-20260711-063\n"
        "\t- Pillar: Test Pillar | Priority: P1 | Weekly priority: "
        "[week-2026-W28-p10]\n",
        encoding="utf-8",
    )

    assert work_server.find_linked_tasks("week-2026-W28-p1") == []
    assert len(work_server.find_linked_tasks("week-2026-W28-p10")) == 1


def test_nested_task_does_not_inherit_parent_metadata(task_vault):
    priority_id = "week-2026-W28-p1"
    task_vault["tasks"].write_text(
        "# Tasks\n\n## Next Week\n"
        "- [ ] Parent launch task ^task-20260711-064\n"
        "    - [ ] Nested checklist task ^task-20260711-065\n"
        f"    - Pillar: Test Pillar | Priority: P1 | Weekly priority: [{priority_id}]\n",
        encoding="utf-8",
    )

    linked = work_server.find_linked_tasks(priority_id)

    assert [task["task_id"] for task in linked] == ["task-20260711-064"]
    tasks = work_server.parse_tasks_file(task_vault["tasks"])
    assert next(task for task in tasks if task["task_id"] == "task-20260711-065")[
        "priority"
    ] == "P2"


def test_related_tasks_table_uses_metadata_priority_and_pillar_key(task_vault):
    person_path = "05-Areas/People/External/Jane_Doe.md"
    person_file = task_vault["root"] / person_path
    person_file.parent.mkdir(parents=True)
    person_file.write_text("# Jane Doe\n", encoding="utf-8")
    task_vault["tasks"].write_text(
        "# Tasks\n\n## Next Week\n"
        "- [ ] **Prepare renewal evidence for Jane** | "
        f"{person_path} ^task-20260711-046\n"
        "\t- Pillar: Test Pillar | Priority: P1\n",
        encoding="utf-8",
    )

    tasks = work_server.find_tasks_for_page(person_path)
    sync_result = work_server.sync_task_refs_for_page(person_path)

    assert tasks[0]["priority"] == "P1"
    assert tasks[0]["pillar"] == "pillar_1"
    assert sync_result["success"] is True
    assert "| P1 |" in person_file.read_text(encoding="utf-8")


def test_create_task_schema_adds_owned_fields_without_source():
    tools = asyncio.run(work_server.handle_list_tools())
    create_tool = next(tool for tool in tools if tool.name == "create_task")
    properties = create_tool.inputSchema["properties"]

    assert {"due", "project", "goal", "on_duplicate"} <= properties.keys()
    # The entity engine adds an optional `source` file-ref param (meeting <-> task
    # backlinks); this test froze the schema before that branch merged.
    assert "source" in properties
    assert properties["on_duplicate"]["enum"] == ["fail", "force"]
    assert properties["on_duplicate"]["default"] == "fail"


def test_process_inbox_with_dedup_classifies_without_creating_tasks(task_vault):
    tools = asyncio.run(work_server.handle_list_tools())
    inbox_tool = next(tool for tool in tools if tool.name == "process_inbox_with_dedup")
    assert "auto_create" not in inbox_tool.inputSchema["properties"]

    task_vault["tasks"].write_text(
        "# Tasks\n\n## Next Week\n"
        "- [ ] Prepare quarterly customer renewal brief ^task-20260711-070\n",
        encoding="utf-8",
    )
    before = task_vault["tasks"].read_text(encoding="utf-8")

    result = _call_tool(
        "process_inbox_with_dedup",
        {
            "items": [
                "Prepare quarterly customer renewal brief",
                "Fix bug",
                "Draft customer onboarding plan for this week",
            ],
            "auto_create": True,
        },
    )

    assert [entry["item"] for entry in result["potential_duplicates"]] == [
        "Prepare quarterly customer renewal brief"
    ]
    assert [entry["item"] for entry in result["needs_clarification"]] == ["Fix bug"]
    assert result["new_tasks"] == [
        {
            "item": "Draft customer onboarding plan for this week",
            "suggested_pillar": "pillar_2",
            "suggested_priority": "P1",
            "ready_to_create": True,
        }
    ]
    assert result["summary"]["total_items"] == 3
    assert result["summary"]["new_tasks"] == 1
    assert result["summary"]["duplicates_found"] == 1
    assert result["summary"]["needs_clarification"] == 1
    assert "auto_created" not in result
    assert task_vault["tasks"].read_text(encoding="utf-8") == before


def test_create_task_writes_and_parses_due_project_and_goal(task_vault):
    project = task_vault["root"] / "04-Projects" / "Customer_Renewal.md"
    project.parent.mkdir(parents=True)
    project.write_text("# Customer Renewal\n", encoding="utf-8")
    goal_id = "Q3-2026-goal-2"
    task_vault["goals"].write_text(
        "# Quarterly Goals\n\n"
        f"### 1. Retain strategic accounts — **Test Pillar** ^{goal_id}\n",
        encoding="utf-8",
    )

    created = _call_tool(
        "create_task",
        {
            "title": "Assemble strategic account evidence",
            "pillar": "pillar_1",
            "priority": "P1",
            "due": "2026-07-18",
            "project": "04-Projects/Customer_Renewal.md",
            "goal": goal_id,
        },
    )

    assert created["success"] is True
    text = task_vault["tasks"].read_text(encoding="utf-8")
    assert (
        "\t- Pillar: Test Pillar | Priority: P1 | Due: 2026-07-18 | "
        "Project: 04-Projects/Customer_Renewal.md | Goal: Q3-2026-goal-2"
    ) in text
    task = next(
        item
        for item in work_server.parse_tasks_file(task_vault["tasks"])
        if item["task_id"] == created["task"]["task_id"]
    )
    assert (task["due"], task["project"], task["goal"]) == (
        "2026-07-18",
        "04-Projects/Customer_Renewal.md",
        goal_id,
    )


@pytest.mark.parametrize("due", ["18-07-2026", "2026/07/18", "2026-7-18"])
def test_create_task_rejects_non_iso_due_without_writing(task_vault, due):
    before = task_vault["tasks"].read_text(encoding="utf-8")

    result = _call_tool(
        "create_task",
        {
            "title": "Prepare dated evidence package",
            "pillar": "pillar_1",
            "due": due,
        },
    )

    assert result["success"] is False
    assert "YYYY-MM-DD" in result["error"]
    assert task_vault["tasks"].read_text(encoding="utf-8") == before


def test_create_task_rejects_missing_project_with_substring_matches(task_vault):
    projects_dir = task_vault["root"] / "04-Projects"
    projects_dir.mkdir()
    (projects_dir / "Customer_Renewal_2026.md").write_text("# Renewal\n", encoding="utf-8")
    before = task_vault["tasks"].read_text(encoding="utf-8")

    result = _call_tool(
        "create_task",
        {
            "title": "Prepare customer renewal materials",
            "pillar": "pillar_1",
            "project": "04-Projects/Customer_Renewal.md",
        },
    )

    assert result["success"] is False
    assert result["close_matches"] == ["04-Projects/Customer_Renewal_2026.md"]
    assert task_vault["tasks"].read_text(encoding="utf-8") == before


def test_create_task_rejects_existing_file_outside_projects(task_vault):
    outside = task_vault["root"] / "00-Inbox" / "Not_A_Project.md"
    outside.parent.mkdir(parents=True)
    outside.write_text("# No\n", encoding="utf-8")
    before = task_vault["tasks"].read_text(encoding="utf-8")

    result = _call_tool(
        "create_task",
        {
            "title": "Prepare bounded project reference",
            "pillar": "pillar_1",
            "project": "00-Inbox/Not_A_Project.md",
        },
    )

    assert result["success"] is False
    assert "04-Projects/" in result["error"]
    assert task_vault["tasks"].read_text(encoding="utf-8") == before


def test_create_task_rejects_unknown_goal_and_lists_available_ids(task_vault):
    available_id = "Q3-2026-goal-2"
    task_vault["goals"].write_text(
        "# Quarterly Goals\n\n"
        f"### 1. Retain strategic accounts — **Test Pillar** ^{available_id}\n",
        encoding="utf-8",
    )
    before = task_vault["tasks"].read_text(encoding="utf-8")

    result = _call_tool(
        "create_task",
        {
            "title": "Prepare aligned evidence package",
            "pillar": "pillar_1",
            "goal": "Q3-2026-goal-999",
        },
    )

    assert result["success"] is False
    assert "Q3-2026-goal-999" in result["error"]
    assert available_id in result["error"]
    assert task_vault["tasks"].read_text(encoding="utf-8") == before


def test_optional_metadata_omission_keeps_existing_metadata_line(task_vault):
    created = _call_tool(
        "create_task",
        {
            "title": "Prepare byte stable metadata example",
            "pillar": "pillar_1",
            "priority": "P2",
        },
    )

    assert created["success"] is True
    lines = task_vault["tasks"].read_text(encoding="utf-8").splitlines()
    assert "\t- Pillar: Test Pillar | Priority: P2" in lines
    assert not any("Due:" in line or "Project:" in line or "Goal:" in line for line in lines)


def test_duplicate_defaults_to_fail_and_force_skips_only_similarity_gate(task_vault):
    arguments = {
        "title": "Prepare unique renewal decision record",
        "pillar": "pillar_1",
    }
    first = _call_tool("create_task", arguments)
    duplicate = _call_tool("create_task", arguments)
    forced = _call_tool("create_task", {**arguments, "on_duplicate": "force"})

    assert first["success"] is True
    assert duplicate["success"] is False
    assert "on_duplicate=force" in duplicate["suggestion"]
    assert forced["success"] is True


@pytest.mark.skipif(os.name != "posix", reason="the stand-in qmd is a shell script")
def test_saving_a_task_never_starts_a_qmd_search(task_vault, tmp_path, monkeypatch):
    """Intent: the duplicate check drops a search that cost seconds and caught no reworded duplicate."""
    calls = tmp_path / "qmd-calls.txt"
    qmd = tmp_path / "qmd"
    qmd.write_text(f"#!/bin/sh\necho \"$1\" >> '{calls}'\necho '[]'\n", encoding="utf-8")
    qmd.chmod(0o755)
    monkeypatch.setattr(qmd_query, "_qmd_path", str(qmd))
    monkeypatch.setattr(qmd_query, "_qmd_available", True)

    created = _call_tool(
        "create_task",
        {"title": "Send the offer letter to the new designer", "pillar": "pillar_1"},
    )
    sorted_items = _call_tool(
        "process_inbox_with_dedup",
        {"items": ["Send offer letter to the new designer", "Renew the office insurance policy"]},
    )

    assert created["success"] is True
    assert [d["item"] for d in sorted_items["potential_duplicates"]] == ["Send offer letter to the new designer"]
    assert [n["item"] for n in sorted_items["new_tasks"]] == ["Renew the office insurance policy"]
    assert not calls.exists(), f"qmd was started: {calls.read_text(encoding='utf-8')}"


def test_duplicate_force_does_not_bypass_ambiguity(task_vault):
    result = _call_tool(
        "create_task",
        {
            "title": "Fix bug",
            "pillar": "pillar_1",
            "on_duplicate": "force",
        },
    )

    assert result["success"] is False
    assert result["error"] == "Task is too vague"


def test_first_duplicate_section_insert_preserves_every_original_byte(task_vault):
    before = (
        "# Tasks\n\n"
        "## Next Week\n"
        "- [ ] First existing task ^task-20260711-001\n\n"
        "## Archive\n"
        "Archive body\n\n"
        "## Next Week\n"
        "- [ ] Second existing task ^task-20260711-002\n"
        "TRAILING-SENTINEL\n"
    )
    task_vault["tasks"].write_text(before, encoding="utf-8")

    created = _call_tool(
        "create_task",
        {
            "title": "Insert without losing user data",
            "pillar": "pillar_1",
            "section": "Next Week",
        },
    )

    assert created["success"] is True
    task_id = created["task"]["task_id"]
    task_entry = (
        f"- [ ] **Insert without losing user data** ^{task_id}\n"
        "\t- Pillar: Test Pillar | Priority: P2"
    )
    after = task_vault["tasks"].read_text(encoding="utf-8")
    expected = before.replace(
        "## Next Week",
        f"## Next Week\n{task_entry}\n",
        1,
    )
    assert after == expected
    assert after.count("## Next Week") == 2
    assert after.endswith("TRAILING-SENTINEL\n")


@pytest.mark.parametrize(
    "task_line",
    [
        "- [x] **Finish launch report** ^task-20260711-047 ✅ 2026-07-10 08:30",
        "- [x] **Finish launch report** ✅ 2026-07-10 08:30 ^task-20260711-047",
    ],
    ids=["old-layout", "block-ref-safe-layout"],
)
def test_completion_normalizes_old_and_new_layouts_with_anchor_last(
    task_vault, monkeypatch, task_line
):
    task_vault["tasks"].write_text(f"# Tasks\n\n## Done\n{task_line}\n", encoding="utf-8")
    monkeypatch.setattr(work_server, "_tz_now", lambda: datetime(2026, 7, 11, 21, 15))

    result = work_server.update_task_status_everywhere(
        "task-20260711-047", completed=True
    )

    assert result["success"] is True
    assert result["title"] == "Finish launch report"
    completed_line = next(
        line
        for line in task_vault["tasks"].read_text(encoding="utf-8").splitlines()
        if "task-20260711-047" in line
    )
    assert completed_line == (
        "- [x] **Finish launch report** ✅ 2026-07-11 21:15 "
        "^task-20260711-047"
    )
    assert completed_line.count("✅") == 1
    [parsed] = work_server.parse_tasks_file(task_vault["tasks"])
    assert parsed["title"] == "Finish launch report"


def test_status_tool_completes_blocked_canonical_task_and_open_copy(
    task_vault, monkeypatch
):
    task_id = "task-20260711-049"
    task_vault["tasks"].write_text(
        f"# Tasks\n\n## Blocked\n- [b] Ship launch brief ^{task_id}\n",
        encoding="utf-8",
    )
    archive_file = task_vault["root"] / "05-Areas" / "Projects" / "Launch.md"
    archive_file.parent.mkdir(parents=True)
    archive_file.write_text(
        f"# Launch\n\n- [ ] Ship launch brief ^{task_id}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(work_server, "_tz_now", lambda: datetime(2026, 7, 11, 21, 15))

    result = _call_tool(
        "update_task_status",
        {"task_id": task_id, "status": "d"},
    )

    assert result["success"] is True
    assert result["instances_found"] == 2
    expected_line = (
        "- [x] Ship launch brief ✅ 2026-07-11 21:15 "
        f"^{task_id}"
    )
    assert task_vault["tasks"].read_text(encoding="utf-8").splitlines()[-1] == (
        expected_line
    )
    assert archive_file.read_text(encoding="utf-8").splitlines()[-1] == expected_line


def test_status_tool_marks_every_task_copy_blocked(task_vault):
    task_id = "task-20260711-050"
    task_vault["tasks"].write_text(
        f"# Tasks\n\n## Next\n- [ ] Wait for customer evidence ^{task_id}\n",
        encoding="utf-8",
    )
    project_file = task_vault["root"] / "04-Projects" / "Launch.md"
    project_file.parent.mkdir(parents=True)
    project_file.write_text(
        f"# Launch\n\n- [ ] Wait for customer evidence ^{task_id}\n",
        encoding="utf-8",
    )

    result = _call_tool(
        "update_task_status",
        {"task_id": task_id, "status": "b"},
    )

    assert result["success"] is True
    assert result["status"] == "blocked"
    assert result["instances_found"] == 2
    expected_line = f"- [b] Wait for customer evidence ^{task_id}"
    assert task_vault["tasks"].read_text(encoding="utf-8").splitlines()[-1] == (
        expected_line
    )
    assert project_file.read_text(encoding="utf-8").splitlines()[-1] == expected_line


def test_status_tool_finds_and_completes_blocked_task_by_title(
    task_vault, monkeypatch
):
    task_id = "task-20260711-051"
    task_vault["tasks"].write_text(
        f"# Tasks\n\n## Blocked\n- [b] Publish launch brief ^{task_id}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(work_server, "_tz_now", lambda: datetime(2026, 7, 11, 21, 15))

    result = _call_tool(
        "update_task_status",
        {"task_title": "Publish launch brief", "status": "d"},
    )

    assert result["success"] is True
    assert result["status"] == "completed"
    assert task_vault["tasks"].read_text(encoding="utf-8").splitlines()[-1] == (
        "- [x] Publish launch brief ✅ 2026-07-11 21:15 "
        f"^{task_id}"
    )


@pytest.mark.parametrize(
    "task_line",
    [
        "- [x] Finish launch report ^task-20260711-048 ✅ 2026-07-10 08:30",
        "- [x] Finish launch report ✅ 2026-07-10 08:30 ^task-20260711-048",
    ],
)
def test_uncompletion_accepts_both_stored_completion_layouts(task_vault, task_line):
    task_vault["tasks"].write_text(f"# Tasks\n\n## Done\n{task_line}\n", encoding="utf-8")

    result = work_server.update_task_status_everywhere(
        "task-20260711-048", completed=False
    )

    assert result["success"] is True
    assert task_vault["tasks"].read_text(encoding="utf-8").splitlines()[-1] == (
        "- [ ] Finish launch report ^task-20260711-048"
    )


def test_over_limit_priority_creates_task_with_warning_not_refusal(task_vault, monkeypatch):
    """Issue #80: an over-limit priority warns but still creates the task."""
    task_vault["tasks"].write_text(
        "# Tasks\n\n## Next Week\n"
        "- [ ] Existing launch brief ^task-20260711-051\n"
        "\t- Pillar: Test Pillar | Priority: P1\n"
        "- [ ] Existing evidence review ^task-20260711-052\n"
        "\t- Pillar: Test Pillar | Priority: P1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(work_server, "PRIORITY_LIMITS", {"P0": 3, "P1": 2, "P2": 10})

    result = _call_tool(
        "create_task",
        {
            "title": "Prepare another planning record",
            "pillar": "pillar_1",
            "priority": "P1",
        },
    )

    # The task is created, not refused.
    assert result["success"] is True
    assert "Prepare another planning record" in task_vault["tasks"].read_text(encoding="utf-8")
    # ...but a warning surfaces the over-limit state.
    warning = result["priority_warning"]
    assert warning["priority"] == "P1"
    assert warning["current_count"] == 3
    assert warning["limit"] == 2
    assert "guideline is 2" in warning["warning"]


def test_within_limit_priority_has_no_warning(task_vault, monkeypatch):
    task_vault["tasks"].write_text(
        "# Tasks\n\n## Next Week\n"
        "- [ ] Existing launch brief ^task-20260711-051\n"
        "\t- Pillar: Test Pillar | Priority: P1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(work_server, "PRIORITY_LIMITS", {"P0": 3, "P1": 5, "P2": 10})

    result = _call_tool(
        "create_task",
        {"title": "One more planning record", "pillar": "pillar_1", "priority": "P1"},
    )

    assert result["success"] is True
    assert "priority_warning" not in result


def test_python_meeting_cache_recurses_dated_folders_and_skips_queue(
    task_vault, monkeypatch
):
    day = date.today().isoformat()
    meetings_dir = task_vault["root"] / "00-Inbox" / "Meetings"
    dated_dir = meetings_dir / day
    dated_dir.mkdir(parents=True)
    (dated_dir / "customer-sync.md").write_text(
        f"---\ndate: {day}\nparticipants: [Jane Doe]\n---\n"
        "# Customer Sync\n\n## Decisions\n\n- Ship it\n\n"
        "## Action Items\n\n"
        "- [x] Close old loop ^task-20260711-061 ✅ 2026-07-10 08:30\n"
        "- [x] Close new loop ✅ 2026-07-10 08:30 ^task-20260711-062\n",
        encoding="utf-8",
    )
    external_file = task_vault["root"].parent / "external-secret-meeting.md"
    external_file.write_text(
        f"---\ndate: {day}\n---\n# External Secret Must Not Cache\n",
        encoding="utf-8",
    )
    (dated_dir / "external-secret-link.md").symlink_to(external_file)
    queue_dir = dated_dir / "queue"
    queue_dir.mkdir()
    (queue_dir / "must-not-cache.md").write_text(
        f"---\ndate: {day}\n---\n# Must Not Cache\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(work_server, "get_meetings_dir", lambda: meetings_dir)
    monkeypatch.setattr(
        work_server,
        "get_archived_meetings_dir",
        lambda: task_vault["root"] / "07-Archives" / "Meetings",
    )

    result = work_server.rebuild_meeting_cache_data()

    assert result["success"] is True
    assert result["processed"] == 1
    cache = json.loads(task_vault["cache"].read_text(encoding="utf-8"))
    assert [meeting["title"] for meeting in cache["meetings"]] == ["Customer Sync"]
    assert cache["meetings"][0]["source_file"] == (
        f"00-Inbox/Meetings/{day}/customer-sync.md"
    )
    assert cache["meetings"][0]["action_items"] == ["Close old loop", "Close new loop"]


def test_two_task_ids_on_one_line_are_left_unchanged(task_vault, monkeypatch):
    first = "task-20260101-001"
    second = "task-20260101-002"
    archive = task_vault["root"] / "07-Archives" / "Reviews" / "week.md"
    archive.parent.mkdir(parents=True)
    archive_line = (
        f"- [ ] Due today, not done: Alpha ^{first}, Beta ^{second}\n"
    )
    archive.write_text("# Review\n\n" + archive_line, encoding="utf-8")
    task_vault["tasks"].write_text(
        "# Tasks\n\n"
        f"- [ ] Alpha ^{first}\n"
        f"- [ ] Beta ^{second}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(work_server, "_tz_now", lambda: datetime(2026, 1, 1, 10, 0))

    result = work_server.update_task_status_everywhere(second, "d")

    tasks = task_vault["tasks"].read_text(encoding="utf-8")
    assert f"- [x] Beta ✅ 2026-01-01 10:00 ^{second}" in tasks
    assert f"- [ ] Alpha ^{first}" in tasks
    assert archive.read_text(encoding="utf-8").endswith(archive_line)
    failed = result.get("failed_files") or []
    assert any("more than one task id" in str(item.get("error", "")) for item in failed)
