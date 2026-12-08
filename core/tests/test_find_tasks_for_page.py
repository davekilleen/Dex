"""Related Tasks must match an explicit page link, not a shared word."""

from __future__ import annotations

from core.task_page_refs import (
    page_ref_keys,
    task_explicitly_references_page,
)


def test_short_meeting_name_does_not_match_unrelated_tasks() -> None:
    meeting = "00-Inbox/Meetings/2026-07-11/Dave.md"

    assert not task_explicitly_references_page(
        "- [ ] Call Dave about pricing ^task-20260711-101",
        meeting,
    )
    assert not task_explicitly_references_page(
        "- [ ] Follow up with Dave Smith | "
        "05-Areas/People/External/Dave_Smith.md ^task-20260711-102",
        meeting,
    )
    assert task_explicitly_references_page(
        f"- [ ] Prep for the Dave meeting | {meeting} ^task-20260711-103",
        meeting,
    )
    assert task_explicitly_references_page(
        "- [ ] Review the Dave note [[Dave]] ^task-20260711-104",
        meeting,
    )
    assert task_explicitly_references_page(
        "- [ ] Review the Dave note [[00-Inbox/Meetings/2026-07-11/Dave]] "
        "^task-20260711-106",
        meeting,
    )
    assert task_explicitly_references_page(
        "- [ ] Send the deck ^task-20260711-105",
        meeting,
        source="00-Inbox/Meetings/2026-07-11/Dave.md",
    )


def test_person_page_still_matches_path_and_spaced_wikilink() -> None:
    person = "05-Areas/People/External/Jane_Doe.md"

    assert task_explicitly_references_page(
        f"- [ ] **Prepare renewal evidence for Jane** | {person} "
        "^task-20260711-046",
        person,
    )
    assert task_explicitly_references_page(
        "- [ ] Confirm with [[Jane_Doe]] ^task-20260711-048",
        person,
    )
    assert task_explicitly_references_page(
        "- [ ] Confirm with [[Jane Doe]] ^task-20260711-049",
        person,
    )
    assert not task_explicitly_references_page(
        "- [ ] Mention Jane in the newsletter ^task-20260711-047",
        person,
    )


def test_page_ref_keys_do_not_treat_dave_as_dave_smith() -> None:
    dave = page_ref_keys("00-Inbox/Meetings/Dave.md")
    dave_smith = page_ref_keys("05-Areas/People/External/Dave_Smith.md")
    assert dave & dave_smith == set()
    assert page_ref_keys("[[Dave]]") & dave
    assert page_ref_keys("[[Dave_Smith]]") & dave_smith
    assert not page_ref_keys("[[Dave_Smith]]") & dave
    assert page_ref_keys("[[Jane Doe]]") & page_ref_keys(
        "05-Areas/People/External/Jane_Doe.md"
    )
