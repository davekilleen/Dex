"""A skill's instruction section must live where a Dex update keeps it.

Intent: the reported bug that create-mcp, integrate-mcp and diff-adopt told
Dex to type their sections into CLAUDE.md, and diff-remove took them out of
it, and that xray told people to type their own rules there. CLAUDE.md is
composed from the release template plus CLAUDE-custom.md, so a section typed
into it made the next update hold the whole file back, and a section removed
only from it came back. It also guards the reported bug that create-mcp typed
the new tool into the shipped System Guide, which made every later update keep
the person's old guide, and the same freeze on the shipped Python package list
when create-mcp added the new tool's packages to it.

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
SHIPPED_PACKAGES = "core/mcp/requirements.txt"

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


def _package_files(skill: str) -> list[str]:
    """Every file the skill's implementation phase tells Dex to add packages to."""
    text = (REPO_ROOT / ".claude/skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    phase = text.split("## Phase 3: Implementation", 1)[1].split("\n## Phase 4", 1)[0]
    named = list(dict.fromkeys(ADD_TO_FILE.findall(phase)))
    assert named, f"{skill} names no file for the new tool's packages"
    return named


def _publish(fixture: dict[str, object], version: str, relative: str, content: bytes) -> None:
    """Release a version shipping this file and point the fixture at it."""
    release = fixture["release"]
    _write(release, relative, content)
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
    _publish(split_release_fixture, "1.65.0", SYSTEM_GUIDE, b"# System Guide\n\nOld guide.\n")
    apply_update.apply_verified_release(vault, _verified(split_release_fixture))
    assert b"Old guide." in (vault / SYSTEM_GUIDE).read_bytes()

    for relative in _documentation_files("create-mcp"):
        _add_at_end(vault, relative, SECTION)

    new_guide = b"# System Guide\n\nNew guide.\n"
    _publish(split_release_fixture, "1.66.0", SYSTEM_GUIDE, new_guide)
    result = apply_update.apply_verified_release(vault, _verified(split_release_fixture))

    assert result["kept_reasons"].get(SYSTEM_GUIDE) is None
    assert (vault / SYSTEM_GUIDE).read_bytes() == new_guide
    assert SECTION in (vault / "CLAUDE.md").read_bytes()


def test_updates_keep_delivering_dex_packages_after_create_mcp_lists_its_own(
    split_release_fixture: dict[str, object],
) -> None:
    vault = split_release_fixture["vault"]
    _publish(split_release_fixture, "1.65.0", SHIPPED_PACKAGES, b"mcp>=1.0\n")
    apply_update.apply_verified_release(vault, _verified(split_release_fixture))

    package_files = _package_files("create-mcp")
    for relative in package_files:
        _add_at_end(vault, relative, b"acme-sdk>=2\n")

    for version, shipped in (("1.66.0", b"mcp>=1.1\n"), ("1.67.0", b"mcp>=1.2\n")):
        _publish(split_release_fixture, version, SHIPPED_PACKAGES, shipped)
        result = apply_update.apply_verified_release(vault, _verified(split_release_fixture))

        assert result["kept_reasons"].get(SHIPPED_PACKAGES) is None
        assert (vault / SHIPPED_PACKAGES).read_bytes() == shipped
        for relative in package_files:
            assert b"acme-sdk>=2\n" in (vault / relative).read_bytes()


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
