"""Turning on Obsidian mode from a chat, using the commands the setup skill gives.

Intent: someone can turn on Obsidian mode in a chat, which has no keyboard to
answer a prompt, and their task titles, task codes and existing links stay as
written (the Dex Core 1.97.38 Obsidian repairs).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SETUP_SKILL = REPO_ROOT / ".claude/skills/dex-obsidian-setup/SKILL.md"

TASKS = (
    "# Tasks\n\n"
    "- [ ] Send Maria_Silva the Acme_Ltd renewal ^task-20261201-001\n\n"
    "Ask Maria_Silva about pricing.\n"
)
COMPANY = "# Acme Ltd\n\nContact: [Maria](../People/External/Maria_Silva.md)\n"


def _skill_commands(step: str) -> list[str]:
    skill = SETUP_SKILL.read_text(encoding="utf-8")
    section = skill.split(f"## {step}:", 1)[1].split("\n## ", 1)[0]
    blocks = re.findall(r"```bash\n(.*?)```", section, re.DOTALL)
    return [line for block in blocks for line in block.splitlines() if line.strip()]


def _run(command: str, vault: Path) -> subprocess.CompletedProcess[str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))
        and key not in {"VAULT_PATH", "PYTHONPATH"}
    }
    return subprocess.run(
        ["bash", "-c", command],
        cwd=vault,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.skipif(os.name == "nt", reason="the skill's commands are bash with python3")
def test_the_setup_skills_commands_turn_on_obsidian_mode_without_a_keyboard(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    shutil.copytree(
        REPO_ROOT / "core",
        vault / "core",
        ignore=shutil.ignore_patterns("tests", "__pycache__"),
    )
    pages = {
        "03-Tasks/Tasks.md": TASKS,
        "05-Areas/Companies/Acme_Ltd.md": COMPANY,
        "05-Areas/People/External/Maria_Silva.md": "# Maria Silva\n",
    }
    for relative, content in pages.items():
        (vault / relative).parent.mkdir(parents=True, exist_ok=True)
        (vault / relative).write_text(content, encoding="utf-8")
    for setup in (
        "git init -q",
        "git config user.name 'Dex Test'",
        "git config user.email test@example.com",
        "git add -A",
        "git commit -q -m 'vault before Obsidian mode'",
    ):
        assert _run(setup, vault).returncode == 0

    commands = _skill_commands("Step 3") + _skill_commands("Step 5")
    assert len(commands) == 2
    for command in commands:
        result = _run(command, vault)
        assert result.returncode == 0, command + "\n" + result.stdout + result.stderr

    tasks = (vault / "03-Tasks/Tasks.md").read_text(encoding="utf-8")
    assert "- [ ] Send Maria_Silva the Acme_Ltd renewal ^task-20261201-001\n" in tasks
    assert "Ask [[Maria_Silva]] about pricing." in tasks
    assert (vault / "05-Areas/Companies/Acme_Ltd.md").read_text(encoding="utf-8") == COMPANY
    app = json.loads((vault / ".obsidian/app.json").read_text(encoding="utf-8"))
    assert app["useMarkdownLinks"] is False
