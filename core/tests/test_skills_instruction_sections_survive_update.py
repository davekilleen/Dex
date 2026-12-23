"""A skill's instruction section must live where a Dex update keeps it.

Intent: the reported bug that create-mcp, integrate-mcp and diff-adopt told
Dex to type their sections into CLAUDE.md, and diff-remove took them out of
it, and that xray told people to type their own rules there. CLAUDE.md is
composed from the release template plus CLAUDE-custom.md, so a section typed
into it made the next update hold the whole file back, and a section removed
only from it came back. It also guards the reported bug that create-mcp typed
the new tool into the shipped System Guide, which made every later update keep
the person's old guide.

Each test reads the file a skill names for its section, does there what the
skill says, and runs the real update on a vault with a real brain store.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from core.tests import test_apply_update as update_tests
from core.tests.test_apply_update import _commit_release, _git, _verified, _write
from core.update import apply_update
from core.utils.claude_composition import recompose_if_needed

REPO_ROOT = Path(__file__).resolve().parents[2]

# Bound by assignment: importing the fixture by name makes ruff read every
# test parameter that requests it as a redefinition (F811).
split_release_fixture = update_tests.split_release_fixture

INSTRUCTIONS_FILE = re.compile(r"\*\*Instructions file:\*\* `([^`]+)`")
ADD_TO_FILE = re.compile(r"^Add\b[^`\n]*\bto `([^`]+)`", re.MULTILINE)

SYSTEM_GUIDE = "06-Resources/Dex_System/Dex_System_Guide.md"

HEADING = b"### Acme Tickets Integration"
SECTION = (
    HEADING + b"\n\n"
    b"**MCP Server:** acme-tickets\n"
    b"**Purpose:** Read and update support tickets in Acme Tickets\n\n"
    b"**Usage:**\n"
    b'- "Show my open Acme tickets"\n'
)
OWN_RULE = b"## My own rule\n\nKeep answers short.\n"
# The fixture's target release replaces "# Old instructions" with this line.
NEW_RELEASE_WORDING = b"# New instructions"


def _instruction_files(skill: str) -> list[str]:
    """Each distinct file the skill names as the home of its instruction section."""
    text = (REPO_ROOT / ".claude/skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    named = list(dict.fromkeys(INSTRUCTIONS_FILE.findall(text)))
    assert named, f"{skill} names no instructions file for its section"
    return named


def _documentation_files(skill: str) -> list[str]:
    """Every file the skill's integration phase tells Dex to write the new tool into."""
    text = (REPO_ROOT / ".claude/skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    phase = text.split("## Phase 4: Integration", 1)[1].split("\n## Phase 5", 1)[0]
    named = [*INSTRUCTIONS_FILE.findall(phase), *ADD_TO_FILE.findall(phase)]
    assert named, f"{skill} names no file for the new tool's documentation"
    return list(dict.fromkeys(named))


def _publish_guide(fixture: dict[str, object], version: str, guide: bytes) -> None:
    """Release a version shipping this System Guide and point the fixture at it."""
    release = fixture["release"]
    _write(release, SYSTEM_GUIDE, guide)
    fixture["target"] = _commit_release(release, version)
    _git(
        fixture["vault"],
        f"--git-dir={fixture['brain']}",
        "fetch",
        "--quiet",
        "--tags",
        str(release),
        f"+{fixture['target'][2]}:refs/remotes/upstream/release",
    )


def _add_at_end(vault: Path, relative: str, content: bytes) -> None:
    target = vault / relative
    existing = target.read_bytes() if target.exists() else b""
    _write(vault, relative, existing + (b"\n" if existing else b"") + content)


def _remove_section(path: Path, heading: bytes) -> None:
    """Drop the heading and everything up to the next heading of equal or higher level."""
    level = len(heading) - len(heading.lstrip(b"#"))
    kept: list[bytes] = []
    inside = False
    for line in path.read_bytes().splitlines(keepends=True):
        if line.rstrip(b"\r\n") == heading:
            inside = True
            continue
        hashes = len(line) - len(line.lstrip(b"#"))
        if inside and 0 < hashes <= level and line[hashes:hashes + 1] == b" ":
            inside = False
        if not inside:
            kept.append(line)
    path.write_bytes(b"".join(kept))


@pytest.mark.parametrize("skill", ["create-mcp", "integrate-mcp", "diff-adopt", "xray"])
def test_update_rewrites_claude_after_a_skill_adds_its_section(
    skill: str,
    split_release_fixture: dict[str, object],
) -> None:
    vault = split_release_fixture["vault"]
    for relative in _instruction_files(skill):
        _add_at_end(vault, relative, SECTION)

    result = apply_update.apply_verified_release(vault, _verified(split_release_fixture))

    assert result["kept_reasons"].get("CLAUDE.md") is None
    composed = (vault / "CLAUDE.md").read_bytes()
    assert NEW_RELEASE_WORDING in composed
    assert SECTION in composed


def test_update_delivers_the_new_system_guide_after_create_mcp_documents_a_tool(
    split_release_fixture: dict[str, object],
) -> None:
    vault = split_release_fixture["vault"]
    _publish_guide(split_release_fixture, "1.65.0", b"# System Guide\n\nOld guide.\n")
    apply_update.apply_verified_release(vault, _verified(split_release_fixture))
    assert b"Old guide." in (vault / SYSTEM_GUIDE).read_bytes()

    for relative in _documentation_files("create-mcp"):
        _add_at_end(vault, relative, SECTION)

    new_guide = b"# System Guide\n\nNew guide.\n"
    _publish_guide(split_release_fixture, "1.66.0", new_guide)
    result = apply_update.apply_verified_release(vault, _verified(split_release_fixture))

    assert result["kept_reasons"].get(SYSTEM_GUIDE) is None
    assert (vault / SYSTEM_GUIDE).read_bytes() == new_guide
    assert SECTION in (vault / "CLAUDE.md").read_bytes()


def test_update_does_not_bring_back_a_section_diff_remove_took_out(
    split_release_fixture: dict[str, object],
) -> None:
    vault = split_release_fixture["vault"]
    _write(vault, "CLAUDE-custom.md", OWN_RULE + b"\n" + SECTION)
    assert recompose_if_needed(vault, force=True) == "recomposed"
    assert SECTION in (vault / "CLAUDE.md").read_bytes()

    for relative in _instruction_files("diff-remove"):
        _remove_section(vault / relative, HEADING)

    result = apply_update.apply_verified_release(vault, _verified(split_release_fixture))

    assert result["kept_reasons"].get("CLAUDE.md") is None
    composed = (vault / "CLAUDE.md").read_bytes()
    assert NEW_RELEASE_WORDING in composed
    assert HEADING not in composed
    assert OWN_RULE in composed
