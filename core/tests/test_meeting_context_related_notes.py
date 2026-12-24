"""Meeting prep must show the related notes its qmd search returns.

Source: bug fix. Prep read a field the search never sets and looked for folder
names in ``qmd://`` addresses, so every result was thrown away.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from core.mcp import work_server
from core.tests.support.qmd_doctor import ALL_MODELS
from core.utils import qmd_query

# Score, address and snippet printed by qmd 2.9.0 for
# `qmd search "renewal pricing" -n 20 --json` over a 66-note made-up vault,
# first with one collection per folder, then with one for the whole vault.
PER_FOLDER_ROWS = [
    (0.9, "qmd://projects/Renewal_Pricing.md",
     "@@ -1,3 @@ (0 before, 1 after)\n# Renewal pricing project\n\nStatus: renewal pricing model in draft."),
    (0.89, "qmd://meetings_archive/2025-11-02_Old_Renewal.md",
     "@@ -1,3 @@ (0 before, 1 after)\n# Renewal pricing\n\nRenewal pricing discussion archived notes, discount agreed."),
    (0.85, "qmd://priorities/Week_Priorities.md",
     "@@ -2,3 @@ (1 before, 0 after)\n\n- Finish renewal pricing proposal\n"),
    (0.85, "qmd://people/External/Ada_Lovelace.md",
     "@@ -2,3 @@ (1 before, 0 after)\n\nCares about renewal pricing.\n"),
    (0.85, "qmd://resources/Guide.md",
     "@@ -2,3 @@ (1 before, 0 after)\n\nHow renewal pricing works in general.\n"),
    (0.84, "qmd://meetings/2026-12-01/Acme Renewal – Sync.md",
     "@@ -2,3 @@ (1 before, 0 after)\n\nAcme asked for a renewal pricing walkthrough and weekly outage summary.\n"),
]
PER_FOLDER_COLLECTIONS = {
    "meetings": "00-Inbox/Meetings",
    "meetings_archive": "07-Archives/Meetings",
    "projects": "04-Projects",
    "priorities": "02-Week_Priorities",
    "people": "05-Areas/People",
    "resources": "06-Resources",
}
WHOLE_VAULT_ROWS = [
    (score, address.replace(f"qmd://{name}/", f"qmd://notes/{folder}/"), snippet)
    for score, address, snippet in PER_FOLDER_ROWS
    for name, folder in PER_FOLDER_COLLECTIONS.items()
    if address.startswith(f"qmd://{name}/")
]

QMD_STAND_IN = """#!{python}
import json, sys
args = sys.argv[1:]
if args == ["status"]:
    sys.exit(0)
if args == ["doctor"]:
    sys.stdout.buffer.write({models!r}.encode())
    sys.exit(0)
if args[:2] == ["collection", "show"]:
    root = {roots!r}.get(args[2])
    if root is None:
        print("Collection not found: " + args[2], file=sys.stderr)
        sys.exit(1)
    print("Collection: " + args[2])
    print("  Path:     " + root)
    print("  Pattern:  **/*.md")
    sys.exit(0)
limit = int(args[args.index("-n") + 1])
print(json.dumps([
    {{"score": score, "file": address, "snippet": snippet}}
    for score, address, snippet in {rows!r}[:limit]
]))
"""


@pytest.fixture
def prep_with_qmd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("VAULT_PATH", str(vault))
    monkeypatch.setattr(work_server, "BASE_DIR", vault)
    monkeypatch.setattr(work_server, "HAS_QMD", True)

    def prepare(rows: list, collections: dict[str, str]) -> dict:
        binary = tmp_path / "qmd"
        roots = {name: str(vault / folder) for name, folder in collections.items()}
        binary.write_text(
            QMD_STAND_IN.format(
                python=sys.executable, roots=roots, rows=rows, models=ALL_MODELS
            ),
            encoding="utf-8",
        )
        binary.chmod(0o755)
        monkeypatch.setattr(qmd_query, "_qmd_path", str(binary))
        monkeypatch.setattr(qmd_query, "_qmd_available", None)
        monkeypatch.setattr(qmd_query, "_qmd_models_complete", False)
        reply = asyncio.run(
            work_server.handle_call_tool(
                "get_meeting_context",
                {"meeting_title": "Renewal pricing", "attendees": ["Ada Lovelace"]},
            )
        )
        return json.loads(reply[0].text)

    prepare.vault = vault
    return prepare


@pytest.mark.parametrize(
    ("rows", "collections"),
    [
        pytest.param(PER_FOLDER_ROWS, PER_FOLDER_COLLECTIONS, id="one-collection-per-folder"),
        pytest.param(WHOLE_VAULT_ROWS, {"notes": ""}, id="one-collection-for-the-vault"),
    ],
)
def test_meeting_prep_lists_related_notes_and_leaves_out_other_pages(
    prep_with_qmd, rows: list, collections: dict[str, str]
) -> None:
    result = prep_with_qmd(rows, collections)

    assert result["semantic_context"] == [
        {
            "filepath": "04-Projects/Renewal_Pricing.md",
            "snippet": "# Renewal pricing project\n\nStatus: renewal pricing model in draft.",
            "relevance_score": 0.9,
        },
        {
            "filepath": "07-Archives/Meetings/2025-11-02_Old_Renewal.md",
            "snippet": "# Renewal pricing\n\nRenewal pricing discussion archived notes, discount agreed.",
            "relevance_score": 0.89,
        },
        {
            "filepath": "02-Week_Priorities/Week_Priorities.md",
            "snippet": "- Finish renewal pricing proposal",
            "relevance_score": 0.85,
        },
        {
            "filepath": "00-Inbox/Meetings/2026-12-01/Acme Renewal – Sync.md",
            "snippet": "Acme asked for a renewal pricing walkthrough and weekly outage summary.",
            "relevance_score": 0.84,
        },
    ]
    assert "Review 4 related past discussions (semantic match)" in result["prep_suggestions"]


def test_meeting_prep_does_not_present_keyword_matches_as_related(prep_with_qmd) -> None:
    note = prep_with_qmd.vault / "00-Inbox" / "Meetings" / "Office move.md"
    note.parent.mkdir(parents=True)
    note.write_text("# Office move\n\nPricing for the new desks.\n", encoding="utf-8")

    result = prep_with_qmd([], PER_FOLDER_COLLECTIONS)

    assert result["semantic_context"] == []
