"""Career evidence must count the work a person has really finished (DES-3425).

The goal and task files below are what Dex Desktop's own writers produced:
a Done goal gets a Status line and keeps its old Progress, and a finished task
gets a ticked box and a completion stamp.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from core.mcp import career_server
from core.utils import qmd_query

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


def test_skills_gap_names_the_note_a_semantic_search_matched(vault, monkeypatch):
    """A search result says where it was found under "path"; qmd gives a qmd:// address."""
    (vault / "05-Areas/Career/Career_Ladder.md").write_text(LADDER, encoding="utf-8")
    note = "qmd://vault/05-Areas/Career/Evidence/Achievements/2026-12-18 - Roadmap.md"
    # What `qmd query --json` returns, read by Dex's own parser.
    found = qmd_query._parse_qmd_output(json.dumps(
        [{"score": 0.81, "file": note, "snippet": "Set the two-quarter product direction."}]
    ))
    monkeypatch.setattr(career_server, "HAS_QMD", True)
    monkeypatch.setattr(career_server, "is_qmd_available", lambda: True, raising=False)
    monkeypatch.setattr(career_server, "vault_search", lambda **kwargs: found, raising=False)

    payload = _call("skills_gap_analysis")

    assert [hit["filepath"] for hit in payload["semantic_evidence"]["Product Strategy"]] == [note]
