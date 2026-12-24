"""Career evidence must count the work a person has really finished.

The goal and task files below are what Dex Desktop's own writers produced:
a Done goal gets a Status line and keeps its old Progress, and a finished task
gets a ticked box and a completion stamp.
"""

from __future__ import annotations

import asyncio
import errno
import json
import os
import sys
from datetime import date
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from core.mcp import career_server
from core.tests.support.qmd_doctor import ALL_MODELS

DESKTOP_GOALS = """# Quarter Goals

## 🎯 This Quarter

### 1. Renew Aurora — **Customers** ^Q4-2026-goal-1
**Status:** Done

**What success looks like:**
Aurora signs for another year.

**Progress:** 0% 🔴

- **Impact level:** high 🔥
- History: 2026-12-18 Done by you
"""

DESKTOP_TASKS = """# Tasks

## P1 - Important (max 5)
- [x] **Cut onboarding time by 40%** ✅ 2026-12-18 14:05 ^task-20261201-004
\t- Pillar: Product | Priority: P1
- [x] **Ship the A/B pricing test** ✅ 2026-12-18 14:05 ^task-20261201-005
- [ ] **Draft the hiring plan** ^task-20261201-006
"""

LADDER = """# Career Ladder

**Current Level:** PM
**Target Level:** Senior PM

## Target Level: Senior PM

### Product Strategy
- Set multi-quarter product direction
"""


@pytest.fixture
def vault(tmp_path: Path, monkeypatch) -> Path:
    for folder in ("01-Quarter_Goals", "03-Tasks", "07-Archives/Tasks", "System",
                   "05-Areas/Career/Evidence"):
        (tmp_path / folder).mkdir(parents=True)
    profile = tmp_path / "System/user-profile.yaml"
    profile.write_text("capabilities:\n  career:\n    enabled: true\n", encoding="utf-8")
    career = tmp_path / "05-Areas/Career"
    monkeypatch.setattr(career_server, "BASE_DIR", tmp_path)
    monkeypatch.setattr(career_server, "CAREER_DIR", career)
    monkeypatch.setattr(career_server, "EVIDENCE_DIR", career / "Evidence")
    monkeypatch.setattr(career_server, "LADDER_FILE", career / "Career_Ladder.md")
    monkeypatch.setattr(career_server, "USER_PROFILE_FILE", profile)
    (tmp_path / "01-Quarter_Goals/Quarter_Goals.md").write_text(DESKTOP_GOALS, encoding="utf-8")
    (tmp_path / "03-Tasks/Tasks.md").write_text(DESKTOP_TASKS, encoding="utf-8")
    return tmp_path


def _call(tool: str, arguments: dict | None = None) -> dict:
    result = asyncio.run(career_server.handle_call_tool(tool, arguments or {}))
    return json.loads(result[0].text)


def _notes(vault: Path) -> list[Path]:
    return sorted((vault / "05-Areas/Career/Evidence").rglob("*.md"))


def _goal_candidates() -> list[dict]:
    found = _call("scan_work_for_evidence")["evidence_candidates"]
    return [c for c in found if c["type"] == "quarterly_goal"]


def _write_goals(vault: Path, text: str, newline: str = "\n") -> None:
    page = vault / "01-Quarter_Goals/Quarter_Goals.md"
    page.write_bytes(text.replace("\n", newline).encode("utf-8"))


def test_scan_finds_the_done_goal_and_finished_tasks(vault):
    payload = _call("scan_work_for_evidence")

    assert [(c["type"], c["title"]) for c in payload["evidence_candidates"]] == [
        ("quarterly_goal", "Renew Aurora"),
        ("task", "Cut onboarding time by 40%"),
        ("task", "Ship the A/B pricing test"),
    ]
    assert payload["candidates_found"] == 3
    assert payload["evidence_candidates"][1]["completed_date"] == "2026-12-18"


def test_an_unrated_done_goal_is_not_hidden_by_the_impact_filter(vault):
    goals = vault / "01-Quarter_Goals/Quarter_Goals.md"
    goals.write_text(DESKTOP_GOALS.replace("- **Impact level:** high 🔥\n", ""), encoding="utf-8")

    payload = _call("scan_work_for_evidence", {"impact_level": "high"})

    assert payload["evidence_candidates"][0]["title"] == "Renew Aurora"


# The page may still say 100% from before milestones set the percentage.
# The bulleted goal below it keeps its own milestones.
@pytest.mark.parametrize(("last_mark", "titles"), [(" ", []), ("x", ["Win Borealis"])])
def test_a_goal_with_open_milestones_is_not_finished_work(vault, last_mark, titles):
    (vault / "01-Quarter_Goals/Quarter_Goals.md").write_text(
        "### 1. Win Borealis — **Customers** ^Q4-2026-goal-1\n\n"
        f"**Key milestones:**\n- [x] Pilot agreed\n- [{last_mark}] Contract signed\n\n"
        "**Progress:** 100% 🟢\n\n"
        "- Ship the pricing pilot · Moving ^Q4-2026-goal-8\n"
        "\t- Key milestones:\n\t\t- [ ] Invite the first cohort\n",
        encoding="utf-8",
    )

    found = _call("scan_work_for_evidence")["evidence_candidates"]

    assert [c["title"] for c in found if c["type"] == "quarterly_goal"] == titles


def test_scan_reads_archived_tasks_once_and_honours_the_dates(vault):
    (vault / "07-Archives/Tasks/Completed_2026-09-01.md").write_text(
        "- [x] **Hire two designers** ✅ 2026-08-28 09:00 ^task-20260801-001\n"
        # Reopened since it was archived: the live row is open.
        "- [x] **Draft the hiring plan** ✅ 2026-12-18 09:00 ^task-20261201-006\n",
        encoding="utf-8",
    )

    everything = _call("scan_work_for_evidence", {"include_goals": False})
    december = _call(
        "scan_work_for_evidence",
        {"include_goals": False, "date_range": "2026-12-01:2026-12-31"},
    )

    assert [c["task_id"] for c in everything["evidence_candidates"]] == [
        "task-20261201-004", "task-20261201-005", "task-20260801-001",
    ]
    assert [c["task_id"] for c in december["evidence_candidates"]] == [
        "task-20261201-004", "task-20261201-005",
    ]


def test_a_long_history_of_finished_tasks_is_paged(vault):
    rows = "".join(
        f"- [x] **Closed ticket {n}** ✅ 2026-11-02 10:00 ^task-20261102-{n:03d}\n"
        for n in range(100, 250)
    )
    (vault / "07-Archives/Tasks/Completed_2026-11-02.md").write_text(rows, encoding="utf-8")

    payload = _call("scan_work_for_evidence")

    assert payload["candidates_found"] == 153
    assert len(payload["evidence_candidates"]) == 100
    assert payload["reply_cap"]["truncated"] is True


def test_a_high_impact_done_goal_counts_toward_delivery(vault):
    (vault / "05-Areas/Career/Career_Ladder.md").write_text(LADDER, encoding="utf-8")

    payload = _call("promotion_readiness_score")

    assert payload["score_breakdown"]["work_delivery"]["high_impact_goals_completed"] == 1


def test_no_promotion_score_before_career_setup(vault):
    payload = _call("promotion_readiness_score")

    assert payload["feature_status"] == "off"
    assert "/career-setup" in payload["user_message"]
    assert "readiness" not in payload and "percentage" not in payload


def test_evidence_from_a_task_carries_its_title_and_date(vault):
    payload = _call(
        "generate_evidence_from_work",
        {"work_id": "task-20261201-005", "work_type": "task"},
    )

    note = Path(payload["file_path"])
    assert note.name == "2026-12-18-Ship_the_A-B_pricing_test.md"
    assert note.read_text(encoding="utf-8").startswith("# Ship the A/B pricing test\n")


@pytest.mark.parametrize(
    "work_id,work_type",
    [
        ("task-20261201-006", "task"),  # still open
        ("task-20261201-999", "task"),  # no such task
        ("week-2026-W50-p1", "weekly_priority"),  # never read by this tool
    ],
)
def test_no_placeholder_note_when_the_work_cannot_be_read(vault, work_id, work_type):
    payload = _call("generate_evidence_from_work", {"work_id": work_id, "work_type": work_type})

    assert payload["success"] is False
    assert _notes(vault) == []


def test_a_note_the_person_already_has_is_left_as_it_is(vault):
    arguments = {"work_id": "task-20261201-004", "work_type": "task"}
    note = Path(_call("generate_evidence_from_work", arguments)["file_path"])
    note.write_text("# My own words\n", encoding="utf-8")

    again = _call("generate_evidence_from_work", arguments)

    assert again["success"] is False
    assert note.read_text(encoding="utf-8") == "# My own words\n"


# Replay qmd 2.0.1 search rows from a disposable vault. A skill name can
# match the ladder itself, and older qmd addresses use lower-case slugs.
_QMD = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if args == ["status"]:
    sys.exit(0)
if args == ["doctor"]:
    sys.stdout.buffer.write(%(models)r.encode())
    sys.exit(0)
if args == ["collection", "show", "notes"]:
    print("  Path:     " + os.environ["VAULT_PATH"])
    sys.exit(0)
rows = {
    "demonstrated Product Strategy": [{
        "score": 0.82,
        "file": "qmd://notes/05-areas/career/evidence/achievements/roadmap-review.md",
        "snippet": "@@ -2,3 @@ (1 before, 0 after)\n\nI demonstrated product strategy by aligning the roadmap to our retention goal.\n",
    }],
    "demonstrated Technical Depth": [{
        "score": 0.74,
        "file": "qmd://notes/05-areas/career/career-ladder.md",
        "snippet": "@@ -13,4 @@ (12 before, 0 after)\n\n### Technical Depth\n- Review a system design\n",
    }],
}
print(json.dumps(rows.get(args[1], []) if args[0] == "query" else []))
'''


@pytest.mark.serial_sensitive
def test_skills_gap_names_the_note_a_semantic_search_matched(vault):
    """Regression: forcing HAS_QMD in-process hid a broken import on script startup."""
    career = vault / "05-Areas/Career"
    (career / "Career_Ladder.md").write_text(
        LADDER + "\n### Technical Depth\n- Review a system design\n\n### Mentoring\n- Help another team member\n",
        encoding="utf-8",
    )
    achievements = career / "Evidence/Achievements"
    achievements.mkdir()
    (achievements / "Roadmap review.md").write_text(
        "# Roadmap review\n\nI demonstrated product strategy by aligning the roadmap to our retention goal.\n",
        encoding="utf-8",
    )
    binary = vault / "qmd"
    binary.write_text(_QMD % {"models": ALL_MODELS}, encoding="utf-8")
    if os.name == "nt":
        (vault / "qmd.cmd").write_text(f'@"{sys.executable}" "{binary}" %*\n', encoding="utf-8")
    else:
        binary.chmod(0o755)
    server = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(career_server.__file__).resolve())],
        cwd=vault,
        env={
            "VAULT_PATH": str(vault),
            "HOME": str(vault),
            "USERPROFILE": str(vault),
            "PATH": os.pathsep.join((str(vault), str(Path(sys.executable).parent), os.defpath)),
        },
    )

    async def analyze():
        async with asyncio.timeout(30), stdio_client(server) as streams, ClientSession(*streams) as session:
            await session.initialize()
            return await session.call_tool("skills_gap_analysis", {})

    reply = asyncio.run(analyze())
    assert not reply.isError, reply.content
    payload = json.loads(reply.content[0].text)

    assert payload["semantic_search_used"] is True
    assert payload["skills_gap"] == ["Technical Depth", "Mentoring"]
    assert payload["actively_developed"] == [
        {"skill": "Product Strategy", "development_count": 1, "sources": ["semantic_detection"]}
    ]
    assert payload["semantic_evidence"]["Product Strategy"] == [{
        "filepath": "qmd://notes/05-areas/career/evidence/achievements/roadmap-review.md",
        "score": 0.82,
        "snippet": "I demonstrated product strategy by aligning the roadmap to our retention goal.",
    }]


def test_a_status_line_outside_the_goal_does_not_finish_it(vault):
    """Only a goal's own lines say whether it is done."""
    (vault / "01-Quarter_Goals/Quarter_Goals.md").write_text(
        "### 1. Visit · Donegal — **Customers** ^Q4-2026-goal-1\n"
        "- **Skills developing:** Travel\n- **Impact level:** high\n\n---\n**Status:** Done\n\n"
        "### 2. Hire a lead — **Team** ^Q4-2026-goal-2\n"
        "- **Skills developing:** Hiring\n- **Impact level:** high\n\n#### Notes\n**Status:** Done\n",
        encoding="utf-8",
    )

    assert [(g["title"], g["status"]) for g in _goal_candidates()] == [
        ("Visit · Donegal", None),
        ("Hire a lead", None),
    ]


def test_vault_files_are_read_as_utf8_on_a_windows_codec(vault, monkeypatch):
    """A locale decoder must not lose completion marks or headings."""
    read_text = Path.read_text
    # Stands in for Windows, where a read without an encoding uses cp1252.
    monkeypatch.setattr(
        Path,
        "read_text",
        lambda self, encoding=None, errors=None: read_text(
            self, encoding=encoding or "cp1252", errors=errors or "replace"
        ),
    )

    found = _call("scan_work_for_evidence")["evidence_candidates"]

    assert [(c["title"], c["completed_date"]) for c in found] == [
        ("Renew Aurora", "2026-12-18"),
        ("Cut onboarding time by 40%", "2026-12-18"),
        ("Ship the A/B pricing test", "2026-12-18"),
    ]


def test_this_quarter_leaves_out_older_work_and_an_unknown_filter_is_refused(vault):
    """A date filter never widens to the whole history."""
    (vault / "03-Tasks/Tasks.md").write_text(
        f"- [x] **New work** ✅ {date.today().isoformat()} 09:00 ^task-20261201-001\n"
        "- [x] **Old work** ✅ 2001-02-03 09:00 ^task-20010203-001\n",
        encoding="utf-8",
    )

    quarter = _call("scan_work_for_evidence", {"include_goals": False, "date_range": "this-quarter"})
    unknown = _call("scan_work_for_evidence", {"date_range": "recently"})
    timeline = _call("timeline_analysis", {"period": "recently"})

    assert [c["title"] for c in quarter["evidence_candidates"]] == ["New work"]
    assert "evidence_candidates" not in unknown and "recently" in unknown["error"]
    assert "recently" in timeline["error"]


def test_a_note_for_undated_work_says_the_date_is_unknown(vault):
    """A finish date is never made up."""
    (vault / "07-Archives/Tasks/Completed_2026-09-01.md").write_text(
        "- [x] **Mentor a new hire** ^task-20260801-002\n", encoding="utf-8"
    )

    payload = _call(
        "generate_evidence_from_work", {"work_id": "task-20260801-002", "work_type": "task"}
    )

    note = Path(payload["file_path"])
    assert note.name == "Undated-Mentor_a_new_hire.md"
    assert "**Date:** Unknown\n" in note.read_text(encoding="utf-8")


def test_a_done_goal_note_carries_the_day_it_was_marked_done(vault):
    """A finish date comes from the work, not from today."""
    payload = _call(
        "generate_evidence_from_work",
        {"work_id": "Q4-2026-goal-1", "work_type": "quarterly_goal"},
    )

    assert Path(payload["file_path"]).name == "2026-12-18-Renew_Aurora.md"


def test_an_unreadable_old_archive_does_not_block_a_live_task(vault):
    """Later archives are not read once the task's own row is found."""
    (vault / "07-Archives/Tasks/Completed_2026-01-01.md").write_bytes(b"\xff\xfe not text")

    payload = _call(
        "generate_evidence_from_work", {"work_id": "task-20261201-005", "work_type": "task"}
    )

    assert payload["success"] is True


def test_a_note_is_never_written_through_a_link(vault, tmp_path_factory):
    """A link must not carry the note elsewhere."""
    achievements = vault / "05-Areas/Career/Evidence/Achievements"
    arguments = {"work_id": "task-20261201-005", "work_type": "task"}
    achievements.mkdir()
    target = vault / "05-Areas/Career/elsewhere.md"
    (achievements / "2026-12-18-Ship_the_A-B_pricing_test.md").symlink_to(target)

    linked_note = _call("generate_evidence_from_work", arguments)

    outside = tmp_path_factory.mktemp("outside")
    (achievements / "2026-12-18-Ship_the_A-B_pricing_test.md").unlink()
    achievements.rmdir()
    achievements.symlink_to(outside, target_is_directory=True)

    linked_folder = _call("generate_evidence_from_work", arguments)

    assert linked_note["success"] is False and not target.exists()
    assert linked_folder["success"] is False and list(outside.iterdir()) == []


@pytest.mark.parametrize("title", ["2026-03-01 rollout", "README"])
def test_an_undated_note_reads_back_whole_and_undated(vault, title):
    """The evidence reader takes dates and skips files by their names."""
    (vault / "07-Archives/Tasks/Completed_2026-09-01.md").write_text(
        f"- [x] **{title}** ^task-20260801-002\n", encoding="utf-8"
    )
    _call("generate_evidence_from_work", {"work_id": "task-20260801-002", "work_type": "task"})

    found = _call("scan_evidence")["evidence_files"]

    assert [(e["title"], e["date"]) for e in found] == [(title, None)]


def test_a_note_that_fails_to_save_leaves_nothing_behind(vault, monkeypatch):
    """A part-written note would count as evidence and block the retry."""
    arguments = {"work_id": "task-20261201-005", "work_type": "task"}

    class FullDisk:
        def __init__(self, descriptor, *args, **kwargs):
            self.descriptor = descriptor

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            os.close(self.descriptor)

        def write(self, data):
            os.write(self.descriptor, data[:10])
            raise OSError(errno.ENOSPC, "No space left on device")

    with monkeypatch.context() as full:
        full.setattr(os, "fdopen", FullDisk)
        failed = _call("generate_evidence_from_work", arguments)

    assert "error" in failed and _notes(vault) == []
    assert _call("generate_evidence_from_work", arguments)["success"] is True


@pytest.mark.parametrize("value", ["recently", "2026-Q10", "last-9-daysago", "last-2-monthsx"])
def test_every_date_filter_refuses_what_it_cannot_read_in_full(vault, value):
    """A half-read filter would report a different period than the one asked for."""
    (vault / "05-Areas/Career/Career_Ladder.md").write_text(LADDER, encoding="utf-8")

    replies = [
        _call("analyze_coverage", {"date_range": value}),
        _call("scan_evidence", {"date_range": value}),
        _call("scan_work_for_evidence", {"date_range": value}),
        _call("timeline_analysis", {"period": value}),
    ]

    assert all(value in reply["error"] for reply in replies)


# Intent: the career tools read bulleted quarter goals that carry a goal ID, as
# the Work tools do. The goal, Success, Status and History lines below are
# spelled the way Dex Desktop writes them under a bulleted goal.
BULLETED_GOALS = (
    "- Open the Lisbon office · Done ^Q4-2026-goal-4\n"
    "\t- Success: Lisbon staff work from the new office.\n"
    "\t- Key milestones:\n"
    "\t\t- [x] Sign the lease\n"
    "\t- History: 2026-12-11 Done by you\n"
    "- Ship the pricing pilot · Moving ^Q4-2026-goal-8\n"
    "\t- Success: Twenty accounts use the pilot.\n"
)
# A goal line with no status word gets its status as a nested line.
BULLETED_GOALS_STATUS_BELOW = (
    "- Open the Lisbon office ^Q4-2026-goal-4\n"
    "\t- Success: Lisbon staff work from the new office.\n"
    "\t- Status: Done\n"
    "\t- History: 2026-12-11 Done by you\n"
    "- Ship the pricing pilot ^Q4-2026-goal-8\n"
    "\t- Success: Twenty accounts use the pilot.\n"
    "\t- Status: Moving\n"
)


@pytest.mark.parametrize(
    ("bulleted", "newline"),
    [
        pytest.param(BULLETED_GOALS, "\n", id="status-on-the-goal-line"),
        pytest.param(
            BULLETED_GOALS_STATUS_BELOW, "\r\n", id="status-below-and-windows-line-endings"
        ),
    ],
)
def test_scan_offers_a_done_bulleted_goal_beside_the_heading_goal(vault, bulleted, newline):
    _write_goals(vault, DESKTOP_GOALS + "\n" + bulleted, newline)

    found = sorted(
        (g["goal_id"], g["title"], g["status"], g["completed_date"]) for g in _goal_candidates()
    )

    assert found == [
        ("Q4-2026-goal-1", "Renew Aurora", "Done", "2026-12-18"),
        ("Q4-2026-goal-4", "Open the Lisbon office", "Done", "2026-12-11"),
    ]


@pytest.mark.parametrize(
    "success_lines",
    [
        pytest.param(
            "\t- Success: Lisbon staff work from the new office.\n", id="desktop-success-line"
        ),
        pytest.param(
            "\t- **What success looks like:**\n\t  Lisbon staff work from the new office.\n",
            id="success-below-its-label",
        ),
    ],
)
def test_a_done_bulleted_goal_becomes_an_evidence_note(vault, success_lines):
    desktop_line = "\t- Success: Lisbon staff work from the new office.\n"
    _write_goals(vault, DESKTOP_GOALS + "\n" + BULLETED_GOALS.replace(desktop_line, success_lines))

    payload = _call(
        "generate_evidence_from_work",
        {"work_id": "Q4-2026-goal-4", "work_type": "quarterly_goal"},
    )

    note = Path(payload["file_path"])
    text = note.read_text(encoding="utf-8")
    assert note.name == "2026-12-11-Open_the_Lisbon_office.md"
    assert "## What I Did\n\nLisbon staff work from the new office.\n\n---" in text
    # A bulleted goal has no pillar to name as the project.
    assert "**Project:** \n" not in text


def test_a_high_impact_done_bulleted_goal_counts_toward_delivery(vault):
    (vault / "05-Areas/Career/Career_Ladder.md").write_text(LADDER, encoding="utf-8")
    rated = BULLETED_GOALS.replace(
        "\t- History: 2026-12-11", "\t- **Impact level:** high\n\t- History: 2026-12-11"
    )
    _write_goals(vault, DESKTOP_GOALS + "\n" + rated)

    payload = _call("promotion_readiness_score")

    assert payload["score_breakdown"]["work_delivery"]["high_impact_goals_completed"] == 2


def test_a_bullet_repeating_a_heading_goals_id_is_not_a_goal(vault):
    """Such a bullet points at that goal, so the lines below it stay where they are."""
    _write_goals(
        vault,
        "### 1. Renew Aurora — **Customers** ^Q4-2026-goal-1\n"
        "**Status:** Done\n\n"
        "- Depends on ^Q4-2026-goal-2\n"
        "- History: 2026-12-18 Done by you\n\n"
        "### 2. Hire a lead — **Team** · Moving ^Q4-2026-goal-2\n",
    )

    assert [(g["goal_id"], g["completed_date"]) for g in _goal_candidates()] == [
        ("Q4-2026-goal-1", "2026-12-18"),
    ]


def test_a_finish_date_under_a_plain_bullet_is_not_the_bulleted_goals_above(vault):
    """Only a goal's own lines say when it was finished."""
    _write_goals(
        vault,
        "- Open the Lisbon office · Done ^Q4-2026-goal-4\n"
        "\t- History: 2026-12-11 Done by you\n"
        "- Tidy the shared drive\n"
        "\t- Status: Done\n"
        "\t- History: 2026-12-18 Done by you\n",
    )

    assert [(g["goal_id"], g["completed_date"]) for g in _goal_candidates()] == [
        ("Q4-2026-goal-4", "2026-12-11"),
    ]


@pytest.mark.parametrize(("last_mark", "ids"), [(" ", []), ("X", ["Q4-2026-goal-8"])])
def test_a_bulleted_goals_nested_milestones_decide_whether_it_is_finished(vault, last_mark, ids):
    _write_goals(
        vault,
        "- Ship the pricing pilot · Moving ^Q4-2026-goal-8\n"
        "\t- Key milestones:\n"
        "\t\t* [x] Invite the first cohort\n"
        f"\t\t* [{last_mark}] Agree the price\n",
    )

    assert [g["goal_id"] for g in _goal_candidates()] == ids


# Intent: under a heading goal a sentence of success text ends at the next list
# item, so the rating, skills, status and finish date below it are still read.
DETAILS_RIGHT_UNDER_SUCCESS = (
    "### 1. Renew Aurora — **Customers** ^Q4-2026-goal-1\n\n"
    "**What success looks like:**\n"
    "Aurora signs for another year.\n"
    "- Agreed with finance in November\n"
    "- **Impact level:** high\n"
    "- **Skills developing:** Negotiation, Forecasting\n"
    "- Status: Done\n"
    "- History: 2026-12-18 Done by you\n"
)


@pytest.mark.parametrize(
    ("marker", "newline"),
    [
        pytest.param("-", "\n", id="dashes"),
        pytest.param("*", "\r\n", id="asterisks-and-windows-line-endings"),
    ],
)
def test_details_right_under_a_heading_goals_success_text_are_read(vault, marker, newline):
    _write_goals(vault, DETAILS_RIGHT_UNDER_SUCCESS.replace("\n- ", f"\n{marker} "), newline)

    found = [
        (g["status"], g["completed_date"], g["impact_level"], g["skills_developed"])
        for g in _goal_candidates()
    ]

    assert found == [("Done", "2026-12-18", "high", ["Negotiation", "Forecasting"])]


def test_a_heading_goals_note_and_score_leave_out_the_list_under_its_success_text(vault):
    (vault / "05-Areas/Career/Career_Ladder.md").write_text(LADDER, encoding="utf-8")
    _write_goals(vault, DETAILS_RIGHT_UNDER_SUCCESS)

    score = _call("promotion_readiness_score")
    payload = _call(
        "generate_evidence_from_work",
        {"work_id": "Q4-2026-goal-1", "work_type": "quarterly_goal"},
    )

    note = Path(payload["file_path"])
    assert score["score_breakdown"]["work_delivery"]["high_impact_goals_completed"] == 1
    assert note.name == "2026-12-18-Renew_Aurora.md"
    assert "## What I Did\n\nAurora signs for another year.\n\n---" in note.read_text(
        encoding="utf-8"
    )


def test_success_text_written_as_a_list_is_kept_up_to_the_goals_own_details(vault):
    """A list right below the label is the success text, not the next detail."""
    _write_goals(
        vault,
        "### 1. Launch the partner portal — **Growth** ^Q4-2026-goal-2\n"
        "**Status:** Done\n\n"
        "**What success looks like:**\n"
        "- Ten partners sign in during the first month.\n"
        "- Requests about partner access fall by half.\n"
        "- **Impact level:** high\n"
        "- History: 2026-12-11 Done by you\n",
    )

    rated = [(g["impact_level"], g["completed_date"]) for g in _goal_candidates()]
    payload = _call(
        "generate_evidence_from_work",
        {"work_id": "Q4-2026-goal-2", "work_type": "quarterly_goal"},
    )

    assert rated == [("high", "2026-12-11")]
    assert (
        "## What I Did\n\n- Ten partners sign in during the first month. "
        "- Requests about partner access fall by half.\n\n---"
    ) in Path(payload["file_path"]).read_text(encoding="utf-8")
