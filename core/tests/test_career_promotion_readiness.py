"""Promotion-readiness score must use real career readers, not dummy points."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from core.mcp import career_server

STRUCTURED_LADDER = """# Career Ladder

**Company:** Acme
**Current Level:** PM
**Target Level:** Senior PM
**Last Updated:** 2026-08-01

---

## Career Framework

Company ladder used by career-setup.

---

## Current Level: PM

**Expectations:**
- Ship assigned features

---

## Target Level: Senior PM

**Requirements for Promotion:**

### Product Strategy
- Set multi-quarter product direction
- Align the roadmap to company outcomes

### Technical Depth
- Lead a system design review
- Debug a production incident

### Stakeholder Leadership
- Influence without authority
- Run an exec review
"""

# The shape career-setup saved in a real run when the person gave their
# expectations as a plain list, with no categories to use as ### headings.
PLAIN_LIST_LADDER = """# Career Ladder

**Company:** Acme
**Current Level:** PM
**Target Level:** Senior PM
**Last Updated:** 2026-12-23

---

## Current Level: PM

**Expectations:** Not provided.

---

## Target Level: Senior PM

**Expectations:**

- Own a product area end to end
- Set a two-quarter roadmap
  - Agree it with sales
- Mentor one product manager

---

## Gap Analysis

**What I am already demonstrating:**
- To be filled during career-coach sessions
"""

PLAIN_LIST_EXPECTATIONS = [
    "Own a product area end to end",
    "Set a two-quarter roadmap",
    "Mentor one product manager",
]

COMPETENCY_HEADINGS = [
    "Product Strategy",
    "Technical Depth",
    "Stakeholder Leadership",
]


def _decode(result) -> dict:
    return json.loads(result[0].text)


def _enable_career_room(tmp_path: Path, monkeypatch) -> Path:
    vault = tmp_path / "vault"
    career_dir = vault / "05-Areas" / "Career"
    evidence_dir = career_dir / "Evidence"
    ladder_file = career_dir / "Career_Ladder.md"
    profile_file = vault / "System" / "user-profile.yaml"
    profile_file.parent.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    profile_file.write_text(
        "capabilities:\n  career:\n    enabled: true\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(career_server, "BASE_DIR", vault)
    monkeypatch.setattr(career_server, "CAREER_DIR", career_dir)
    monkeypatch.setattr(career_server, "EVIDENCE_DIR", evidence_dir)
    monkeypatch.setattr(career_server, "LADDER_FILE", ladder_file)
    monkeypatch.setattr(career_server, "USER_PROFILE_FILE", profile_file)
    return vault


def _write_evidence(path: Path, title: str) -> None:
    path.write_text(
        f"# {title}\n\n**Category:** Achievements\n\nA captured career win.\n",
        encoding="utf-8",
    )


def _write_mapped_evidence(path: Path, title: str, competency: str) -> None:
    path.write_text(
        f"# {title}\n\n"
        "**Category:** Achievements\n\n"
        "## Skills Demonstrated\n"
        f"- {competency}\n\n"
        "## Ladder Alignment\n\n"
        f"**Maps to:** {competency}\n",
        encoding="utf-8",
    )


def _score(arguments: dict | None = None) -> dict:
    return _decode(
        asyncio.run(
            career_server.handle_call_tool(
                "promotion_readiness_score",
                arguments or {"time_in_role_months": 3},
            )
        )
    )


def _skills_gap(arguments: dict | None = None) -> dict:
    return _decode(
        asyncio.run(
            career_server.handle_call_tool(
                "skills_gap_analysis",
                arguments or {"target_level": "Senior PM"},
            )
        )
    )


def _parse_ladder() -> dict:
    return _decode(
        asyncio.run(career_server.handle_call_tool("parse_ladder", {}))
    )


def _required_skill_names(payload: dict) -> list[str]:
    return (
        list(payload.get("skills_gap") or [])
        + [item["skill"] for item in payload.get("actively_developed") or []]
        + [item["skill"] for item in payload.get("stale_skills") or []]
    )


@pytest.mark.parametrize(
    "ladder",
    [
        "# Career Ladder\n",
        "# Career Ladder\n\n**Target Level:** Senior PM\n\n"
        "## Target Level: Senior PM\n\nOwns a product area and mentors others.\n",
    ],
    ids=["empty", "prose-only"],
)
@pytest.mark.parametrize(
    ("ask", "withheld"),
    [
        pytest.param(lambda: _score(), {"score_breakdown", "total_score"}, id="score"),
        pytest.param(lambda: _parse_ladder(), set(), id="parse-ladder"),
        pytest.param(
            lambda: _skills_gap(), {"required_skills_count", "skills_gap"}, id="skills-gap"
        ),
    ],
)
def test_career_tools_say_they_could_not_read_a_ladder_with_no_expectations(
    tmp_path, monkeypatch, ladder, ask, withheld
):
    vault = _enable_career_room(tmp_path, monkeypatch)
    (vault / "05-Areas" / "Career" / "Career_Ladder.md").write_text(
        ladder, encoding="utf-8"
    )

    payload = ask()

    assert payload["success"] is False
    assert payload["feature_status"] == "broken"
    assert "could not read" in payload["user_message"]
    assert not withheld & payload.keys()


def test_promotion_score_does_not_invent_growth_velocity_when_evidence_is_empty(
    tmp_path, monkeypatch
):
    vault = _enable_career_room(tmp_path, monkeypatch)
    (vault / "05-Areas" / "Career" / "Career_Ladder.md").write_text(
        STRUCTURED_LADDER, encoding="utf-8"
    )

    payload = _score()
    velocity = payload["score_breakdown"]["growth_velocity"]

    assert velocity["score"] != 5
    assert velocity["score"] == 0
    assert velocity["max"] == 10


def test_promotion_score_counts_evidence_files_sitting_in_the_evidence_folder(
    tmp_path, monkeypatch
):
    vault = _enable_career_room(tmp_path, monkeypatch)
    evidence_dir = vault / "05-Areas" / "Career" / "Evidence"
    (vault / "05-Areas" / "Career" / "Career_Ladder.md").write_text(
        STRUCTURED_LADDER, encoding="utf-8"
    )
    _write_evidence(evidence_dir / "2026-01-10 - Led API migration.md", "Led API migration")
    _write_evidence(evidence_dir / "2026-03-04 - Ran exec review.md", "Ran exec review")
    _write_evidence(evidence_dir / "2026-06-18 - Closed churn gap.md", "Closed churn gap")
    (evidence_dir / "README.md").write_text("# Career Evidence\n", encoding="utf-8")

    payload = _score()
    coverage = payload["score_breakdown"]["evidence_coverage"]

    assert coverage["evidence_count"] == 3
    assert coverage["score"] == 3


def test_promotion_score_uses_real_coverage_for_a_populated_skills_folder(
    tmp_path, monkeypatch
):
    vault = _enable_career_room(tmp_path, monkeypatch)
    career_dir = vault / "05-Areas" / "Career"
    evidence_dir = career_dir / "Evidence"
    (career_dir / "Career_Ladder.md").write_text(STRUCTURED_LADDER, encoding="utf-8")
    _write_mapped_evidence(
        evidence_dir / "2026-01-10 - Strategy memo.md",
        "Strategy memo",
        "Product Strategy",
    )
    _write_mapped_evidence(
        evidence_dir / "2026-02-11 - Design review.md",
        "Design review",
        "Technical Depth",
    )
    _write_mapped_evidence(
        evidence_dir / "2026-03-12 - Exec review.md",
        "Exec review",
        "Stakeholder Leadership",
    )

    payload = _score()
    skills = payload["score_breakdown"]["skills_coverage"]

    # One matching file per competency is "weak" coverage: 0.3 * 25 = 8.
    # A leftover placeholder would still return 15 here.
    assert skills["score"] != 15
    assert skills["score"] == 8
    assert skills["required_competencies"] == 3
    assert skills["coverage"] == {"weak": 3}


def test_skills_gap_reads_a_career_setup_ladder_with_competency_subheadings(
    tmp_path, monkeypatch
):
    vault = _enable_career_room(tmp_path, monkeypatch)
    ladder = vault / "05-Areas" / "Career" / "Career_Ladder.md"
    ladder.write_text(STRUCTURED_LADDER, encoding="utf-8")

    payload = _skills_gap()

    assert payload["required_skills_count"] == 3
    assert payload["success"] is True
    assert _required_skill_names(payload) == COMPETENCY_HEADINGS


def test_skills_gap_and_parse_ladder_agree_on_heading_names(
    tmp_path, monkeypatch
):
    vault = _enable_career_room(tmp_path, monkeypatch)
    ladder = vault / "05-Areas" / "Career" / "Career_Ladder.md"
    ladder.write_text(STRUCTURED_LADDER, encoding="utf-8")

    gap = _skills_gap()
    parsed = _parse_ladder()

    assert parsed["success"] is True
    assert parsed["target_level"] == "Senior PM"
    assert [item["category"] for item in parsed["competencies"]] == COMPETENCY_HEADINGS
    assert _required_skill_names(gap) == [
        item["category"] for item in parsed["competencies"]
    ]


def test_career_tools_read_a_career_setup_ladder_with_a_plain_list(
    tmp_path, monkeypatch
):
    vault = _enable_career_room(tmp_path, monkeypatch)
    career_dir = vault / "05-Areas" / "Career"
    (career_dir / "Career_Ladder.md").write_text(PLAIN_LIST_LADDER, encoding="utf-8")
    _write_mapped_evidence(
        career_dir / "Evidence" / "2026-11-10 - Roadmap.md",
        "Roadmap",
        "Set a two-quarter roadmap",
    )

    parsed = _parse_ladder()
    skills = _score()["score_breakdown"]["skills_coverage"]

    assert parsed["competencies"] == [
        {
            "category": "Own a product area end to end",
            "target_level_requirements": ["Own a product area end to end"],
        },
        {
            "category": "Set a two-quarter roadmap",
            "target_level_requirements": [
                "Set a two-quarter roadmap",
                "Agree it with sales",
            ],
        },
        {
            "category": "Mentor one product manager",
            "target_level_requirements": ["Mentor one product manager"],
        },
    ]
    assert _required_skill_names(_skills_gap()) == PLAIN_LIST_EXPECTATIONS
    # One of three expectations has one matching note: 0.3 / 3 * 25 = 2.5, rounded to 2.
    assert skills["score"] == 2
    assert skills["coverage"] == {"none": 2, "weak": 1}


@pytest.mark.parametrize(
    "expectations",
    [
        "* Own a product area end to end\n* Set a two-quarter roadmap\n* Mentor one product manager\n",
        "1. Own a product area end to end\n2. Set a two-quarter roadmap\n3) Mentor one product manager\n",
        "  - Own a product area end to end\n  - Set a two-quarter roadmap\n  - Mentor one product manager\n",
    ],
    ids=["stars", "numbers", "indented"],
)
def test_parse_ladder_reads_other_plain_list_styles(tmp_path, monkeypatch, expectations):
    vault = _enable_career_room(tmp_path, monkeypatch)
    (vault / "05-Areas" / "Career" / "Career_Ladder.md").write_text(
        "**Target Level:** Senior PM\n\n## Target Level: Senior PM\n\n"
        f"**Expectations:**\n\n{expectations}\n* * *\n",
        encoding="utf-8",
    )

    parsed = _parse_ladder()

    assert [item["category"] for item in parsed["competencies"]] == PLAIN_LIST_EXPECTATIONS


def test_parse_ladder_keeps_headings_as_the_skills_when_their_bullets_are_stars(
    tmp_path, monkeypatch
):
    vault = _enable_career_room(tmp_path, monkeypatch)
    (vault / "05-Areas" / "Career" / "Career_Ladder.md").write_text(
        STRUCTURED_LADDER.replace("\n- ", "\n* "), encoding="utf-8"
    )

    parsed = _parse_ladder()

    assert [item["category"] for item in parsed["competencies"]] == COMPETENCY_HEADINGS
    assert parsed["competencies"][1]["target_level_requirements"] == [
        "Lead a system design review",
        "Debug a production incident",
    ]
