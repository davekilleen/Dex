from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path

import pytest
import yaml

import core.entity_engine.contract as entity_contract
from core import entity_maintenance
from core.entity_engine.contract import render_update_log
from core.utils.entity_pages import (
    parse_entity_page,
    render_company_page,
    render_person_page,
    replace_machine_region,
    replace_machine_region_in_file,
    upsert_frontmatter,
)

FIXTURES = Path(__file__).parent / "fixtures" / "entity_pages"
ROOT = Path(__file__).parents[2]


def test_unmarked_markdown_under_people_is_not_a_person(tmp_path: Path) -> None:
    note = tmp_path / "05-Areas" / "People" / "External" / "Team_Process.md"
    note.parent.mkdir(parents=True)
    note.write_text(
        "# Alex Smith\n\nStandup reminder, not a person record.\n",
        encoding="utf-8",
    )
    parsed = parse_entity_page(note)
    assert parsed["type"] is None
    assert parsed["name"] is None
    assert parsed["declared_non_entity"] is False


def test_pre_frontmatter_template_is_a_person(tmp_path: Path) -> None:
    page = tmp_path / "Alice_Smith.md"
    page.write_text(
        "# Alice Smith\n\n"
        "## Overview\n\n"
        "| Field | Value |\n"
        "|-------|-------|\n"
        "| **Phone** | 555-0100 |\n\n"
        "## Relationship Context\n\n"
        "**Last interaction:** 2026-01-15 — intro call\n\n"
        "## Meeting History\n\n"
        "Earlier notes stay here.\n",
        encoding="utf-8",
    )
    parsed = parse_entity_page(page)
    assert parsed["type"] == "person"
    assert parsed["name"] == "Alice Smith"
    assert parsed["last_interaction"] == "2026-01-15"
    assert "legacy_sections" in parsed["source_formats"] or parsed["last_interaction"]


def test_unreadable_person_page_warning_names_the_page() -> None:
    from core.entity_engine import unreadable_person_page_warning

    warning = unreadable_person_page_warning(
        "Alice Smith",
        "05-Areas/People/External/Alice_Smith.md",
    )
    assert "Alice Smith" in warning
    assert "05-Areas/People/External/Alice_Smith.md" in warning
    assert "unreadable" in warning


def test_skipped_person_page_warning_names_the_page() -> None:
    from core.entity_engine import skipped_person_page_warning

    warning = skipped_person_page_warning(
        "Alice Smith",
        "05-Areas/People/External/Alice_Smith.md",
    )
    assert "Alice Smith" in warning
    assert "05-Areas/People/External/Alice_Smith.md" in warning
    assert "skipped" in warning


@pytest.mark.parametrize(
    ("declared", "expected_location"),
    [
        ("internal", "internal"),
        ("external", "external"),
        ("cpo_network", None),
        ("Internal", "internal"),
    ],
)
def test_location_type_label_is_a_person(
    tmp_path: Path,
    declared: str,
    expected_location: str | None,
) -> None:
    page = tmp_path / "Alice_Smith.md"
    page.write_text(
        f"---\ntype: {declared}\nname: Alice Smith\n---\n"
        "# Alice Smith\n\n## Notes\n\nKept as written.\n",
        encoding="utf-8",
    )
    parsed = parse_entity_page(page)
    assert parsed["type"] == "person"
    assert parsed["name"] == "Alice Smith"
    assert parsed["declared_non_entity"] is False
    assert parsed["location"] == expected_location


def test_note_type_label_is_still_not_a_person(tmp_path: Path) -> None:
    page = tmp_path / "Playbook.md"
    page.write_text(
        "---\ntype: note\nname: Weekly Standup\n---\n# Playbook\n",
        encoding="utf-8",
    )
    parsed = parse_entity_page(page)
    assert parsed["type"] is None
    assert parsed["declared_non_entity"] is True


def test_rewrite_relative_meeting_links_climbs_to_the_vault_from_the_page() -> None:
    """A link that walked up the wrong number of folders reaches the vault.

    Source: the changelog's "Older meeting links open the right note". A
    Markdown reader follows a link from the page's own folder, three folders
    down for a person page, so the right link climbs three.
    """
    from core.entity_engine import rewrite_relative_meeting_links

    text = (
        "- [Roadmap](../../00-Inbox/Meetings/roadmap.md) — 2026-07-10\n"
        "- [Archive](../../../07-Archives/Meetings/old.md) — 2026-06-01\n"
        "- [Current](00-Inbox/Meetings/today.md) — 2026-07-11\n"
    )

    assert rewrite_relative_meeting_links(text, "05-Areas/People/Internal") == (
        "- [Roadmap](../../../00-Inbox/Meetings/roadmap.md) — 2026-07-10\n"
        "- [Archive](../../../07-Archives/Meetings/old.md) — 2026-06-01\n"
        "- [Current](00-Inbox/Meetings/today.md) — 2026-07-11\n"
    )


def test_parse_golden_fixtures() -> None:
    pages = sorted(FIXTURES.glob("[0-9][0-9]-*.md"))
    assert len(pages) >= 10
    for page in pages:
        expected = json.loads(page.with_suffix(".expected.json").read_text(encoding="utf-8"))
        assert parse_entity_page(page) == expected, page.name


def test_parse_touches_only_from_valid_frontmatter(tmp_path: Path) -> None:
    page = tmp_path / "Touched.md"
    touches = [
        {
            "ts": "2026-07-22",
            "type": "meeting",
            "direction": "none",
            "source": {"id": "meeting-1", "title": "Roadmap"},
        }
    ]
    page.write_text(
        "---\n"
        "type: person\n"
        "name: Touched Person\n"
        f"touches: {json.dumps(touches)}\n"
        "last_touched: 2026-07-22\n"
        "---\n"
        "# Touched Person\n",
        encoding="utf-8",
    )
    assert parse_entity_page(page)["touches"] == touches
    assert parse_entity_page(page)["last_touched"] == "2026-07-22"

    unquoted = tmp_path / "Unquoted.md"
    unquoted.write_text(
        "---\n"
        "type: person\n"
        "touches:\n"
        "  - ts: 2026-07-22\n"
        "    type: meeting\n"
        "    source: {id: meeting-1}\n"
        "last_touched: 2026-07-22\n"
        "---\n"
        "# Unquoted\n",
        encoding="utf-8",
    )
    unquoted_parsed = parse_entity_page(unquoted)
    assert unquoted_parsed["touches"][0]["ts"] == "2026-07-22"
    assert unquoted_parsed["last_touched"] == "2026-07-22"

    malformed = tmp_path / "Malformed.md"
    malformed.write_text(
        "---\ntype: person\ntouches: not-a-list\nlast_touched: [bad]\n---\n"
        "# Malformed\n\n**Touches:** legacy must be ignored\n",
        encoding="utf-8",
    )
    assert parse_entity_page(malformed)["touches"] == []
    assert parse_entity_page(malformed)["last_touched"] is None

    quarantined = tmp_path / "Quarantined.md"
    quarantined.write_text(
        "---\ntype: person\ntouches: [broken\n---\n# Quarantined\n",
        encoding="utf-8",
    )
    parsed = parse_entity_page(quarantined)
    assert parsed["quarantined"] is True
    assert parsed["touches"] == []
    assert parsed["last_touched"] is None


def test_relationship_frontmatter_round_trips_and_rejects_unknown_types(
    tmp_path: Path,
) -> None:
    page = tmp_path / "Related.md"
    relationships = [
        {
            "type": "works_at",
            "target": "[[Acme]]",
            "status": "suggested",
            "source": {"kind": "domain-match", "id": "acme.test"},
            "date": "2026-07-23",
        }
    ]
    page.write_text("# Related\n", encoding="utf-8")

    assert upsert_frontmatter(
        page,
        {"relationships": relationships},
    )
    assert parse_entity_page(page)["relationships"] == relationships

    with pytest.raises(ValueError, match="unknown relationship type"):
        upsert_frontmatter(
            page,
            {
                "relationships": [
                    {
                        **relationships[0],
                        "type": "invented_relation",
                    }
                ]
            },
        )


def test_render_relationships_has_stable_golden_bytes() -> None:
    relationships = [
        {
            "type": "related_to",
            "target": "[[Zoe]]",
            "status": "suggested",
            "source": {"kind": "co-attendance", "id": "meeting-2"},
            "date": "2026-07-23",
        },
        {
            "type": "works_at",
            "target": "[[Beta Co]]",
            "status": "confirmed",
            "source": {"kind": "manual", "id": "confirmation-1"},
            "date": "2026-07-22",
        },
        {
            "type": "works_at",
            "target": "[[Acme]]",
            "status": "suggested",
            "source": {"kind": "domain-match", "id": "acme.test"},
            "date": "2026-07-21",
        },
    ]

    expected = (
        "### works_at\n"
        "- [[Acme]] (suggested)\n"
        "- [[Beta_Co]]\n"
        "\n"
        "### related_to\n"
        "- [[Zoe]] (suggested)"
    )
    assert entity_contract.render_relationships(relationships) == expected
    assert entity_contract.render_relationships(reversed(relationships)) == expected


def _relationship(
    target: str,
    *,
    relation_type: str = "works_at",
    status: str = "suggested",
    source_id: str = "acme.test",
) -> dict[str, object]:
    return {
        "type": relation_type,
        "target": target,
        "status": status,
        "source": {"kind": "domain-match", "id": source_id},
        "date": "2026-07-23",
    }


def _write_relationship_page(
    page: Path,
    *,
    current: list[dict[str, object]] | None,
    last_written: list[dict[str, object]] | None,
    dismissed: list[dict[str, str]] | None = None,
    pinned_relationships: bool = False,
) -> None:
    frontmatter: dict[str, object] = {
        "type": "person",
        "name": "Related Person",
        "dex_pinned": {"relationships": "user"} if pinned_relationships else {},
        "dex_last_written": {"type": "person", "name": "Related Person"},
    }
    if current is not None:
        frontmatter["relationships"] = current
    if last_written is not None:
        last = frontmatter["dex_last_written"]
        assert isinstance(last, dict)
        last["relationships"] = last_written
    if dismissed is not None:
        frontmatter["dex_dismissed_relationships"] = dismissed
    page.write_text(
        "---\n"
        f"{yaml.safe_dump(frontmatter, sort_keys=False).rstrip()}\n"
        "---\n"
        "# Related Person\n",
        encoding="utf-8",
    )


def test_confirmed_relationship_survives_while_new_suggestions_append(
    tmp_path: Path,
) -> None:
    page = tmp_path / "Confirmed.md"
    suggested = _relationship("[[Acme]]")
    confirmed = _relationship("[[Acme]]", status="confirmed")
    _write_relationship_page(
        page,
        current=[suggested],
        last_written=[_relationship("[[Acme]]")],
        pinned_relationships=True,
    )

    incoming = [
        _relationship("[[Acme]]", source_id="new-evidence"),
        _relationship("[[Beta]]", source_id="beta.test"),
    ]
    assert upsert_frontmatter(page, {"relationships": incoming})

    frontmatter = yaml.safe_load(page.read_text(encoding="utf-8").split("---", 2)[1])
    assert frontmatter["relationships"] == [
        confirmed,
        _relationship("[[Beta]]", source_id="beta.test"),
    ]
    assert "relationships" not in frontmatter["dex_pinned"]
    assert frontmatter["dex_last_written"]["relationships"] == frontmatter[
        "relationships"
    ]


def test_dismissed_relationship_is_never_resurrected(tmp_path: Path) -> None:
    page = tmp_path / "Dismissed.md"
    dismissed = [{"key": "works_at::[[acme]]", "date": "2026-07-24"}]
    _write_relationship_page(
        page,
        current=[],
        last_written=[],
        dismissed=dismissed,
    )
    original = page.read_bytes()

    assert not upsert_frontmatter(
        page,
        {"relationships": [_relationship("[[Acme]]")]},
    )
    assert page.read_bytes() == original


def test_hand_deleted_relationship_becomes_a_tombstone(tmp_path: Path) -> None:
    page = tmp_path / "HandDeleted.md"
    old = _relationship("[[Acme]]")
    _write_relationship_page(page, current=[], last_written=[old])

    assert upsert_frontmatter(page, {"relationships": [old]})
    frontmatter = yaml.safe_load(page.read_text(encoding="utf-8").split("---", 2)[1])
    assert frontmatter["relationships"] == []
    assert frontmatter["dex_dismissed_relationships"] == [
        {"key": "works_at::[[acme]]", "date": date.today().isoformat()}
    ]


def test_engine_retarget_does_not_tombstone_old_key(tmp_path: Path) -> None:
    page = tmp_path / "Retargeted.md"
    old = _relationship("[[Acme]]")
    new = _relationship("[[Acme_Holdings]]", source_id="acme-holdings.test")
    _write_relationship_page(page, current=[old], last_written=[old])

    updated = entity_contract.merge_frontmatter_text(
        page,
        page.read_text(encoding="utf-8"),
        {"relationships": [new]},
        relationship_removed_keys={"works_at::[[acme]]"},
    )
    assert updated is not None
    frontmatter = yaml.safe_load(updated.split("---", 2)[1])
    assert frontmatter["relationships"] == [new]
    assert "dex_dismissed_relationships" not in frontmatter


def test_user_relabel_tombstones_old_key_and_preserves_new_edge(tmp_path: Path) -> None:
    page = tmp_path / "Relabelled.md"
    old = _relationship("[[Acme]]")
    relabelled = _relationship("[[Acme]]", relation_type="related_to")
    _write_relationship_page(page, current=[relabelled], last_written=[old])

    assert upsert_frontmatter(page, {"relationships": [relabelled]})
    frontmatter = yaml.safe_load(page.read_text(encoding="utf-8").split("---", 2)[1])
    assert frontmatter["relationships"] == [relabelled]
    assert frontmatter["dex_dismissed_relationships"] == [
        {"key": "works_at::[[acme]]", "date": date.today().isoformat()}
    ]


def test_missing_relationship_snapshot_falls_back_to_append_only(
    tmp_path: Path,
) -> None:
    page = tmp_path / "Stale.md"
    old = _relationship("[[Acme]]")
    new = _relationship("[[Beta]]", source_id="beta.test")
    _write_relationship_page(page, current=[old], last_written=None)

    assert upsert_frontmatter(page, {"relationships": [new]})
    frontmatter = yaml.safe_load(page.read_text(encoding="utf-8").split("---", 2)[1])
    assert frontmatter["relationships"] == [old, new]


def test_nfc_and_nfd_targets_share_one_edge_identity(tmp_path: Path) -> None:
    page = tmp_path / "Unicode.md"
    nfd = _relationship("[[Cafe\u0301]]")
    nfc = _relationship("[[Café]]", source_id="nfc")
    _write_relationship_page(page, current=[nfd], last_written=[nfd])

    assert upsert_frontmatter(page, {"relationships": [nfc]})
    frontmatter = yaml.safe_load(page.read_text(encoding="utf-8").split("---", 2)[1])
    assert len(frontmatter["relationships"]) == 1
    assert entity_contract.relationship_edge_key(
        frontmatter["relationships"][0]
    ) == "works_at::[[café]]"


def test_upsert_preserves_unknown_keys_and_is_idempotent(tmp_path: Path) -> None:
    page = tmp_path / "Person.md"
    page.write_text("---\ncustom: keep\nname: Old\n---\n\n# Human body\n", encoding="utf-8")
    page.chmod(0o640)

    assert upsert_frontmatter(
        page,
        {"type": "person", "name": "New", "emails": ["LOUD@EXAMPLE.COM"], "ignored": "no"},
    )
    first = page.read_bytes()
    assert not upsert_frontmatter(
        page,
        {"type": "person", "name": "New", "emails": ["LOUD@EXAMPLE.COM"]},
    )
    assert page.read_bytes() == first
    frontmatter = yaml.safe_load(page.read_text(encoding="utf-8").split("---", 2)[1])
    assert frontmatter["custom"] == "keep"
    assert frontmatter["emails"] == ["loud@example.com"]
    assert "ignored" not in frontmatter
    assert "dex_pinned" not in frontmatter
    assert "dex_last_written" not in frontmatter
    assert page.read_text(encoding="utf-8").endswith("---\n\n# Human body\n")
    assert page.stat().st_mode & 0o777 == 0o640


def test_upsert_owned_fields_and_tombstones_are_byte_identical_across_twins(
    tmp_path: Path,
) -> None:
    original = "---\ncustom: keep\n---\n# Entity\n"
    fields = {
        "emails": ["A@EXAMPLE.COM"],
        "aliases": ["Alias"],
        "domains": ["EXAMPLE.COM"],
        "relationships": [_relationship("[[Beta]]", source_id="beta.test")],
        "dex_dismissed_relationships": [
            {"key": "works_at::[[acme]]", "date": "2026-07-24"}
        ],
    }
    python_page = tmp_path / "python.md"
    javascript_page = tmp_path / "javascript.md"
    python_page.write_text(original, encoding="utf-8")
    javascript_page.write_text(original, encoding="utf-8")

    assert upsert_frontmatter(python_page, fields)
    subprocess.run(
        [
            "node",
            "-e",
            (
                "const { upsertFrontmatter } = require(process.argv[1]);"
                "upsertFrontmatter(process.argv[2], JSON.parse(process.argv[3]));"
            ),
            str(ROOT / ".scripts" / "lib" / "entity-pages.cjs"),
            str(javascript_page),
            json.dumps(fields),
        ],
        cwd=ROOT,
        check=True,
    )

    assert javascript_page.read_bytes() == python_page.read_bytes()
    assert b"dex_dismissed_relationships:" in python_page.read_bytes()


def test_upsert_pins_diverged_field_and_keeps_other_fields_live(tmp_path: Path) -> None:
    page = tmp_path / "Person.md"
    page.write_text(
        "---\n"
        "type: person\n"
        "name: Jane Doe\n"
        "role: User-authored role\n"
        "company: Old Co\n"
        "dex_last_written:\n"
        "  type: person\n"
        "  name: Jane Doe\n"
        "  role: Dex role\n"
        "  company: Old Co\n"
        "---\n"
        "# Jane Doe\n",
        encoding="utf-8",
    )

    fields = {
        "role": "New Dex role",
        "company": "New Co",
        "last_touched": "2026-07-22T12:00:00Z",
        "touches": [{"ts": "2026-07-22T12:00:00Z", "type": "meeting"}],
    }
    assert upsert_frontmatter(page, fields)
    first = page.read_bytes()
    frontmatter = yaml.safe_load(page.read_text(encoding="utf-8").split("---", 2)[1])
    assert frontmatter["role"] == "User-authored role"
    assert frontmatter["dex_pinned"] == {"role": "user"}
    assert frontmatter["dex_last_written"]["role"] == "Dex role"
    assert frontmatter["company"] == "New Co"
    assert frontmatter["dex_last_written"]["company"] == "New Co"
    assert frontmatter["last_touched"] == "2026-07-22T12:00:00Z"
    assert frontmatter["touches"] == [{"ts": "2026-07-22T12:00:00Z", "type": "meeting"}]

    assert not upsert_frontmatter(page, fields)
    assert page.read_bytes() == first


def test_upsert_never_overwrites_explicitly_pinned_field(tmp_path: Path) -> None:
    page = tmp_path / "Person.md"
    page.write_text(
        "---\nrole: Founder\ncompany: Old Co\ndex_pinned: {role: user}\n---\n# Person\n",
        encoding="utf-8",
    )
    assert upsert_frontmatter(page, {"role": "CEO", "company": "New Co"})
    frontmatter = yaml.safe_load(page.read_text(encoding="utf-8").split("---", 2)[1])
    assert frontmatter["role"] == "Founder"
    assert frontmatter["company"] == "New Co"


def test_upsert_preserves_malformed_v2_metadata_without_enabling_ownership(tmp_path: Path) -> None:
    page = tmp_path / "Person.md"
    page.write_text(
        "---\ncompany: Old Co\ndex_pinned: [role]\n---\n# Person\n", encoding="utf-8"
    )
    assert upsert_frontmatter(page, {"company": "New Co"})
    frontmatter = yaml.safe_load(page.read_text(encoding="utf-8").split("---", 2)[1])
    assert frontmatter["company"] == "New Co"
    assert frontmatter["dex_pinned"] == ["role"]
    assert "dex_last_written" not in frontmatter


def test_first_v2_write_conservatively_pins_legacy_facts(tmp_path: Path) -> None:
    page = tmp_path / "Legacy.md"
    page.write_text(
        "# User Name\n\n**Role:** User-authored role\n**Company:** Old Co\n", encoding="utf-8"
    )
    fields = {
        "type": "person",
        "name": "Incoming Name",
        "role": "Incoming role",
        "company": "New Co",
        "last_touched": "2026-07-22T12:00:00Z",
    }
    assert upsert_frontmatter(page, fields)
    frontmatter = yaml.safe_load(page.read_text(encoding="utf-8").split("---", 2)[1])
    assert frontmatter["dex_pinned"] == {
        "role": "user",
        "company": "user",
    }
    assert parse_entity_page(page)["name"] == "Incoming Name"
    assert parse_entity_page(page)["type"] == "person"
    assert parse_entity_page(page)["role"] == "User-authored role"
    assert parse_entity_page(page)["company"] == "Old Co"
    assert frontmatter["last_touched"] == "2026-07-22T12:00:00Z"
    first = page.read_bytes()
    assert not upsert_frontmatter(page, fields)
    assert page.read_bytes() == first


def test_first_v2_write_pins_nonempty_raw_values_before_canonical_validation(
    tmp_path: Path,
) -> None:
    cases = (
        (
            "location",
            "---\nlocation: London\n---\n# Person\n",
            {"location": "external", "last_touched": "2026-07-22T12:00:00Z"},
            "London",
        ),
        (
            "last_interaction",
            "# Person\n\n**Last interaction:** last summer\n",
            {"last_interaction": "2026-07-22", "last_touched": "2026-07-22T12:00:00Z"},
            "**Last interaction:** last summer",
        ),
        (
            "type",
            "# Person\n\n| **type** | colleague |\n",
            {"type": "person", "last_touched": "2026-07-22T12:00:00Z"},
            "| **type** | colleague |",
        ),
    )

    for field, original, fields, raw_value in cases:
        page = tmp_path / f"Legacy-{field}.md"
        page.write_text(original, encoding="utf-8")

        assert upsert_frontmatter(page, fields)
        updated = page.read_text(encoding="utf-8")
        frontmatter = yaml.safe_load(updated.split("---", 2)[1])

        assert frontmatter["dex_pinned"][field] == "user"
        if field == "location":
            assert frontmatter[field] == raw_value
        else:
            assert field not in frontmatter
            assert raw_value in updated


def test_upsert_dry_run_reports_change_without_writing(tmp_path: Path) -> None:
    page = tmp_path / "Person.md"
    page.write_text("# Person\n", encoding="utf-8")
    original = page.read_bytes()
    assert upsert_frontmatter(page, {"type": "person", "name": "Person"}, dry_run=True)
    assert page.read_bytes() == original


def test_upsert_legacy_empty_and_bom_pages_are_safe_and_idempotent(tmp_path: Path) -> None:
    legacy = tmp_path / "Legacy.md"
    legacy_body = "# Legacy\n\n**Role:** Human-authored role\n"
    legacy.write_text(legacy_body, encoding="utf-8")
    assert upsert_frontmatter(legacy, {"type": "person", "name": "Legacy"})
    assert legacy.read_text(encoding="utf-8").endswith(legacy_body)
    legacy_first = legacy.read_bytes()
    assert not upsert_frontmatter(legacy, {"type": "person", "name": "Legacy"})
    assert legacy.read_bytes() == legacy_first

    empty = tmp_path / "Empty.md"
    empty.write_bytes(b"")
    assert upsert_frontmatter(empty, {"type": "person", "name": "Empty"})
    empty_first = empty.read_bytes()
    assert not upsert_frontmatter(empty, {"type": "person", "name": "Empty"})
    assert empty.read_bytes() == empty_first

    bom = tmp_path / "Bom.md"
    bom.write_bytes(b"\xef\xbb\xbf---\nname: Old\n---\n# Old\n")
    assert upsert_frontmatter(bom, {"type": "person", "name": "New"})
    assert bom.read_bytes().startswith(b"\xef\xbb\xbf")
    bom_first = bom.read_bytes()
    assert not upsert_frontmatter(bom, {"type": "person", "name": "New"})
    assert bom.read_bytes() == bom_first


def test_existing_python_consumers_delegate_to_shared_contract(tmp_path: Path) -> None:
    import core.entity_engine as entity_engine
    import core.utils.entity_pages as entity_pages_shim
    from core.mcp.work_server import parse_person_page
    from core.utils.page_generators import generate_person_page

    assert entity_pages_shim.mutate_page is entity_engine.mutate_page
    assert entity_pages_shim.render_person_page is entity_engine.render_person_page

    legacy = tmp_path / "Legacy_Person.md"
    legacy.write_text(
        "# Legacy Person\n\n| **Company** | Acme |\n| **Role** | Lead |\n"
        "| **Email** | LEAD@EXAMPLE.COM |\n**Last interaction:** 2026-07-03\n",
        encoding="utf-8",
    )
    assert parse_person_page(legacy) == {
        "name": "Legacy Person",
        "filepath": str(legacy),
        "company": "Acme",
        "company_page": None,
        "role": "Lead",
        "email": "lead@example.com",
        "last_interaction": "2026-07-03",
        "i_owe_date": None,
        "waiting_on_date": None,
        "next_action_date": None,
    }
    assert generate_person_page(
        "Legacy_Person", role="Lead", company="Acme", email="LEAD@EXAMPLE.COM", notes="Known."
    ) == render_person_page(
        "Legacy Person", role="Lead", company="Acme", emails=["LEAD@EXAMPLE.COM"], notes="Known."
    )


def test_quarantined_page_refuses_upsert(tmp_path: Path) -> None:
    page = tmp_path / "Broken.md"
    original = "---\nname: [broken\n---\n# Broken\n**Company:** Legacy\n"
    page.write_text(original, encoding="utf-8")
    assert parse_entity_page(page)["quarantined"] is True
    assert upsert_frontmatter(page, {"type": "person"}) is False
    assert page.read_text(encoding="utf-8") == original


def test_render_golden_parity() -> None:
    person_input = json.loads((FIXTURES / "render-person.input.json").read_text(encoding="utf-8"))
    company_input = json.loads((FIXTURES / "render-company.input.json").read_text(encoding="utf-8"))
    assert render_person_page(**person_input) == (FIXTURES / "render-person.expected.md").read_text(
        encoding="utf-8"
    )
    assert render_company_page(**company_input) == (FIXTURES / "render-company.expected.md").read_text(
        encoding="utf-8"
    )
    person = render_person_page(**person_input)
    company = render_company_page(**company_input)
    assert person.index("## Relationships") < person.index("## Update Log")
    assert company.index("## Relationships") < company.index("## Update Log")


def test_render_update_log_is_byte_identical_across_twins() -> None:
    touches = [
        {
            "ts": "2026-07-22T10:00:00Z",
            "type": "meeting",
            "direction": "none",
            "source": {"id": "meeting-2", "title": "Roadmap"},
        },
        {
            "ts": "2026-07-23T11:00:00Z",
            "type": "mention",
            "source": {"id": "meeting-3", "title": "Launch review"},
            "nature": "Asked for a follow-up.",
        },
        {
            "ts": "2026-07-24T12:00:00Z",
            "type": "meeting",
            "direction": "out",
            "source": {"id": "meeting-4", "title": "Planning"},
            "nature": "Shared the launch plan.",
        },
        {
            "ts": "2026-07-25T13:00:00Z",
            "type": "meeting",
            "direction": "none",
            "source": {
                "id": " meeting  5 ",
                "title": " Product\n review ",
            },
            "nature": " Agreed\n  next steps. ",
        },
    ]
    relationship_provenance = [
        {
            "recorded_at": "2026-07-21T09:00:00Z",
            "type": "reports_to",
            "target": "05-Areas/People/Internal/Alex.md",
            "source": {"id": "meeting-1", "title": "Weekly 1:1"},
        }
    ]
    creation_metadata = {
        "created_at": "2026-07-20T08:00:00Z",
        "source": {"id": "ritual", "title": "Ritual Intelligence"},
    }

    def render_js(
        touch_values: list[dict[str, object]],
        creation: dict[str, object] | None,
        relationships: list[dict[str, object]] | None = relationship_provenance,
    ) -> str:
        completed = subprocess.run(
            [
                "node",
                "-e",
                (
                    "const { renderUpdateLog } = require(process.argv[1]);"
                    "process.stdout.write(renderUpdateLog(JSON.parse(process.argv[2])));"
                ),
                str(ROOT / ".scripts" / "lib" / "entity-pages.cjs"),
                json.dumps(
                        {
                            "touches": touch_values,
                            "relationshipProvenance": relationships,
                        "creationMetadata": creation,
                    }
                ),
            ],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        return completed.stdout

    expected = render_update_log(
        touches=touches,
        relationship_provenance=relationship_provenance,
        creation_metadata=creation_metadata,
    )
    assert render_js(touches, creation_metadata) == expected
    assert render_js(list(reversed(touches)), creation_metadata) == expected

    touches_only = render_update_log(touches=touches)
    assert render_js(touches, None, []) == touches_only


def test_replace_machine_region_and_atomic_file_write(tmp_path: Path) -> None:
    original = "Before\n<!-- dex:auto:items -->\nold\n<!-- /dex:auto -->\nAfter\n"
    expected = "Before\n<!-- dex:auto:items -->\nnew\nvalue\n<!-- /dex:auto -->\nAfter\n"
    assert replace_machine_region(original, "items", "new\nvalue\n") == expected

    page = tmp_path / "page.md"
    page.write_text(original, encoding="utf-8")
    assert replace_machine_region_in_file(page, "items", "new\nvalue")
    assert page.read_text(encoding="utf-8") == expected
    assert not list(tmp_path.glob("*.tmp"))
    assert not list(tmp_path.glob(".*.tmp"))


def test_compatibility_writers_raise_when_page_is_missing(tmp_path: Path) -> None:
    missing = tmp_path / "missing.md"

    with pytest.raises(FileNotFoundError):
        upsert_frontmatter(missing, {"type": "person"})
    with pytest.raises(FileNotFoundError):
        replace_machine_region_in_file(missing, "items", "new")


def test_upsert_atomic_write_leaves_no_temp_files(tmp_path: Path) -> None:
    page = tmp_path / "page.md"
    page.write_text("# Page\n", encoding="utf-8")
    assert upsert_frontmatter(page, {"type": "person", "name": "Page", "emails": []})
    assert not list(tmp_path.glob("*.tmp"))
    assert not list(tmp_path.glob(".*.tmp"))


def test_normalize_walks_tmp_vault_and_reports_counts(tmp_path: Path, monkeypatch) -> None:
    people = tmp_path / "people"
    companies = tmp_path / "companies"
    people.mkdir()
    companies.mkdir()
    (people / "README.md").write_text("# Docs\n", encoding="utf-8")
    (people / "Team_Process.md").write_text(
        "# Team Process\n\nStandup reminder, not a person record.\n",
        encoding="utf-8",
    )
    (people / "Legacy_Person.md").write_text(
        "# Legacy Person\n\n**Email:** PERSON@EXAMPLE.COM\n", encoding="utf-8"
    )
    (people / "Broken.md").write_text("---\nname: [broken\n---\n# Broken\n", encoding="utf-8")
    (companies / "Legacy_Co.md").write_text(
        "# Legacy Co\n\n**Website:** https://legacy.example\n", encoding="utf-8"
    )
    monkeypatch.setattr(entity_maintenance, "PEOPLE_DIR", people)
    monkeypatch.setattr(entity_maintenance, "COMPANIES_DIR", companies)

    dry_run = entity_maintenance.normalize(dry_run=True)
    assert dry_run == {"scanned": 3, "updated": 2, "unchanged": 0, "quarantined": 1, "skipped": 2}
    assert not (people / "Legacy_Person.md").read_text(encoding="utf-8").startswith("---")
    assert not (people / "Team_Process.md").read_text(encoding="utf-8").startswith("---")

    result = entity_maintenance.normalize()
    assert result == {"scanned": 3, "updated": 2, "unchanged": 0, "quarantined": 1, "skipped": 2}
    assert parse_entity_page(people / "Legacy_Person.md")["emails"] == ["person@example.com"]
    assert parse_entity_page(companies / "Legacy_Co.md")["type"] == "company"
    assert not (people / "Team_Process.md").read_text(encoding="utf-8").startswith("---")
    second = entity_maintenance.normalize()
    assert second["updated"] == 0
    assert second["unchanged"] == 2
    assert second["skipped"] == 2
