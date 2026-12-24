"""Behavioral coverage for quarterly-goal reads through the Work MCP."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from core.mcp import work_server


def _get_quarterly_goals() -> dict:
    result = asyncio.run(work_server.handle_call_tool("get_quarterly_goals", {}))
    return json.loads(result[0].text)


def _use_goals_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, goals_text: str
) -> None:
    goals_file = tmp_path / "01-Quarter_Goals/Quarter_Goals.md"
    goals_file.parent.mkdir(parents=True)
    goals_file.write_text(goals_text, encoding="utf-8")
    profile = tmp_path / "System/user-profile.yaml"
    profile.parent.mkdir(parents=True)
    profile.write_text(
        "capabilities:\n  quarter_goals:\n    enabled: true\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(work_server, "QUARTER_GOALS_FILE", goals_file)
    monkeypatch.setattr(work_server, "USER_PROFILE_FILE", profile)


# Headings at every level, every kind of divider, and a labelled list.
# "## " and "---" were the first boundaries; the others still leaked.
TRAILING_SECTION_BOUNDARIES = [
    "## Carried From Last Quarter",
    "## 🔄 Carried From Last Quarter",
    "# Notes",
    "#### Notes",
    "---",
    "----",
    "--------",
    "***",
    "___",
    "- - -",
    "**Carried from last quarter:**",
]


@pytest.mark.parametrize("boundary", TRAILING_SECTION_BOUNDARIES)
def test_get_quarterly_goals_excludes_checklists_after_goal_section(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    boundary: str,
) -> None:
    _use_goals_file(
        tmp_path,
        monkeypatch,
        "# Q4 2026 Goals\n\n"
        "### 1. Make planning trustworthy — **Product** ^Q4-2026-goal-1\n\n"
        "**Key milestones:**\n"
        "- [x] This milestone belongs to the goal\n\n"
        f"{boundary}\n\n"
        "- [ ] This is unrelated carried work\n",
    )

    payload = _get_quarterly_goals()

    assert payload["goals"][0]["milestones"] == [
        {"title": "This milestone belongs to the goal", "completed": True}
    ]


def test_milestone_list_keeps_boxes_around_progress_and_drops_a_later_section(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Progress is part of the goal. A labelled list after it is not."""
    _use_goals_file(
        tmp_path,
        monkeypatch,
        "### 1. First goal — **Product** ^Q4-2026-goal-1\n\n"
        "**Key milestones:**\n"
        "- [x] First milestone\n\n"
        "### 2. Last goal — **Product** ^Q4-2026-goal-2\n\n"
        "- [ ] First milestone of the last goal\n\n"
        "**Progress:** 5%\n\n"
        "- [x] Second milestone still part of the goal\n\n"
        "**important**\n\n"
        "- [ ] Emphasis between milestones is not a new section\n\n"
        "**Carried from last quarter:**\n"
        "- [x] This is unrelated carried work\n\n"
        "# Notes\n"
        "- [ ] Also unrelated\n",
    )

    payload = _get_quarterly_goals()
    goals = payload["goals"]

    assert [goal["title"] for goal in goals] == ["First goal", "Last goal"]
    assert goals[0]["milestones"] == [
        {"title": "First milestone", "completed": True}
    ]
    assert goals[1]["progress"] == 33
    assert goals[1]["milestones"] == [
        {"title": "First milestone of the last goal", "completed": False},
        {"title": "Second milestone still part of the goal", "completed": True},
        {"title": "Emphasis between milestones is not a new section", "completed": False},
    ]


# Intent: goals Dex's desktop app saved as bullets are read by Core with the
# IDs, success lines and milestones on the page, and the page is not rewritten.
BULLETED_GOALS = (
    "---\nquarter: Q4 2026\n---\n"
    "# Q4 2026 Goals\n\n"
    "- Renew Aurora Health · Moving ^Q4-2026-goal-4\n"
    "\t- Success: Renew at or above current contract value.\n"
    "\t- Key milestones:\n"
    "\t\t- [x] Send the renewal offer\n"
    "\t\t- [ ] Sign the renewal\n"
    "- Ship the pricing pilot · Not started ^Q4-2026-goal-8\n"
    "\t- Success: Twenty accounts use the pilot.\n"
    "\t- Key milestones:\n"
    "\t\t- [ ] Invite the first cohort\n"
)
HEADING_GOAL = (
    "### 3. Publish the renewal guide — **Retention** ^Q4-2026-goal-12\n\n"
    "**What success looks like:**\n"
    "The support team can find the guide.\n\n"
    "**Key milestones:**\n"
    "- [ ] Publish the guide\n\n"
    "**Progress:** 5%\n"
)
RENEW = (
    "Q4-2026-goal-4",
    "Renew Aurora Health",
    "Renew at or above current contract value.",
    [("Send the renewal offer", True), ("Sign the renewal", False)],
)
PILOT = (
    "Q4-2026-goal-8",
    "Ship the pricing pilot",
    "Twenty accounts use the pilot.",
    [("Invite the first cohort", False)],
)
GUIDE = (
    "Q4-2026-goal-12",
    "Publish the renewal guide",
    "The support team can find the guide.",
    [("Publish the guide", False)],
)


def _saved_details(goals: list[dict]) -> list[tuple]:
    return [
        (
            goal["goal_id"],
            goal["title"],
            goal["success_criteria"],
            [(box["title"], box["completed"]) for box in goal["milestones"]],
        )
        for goal in goals
    ]


@pytest.mark.parametrize(
    ("goals_text", "expected"),
    [
        pytest.param(BULLETED_GOALS, [RENEW, PILOT], id="bullets-only"),
        pytest.param(
            BULLETED_GOALS + "\n" + HEADING_GOAL, [RENEW, PILOT, GUIDE], id="bullets-first"
        ),
        pytest.param(
            HEADING_GOAL + BULLETED_GOALS.split("Goals\n\n")[1],
            [GUIDE, RENEW, PILOT],
            id="heading-first",
        ),
        pytest.param(
            BULLETED_GOALS.replace("- ", "* ").replace("[x]", "[X]").replace("\n", "\r\n"),
            [RENEW, PILOT],
            id="star-bullets-and-windows-line-endings",
        ),
    ],
)
def test_bulleted_goals_keep_what_is_saved_on_the_page(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    goals_text: str,
    expected: list[tuple],
) -> None:
    _use_goals_file(tmp_path, monkeypatch, "")
    work_server.QUARTER_GOALS_FILE.write_bytes(goals_text.encode("utf-8"))

    payload = json.loads(
        asyncio.run(
            work_server.handle_call_tool("get_quarterly_goals", {"quarter": "Q4 2026"})
        )[0].text
    )

    assert _saved_details(payload["goals"]) == expected
    assert not any(goal["provisional"] for goal in payload["goals"])
    assert work_server.QUARTER_GOALS_FILE.read_bytes() == goals_text.encode("utf-8")


# Intent: a status word between the bolded pillar and the ID, which a person
# may add by hand, does not hide the ID from the Work tools.
STATUS_HEADING = "### 2. Hire a lead — **Team** · Moving ^Q4-2026-goal-2\n"


@pytest.mark.parametrize(
    ("goals_text", "expected"),
    [
        pytest.param(
            STATUS_HEADING, [("Q4-2026-goal-2", "Hire a lead", "Team")], id="status-before-id"
        ),
        pytest.param(
            "### 2. Hire a lead — **Team** · at risk ^FY27-Q2-goal-2\r\n",
            [("FY27-Q2-goal-2", "Hire a lead", "Team")],
            id="lower-case-status-fiscal-id-and-windows-line-ending",
        ),
        pytest.param(
            "### 1. Visit · Done — **Customers** · Not started ^Q4-2026-goal-1\n",
            [("Q4-2026-goal-1", "Visit · Done", "Customers")],
            id="status-word-inside-the-title-stays-in-the-title",
        ),
        pytest.param(
            STATUS_HEADING + "\n- Depends on ^Q4-2026-goal-2\n",
            [("Q4-2026-goal-2", "Hire a lead", "Team")],
            id="bullet-repeating-the-id-is-not-a-second-goal",
        ),
    ],
)
def test_heading_goal_keeps_its_id_after_a_status_word(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    goals_text: str,
    expected: list[tuple],
) -> None:
    _use_goals_file(tmp_path, monkeypatch, "")
    work_server.QUARTER_GOALS_FILE.write_bytes(goals_text.encode("utf-8"))

    payload = json.loads(
        asyncio.run(
            work_server.handle_call_tool("get_quarterly_goals", {"quarter": "Q4 2026"})
        )[0].text
    )

    assert [
        (goal["goal_id"], goal["title"], goal["pillar"]) for goal in payload["goals"]
    ] == expected
    assert work_server.QUARTER_GOALS_FILE.read_bytes() == goals_text.encode("utf-8")


# Intent: under a heading goal, success text written as a list is read whole, and
# a success sentence ends at any list item, as the career tools read them.
@pytest.mark.parametrize(
    ("below_label", "success_text"),
    [
        pytest.param(
            "- Ten partners sign in.\n- Requests fall by half.\n- **Impact level:** high\n",
            "- Ten partners sign in. - Requests fall by half.",
            id="list-up-to-the-rating",
        ),
        pytest.param(
            "1. Ten partners sign in.\n2. Requests fall by half.\n\n**Impact level:** high\n",
            "1. Ten partners sign in. 2. Requests fall by half.",
            id="numbered-list-up-to-a-blank-line",
        ),
        pytest.param(
            "Aurora signs for\nanother year.\n* **Impact level:** high\n",
            "Aurora signs for another year.",
            id="sentence-over-two-lines-up-to-an-asterisk-item",
        ),
        pytest.param(
            "Aurora signs for another year.\n1. Agreed in November\n- **Impact level:** high\n",
            "Aurora signs for another year.",
            id="sentence-up-to-a-numbered-item",
        ),
    ],
)
@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["unix", "windows"])
def test_heading_goal_success_text_is_a_whole_list_or_ends_at_a_list_item(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    below_label: str,
    success_text: str,
    newline: str,
) -> None:
    goals_text = (
        "### 1. Renew Aurora — **Customers** ^Q4-2026-goal-1\n\n"
        "**What success looks like:**\n" + below_label
    ).replace("\n", newline)
    _use_goals_file(tmp_path, monkeypatch, "")
    work_server.QUARTER_GOALS_FILE.write_bytes(goals_text.encode("utf-8"))

    [goal] = _get_quarterly_goals()["goals"]

    assert (goal["success_criteria"], goal["impact_level"]) == (success_text, "high")


def test_milestones_listed_right_under_a_success_list_are_not_success_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_goals_file(
        tmp_path,
        monkeypatch,
        "### 1. Launch the portal — **Growth** ^Q4-2026-goal-1\n\n"
        "**What success looks like:**\n"
        "- Ten partners sign in.\n"
        "- **Key milestones:**\n"
        "  - [x] Open the beta\n",
    )

    [goal] = _get_quarterly_goals()["goals"]

    assert goal["success_criteria"] == "- Ten partners sign in."
    assert goal["milestones"] == [{"title": "Open the beta", "completed": True}]


def test_milestones_decide_progress_for_a_heading_goal_with_a_status_word(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A typed percentage must not replace the count of ticked milestones."""
    goals_text = (
        STATUS_HEADING
        + "\n**Key milestones:**\n- [x] Agree the role\n- [ ] Make an offer\n\n"
        "**Progress:** 50%\n"
    )
    _use_goals_file(tmp_path, monkeypatch, goals_text)

    result = json.loads(
        asyncio.run(
            work_server.handle_call_tool(
                "update_goal_progress", {"goal_id": "Q4-2026-goal-2", "progress_pct": 90}
            )
        )[0].text
    )

    assert result["success"] is False
    assert result["open_milestones"] == ["Make an offer"]
    assert work_server.QUARTER_GOALS_FILE.read_text(encoding="utf-8") == goals_text


def test_bullets_that_only_mention_a_goal_id_are_not_goals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_goals_file(
        tmp_path,
        monkeypatch,
        HEADING_GOAL
        + "- **Career goal:** Lead the renewals team ^Q3-2026-goal-1\n"
        + "- Depends on ^Q4-2026-goal-13\n"
        + "- [ ] Carry over ^Q3-2026-goal-2\n"
        + "- See ^Q3-2026-goal-3 for background\n\n"
        + HEADING_GOAL.replace("goal-12", "goal-13"),
    )

    goals = work_server.parse_quarterly_goals(work_server.QUARTER_GOALS_FILE)

    assert [goal["goal_id"] for goal in goals] == ["Q4-2026-goal-12", "Q4-2026-goal-13"]


def test_bullet_without_an_id_is_still_recovered_beside_saved_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_goals_file(
        tmp_path, monkeypatch, BULLETED_GOALS + "- Open the Lisbon office\n"
    )

    goals = work_server.parse_quarterly_goals(work_server.QUARTER_GOALS_FILE)

    assert [(goal["goal_id"], goal["title"], goal["provisional"]) for goal in goals] == [
        (RENEW[0], RENEW[1], False),
        (PILOT[0], PILOT[1], False),
        ("Q4-2026-goal-9", "Open the Lisbon office", True),
    ]


def test_progress_for_a_bulleted_goal_leaves_the_page_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The next Progress line down the page belongs to a different goal."""
    goals_text = BULLETED_GOALS + "\n" + HEADING_GOAL.replace("- [ ] Publish the guide\n", "")
    _use_goals_file(tmp_path, monkeypatch, goals_text)

    def update(goal_id: str) -> dict:
        result = asyncio.run(
            work_server.handle_call_tool(
                "update_goal_progress", {"goal_id": goal_id, "progress_pct": 80}
            )
        )
        return json.loads(result[0].text)

    assert update("Q4-2026-goal-8")["success"] is False
    assert work_server.QUARTER_GOALS_FILE.read_text(encoding="utf-8") == goals_text

    assert update("Q4-2026-goal-12")["success"] is True
    assert "**Progress:** 80%" in work_server.QUARTER_GOALS_FILE.read_text(encoding="utf-8")
