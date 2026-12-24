"""Regression coverage for weekly-priority file writes."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from core.mcp import work_server

WEEK_DATE = "2026-07-13"
TOP_3 = "## 🎯 Top 3 This Week"
PILLARS = {
    "customer": {
        "name": "Customer Growth",
        "description": "Customer outcomes",
        "keywords": ["customer"],
    }
}


def _call_create_priority(**overrides) -> dict:
    arguments = {
        "title": "Publish customer renewal playbook",
        "pillar": "customer",
        "week_date": WEEK_DATE,
        **overrides,
    }
    result = asyncio.run(
        work_server.handle_call_tool("create_weekly_priority", arguments)
    )
    return json.loads(result[0].text)


def _call_get_priorities() -> dict:
    result = asyncio.run(work_server.handle_call_tool("get_week_priorities", {}))
    return json.loads(result[0].text)


def _call_get_goal_status(goal_id: str) -> dict:
    result = asyncio.run(
        work_server.handle_call_tool("get_goal_status", {"goal_id": goal_id})
    )
    return json.loads(result[0].text)


@pytest.fixture
def priority_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "02-Week_Priorities" / "Week_Priorities.md"
    path.parent.mkdir(parents=True)
    goals = tmp_path / "01-Quarter_Goals" / "Quarter_Goals.md"
    tasks = tmp_path / "03-Tasks" / "Tasks.md"
    tasks.parent.mkdir(parents=True)
    tasks.write_text("# Tasks\n", encoding="utf-8")

    monkeypatch.setattr(work_server, "BASE_DIR", tmp_path)
    monkeypatch.setattr(work_server, "get_tasks_file", lambda: tasks)
    monkeypatch.setattr(work_server, "get_week_priorities_file", lambda: path)
    monkeypatch.setattr(work_server, "QUARTER_GOALS_FILE", goals)
    monkeypatch.setattr(work_server, "PILLARS", PILLARS)
    monkeypatch.setattr(
        work_server, "_PILLARS_SIGNATURE", work_server._pillars_file_signature()
    )
    return path


def test_create_weekly_priority_fills_empty_section_without_losing_following_content(
    priority_file: Path,
):
    before = (
        "# Week Priorities\n\n"
        "**Week of:** 2026-07-13\n\n"
        "---\n\n"
        f"{TOP_3}\n\n"
        "## 📋 Supporting Tasks\n\n"
        "- [ ] Preserve this task exactly\n\n"
        "## 📝 Notes\n\n"
        "This text must survive the splice.\n"
    )
    priority_file.write_text(before, encoding="utf-8")

    result = _call_create_priority(success_criteria="Playbook is shared with Sales")

    assert result["success"] is True
    assert result["linked_goal"] is None
    assert priority_file.read_text(encoding="utf-8") == (
        "# Week Priorities\n\n"
        "**Week of:** 2026-07-13\n\n"
        "---\n\n"
        f"{TOP_3}\n\n"
        "1. Publish customer renewal playbook — **Customer Growth** "
        "^week-2026-W29-p1\n"
        "   - Success criteria: Playbook is shared with Sales\n\n\n"
        "## 📋 Supporting Tasks\n\n"
        "- [ ] Preserve this task exactly\n\n"
        "## 📝 Notes\n\n"
        "This text must survive the splice.\n"
    )


def test_create_weekly_priority_writes_explicit_goal_link_without_mangling_headings(
    priority_file: Path,
):
    priority_file.write_text(
        "# Week Priorities\n\n"
        f"{TOP_3}\n\n"
        "## 📊 Review\n\n"
        "Review notes stay here.\n",
        encoding="utf-8",
    )

    result = _call_create_priority(quarterly_goal_id="Q3-2026-goal-2")

    assert result["linked_goal"] == "Q3-2026-goal-2"
    content = priority_file.read_text(encoding="utf-8")
    assert content == (
        "# Week Priorities\n\n"
        f"{TOP_3}\n\n"
        "1. Publish customer renewal playbook — **Customer Growth** "
        "^week-2026-W29-p1\n"
        "   - Quarterly goal: [Q3-2026-goal-2]\n\n\n"
        "## 📊 Review\n\n"
        "Review notes stay here.\n"
    )
    assert content.count(TOP_3) == 1
    assert content.count("## 📊 Review") == 1


def test_created_weekly_priority_reads_back_its_goal_after_success_criteria(
    priority_file: Path,
):
    priority_file.write_text(
        "# Week Priorities\n\n"
        f"{TOP_3}\n\n"
        "## 📊 Review\n",
        encoding="utf-8",
    )

    created = _call_create_priority(
        success_criteria="Playbook is shared with Sales",
        quarterly_goal_id="Q3-2026-goal-2",
    )
    listed = _call_get_priorities()

    assert created["linked_goal"] == "Q3-2026-goal-2"
    assert listed["priorities"][0]["linked_goal_id"] == "Q3-2026-goal-2"
    assert listed["alignment_summary"]["priorities_linked_to_goals"] == 1


@pytest.mark.parametrize("existing_count", [0, 3])
def test_created_goal_link_is_visible_to_goal_status_for_any_priority_number(
    priority_file: Path,
    existing_count: int,
):
    goal_id = "Q3-2026-goal-2"
    goals_file = priority_file.parents[1] / "01-Quarter_Goals" / "Quarter_Goals.md"
    goals_file.parent.mkdir(parents=True, exist_ok=True)
    goals_file.write_text(
        "# Quarter Goals\n\n"
        f"### 1. Publish renewal proof — **Customer Growth** ^{goal_id}\n",
        encoding="utf-8",
    )
    existing = "".join(
        f"{number}. Existing priority {number} — **Customer Growth** "
        f"^week-2026-W29-p{number}\n"
        for number in range(1, existing_count + 1)
    )
    priority_file.write_text(
        "# Week Priorities\n\n"
        f"{TOP_3}\n\n"
        f"{existing}\n"
        "## 📊 Review\n",
        encoding="utf-8",
    )

    created = _call_create_priority(quarterly_goal_id=goal_id)
    listed = _call_get_priorities()
    status = _call_get_goal_status(goal_id)

    created_priority = next(
        priority
        for priority in listed["priorities"]
        if priority["priority_id"] == created["priority_id"]
    )
    assert created_priority["linked_goal_id"] == goal_id
    assert status["linked_priorities_count"] == 1
    assert status["progress_method"] == "automatic"
    assert status["stalled"] is False


@pytest.mark.parametrize("existing_count", [1, 2])
def test_create_weekly_priority_appends_after_existing_priorities_in_number_order(
    priority_file: Path,
    existing_count: int,
):
    existing = "".join(
        f"{number}. Existing priority {number} — **Customer Growth** "
        f"^week-2026-W29-p{number}\n"
        for number in range(1, existing_count + 1)
    )
    priority_file.write_text(
        "# Week Priorities\n\n"
        f"{TOP_3}\n\n"
        f"{existing}\n"
        "## 📊 Review\n\n"
        "Tail sentinel.\n",
        encoding="utf-8",
    )

    result = _call_create_priority()

    assert result["success"] is True
    new_number = existing_count + 1
    assert priority_file.read_text(encoding="utf-8") == (
        "# Week Priorities\n\n"
        f"{TOP_3}\n\n"
        f"{existing}"
        f"{new_number}. Publish customer renewal playbook — **Customer Growth** "
        f"^week-2026-W29-p{new_number}\n\n"
        "## 📊 Review\n\n"
        "Tail sentinel.\n"
    )


def test_create_weekly_priority_numbers_a_fourth_item_and_warns(
    priority_file: Path,
):
    before = (
        "# Week Priorities\n\n"
        f"{TOP_3}\n\n"
        "1. First priority — **Customer Growth** ^week-2026-W29-p1\n"
        "2. Second priority — **Customer Growth** ^week-2026-W29-p2\n"
        "3. Third priority — **Customer Growth** ^week-2026-W29-p3\n\n"
        "## 📊 Review\n\n"
        "Tail sentinel.\n"
    )
    priority_file.write_text(before, encoding="utf-8")

    result = _call_create_priority()

    assert result["success"] is True
    assert result["note"] == (
        "You now have 4 priorities this week — 'Top 3' is meant to keep focus "
        "tight; consider clearing one."
    )
    assert priority_file.read_text(encoding="utf-8") == (
        "# Week Priorities\n\n"
        f"{TOP_3}\n\n"
        "1. First priority — **Customer Growth** ^week-2026-W29-p1\n"
        "2. Second priority — **Customer Growth** ^week-2026-W29-p2\n"
        "3. Third priority — **Customer Growth** ^week-2026-W29-p3\n"
        "4. Publish customer renewal playbook — **Customer Growth** "
        "^week-2026-W29-p4\n\n"
        "## 📊 Review\n\n"
        "Tail sentinel.\n"
    )


def test_create_weekly_priority_starts_a_new_week_and_archives_the_old_file(
    priority_file: Path,
):
    last_week = (
        "# Week Priorities\n\n"
        "**Week of:** 2026-07-06\n\n"
        "---\n\n"
        f"{TOP_3}\n\n"
        "1. First leftover — **Customer Growth** ^week-2026-W28-p1\n"
        "2. Second leftover — **Customer Growth** ^week-2026-W28-p2\n"
        "3. Third leftover — **Customer Growth** ^week-2026-W28-p3\n\n"
        "## 📊 Review\n\n"
        "Last week's review notes.\n"
    )
    priority_file.write_text(last_week, encoding="utf-8")

    result = _call_create_priority()

    assert result["success"] is True
    assert result["priority_id"] == "week-2026-W29-p1"
    assert "note" not in result
    assert result["archived_previous_week"] == "07-Archives/Plans/2026-W28.md"
    assert priority_file.read_text(encoding="utf-8") == (
        "# Week Priorities\n\n"
        "**Week of:** 2026-07-13\n\n"
        "---\n\n"
        f"{TOP_3}\n\n"
        "1. Publish customer renewal playbook — **Customer Growth** "
        "^week-2026-W29-p1\n\n"
    )
    archived = priority_file.parents[1] / "07-Archives" / "Plans" / "2026-W28.md"
    assert archived.read_text(encoding="utf-8") == last_week


def test_new_week_limit_counts_only_the_requested_week(priority_file: Path):
    priority_file.write_text(
        "# Week Priorities\n\n"
        "**Week of:** 2026-07-06\n\n"
        f"{TOP_3}\n\n"
        "1. Leftover one — **Customer Growth** ^week-2026-W28-p1\n"
        "2. Leftover two — **Customer Growth** ^week-2026-W28-p2\n"
        "3. Leftover three — **Customer Growth** ^week-2026-W28-p3\n",
        encoding="utf-8",
    )

    first = _call_create_priority(title="This week one")
    second = _call_create_priority(title="This week two")
    third = _call_create_priority(title="This week three")

    assert "note" not in first
    assert "note" not in second
    assert "note" not in third
    listed = _call_get_priorities()
    assert [item["priority_id"] for item in listed["priorities"]] == [
        "week-2026-W29-p1",
        "week-2026-W29-p2",
        "week-2026-W29-p3",
    ]


def test_trailing_goal_tag_on_priority_line_is_a_goal_link(priority_file: Path):
    goal_id = "Q4-2026-goal-2"
    priority_file.write_text(
        "# Week Priorities\n\n"
        f"{TOP_3}\n\n"
        "1. Close the renewal — **Customer Growth** "
        f"^week-2026-W29-p1 [{goal_id}]\n\n"
        "## 📊 Review\n",
        encoding="utf-8",
    )

    listed = _call_get_priorities()

    assert listed["priorities"][0]["linked_goal_id"] == goal_id
    assert listed["alignment_summary"]["priorities_linked_to_goals"] == 1
    assert listed["alignment_summary"]["priorities_unlinked"] == 0


# Intent for the tests below: a priority typed by hand carries no week ID, and
# adding or migrating priorities beside it used to crash.


@pytest.mark.parametrize(
    "existing",
    [
        "1. Call Acme about renewal — **Customer Growth**\n",
        "1. Ship the pricing page — **Customer Growth** ^week-2026-W29-p1\n"
        "2. Call Acme about renewal\n",
    ],
    ids=["only-unmarked", "marked-then-unmarked"],
)
def test_create_weekly_priority_numbers_after_priorities_without_a_week_id(
    priority_file: Path,
    existing: str,
):
    before = f"# Week Priorities\n\n{TOP_3}\n\n{existing}"
    priority_file.write_text(before, encoding="utf-8")

    _call_create_priority(title="Publish renewal playbook")
    _call_create_priority(title="Agree the launch date")

    content = priority_file.read_text(encoding="utf-8")
    assert content.startswith(before)
    listed = _call_get_priorities()["priorities"]
    numbers = [item["priority_num"] for item in listed]
    assert numbers == list(range(1, existing.count("\n") + 3))
    ids = [item["priority_id"] for item in listed if item["priority_id"]]
    assert len(ids) == len(set(ids)) == existing.count("^") + 2


def test_numbered_notes_do_not_count_as_weekly_priorities(priority_file: Path):
    notes = "## 📝 Notes\n\n1. Ask about parking\n2. Book the room\n3. Order lunch\n"
    priority_file.write_text(
        f"# Week Priorities\n\n{TOP_3}\n\n{notes}", encoding="utf-8"
    )

    result = _call_create_priority()

    assert "note" not in result
    assert priority_file.read_text(encoding="utf-8") == (
        f"# Week Priorities\n\n{TOP_3}\n\n"
        "1. Publish customer renewal playbook — **Customer Growth** "
        "^week-2026-W29-p1\n\n\n"
        f"{notes}"
    )


def test_migrate_weekly_priorities_keeps_the_rest_of_each_line(priority_file: Path):
    done = (
        "1. Ship the pricing page — **Customer Growth** "
        "✅ 2026-07-14 ^week-2026-W29-p1\n"
    )
    head = f"# Week Priorities\n\n**Week of:** {WEEK_DATE}\n\n{TOP_3}\n\n{done}"
    priority_file.write_text(
        f"{head}2. Call Acme — **Customer Growth** [Q3-2026-goal-2]\n",
        encoding="utf-8",
    )

    asyncio.run(work_server.handle_call_tool("migrate_weekly_priorities", {}))

    assert priority_file.read_text(encoding="utf-8") == (
        f"{head}2. Call Acme — **Customer Growth** "
        "^week-2026-W29-p2 [Q3-2026-goal-2]\n"
    )


# Intent for the tests below: the starter week page ships blank lines 1 to 3
# under Top 3, and new priorities used to land below the divider after them.
STARTER_PAGE = (
    Path(__file__).resolve().parents[2]
    / "02-Week_Priorities"
    / "Week_Priorities.md"
)
BLANK_LINES = "1. \n2. \n3. \n"


def test_new_priorities_fill_the_starter_page_blank_lines_in_order(
    priority_file: Path,
):
    starter = STARTER_PAGE.read_text(encoding="utf-8")
    before, after = starter.split(BLANK_LINES)
    priority_file.write_text(starter, encoding="utf-8")

    _call_create_priority(
        title="Ship the pricing page", success_criteria="Live by Friday"
    )
    first = (
        "1. Ship the pricing page — **Customer Growth** ^week-2026-W29-p1\n"
        "   - Success criteria: Live by Friday\n"
    )
    assert priority_file.read_text(encoding="utf-8") == (
        f"{before}{first}2. \n3. \n{after}"
    )

    _call_create_priority(title="Agree the launch date")
    _call_create_priority(title="Publish renewal playbook")
    assert priority_file.read_text(encoding="utf-8") == (
        f"{before}{first}"
        "2. Agree the launch date — **Customer Growth** ^week-2026-W29-p2\n"
        "3. Publish renewal playbook — **Customer Growth** ^week-2026-W29-p3\n"
        f"{after}"
    )


@pytest.mark.parametrize(
    ("top3", "expected"),
    [
        ("1. Call Acme\n2. \n3. \n\n---\n", "1. Call Acme\n2. {new}\n3. \n\n---\n"),
        ("1. \n2. Call Acme\n3. \n\n---\n", "1. {new}\n2. Call Acme\n3. \n\n---\n"),
        ("1. \n2. \n3. \n\n---\n1. Call Acme\n", "1. \n2. {new}\n3. \n\n---\n1. Call Acme\n"),
    ],
    ids=["first-typed", "second-typed", "earlier-one-below-divider"],
)
def test_new_priority_takes_the_first_blank_line_with_a_free_number(
    priority_file: Path,
    top3: str,
    expected: str,
):
    page = f"# Week Priorities\n\n{TOP_3}\n\n{{}}\n## 📝 Notes\n\n1. \n"
    priority_file.write_text(page.format(top3), encoding="utf-8")

    _call_create_priority(title="Agree the launch date")

    new = "Agree the launch date — **Customer Growth** ^week-2026-W29-p1"
    assert priority_file.read_text(encoding="utf-8") == page.format(
        expected.format(new=new)
    )


# Intent for the tests below: once lines 1 to 3 are full, the next priority
# belongs under them, but it used to land below the divider that ends the list.
def test_priorities_after_the_third_stay_above_the_starter_page_divider(
    priority_file: Path,
):
    starter = STARTER_PAGE.read_text(encoding="utf-8")
    before, after = starter.split(BLANK_LINES)
    priority_file.write_text(starter, encoding="utf-8")

    _call_create_priority(title="Ship the pricing page")
    _call_create_priority(title="Agree the launch date")
    _call_create_priority(
        title="Publish renewal playbook", success_criteria="Shared with Sales"
    )
    _call_create_priority(title="Book the customer panel")
    _call_create_priority(title="Draft the renewal email")

    assert priority_file.read_text(encoding="utf-8") == (
        f"{before}"
        "1. Ship the pricing page — **Customer Growth** ^week-2026-W29-p1\n"
        "2. Agree the launch date — **Customer Growth** ^week-2026-W29-p2\n"
        "3. Publish renewal playbook — **Customer Growth** ^week-2026-W29-p3\n"
        "   - Success criteria: Shared with Sales\n"
        "4. Book the customer panel — **Customer Growth** ^week-2026-W29-p4\n"
        "5. Draft the renewal email — **Customer Growth** ^week-2026-W29-p5\n"
        f"{after}"
    )


@pytest.mark.parametrize(
    ("top3", "expected"),
    [
        (
            "1. Call Acme\n2. Hire\n\nMoved from last week.\n\n***\n",
            "1. Call Acme\n2. Hire\n\nMoved from last week.\n\n{new}\n\n***\n",
        ),
        (
            "1. Call Acme\n2. Hire\n\nMoved from last week.\n\n\n***\n",
            "1. Call Acme\n2. Hire\n\nMoved from last week.\n\n{new}\n\n***\n",
        ),
        (
            "Pick three.\n\n---\n\n1. Call Acme\n2. Hire\n\n---\n",
            "Pick three.\n\n---\n\n1. Call Acme\n2. Hire\n{new}\n\n---\n",
        ),
    ],
    ids=[
        "note-under-the-list",
        "note-then-two-blank-lines",
        "divider-above-the-list-too",
    ],
)
def test_new_priority_goes_above_the_divider_that_ends_the_list(
    priority_file: Path,
    top3: str,
    expected: str,
):
    page = f"# Week Priorities\n\n{TOP_3}\n\n{{}}\n## 📝 Notes\n\n---\n"
    priority_file.write_text(page.format(top3), encoding="utf-8")

    _call_create_priority(title="Agree the launch date")

    new = "3. Agree the launch date — **Customer Growth** ^week-2026-W29-p1"
    assert priority_file.read_text(encoding="utf-8") == page.format(
        expected.format(new=new)
    )


# Intent for the tests below: with the numbered lines under Top 3 deleted, the
# first new priority used to land below the divider that ends the section.
def test_first_priority_stays_above_the_divider_once_the_blank_lines_are_deleted(
    priority_file: Path,
):
    starter = STARTER_PAGE.read_text(encoding="utf-8")
    before, after = starter.split(BLANK_LINES)
    priority_file.write_text(f"{before}{after}", encoding="utf-8")

    _call_create_priority(
        title="Ship the pricing page", success_criteria="Live by Friday"
    )
    first = (
        "1. Ship the pricing page — **Customer Growth** ^week-2026-W29-p1\n"
        "   - Success criteria: Live by Friday\n"
    )
    assert priority_file.read_text(encoding="utf-8") == f"{before}{first}{after}"

    _call_create_priority(title="Agree the launch date")
    assert priority_file.read_text(encoding="utf-8") == (
        f"{before}{first}"
        "2. Agree the launch date — **Customer Growth** ^week-2026-W29-p2\n"
        f"{after}"
    )
    listed = _call_get_priorities()["priorities"]
    assert [(item["priority_num"], item["title"]) for item in listed] == [
        (1, "Ship the pricing page"),
        (2, "Agree the launch date"),
    ]


@pytest.mark.parametrize(
    ("top3", "expected"),
    [
        ("Pick three.\n\n---\n", "Pick three.\n\n{new}\n\n---\n"),
        ("---\n", "{new}\n\n---\n"),
        (
            "Pick three.\n\n\n\n***\n\nKeep it short.\n\n---\n",
            "Pick three.\n\n{new}\n\n\n***\n\nKeep it short.\n\n---\n",
        ),
    ],
    ids=["one-blank-line", "only-the-divider", "first-of-two-dividers"],
)
def test_first_priority_goes_above_the_first_divider_when_top3_has_no_list(
    priority_file: Path,
    top3: str,
    expected: str,
):
    page = f"# Week Priorities\n\n---\n\n{TOP_3}\n\n{{}}\n## 📝 Notes\n\n---\n"
    priority_file.write_text(page.format(top3), encoding="utf-8")

    _call_create_priority(title="Agree the launch date")

    new = "1. Agree the launch date — **Customer Growth** ^week-2026-W29-p1"
    assert priority_file.read_text(encoding="utf-8") == page.format(
        expected.format(new=new)
    )
