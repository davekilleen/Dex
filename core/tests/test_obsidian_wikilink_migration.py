"""Command-level coverage for the Obsidian wiki-link migration."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_SCRIPT = REPO_ROOT / "core/obsidian/migrate_to_wikilinks.py"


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
    _git(vault, "add", "-A")
    _git(vault, "commit", "-q", "-m", "vault before migration")


def _migrate(vault: Path) -> subprocess.CompletedProcess[str]:
    """Run the migration command, with stand-ins for its Mac notification programs."""
    tools = vault.parent / "bin"
    for name in ("osascript", "afplay"):
        executable = tools / name
        _write(executable, "#!/bin/sh\nexit 0\n")
        executable.chmod(0o755)
    result = subprocess.run(
        [sys.executable, str(MIGRATION_SCRIPT)],
        cwd=vault,
        env={
            **os.environ,
            "PATH": f"{tools}:{os.environ['PATH']}",
            "VAULT_PATH": str(vault),
            "GIT_AUTHOR_NAME": "Dex Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Dex Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        },
        input="\n",
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result


def test_fresh_vault_migration_only_rewrites_user_content(tmp_path: Path) -> None:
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
        "Convert the real anchor ^task-20260128-002.\n",
    )

    _commit_vault(vault)
    head_before = _git(vault, "rev-parse", "HEAD").stdout.strip()

    result = _migrate(vault)

    assert "Found 0 people" in result.stdout
    assert "Found 0 projects" in result.stdout
    assert "Found 0 companies" in result.stdout
    assert "git reset --hard HEAD~1" not in result.stdout
    assert head_before in result.stdout
    assert _git(vault, "rev-parse", "HEAD").stdout.strip() == head_before
    for relative, content in product_files.items():
        assert (vault / relative).read_text(encoding="utf-8") == content
    assert tasks.read_text(encoding="utf-8") == (
        "Keep README plain and `^task-20260128-001` literal.\n"
        "Convert the real anchor [[^task-20260128-002]].\n"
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

    _migrate(vault)

    migrated = note.read_text(encoding="utf-8")
    assert migrated == (
        f"[[Rita_Lee]] and [[Omar_Diaz]] met [[Acme]].\n\n{links}\n"
        f"[[Rita_Lee]][her page]({people}/Rita_Lee.md)\n"
    )

    _migrate(vault)
    assert note.read_text(encoding="utf-8") == migrated
