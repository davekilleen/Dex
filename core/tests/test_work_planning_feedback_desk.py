"""Regression coverage for the work-planning feedback desk batch.

DEX-185 complete_weekly_priority must write
DEX-186 get_week_progress must not invent completed counts or leave priorities stuck
DEX-188 check_priority_limits must ignore Tasks.md legend examples
DEX-195 update_task_status must not hang the harness
DEX-214 update_task_status must sync the weekly priorities file
DEX-216 create_quarterly_goal must honor quarter=
DEX-219 get_commitments_due must not extract single-character garbage
DEX-239 create_quarterly_goal heading uses the pillar display name
DEX-239 the seeded example goal does not become goal 2
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime
from pathlib import Path

import pytest

from core.context import session_boot
from core.mcp import work_server

TEST_PILLARS = {
    "pillar_1": {
        "name": "Test Pillar",
        "description": "Neutral test work",
        "keywords": ["test"],
    },
}


def _decode(result) -> dict:
    return json.loads(result[0].text)


def _call(name: str, arguments: dict | None = None) -> dict:
    return _decode(asyncio.run(work_server.handle_call_tool(name, arguments or {})))


@pytest.fixture
def planning_vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    tasks = tmp_path / "03-Tasks" / "Tasks.md"
    priorities = tmp_path / "02-Week_Priorities" / "Week_Priorities.md"
    goals = tmp_path / "01-Quarter_Goals" / "Quarter_Goals.md"
    profile = tmp_path / "System" / "user-profile.yaml"
    meetings = tmp_path / "00-Inbox" / "Meetings"
    people = tmp_path / "05-Areas" / "People" / "External"
    for path in (tasks, priorities, goals, profile):
        path.parent.mkdir(parents=True, exist_ok=True)
    meetings.mkdir(parents=True)
    people.mkdir(parents=True)
    tasks.write_text("# Tasks\n\n## Next Week\n", encoding="utf-8")
    profile.write_text(
        "capabilities:\n  quarter_goals:\n    enabled: true\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(work_server, "BASE_DIR", tmp_path)
    monkeypatch.setattr(work_server, "get_tasks_file", lambda: tasks)
    monkeypatch.setattr(work_server, "get_week_priorities_file", lambda: priorities)
    monkeypatch.setattr(work_server, "QUARTER_GOALS_FILE", goals)
    monkeypatch.setattr(work_server, "USER_PROFILE_FILE", profile)
    monkeypatch.setattr(work_server, "get_meetings_dir", lambda: meetings)
    monkeypatch.setattr(work_server, "get_people_dir", lambda: people.parent)
    monkeypatch.setattr(work_server, "PILLARS", TEST_PILLARS)
    monkeypatch.setattr(
        work_server, "_PILLARS_SIGNATURE", work_server._pillars_file_signature()
    )
    monkeypatch.setattr(work_server, "_fire_analytics_event", lambda *a, **k: None)
    monkeypatch.setattr(work_server, "refresh_search_index", lambda: None)
    monkeypatch.setattr(work_server, "_tz_today", lambda: date(2026, 10, 2))
    monkeypatch.setattr(
        work_server, "_tz_now", lambda: datetime(2026, 10, 2, 9, 15)
    )

    return {
        "root": tmp_path,
        "tasks": tasks,
        "priorities": priorities,
        "goals": goals,
        "meetings": meetings,
        "people": people,
        "profile": profile,
    }


def test_complete_weekly_priority_writes_completion_mark(planning_vault):
    priority_id = "week-2026-W40-p1"
    planning_vault["priorities"].write_text(
        "# Week Priorities\n\n"
        f"1. Ship customer launch — **Test Pillar** ^{priority_id}\n",
        encoding="utf-8",
    )

    result = _call("complete_weekly_priority", {"priority_id": priority_id})

    assert result["success"] is True
    assert result["completed"] is True
    written = planning_vault["priorities"].read_text(encoding="utf-8")
    assert f"✅ 2026-10-02 ^{priority_id}" in written

    progress = _call("get_week_progress")
    [priority] = progress["priorities"]
    assert priority["status"] == "complete"
    assert progress["summary"]["complete"] == 1
    assert progress["summary"]["not_started"] == 0


def test_completing_a_priority_for_a_bulleted_goal_leaves_the_goals_page_alone(
    planning_vault,
):
    """Intent: reading bulleted goals must never lead Dex to rewrite the page."""
    priority_id = "week-2026-W40-p1"
    goals_text = (
        "- Ship the pricing pilot · Moving ^Q4-2026-goal-8\n"
        "\t- Success: Twenty accounts use the pilot.\n\n"
        "### 2. Publish the renewal guide — **Test Pillar** ^Q4-2026-goal-12\n\n"
        "**Progress:** 5%\n"
    )
    planning_vault["goals"].write_text(goals_text, encoding="utf-8")
    planning_vault["priorities"].write_text(
        "# Week Priorities\n\n"
        f"1. Sign the pilot accounts — **Test Pillar** [Q4-2026-goal-8] ^{priority_id}\n",
        encoding="utf-8",
    )

    result = _call("complete_weekly_priority", {"priority_id": priority_id})

    assert result["goal_progress"]["total_priorities"] == 1
    assert result["linked_goal_updated"] is False
    assert planning_vault["goals"].read_text(encoding="utf-8") == goals_text


FOUR_MILESTONES = (
    "- [x] Pick pilot customers\n- [ ] Run the pilot\n- [ ] Set the price\n- [ ] Launch\n"
)


def _goal_section(number: int, milestones: str, progress: str) -> str:
    return (
        f"### {number}. Customer outcome {number} — **Test Pillar** ^Q4-2026-goal-{number}\n\n"
        "**What success looks like:**\nCustomers renew.\n\n"
        f"**Key milestones:**\n{milestones}\n"
        f"{progress}---\n\n"
    )


def _linked_priority(number: int) -> str:
    return (
        f"{number}. Launch step {number} — **Test Pillar** ^week-2026-W40-p{number}\n"
        "   - Quarterly goal: [Q4-2026-goal-1]\n"
    )


NEIGHBOUR = _goal_section(2, "", "**Progress:** 45% 🟡\n\n")


# A goal's percentage is the share of its milestones ticked, or the
# person's own number without milestones. Finishing a week's work moves neither.
@pytest.mark.parametrize("linked", [1, 3])
@pytest.mark.parametrize(
    ("milestones", "saved", "expected", "updated"),
    [
        pytest.param(FOUR_MILESTONES, "25% 🔴", "25% 🔴", False, id="milestones"),
        pytest.param(FOUR_MILESTONES, "60% 🟡", "25% 🔴", True, id="page-out-of-date"),
        pytest.param("", "25% 🔴", "25% 🔴", False, id="no-milestones"),
        pytest.param("- [ ] [Milestone 1]\n", "60% 🟡", "60% 🟡", False, id="placeholder"),
    ],
)
def test_finishing_every_linked_priority_does_not_finish_the_goal(
    planning_vault, milestones, saved, expected, updated, linked
):
    planning_vault["goals"].write_text(
        _goal_section(1, milestones, f"**Progress:** {saved}\n\n") + NEIGHBOUR,
        encoding="utf-8",
    )
    planning_vault["priorities"].write_text(
        "# Week Priorities\n\n"
        + "".join(_linked_priority(number) for number in range(1, linked + 1)),
        encoding="utf-8",
    )

    results = [
        _call("complete_weekly_priority", {"priority_id": f"week-2026-W40-p{number}"})
        for number in range(1, linked + 1)
    ]

    percent = int(expected.split("%")[0])
    assert [r["goal_progress"]["progress"] for r in results] == [percent] * linked
    assert results[-1]["goal_progress"]["completed_priorities"] == linked
    assert results[0]["linked_goal_updated"] is updated
    assert planning_vault["goals"].read_text(encoding="utf-8") == (
        _goal_section(1, milestones, f"**Progress:** {expected}\n\n") + NEIGHBOUR
    )
    assert _call("get_goal_status", {"goal_id": "Q4-2026-goal-1"})["progress"] == percent
    assert _call("get_quarter_velocity")["completed_goals"] == 0


# Ticking a milestone moves the goal everywhere Dex shows it, even while
# the page still carries the older number.
@pytest.mark.parametrize(
    ("ticked", "percent", "line", "completed_goals"),
    [
        (0, 0, "**Progress:** 0% 🔴", 0),
        (2, 66, "**Progress:** 66% 🟡", 0),
        (3, 100, "**Progress:** 100% 🟢", 1),
    ],
)
def test_ticked_milestones_set_the_percentage_dex_shows(
    planning_vault, ticked, percent, line, completed_goals
):
    marks = ["X"] * ticked + [" "] * (3 - ticked)
    planning_vault["goals"].write_text(
        _goal_section(
            1,
            "".join(f"- [{mark}] Step {n}\n" for n, mark in enumerate(marks, 1)),
            "**Progress:** 50% 🟡\n\n",
        )
        + NEIGHBOUR,
        encoding="utf-8",
    )
    vault = planning_vault["goals"].parent.parent

    listed = _call("get_quarterly_goals", {"quarter": "Q4 2026"})["goals"]
    status = _call("get_goal_status", {"goal_id": "Q4-2026-goal-1"})
    session_start = session_boot.build_session_boot(vault)["quarter_goals"]

    assert [goal["progress"] for goal in listed if goal["goal_num"] == 1] == [percent]
    assert (status["progress"], status["completed_milestones"]) == (percent, ticked)
    assert _call("get_quarter_velocity")["completed_goals"] == completed_goals
    assert [goal["progress"] for goal in session_start] == [line, "**Progress:** 45% 🟡"]


# A bulleted goal has no Progress line, so its milestones are all Dex can show.
# They never count toward the heading goal above it.
def test_bulleted_and_heading_goals_each_count_their_own_milestones(planning_vault):
    planning_vault["goals"].write_text(
        "### 1. Publish the renewal guide — **Test Pillar** ^Q4-2026-goal-12\n\n"
        "**Key milestones:**\n- [x] Publish the guide\n\n"
        "**Progress:** 5%\n\n"
        "- Ship the pricing pilot · Moving ^Q4-2026-goal-8\n"
        "\t- Key milestones:\n"
        "\t\t- [x] Invite the first cohort\n"
        "\t\t- [ ] Sign the pilot accounts\n",
        encoding="utf-8",
    )
    vault = planning_vault["goals"].parent.parent

    listed = _call("get_quarterly_goals", {"quarter": "Q4 2026"})["goals"]
    session_start = session_boot.build_session_boot(vault)["quarter_goals"]

    assert {goal["goal_id"]: goal["progress"] for goal in listed} == {
        "Q4-2026-goal-12": 100,
        "Q4-2026-goal-8": 50,
    }
    assert [goal["progress"] for goal in session_start] == ["**Progress:** 100% 🟢"]


# Milestones replace the person's own number, so Dex says so instead of
# saving a number it would then ignore.
def test_setting_a_percentage_names_the_open_milestones(planning_vault):
    page = _goal_section(1, FOUR_MILESTONES, "**Progress:** 25% 🔴\n\n") + NEIGHBOUR
    planning_vault["goals"].write_text(page, encoding="utf-8")

    refused = _call("update_goal_progress", {"goal_id": "Q4-2026-goal-1", "progress_pct": 60})
    saved = _call("update_goal_progress", {"goal_id": "Q4-2026-goal-2", "progress_pct": 60})

    assert refused["success"] is False
    assert refused["open_milestones"] == ["Run the pilot", "Set the price", "Launch"]
    assert saved["success"] is True
    assert planning_vault["goals"].read_text(encoding="utf-8") == page.replace("45%", "60%")


# A goal with no Progress line must not have the next goal's overwritten.
@pytest.mark.parametrize(
    ("tool", "arguments", "milestones"),
    [
        ("complete_weekly_priority", {"priority_id": "week-2026-W40-p1"}, FOUR_MILESTONES),
        ("update_goal_progress", {"goal_id": "Q4-2026-goal-1", "progress_pct": 80}, ""),
    ],
)
def test_goal_without_progress_line_leaves_next_goal_alone(
    planning_vault, tool, arguments, milestones
):
    page = _goal_section(1, milestones, "") + NEIGHBOUR
    planning_vault["goals"].write_text(page, encoding="utf-8")
    planning_vault["priorities"].write_text(
        "# Week Priorities\n\n" + _linked_priority(1), encoding="utf-8"
    )

    result = _call(tool, arguments)

    reported_saved = (
        result["success"]
        if tool == "update_goal_progress"
        else result["linked_goal_updated"]
    )
    assert reported_saved is False
    assert planning_vault["goals"].read_text(encoding="utf-8") == page


def test_week_progress_does_not_invent_completed_task_counts(planning_vault):
    planning_vault["tasks"].write_text(
        "# Tasks\n\n"
        "- [x] Old completed work without a stamp ^task-20260101-001\n"
        "- [x] Finished last month ^task-20260901-002 ✅ 2026-09-01 08:00\n"
        "- [x] Finished this week ^task-20261001-003 ✅ 2026-10-01 11:00\n"
        "- [ ] Still open ^task-20261002-004\n",
        encoding="utf-8",
    )
    planning_vault["priorities"].write_text(
        "# Week Priorities\n\n"
        "1. Open priority — **Test Pillar** ^week-2026-W40-p1\n",
        encoding="utf-8",
    )

    progress = work_server.get_week_progress_data()

    assert progress["tasks_completed_this_week"] == 1
    assert progress["summary"]["complete"] == 0
    assert progress["priorities"][0]["status"] == "not_started"


def test_check_priority_limits_ignores_tasks_md_legend(planning_vault):
    planning_vault["tasks"].write_text(
        "# Tasks\n\n"
        "## P2 - Normal (max 10)\n"
        "- [ ] Real backlog item ^task-20261002-001\n\n"
        "## Task Format\n\n"
        "```\n"
        "- [ ] **Task title** ^task-YYYYMMDD-XXX\n"
        "	- Pillar: Pillar Name | Priority: P2 | Due: 2026-01-31\n"
        "- [/] Started task\n"
        "- [b] Blocked task (note blocker)\n"
        "- [x] Completed task\n"
        "```\n",
        encoding="utf-8",
    )

    result = _call("check_priority_limits")

    assert result["priority_counts"] == {"P2": 1}
    assert result["alerts"] == []
    assert result["balanced"] is True
    parsed = work_server.parse_tasks_file(planning_vault["tasks"])
    assert [task["title"] for task in parsed] == ["Real backlog item"]


def test_update_task_status_skips_non_user_markdown(planning_vault):
    task_id = "task-20261002-010"
    planning_vault["tasks"].write_text(
        f"# Tasks\n\n- [ ] Ship the brief ^{task_id}\n",
        encoding="utf-8",
    )
    decoy = planning_vault["root"] / "docs" / "examples.md"
    decoy.parent.mkdir(parents=True)
    decoy.write_text(f"- [ ] Ship the brief ^{task_id}\n", encoding="utf-8")

    read_paths: list[Path] = []
    original = work_server.read_vault_text

    def track(path: Path) -> str:
        read_paths.append(Path(path))
        return original(path)

    work_server.read_vault_text = track
    try:
        result = work_server.update_task_status_everywhere(task_id, "d")
    finally:
        work_server.read_vault_text = original

    assert result["success"] is True
    assert not any(path == decoy or "docs" in path.parts for path in read_paths)
    assert decoy.read_text(encoding="utf-8") == f"- [ ] Ship the brief ^{task_id}\n"
    assert "- [x]" in planning_vault["tasks"].read_text(encoding="utf-8")


def test_update_task_status_does_not_mark_weekly_priority_complete(
    planning_vault,
):
    priority_id = "week-2026-W40-p2"
    task_id = "task-20261002-020"
    planning_vault["priorities"].write_text(
        "# Week Priorities\n\n"
        f"1. Restore customer confidence — **Test Pillar** ^{priority_id}\n"
        f"   - Success criteria: Complete {task_id}\n"
        "## Supporting Tasks\n"
        f"- [ ] Restore customer confidence ^{task_id}\n",
        encoding="utf-8",
    )
    planning_vault["tasks"].write_text(
        "# Tasks\n\n"
        f"- [ ] Restore customer confidence ^{task_id}\n"
        f"\t- Weekly priority: [{priority_id}]\n",
        encoding="utf-8",
    )

    result = _call("update_task_status", {"task_id": task_id, "status": "d"})

    assert result["success"] is True
    week_text = planning_vault["priorities"].read_text(encoding="utf-8")
    assert f"✅ 2026-10-02 ^{priority_id}" not in week_text
    assert f"^{priority_id}" in week_text
    assert f"- [x] Restore customer confidence ✅ 2026-10-02 09:15 ^{task_id}" in week_text

    progress = _call("get_week_progress")
    [priority] = progress["priorities"]
    assert priority["tasks_done"] == 1
    assert priority["tasks_total"] == 1


def test_omitted_quarter_continues_the_file_and_listing_stays_visible(
    planning_vault,
):
    """Last-quarter IDs must stay visible, and a new goal continues them.

    After a quarter rolls over, a file still holding Q3-2026-goal-1 is the
    page the user can see. create without quarter= must not start a Q4
    series at -goal-1, and get_quarterly_goals() must not hide that page.
    """
    planning_vault["goals"].write_text(
        "# Quarter Goals\n\n"
        "### 1. Ship the launch — **Test Pillar** ^Q3-2026-goal-1\n\n"
        "### 2. Hand written goal without an anchor — **Test Pillar**\n",
        encoding="utf-8",
    )

    created = _call(
        "create_quarterly_goal",
        {
            "title": "A brand new goal",
            "pillar": "pillar_1",
            "success_criteria": "The new goal is reachable.",
        },
    )
    listed = _call("get_quarterly_goals")

    assert created["success"] is True
    assert created["goal_id"] == "Q3-2026-goal-2"
    assert listed["quarter"] == "Q3 2026"
    assert {goal["goal_id"] for goal in listed["goals"]} >= {
        "Q3-2026-goal-1",
        "Q3-2026-goal-2",
    }


def test_create_quarterly_goal_honors_explicit_quarter(planning_vault):
    result = _call(
        "create_quarterly_goal",
        {
            "title": "Prepare next-quarter launch",
            "pillar": "pillar_1",
            "success_criteria": "Launch plan is written",
            "quarter": "Q1-2027",
        },
    )

    assert result["success"] is True
    assert result["goal_id"] == "Q1-2027-goal-1"
    written = planning_vault["goals"].read_text(encoding="utf-8")
    assert "quarter: Q1 2027" in written
    assert "^Q1-2027-goal-1" in written

    listed = _call("get_quarterly_goals", {"quarter": "Q1 2027"})
    assert listed["count"] == 1
    assert listed["goals"][0]["quarter"] == "Q1 2027"
    assert listed["goals"][0]["goal_id"] == "Q1-2027-goal-1"


def test_create_quarterly_goal_keeps_requested_quarter_on_existing_file(
    planning_vault,
):
    planning_vault["goals"].write_text(
        "---\nquarter: Q4 2026\n---\n\n"
        "### 1. Finish this quarter — **Test Pillar** ^Q4-2026-goal-1\n",
        encoding="utf-8",
    )

    result = _call(
        "create_quarterly_goal",
        {
            "title": "Start the next quarter early",
            "pillar": "pillar_1",
            "success_criteria": "Next quarter goal exists",
            "quarter": "Q1 2027",
        },
    )

    assert result["success"] is True
    assert result["goal_id"] == "Q1-2027-goal-1"
    parsed = work_server.parse_quarterly_goals(planning_vault["goals"])
    by_id = {goal["goal_id"]: goal["quarter"] for goal in parsed}
    assert by_id == {
        "Q4-2026-goal-1": "Q4 2026",
        "Q1-2027-goal-1": "Q1 2027",
    }


def test_create_quarterly_goal_heading_uses_pillar_display_name(planning_vault):
    result = _call(
        "create_quarterly_goal",
        {
            "title": "Ship the customer launch",
            "pillar": "pillar_1",
            "success_criteria": "Launch is live",
            "quarter": "Q4 2026",
        },
    )

    assert result["success"] is True
    written = planning_vault["goals"].read_text(encoding="utf-8")
    assert "### 1. Ship the customer launch — **Test Pillar** ^Q4-2026-goal-1" in written
    assert "**pillar_1**" not in written


def test_create_quarterly_goal_replaces_template_example_as_goal_one(
    planning_vault,
):
    planning_vault["goals"].write_text(
        "# Quarter Goals\n\n"
        "Your 2–4 most important outcomes for this quarter.\n\n"
        "### 1. Replace this with your first goal — **Your Pillar** "
        "^Q1-2026-goal-1\n\n"
        "**What success looks like:**\n"
        "One sentence describing the finish line.\n\n"
        "**Key milestones:**\n"
        "- [ ] First milestone on the way there\n\n"
        "**Progress:** 0% 🔴\n",
        encoding="utf-8",
    )

    result = _call(
        "create_quarterly_goal",
        {
            "title": "Make planning trustworthy",
            "pillar": "pillar_1",
            "success_criteria": "Reviews show every priority linked",
            "quarter": "Q4 2026",
        },
    )

    assert result["success"] is True
    assert result["goal_id"] == "Q4-2026-goal-1"
    assert result["goal_num"] == 1
    written = planning_vault["goals"].read_text(encoding="utf-8")
    assert "Replace this with your first goal" not in written
    assert "^Q1-2026-goal-1" not in written
    assert "### 1. Make planning trustworthy — **Test Pillar** ^Q4-2026-goal-1" in written
    assert "### 2." not in written


def test_get_commitments_due_drops_single_character_garbage(planning_vault):
    planning_vault["meetings"].joinpath("2026-10-01 - Follow up.md").write_text(
        "# Follow up\n\n"
        "I'll send x.\n"
        "We will provide a.\n"
        "I'll send the revised budget to finance.\n"
        "Action items: x\n"
        "Follow-up: send the signed contract today\n",
        encoding="utf-8",
    )

    extracted = work_server.extract_commitments_from_text(
        "I'll send x. We will provide a. I'll send the deck by Friday."
    )
    texts = [item["commitment"] for item in extracted]
    assert "x" not in texts
    assert "a" not in texts
    assert any("deck" in item for item in texts)

    result = _call("get_commitments_due", {"date_range": "all"})
    commitments = (
        result["commitments_due_today"]
        + result["commitments_due_this_week"]
        + result["commitments_no_date"]
    )
    captured = [item["commitment"] for item in commitments]
    assert "x" not in captured
    assert "a" not in captured
    assert any("revised budget" in item for item in captured)
    assert any("signed contract" in item for item in captured)


def test_get_commitments_due_reads_nested_dated_folders_and_flat_notes(
    planning_vault, tmp_path, monkeypatch
):
    meetings = planning_vault["meetings"]
    nested = meetings / "2026-10"
    nested.mkdir()
    (nested / "2026-10-01 - Nested call.md").write_text(
        "# Nested call\n\n"
        "## Action Items\n"
        "- [ ] Send the nested deck - by Friday\n",
        encoding="utf-8",
    )
    (meetings / "2026-10-01 - Flat call.md").write_text(
        "# Flat call\n\nI'll send the flat summary to the whole team by Friday.\n",
        encoding="utf-8",
    )
    queue = nested / "queue"
    queue.mkdir()
    (queue / "2026-10-01 - Queued.md").write_text(
        "# Queued\n\nI'll send the queued secret by Friday.\n",
        encoding="utf-8",
    )
    (meetings / "README.md").write_text(
        "# Meetings\n\nI'll send the readme secret by Friday.\n",
        encoding="utf-8",
    )
    outside = tmp_path / "outside-meeting.md"
    outside.write_text(
        "# Outside\n\nI'll send the symlink secret by Friday.\n",
        encoding="utf-8",
    )
    (nested / "linked.md").symlink_to(outside)
    archived = planning_vault["root"] / "07-Archives" / "Meetings"
    archived.mkdir(parents=True)
    (archived / "2026-10-01 - Archived.md").write_text(
        "# Archived\n\nI'll send the archived secret by Friday.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(work_server, "get_archived_meetings_dir", lambda: archived)

    result = _call("get_commitments_due", {"date_range": "all"})
    commitments = (
        result["commitments_due_today"]
        + result["commitments_due_this_week"]
        + result["commitments_no_date"]
    )
    captured = [item["commitment"] for item in commitments]
    sources = " ".join(result["sources_scanned"])

    assert any("nested deck" in item for item in captured)
    assert any("flat summary" in item for item in captured)
    assert not any("queued secret" in item for item in captured)
    assert not any("readme secret" in item for item in captured)
    assert not any("symlink secret" in item for item in captured)
    assert not any("archived secret" in item for item in captured)
    assert "2026-10/2026-10-01 - Nested call.md" in sources
    assert "2026-10-01 - Flat call.md" in sources
