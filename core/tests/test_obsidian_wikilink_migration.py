"""Command-level coverage for the Obsidian wiki-link migration."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from core.entity_engine.contract import _FIELD_LABELS, parse_entity_page
from core.mcp.work_server import parse_tasks_file

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _git(vault: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=Dex Test", "-c", "user.email=test@example.com", *args],
        cwd=vault,
        check=True,
        capture_output=True,
        text=True,
    )


def _commit_vault(vault: Path) -> None:
    _git(vault, "init", "-q")
    _git(vault, "config", "user.name", "Dex Test")
    _git(vault, "config", "user.email", "test@example.com")
    _git(vault, "add", "-A")
    _git(vault, "commit", "-q", "-m", "vault before migration")


def _migrate(vault: Path, *args: str, enter: bool = False) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git")
    assert git is not None
    if os.name == "nt":
        path = Path(git).parent
    else:
        path = vault.parent / "bin"
        path.mkdir(exist_ok=True)
        if not (path / "git").exists():
            (path / "git").symlink_to(git)
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))
    }
    env.update(PATH=str(path), VAULT_PATH=str(vault), PYTHONPATH=str(REPO_ROOT))
    return subprocess.run(
        [sys.executable, "-m", "core.obsidian.migrate_to_wikilinks", *args],
        cwd=vault,
        env=env,
        **({"input": "\n"} if enter else {"stdin": subprocess.DEVNULL}),
        capture_output=True,
        text=True,
        timeout=10,
    )


def test_fresh_vault_migration_only_rewrites_user_content(tmp_path: Path) -> None:
    """The Obsidian setup must leave release-owned pages and folder placeholders alone."""
    vault = tmp_path / "vault"
    product_files = {
        "CLAUDE.md": "Read `.claude/skills/README.md`, README, and ^task-20260128-010.\n",
        ".claude/skills/README.md": "This README is product documentation.\n",
        "docs/Dex_Technical_Guide.md": "Example: `^task-20260128-011`.\n",
    }
    placeholders = (
        "04-Projects/README.md",
        "05-Areas/People/README.md",
        "05-Areas/Companies/README.md",
    )
    for relative, content in product_files.items():
        _write(vault / relative, content)
    for relative in placeholders:
        _write(vault / relative, "Placeholder README only.\n")
    tasks = vault / "03-Tasks/Tasks.md"
    _write(
        tasks,
        "Keep README plain and `^task-20260128-001` literal.\n"
        "Ask Rita_Lee for a review.\n",
    )

    _write(vault / "05-Areas/People/External/Rita_Lee.md", "# Rita Lee\n")
    _commit_vault(vault)
    head_before = _git(vault, "rev-parse", "HEAD").stdout.strip()

    result = _migrate(vault, "--yes")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Found 1 people" in result.stdout
    assert "Found 0 projects" in result.stdout
    assert "Found 0 companies" in result.stdout
    assert "git reset --hard HEAD~1" not in result.stdout
    assert head_before in result.stdout
    assert _git(vault, "rev-parse", "HEAD").stdout.strip() == head_before
    for relative, content in product_files.items():
        assert (vault / relative).read_text(encoding="utf-8") == content
    assert tasks.read_text(encoding="utf-8") == (
        "Keep README plain and `^task-20260128-001` literal.\n"
        "Ask [[Rita_Lee]] for a review.\n"
    )


def test_links_already_in_a_vault_open_the_same_note_after_migration(tmp_path: Path) -> None:
    """Turning on Obsidian mode links plain names and leaves every existing link as written."""
    vault = tmp_path / "vault"
    for page in (
        "05-Areas/People/External/Rita_Lee.md",
        "05-Areas/People/External/Omar_Diaz.md",
        "05-Areas/Companies/Acme.md",
        "04-Projects/Annual_Pricing.md",
    ):
        _write(vault / page, "A page.\n")
    people = "../05-Areas/People/External"
    links = f"""\
| [Rita Lee]({people}/Rita_Lee.md) | [Pricing](../04-Projects/Annual_Pricing.md) |
| [Rita_Lee at Acme]({people}/Rita_Lee.md#Notes) | ![Acme](../05-Areas/Companies/Acme.md) |
| [2026-12-12]({vault}/00-Inbox/Meetings/2026-12-12 - Acme pricing.md) |
- [Send the quote](03-Tasks/Tasks.md#^task-20261201-001)
- [Omar (Acme)](<{people}/Omar_Diaz.md> "Omar_Diaz (he") sent [slides](../05-Areas/Companies/Acme/deck_(v2).md)
- [1][Rita]({people}/Rita_Lee.md) and [`Rita_Lee`]({people}/Rita_Lee.md)
- [a [[nested]] pair]({people}/Rita_Lee.md) and [words that
  wrap for Rita_Lee]({people}/Rita_Lee.md)
- [Rita Lee][rl], [Omar_Diaz][], [Acme]
- [[05-Areas/People/External/Rita_Lee|Rita Lee]] and https://example.com/Acme

[rl]: {people}/Rita_Lee.md
[Omar_Diaz]: <{people}/Omar_Diaz.md>
[acme]: ../05-Areas/Companies/Acme.md "The page"
"""
    note = vault / "00-Inbox/Wins.md"
    _write(note, f"Rita_Lee and Omar_Diaz met Acme.\n\n{links}\nRita_Lee[her page]({people}/Rita_Lee.md)\n")
    _commit_vault(vault)

    result = _migrate(vault, "--yes")
    assert result.returncode == 0, result.stdout + result.stderr

    migrated = note.read_text(encoding="utf-8")
    assert migrated == (
        f"[[Rita_Lee]] and [[Omar_Diaz]] met [[Acme]].\n\n{links}\n"
        f"[[Rita_Lee]][her page]({people}/Rita_Lee.md)\n"
    )

    result = _migrate(vault, "--yes")
    assert result.returncode == 0, result.stdout + result.stderr
    assert note.read_text(encoding="utf-8") == migrated


def test_migration_keeps_task_codes_titles_and_written_paths(tmp_path: Path) -> None:
    """DES-3891: task titles and written-out page paths survive migration as written."""
    vault = tmp_path / "vault"
    paths = (
        "05-Areas/People/External/Rita_Lee.md",
        "05-Areas/Companies/Aurora_Health.md",
        "05-Areas/Companies/Aurora Health.md",
        "04-Projects/Rita_Lee/Annual Pricing.md",
    )
    for page in paths:
        _write(vault / page, "# Page\n")
    tasks = vault / "03-Tasks/Tasks.md"
    task_text = (
        "# Tasks\n\n- [ ] Read concept ^task-20261201-001\n"
        "- [ ] Review 05-Areas/Companies/Aurora_Health.md ^task-20261201-1000\n"
        "- [ ] Ask Rita_Lee for a review ^task-20261201-1001\n"
    )
    _write(tasks, task_text)
    note = vault / "00-Inbox/Handoff.md"
    written_paths = (
        f"{paths[0]}, ./{paths[1]}#Notes, ../{paths[2]}, and {paths[3]}.\n"
        "Also see 05-Areas\\Companies\\Aurora_Health.md and Aurora_Health.md.\n"
        "The earlier concept was ^task-20261201-001.\n"
    )
    _write(note, "Ask Rita_Lee about Aurora_Health.\n" + written_paths)
    _commit_vault(vault)
    titles = [
        "Read concept",
        "Review 05-Areas/Companies/Aurora_Health.md",
        "Ask Rita_Lee for a review",
    ]
    assert [task["title"] for task in parse_tasks_file(tasks)] == titles

    _migrate(vault, "--yes", enter=True)

    assert [task["title"] for task in parse_tasks_file(tasks)] == titles
    assert tasks.read_text(encoding="utf-8") == task_text
    assert note.read_text(encoding="utf-8") == (
        "Ask [[Rita_Lee]] about [[Aurora_Health]].\n" + written_paths
    )


def test_migration_requires_consent_before_changing_a_vault(tmp_path: Path) -> None:
    """DES-3891: a chat without consent must stop cleanly before backup or conversion."""
    vault = tmp_path / "vault"
    _write(vault / "05-Areas/Companies/Aurora_Health.md", "# Aurora Health\n")
    _commit_vault(vault)
    note = vault / "00-Inbox/Handoff.md"
    _write(note, "Ask Aurora_Health for an update.\n")
    head = _git(vault, "rev-parse", "HEAD").stdout

    result = _migrate(vault)
    assert result.returncode != 0
    assert "Migration stopped: confirmation required" in result.stdout
    assert not result.stderr
    assert _git(vault, "rev-parse", "HEAD").stdout == head
    assert _git(vault, "status", "--porcelain").stdout == "?? 00-Inbox/\n"
    assert note.read_text(encoding="utf-8") == "Ask Aurora_Health for an update.\n"


def test_confirmed_migration_finishes_without_keyboard_or_mac_tools(tmp_path: Path) -> None:
    """DES-3891: chat consent is sufficient, even without Mac notifications."""
    vault = tmp_path / "vault"
    _write(vault / "05-Areas/Companies/Aurora_Health.md", "# Aurora Health\n")
    _commit_vault(vault)
    note = vault / "00-Inbox/Handoff.md"
    _write(note, "Ask Aurora_Health for an update.\n")

    result = _migrate(vault, "--yes")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Migration Complete!" in result.stdout
    assert note.read_text(encoding="utf-8") == "Ask [[Aurora_Health]] for an update.\n"
    assert _git(vault, "show", "HEAD:00-Inbox/Handoff.md").stdout == (
        "Ask Aurora_Health for an update.\n"
    )


def test_names_written_with_spaces_link_to_pages_named_with_underscores(tmp_path: Path) -> None:
    """DES-6201: a note says Priya Nair, her page is Priya_Nair.md, and the two are linked."""
    vault = tmp_path / "vault"
    for page in (
        "05-Areas/People/External/Priya_Nair.md",
        "05-Areas/People/Internal/Rita Lee.md",
        "05-Areas/Companies/Aurora.md",
        "05-Areas/Companies/Aurora_Health.md",
    ):
        _write(vault / page, "A page.\n")
    note = vault / "00-Inbox/Meetings/2026-12-01/renewal.md"
    # The closing rule's dash must not count as a dash before the first name.
    _write(note, """\
Priya Nair's team at Aurora Health met Rita Lee, not Aurora.
Priya_Nair wrote to Priya Nair-Smith, Mary-Priya Nair and Priya Nair Shah.
Notes: 00-Inbox/Meetings/2026-12-01 - Aurora Health renewal.md

| Who | Company |
|-----|---------|
| Priya Nair | Aurora Health |

After the table, Priya Nair | Aurora Health agreed.

---""")
    _commit_vault(vault)

    result = _migrate(vault, "--yes")
    assert result.returncode == 0, result.stdout + result.stderr

    migrated = note.read_text(encoding="utf-8")
    assert migrated == """\
[[Priya_Nair|Priya Nair]]'s team at [[Aurora_Health|Aurora Health]] met [[Rita Lee]], not [[Aurora]].
[[Priya_Nair]] wrote to Priya Nair-Smith, Mary-Priya Nair and Priya Nair Shah.
Notes: 00-Inbox/Meetings/2026-12-01 - Aurora Health renewal.md

| Who | Company |
|-----|---------|
| [[Priya_Nair\\|Priya Nair]] | [[Aurora_Health\\|Aurora Health]] |

After the table, [[Priya_Nair|Priya Nair]] | [[Aurora_Health|Aurora Health]] agreed.

---"""

    result = _migrate(vault, "--yes")
    assert result.returncode == 0, result.stdout + result.stderr
    assert note.read_text(encoding="utf-8") == migrated


def test_dex_reads_the_same_details_after_names_are_linked(tmp_path: Path) -> None:
    """DES-6201: linking spaced names leaves what Dex reads from pages and tasks unchanged."""
    vault = tmp_path / "vault"
    people = vault / "05-Areas/People/External"
    _write(vault / "05-Areas/Companies/Aurora_Health.md", "# Aurora Health\n")
    current = people / "Priya_Nair.md"
    _write(current, """\
---
type: person
name: Priya Nair
company: Aurora Health
---
# Priya Nair

<!-- Contacts at Aurora Health -->
Runs renewals at Aurora Health.
""")
    older = people / "Omar_Diaz.md"
    _write(older, """\
# Omar Diaz

## Overview

| Field | Value |
|-------|-------|
| **Role** | Adviser to Priya Nair |
| **Company** | Aurora Health |

## Notes

Introduced by Priya Nair.
""")
    labelled = people / "Rita_Lee.md"
    details = "".join(
        f"| **{label.title()}** | Aurora Health |\n**{label.title()}:** Aurora Health\n" for label in _FIELD_LABELS
    )
    _write(labelled, "# Rita Lee\n\n" + details)
    tasks = vault / "03-Tasks/Tasks.md"
    task_text = """\
# Tasks

- [ ] Send the quote to Priya Nair ^task-20261201-001
  - Pillar: Growth | Source: Aurora Health | Priority: P1
"""
    _write(tasks, task_text)
    _commit_vault(vault)
    before = [parse_entity_page(page) for page in (current, older)]
    assert [page["company"] for page in before] == ["Aurora Health", "Aurora Health"]

    result = _migrate(vault, "--yes")
    assert result.returncode == 0, result.stdout + result.stderr

    assert [parse_entity_page(page) for page in (current, older)] == before
    assert "Runs renewals at [[Aurora_Health|Aurora Health]]." in current.read_text(encoding="utf-8")
    assert "Introduced by [[Priya_Nair|Priya Nair]]." in older.read_text(encoding="utf-8")
    assert labelled.read_text(encoding="utf-8") == "# Rita Lee\n\n" + details
    assert tasks.read_text(encoding="utf-8") == task_text
