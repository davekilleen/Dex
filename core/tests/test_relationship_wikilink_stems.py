"""Person relationship links must open First_Last.md, not a spaced name."""

from __future__ import annotations

from pathlib import Path

import yaml

from core.entity_engine import (
    canonical_relationship_target,
    fingerprint_page,
    mutate_relationships,
    relationship_target_from_intent,
    repair_relationship_wikilinks,
    wikilink_from_entity_path,
)
from core.entity_engine.contract import (
    relationship_edge_key,
    render_person_page,
    render_relationships,
)


def _frontmatter(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---", 2)[1])


def test_spaced_and_aliased_wikilinks_become_the_filename_stem() -> None:
    assert canonical_relationship_target("[[Jane Doe]]") == "[[Jane_Doe]]"
    assert canonical_relationship_target("[[Jane_Doe|Jane Doe]]") == "[[Jane_Doe]]"
    assert canonical_relationship_target("[[Jane_Doe]]") == "[[Jane_Doe]]"
    assert canonical_relationship_target("jane@example.com") == "jane@example.com"
    assert canonical_relationship_target("[[Cafe\u0301]]") == "[[Cafe\u0301]]"
    assert relationship_edge_key(
        {"type": "works_at", "target": "[[Cafe\u0301]]"}
    ) == relationship_edge_key({"type": "works_at", "target": "[[Café]]"})
    assert wikilink_from_entity_path(
        "05-Areas/People/External/Jane_Doe.md"
    ) == "[[Jane_Doe]]"
    assert relationship_target_from_intent(
        "[[Jane Doe]]",
        "05-Areas/People/External/Jane_Doe.md",
    ) == "[[Jane_Doe]]"


def test_spaced_and_underscore_targets_share_one_edge_key() -> None:
    spaced = {"type": "related_to", "target": "[[Jane Doe]]"}
    underscored = {"type": "related_to", "target": "[[Jane_Doe]]"}
    aliased = {"type": "related_to", "target": "[[Jane_Doe|Jane Doe]]"}
    assert relationship_edge_key(spaced) == relationship_edge_key(underscored)
    assert relationship_edge_key(aliased) == "related_to::[[jane_doe]]"


def test_mutate_writes_filename_stem_from_target_id(tmp_path: Path) -> None:
    page = tmp_path / "Related.md"
    page.write_text(
        render_person_page("Related Person", emails=["related@example.com"]),
        encoding="utf-8",
    )
    result = mutate_relationships(
        page,
        fingerprint_page(page),
        {
            "kind": "relationship",
            "relationships": [
                {
                    "type": "related_to",
                    "target_id": "05-Areas/People/External/Jane_Doe.md",
                    "target_ref": "[[Jane Doe]]",
                    "source": {
                        "kind": "co-attendance",
                        "id": "meeting-1",
                        "date": "2026-07-23",
                    },
                    "confidence": "suggested",
                }
            ],
        },
    )
    assert result.status == "updated"
    text = page.read_text(encoding="utf-8")
    assert "[[Jane_Doe]]" in text
    assert "[[Jane Doe]]" not in text
    assert _frontmatter(page)["relationships"][0]["target"] == "[[Jane_Doe]]"
    assert "- [[Jane_Doe]] (suggested)" in text


def test_repair_rewrites_existing_spaced_person_links(
    tmp_path: Path, monkeypatch
) -> None:
    people = tmp_path / "05-Areas" / "People" / "External"
    people.mkdir(parents=True)
    page = people / "Related_Person.md"
    page.write_text(
        "---\n"
        "type: person\n"
        "name: Related Person\n"
        "relationships:\n"
        "- type: related_to\n"
        "  target: '[[Jane Doe]]'\n"
        "  status: suggested\n"
        "  source: {kind: co-attendance, id: meeting-1}\n"
        "  date: '2026-07-23'\n"
        "dex_pinned: {}\n"
        "dex_last_written:\n"
        "  relationships:\n"
        "  - type: related_to\n"
        "    target: '[[Jane Doe]]'\n"
        "    status: suggested\n"
        "    source: {kind: co-attendance, id: meeting-1}\n"
        "    date: '2026-07-23'\n"
        "---\n"
        "# Related Person\n\n"
        "## Relationships\n\n"
        "<!-- dex:auto:relationships -->\n"
        "### related_to\n"
        "- [[Jane Doe]] (suggested)\n"
        "<!-- /dex:auto -->\n\n"
        "## Update Log\n\n"
        "<!-- dex:auto:update-log -->\n"
        "- 2026-07-23 — relationship · related_to — [[Jane Doe]]\n"
        "<!-- /dex:auto -->\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("core.entity_engine.write.PEOPLE_DIR", tmp_path / "05-Areas" / "People")
    monkeypatch.setattr("core.entity_engine.write.COMPANIES_DIR", tmp_path / "05-Areas" / "Companies")

    dry = repair_relationship_wikilinks(dry_run=True)
    assert dry["updated"] == 1
    assert "[[Jane Doe]]" in page.read_text(encoding="utf-8")

    result = repair_relationship_wikilinks()
    assert result["updated"] == 1
    text = page.read_text(encoding="utf-8")
    assert "[[Jane_Doe]]" in text
    assert "[[Jane Doe]]" not in text
    second = repair_relationship_wikilinks()
    assert second["updated"] == 0
    assert second["unchanged"] >= 1


def test_render_relationships_emits_filename_stems() -> None:
    rendered = render_relationships(
        [
            {
                "type": "related_to",
                "target": "[[Jane Doe]]",
                "status": "suggested",
                "source": {"kind": "co-attendance", "id": "meeting-1"},
                "date": "2026-07-23",
            }
        ]
    )
    assert "- [[Jane_Doe]] (suggested)" in rendered
    assert "[[Jane Doe]]" not in rendered
