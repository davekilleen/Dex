"""Refreshing a company page lists its people and its meetings correctly.

Source: a bug found on 2026-12-22 by running the meeting sync on made-up data.
Refreshing the company page it created found none of its people, and showed each
meeting with a cut-off file name as its date and ``---`` as its title.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from core.entity_engine import (
    render_company_page,
    render_person_page,
    upsert_frontmatter,
)
from core.mcp import work_server


@pytest.fixture
def vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    companies = tmp_path / "05-Areas" / "Companies"
    people = tmp_path / "05-Areas" / "People"
    meetings = tmp_path / "00-Inbox" / "Meetings"
    for folder in (companies, people / "External", meetings):
        folder.mkdir(parents=True)
    (companies / "Acme_Inc.md").write_text(
        render_company_page("Acme, Inc.", domains=["acme.com"]), encoding="utf-8"
    )
    monkeypatch.setattr(work_server, "BASE_DIR", tmp_path)
    monkeypatch.setattr(work_server, "COMPANIES_DIR", companies)
    monkeypatch.setattr(work_server, "PEOPLE_DIR", people)
    monkeypatch.setattr(work_server, "MEETINGS_DIR", meetings)
    monkeypatch.setattr(work_server, "TASKS_FILE", tmp_path / "Tasks.md")
    return tmp_path


def _add_person(
    vault: Path,
    name: str,
    *,
    company: str | None = None,
    works_at: str | None = None,
    status: str = "suggested",
) -> None:
    page = (
        vault / "05-Areas" / "People" / "External" / f"{name.replace(' ', '_')}.md"
    )
    page.write_text(render_person_page(name, company=company), encoding="utf-8")
    if works_at:
        upsert_frontmatter(
            page,
            {
                "relationships": [
                    {
                        "type": "works_at",
                        "target": f"[[{works_at}]]",
                        "status": status,
                        "source": {"kind": "domain-match", "id": "acme.com"},
                        "date": "2026-06-01",
                    }
                ]
            },
        )


def _table_rows(vault: Path, heading: str, company: str = "Acme_Inc") -> list[str]:
    page = vault / "05-Areas" / "Companies" / f"{company}.md"
    section = page.read_text(encoding="utf-8").split(f"## {heading}\n")[1]
    section = section.split("\n## ")[0]
    return [line for line in section.splitlines() if line.startswith("| ")][1:]


def test_company_refresh_lists_people_whose_pages_say_they_work_there(
    vault: Path,
) -> None:
    _add_person(vault, "Guessed Gail", works_at="Acme_Inc")
    _add_person(vault, "Named Ned", company="Acme, Inc.")
    _add_person(vault, "Both Bea", company="Acme, Inc.", works_at="Acme_Inc")
    _add_person(
        vault, "Confirmed Cy", company="Globex", works_at="Acme_Inc", status="confirmed"
    )
    _add_person(vault, "Moved Mo", company="Globex", works_at="Acme_Inc")
    _add_person(vault, "Elsewhere Eli", works_at="Globex")
    # Meeting sync's company field is informational, not a confirmed link.
    _add_person(vault, "Synced Sol", company="Acme, Inc. (suggested)", works_at="Acme_Inc")
    _add_person(vault, "Dismissed Dee", company="Acme, Inc. (suggested)")

    result = work_server.refresh_company_page("Acme_Inc")

    marked_as_guess = {
        row.split("]")[0].removeprefix("| ["): "(suggested)" in row
        for row in _table_rows(vault, "Key Contacts")
    }
    assert marked_as_guess == {
        "Guessed Gail": True,
        "Named Ned": False,
        "Both Bea": False,
        "Confirmed Cy": False,
        "Synced Sol": True,
    }
    assert result["contacts_found"] == len(marked_as_guess)
    assert work_server.list_companies()[0]["contacts"] == len(marked_as_guess)


def test_company_refresh_shows_each_meetings_own_date_and_title(vault: Path) -> None:
    meetings = vault / "00-Inbox" / "Meetings"
    notes = {
        # As the background sync writes it: dated folder, no date in the file name.
        "2026-06-08/pricing-phase-two.md": (
            "---\ndate: 2026-06-08\ntime: 10:00\ntype: meeting-note\n"
            'title: "Pricing | phase\\two"\n'
            "attendees:\n  - name: Jane Doe\n    email: jane@acme.com\n---\n\n"
            "# Pricing | phase\\two\n\n**Date:** 2026-06-08 10:00\n"
        ),
        "2026-06-05/intro.md": "# Intro call\n\nMet jane@acme.com.\n",
        "2026-06-01 - Kickoff.md": "Kickoff with jane@acme.com.\n",
        "Undated chat.md": "# Undated chat\n\nSpoke to jane@acme.com.\n",
    }
    for name, text in notes.items():
        note = meetings / name
        note.parent.mkdir(exist_ok=True)
        note.write_text(text, encoding="utf-8")

    work_server.refresh_company_page("Acme_Inc")

    date_and_title = [
        row.rsplit(" | [", 1)[0] for row in _table_rows(vault, "Meeting History")
    ]
    assert date_and_title == [
        "| 2026-06-08 | Pricing \\| phase\\two",
        "| 2026-06-05 | Intro call",
        "| 2026-06-01 | Kickoff",
        "| - | Undated chat",
    ]


def test_company_refresh_keeps_similarly_named_businesses_separate(vault: Path) -> None:
    """A shared part of a name is not a company link (refresh bug report)."""
    companies = vault / "05-Areas" / "Companies"
    (companies / "Acme.md").write_text(
        render_company_page("Acme", domains=["acme.example"]), encoding="utf-8"
    )
    (companies / "Acme_Labs.md").write_text(
        render_company_page("Acme Labs", domains=["acme-labs.example"]), encoding="utf-8"
    )
    _add_person(vault, "Rita Lee", company="Acme")
    _add_person(vault, "Sam Patel", company="Acme Labs")
    _add_person(vault, "Ira Park", company="Acme Inc")
    meetings = vault / "00-Inbox" / "Meetings"
    (meetings / "2026-06-01 - Kickoff.md").write_text(
        '---\ncompany: "Acme"\n---\n# Kickoff\n', encoding="utf-8"
    )
    (meetings / "2026-06-02 - Labs launch.md").write_text(
        '---\ncompany: "Acme Labs"\n---\n# Acme Labs launch\n', encoding="utf-8"
    )
    (meetings / "2026-06-03 - Vendor review.md").write_text(
        "# Vendor review\n\nOpen the renewal at not-acme.example.\n", encoding="utf-8"
    )

    work_server.refresh_company_page("Acme")
    work_server.refresh_company_page("Acme_Inc")
    assert [row.split("]", 1)[0] for row in _table_rows(vault, "Key Contacts", "Acme")] == [
        "| [Rita Lee"
    ]
    assert [row.split(" | ")[1] for row in _table_rows(vault, "Meeting History", "Acme")] == [
        "Kickoff"
    ]
    assert [row.split("]", 1)[0] for row in _table_rows(vault, "Key Contacts")] == [
        "| [Ira Park"
    ]


def test_company_refresh_keeps_the_usual_ways_to_write_one_company(vault: Path) -> None:
    """Separating similar companies must not drop a company's own records.

    Source: the ask to check the partial matches people rely on, such as Acme
    and Acme Inc, before removing them. Obsidian mode writes wikilinks.
    """
    companies = vault / "05-Areas" / "Companies"
    for name in ("Northwind", "Northwind Labs", "Northwind Holdings Ltd"):
        (companies / f"{name.replace(' ', '_')}.md").write_text(
            render_company_page(name, domains=[]), encoding="utf-8"
        )
    _add_person(vault, "Legal Lena", company="Northwind, Inc.")
    _add_person(vault, "Linked Leo", company="[[Northwind]]")
    _add_person(vault, "Alias Ana", company="[[05-Areas/Companies/Northwind|NW]]")
    _add_person(vault, "Markdown Mo", company="[NW](05-Areas/Companies/Northwind.md)")
    _add_person(vault, "Labs Lou", company="Northwind Labs")
    _add_person(vault, "Pageless Pia", company="Northwind Foods")
    _add_person(vault, "Holdings Hal", company="Northwind Holdings Ltd")
    meetings = vault / "00-Inbox" / "Meetings"
    for name, text in {
        "2026-06-01 - Kickoff": "# Northwind kickoff\n",
        "2026-06-02 - Scope": "# Scope\n\nAccount: [[Northwind]]\n",
        "2026-06-03 - Renewal": '---\ncompany: "Northwind Ltd"\n---\n# Renewal\n',
        "2026-06-04 - Labs": "# Northwind Labs launch\n",
        "2026-06-05 - Link": "# Link\n\nSee [[Northwind_Labs]]\n",
        "2026-06-06 - Both": "# Northwind Labs joins Northwind\n",
        "2026-06-07 - Other": "# Northwinds and southwinds\n",
    }.items():
        (meetings / f"{name}.md").write_text(text, encoding="utf-8")

    work_server.refresh_company_page("Northwind")

    assert {
        row.split("]", 1)[0].removeprefix("| [")
        for row in _table_rows(vault, "Key Contacts", "Northwind")
    } == {"Legal Lena", "Linked Leo", "Alias Ana", "Markdown Mo"}
    assert [
        row.split(" | ")[1] for row in _table_rows(vault, "Meeting History", "Northwind")
    ] == ["Northwind Labs joins Northwind", "Renewal", "Scope", "Northwind kickoff"]
