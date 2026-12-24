"""Every npx tool Dex ships or tells the user to add must start through the wrapper.

Reported: npx leaves processes running when Claude Code closes. Only the wrapper
stops them, so an entry that starts npx itself brings the leftovers back.

Each test takes an entry as Dex gives it, runs it with a stand-in for npx, and
reads what npx was asked to do and which process asked it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.lifecycle import service
from core.utils import doctor

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS = REPO_ROOT / ".claude/skills"
JSON_BLOCK = re.compile(r"```json\n(.*?)```", re.DOTALL)
COMMAND_BLOCK = re.compile(r"```\n(claude mcp add .*?)```", re.DOTALL)

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the entries name the macOS and Linux Python")


@pytest.fixture
def dex(tmp_path: Path) -> Path:
    """A Dex folder, with programs that record how they were started on its PATH."""

    folder = (tmp_path / "My Dex").resolve()
    (folder / ".venv/bin").mkdir(parents=True)
    (folder / ".venv/bin/python").symlink_to(sys.executable)
    (folder / "core").symlink_to(REPO_ROOT / "core", target_is_directory=True)
    programs = folder / "programs"
    programs.mkdir()
    recorder = programs / "record.py"
    recorder.write_text(
        "import json, os, pathlib, subprocess, sys\n"
        "parent = subprocess.run(['ps', '-ww', '-p', str(os.getppid()), '-o', 'command='],"
        " capture_output=True, text=True).stdout\n"
        "pathlib.Path(__file__).with_name(sys.argv[1] + '.json').write_text("
        "json.dumps({'arguments': sys.argv[2:], 'parent': parent}))\n",
        encoding="utf-8",
    )
    for name in ("npx", "claude"):
        program = programs / name
        # Not a "#!" line naming Python, which cannot hold a path with a space.
        program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{recorder}" {name} "$@"\n', encoding="utf-8")
        program.chmod(0o755)
    return folder


def _environment(dex: Path) -> dict[str, str]:
    return {
        "PATH": f"{dex / 'programs'}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
        "PWD": str(dex),
        "DEX_MCP_LIFECYCLE_DIR": str(dex / "lifecycle"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _npx_as_started_by(dex: Path, command: list[str]) -> list[str]:
    """Run an entry's command; return npx's arguments once the wrapper is shown to have started it."""

    recorded = dex / "programs/npx.json"
    # Its input stays open until npx is done, as Claude Code keeps it: the
    # wrapper stops the tool once that closes.
    with subprocess.Popen(
        command,
        cwd=dex,
        env=_environment(dex),
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    ) as wrapper:
        try:
            wrapper.wait(timeout=30)
        finally:
            wrapper.kill()
        assert wrapper.stderr is not None
        assert recorded.is_file(), f"npx was never started: {wrapper.stderr.read()}"
    started = json.loads(recorded.read_text(encoding="utf-8"))
    assert "core/utils/mcp_session_lifecycle.py serve" in started["parent"]
    return started["arguments"]


def _entry_from_skill(dex: Path, skill: str) -> dict[str, object]:
    text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
    entries = [block for block in JSON_BLOCK.findall(text) if '"npx"' in block]
    assert len(entries) == 1, f"{skill} gives {len(entries)} entries that start npx"
    ((entry,),) = [json.loads(entries[0].replace("[full-path-to-dex]", str(dex))).values()]
    return entry


def _shipped_slack_entry(dex: Path) -> dict[str, object]:
    template = json.loads((REPO_ROOT / "System/.mcp.json.example").read_text(encoding="utf-8"))
    return service._substitute_vault_path(template, str(dex))["mcpServers"]["slack-mcp"]


def test_the_shipped_slack_entry_starts_through_the_wrapper(dex: Path) -> None:
    entry = _shipped_slack_entry(dex)

    assert _npx_as_started_by(dex, [entry["command"], *entry["args"]]) == ["-y", "slack-mcp"]


@pytest.mark.parametrize(
    ("skill", "arguments"),
    [
        ("atlassian-setup", ["-y", "mcp-remote@latest", "https://mcp.atlassian.com/v1/sse"]),
        ("ms-teams-setup", ["-y", "teams-mcp"]),
        ("things-setup", ["-y", "things3-mcp"]),
    ],
)
def test_the_entry_a_setup_skill_gives_starts_through_the_wrapper(
    dex: Path, skill: str, arguments: list[str]
) -> None:
    entry = _entry_from_skill(dex, skill)

    assert _npx_as_started_by(dex, [entry["command"], *entry["args"]]) == arguments


def test_every_npx_command_dex_add_mcp_gives_starts_through_the_wrapper(dex: Path) -> None:
    text = (SKILLS / "dex-add-mcp/SKILL.md").read_text(encoding="utf-8")
    commands = [line for block in COMMAND_BLOCK.findall(text) for line in block.splitlines() if " npx " in line]
    assert commands

    for command in commands:
        subprocess.run(["bash", "-c", command], cwd=dex, env=_environment(dex), check=True, timeout=30)
        registered = json.loads((dex / "programs/claude.json").read_text(encoding="utf-8"))["arguments"]
        # Claude Code starts what follows the first separator.
        entry = registered[registered.index("--") + 1 :]
        assert _npx_as_started_by(dex, entry) == ["-y", "acme-mcp"]


@pytest.mark.parametrize("installed", [True, False])
def test_the_health_check_notices_when_the_wrapped_npx_is_missing(
    dex: Path, monkeypatch: pytest.MonkeyPatch, installed: bool
) -> None:
    (dex / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"slack-mcp": _shipped_slack_entry(dex)}}), encoding="utf-8"
    )
    monkeypatch.setenv("PATH", str(dex / "programs") if installed else os.devnull)

    checked = doctor._probe_mcp_registered(
        doctor.DoctorContext(
            vault_root=dex, repo_root=dex, home=dex, now=datetime(2026, 12, 24, tzinfo=timezone.utc)
        )
    )

    assert (checked.verdict == "OK") is installed, checked.detail
    assert ("slack-mcp -> command npx" in checked.detail) is not installed
