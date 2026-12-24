"""A setup guide must get a key to the tool that needs it without seeing the key.

Intent: the ask that no Dex setup guide have people paste a key, token or
credentials file into the conversation, where it reaches the AI provider and
stays in the session's history. A key also reaches the conversation when a
guide's command prints the keys file, so these tests run each guide's commands
in a Dex folder, make the edit the guide asks the person for, and read what
the commands printed and what the tool then finds.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import pytest

from core.integrations.pipedrive import pipedrive_server
from core.mcp import granola_server
from core.utils import doctor
from core.utils.integration_credentials import read_vault_env

REPO_ROOT = Path(__file__).resolve().parents[2]
BASH_BLOCK = re.compile(r"^( *)```bash\n(.*?)^\1```", re.DOTALL | re.MULTILINE)
KEY = "example-key-typed-by-the-person"
KEY_OF_ANOTHER_TOOL = "example-key-of-another-tool"

pytestmark = pytest.mark.skipif(
    os.name == "nt",
    reason="on Windows the guides have the person add the line, and Dex refuses to write it",
)


@dataclass(frozen=True)
class Guide:
    path: str
    starts: str
    ends: str
    name: str
    tool_reads: Callable[[Path], str | None]


GUIDES = (
    Guide(
        ".claude/skills/granola-setup/SKILL.md",
        "### Step 4:",
        "### Step 5:",
        "GRANOLA_API_KEY",
        lambda _dex: granola_server._read_key_from_env_file(),
    ),
    Guide(
        ".claude/skills/pipedrive-setup/SKILL.md",
        "### Step 4:",
        "### Step 5:",
        "PIPEDRIVE_API_TOKEN",
        lambda _dex: pipedrive_server._load_token().get("api_token"),
    ),
    Guide(
        "core/onboarding/FLOW.md",
        "**If automatic:**",
        "### Analytics Notice",
        "GEMINI_API_KEY",
        lambda dex: read_vault_env(dex).get("GEMINI_API_KEY") or None,
    ),
)


@pytest.fixture
def dex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A Dex folder with its own Python and a keys file from an earlier setup."""
    folder = tmp_path / "Dex"
    (folder / ".venv/bin").mkdir(parents=True)
    (folder / "core").symlink_to(REPO_ROOT / "core", target_is_directory=True)
    python = folder / ".venv/bin/python"
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n', encoding="utf-8")
    python.chmod(0o755)
    keys = folder / ".env"
    keys.write_text(f"# my keys\nOTHER_TOOL_KEY={KEY_OF_ANOTHER_TOOL}\n", encoding="utf-8")
    keys.chmod(0o644)
    monkeypatch.setenv("VAULT_PATH", str(folder))
    monkeypatch.delenv("VAULT_ROOT", raising=False)
    monkeypatch.delenv("PIPEDRIVE_API_TOKEN", raising=False)
    # Without this, a Mac's real Keychain would answer for the scratch folder.
    monkeypatch.setattr(pipedrive_server.shutil, "which", lambda _name: None)
    return folder


def _run(guide: Guide, action: str, dex: Path) -> subprocess.CompletedProcess[str]:
    """Run the one command block in which the guide takes this action."""
    text = (REPO_ROOT / guide.path).read_text(encoding="utf-8")
    section = text.split(guide.starts, 1)[1].split(guide.ends, 1)[0]
    (block,) = [body for _, body in BASH_BLOCK.findall(section) if f" {action} " in body]
    return subprocess.run(
        ["bash", "-c", textwrap.dedent(block)], cwd=dex, capture_output=True, text=True, timeout=60
    )


@pytest.mark.parametrize("guide", GUIDES, ids=lambda guide: guide.name)
def test_the_key_reaches_the_tool_without_passing_through_the_conversation(
    guide: Guide, dex: Path
) -> None:
    keys = dex / ".env"

    blanked = _run(guide, "key-blank", dex)
    before = _run(guide, "key-check", dex)
    found_before = guide.tool_reads(dex)
    # What the person does in their own editor, following the guide's words.
    lines = keys.read_text(encoding="utf-8").splitlines()
    assert lines.count(f"{guide.name}=") == 1
    keys.write_text(
        "\n".join(f"{line}{KEY}" if line == f"{guide.name}=" else line for line in lines) + "\n",
        encoding="utf-8",
    )
    after = _run(guide, "key-check", dex)

    assert json.loads(before.stdout)["filled_in"] is False
    assert found_before is None, "an abandoned setup must count as not connected"
    assert json.loads(after.stdout)["filled_in"] is True
    assert guide.tool_reads(dex) == KEY
    printed = "".join(ran.stdout + ran.stderr for ran in (blanked, before, after))
    assert KEY not in printed
    assert KEY_OF_ANOTHER_TOOL not in printed
    assert lines[:2] == ["# my keys", f"OTHER_TOOL_KEY={KEY_OF_ANOTHER_TOOL}"]
    assert keys.stat().st_mode & 0o077 == 0


def test_a_blank_granola_line_leaves_the_health_check_at_off(
    dex: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GRANOLA_API_KEY", raising=False)
    assert _run(GUIDES[0], "key-blank", dex).returncode == 0

    result = doctor._probe_granola_query_path(
        doctor.DoctorContext(
            vault_root=dex,
            repo_root=dex,
            home=tmp_path,
            now=datetime(2026, 12, 24, tzinfo=timezone.utc),
        )
    )

    assert result.verdict == "OFF"
