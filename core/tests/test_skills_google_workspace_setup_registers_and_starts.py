"""A connector registered as google-workspace-setup says must start, and Dex must accept it.

Intent: the reported bug that the skill showed an entry holding an unfilled
`{{VAULT_PATH}}` value and a bare `python3`. Added as written, Dex's health
check called the entry broken and the command could not find its file.

Each test registers the entry the skill shows in a Dex folder holding the tool
list the installer writes. The computer's PATH holds `npx` and no Python, as on
a computer whose only Python is the one Dex installed for itself.
"""

from __future__ import annotations

import json
import os
import re
import venv
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.lifecycle import service
from core.utils import doctor
from core.utils.mcp_handshake import mcp_stdio_handshake

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / ".claude/skills/google-workspace-setup/SKILL.md"
CONNECTOR = "google-workspace-mcp"

pytestmark = pytest.mark.skipif(
    os.name == "nt",
    reason="the entry the skill shows is written for macOS and Linux",
)

# Answers only the command that starts the real connector, using shell built-ins
# because the PATH holds nothing else.
NPX = """#!/bin/sh
[ "$*" = "-y google-workspace-mcp serve" ] || exit 64
read -r request
echo '{"jsonrpc":"2.0","id":1,"result":{"capabilities":{},"serverInfo":{"name":"google-workspace-mcp","version":"1"}}}'
"""


@pytest.fixture
def dex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An installed Dex folder after the skill's registration step."""
    dex = (tmp_path / "Dex Vault").resolve()
    dex.mkdir()
    # Dex's own entries name files under core/, which this checkout holds.
    (dex / "core").symlink_to(REPO_ROOT / "core", target_is_directory=True)
    venv.EnvBuilder(symlinks=True).create(dex / ".venv")

    programs = tmp_path / "bin"
    programs.mkdir()
    (programs / "npx").write_text(NPX, encoding="utf-8")
    (programs / "npx").chmod(0o755)
    monkeypatch.setenv("PATH", str(programs))

    template = json.loads((REPO_ROOT / "System/.mcp.json.example").read_text(encoding="utf-8"))
    config = service._substitute_vault_path(template, str(dex))
    step = SKILL.read_text(encoding="utf-8").split("### Step 4:", 1)[1].split("\n### Step 5:", 1)[0]
    shown = re.search(r"```json\n(.*?)```", step, re.DOTALL).group(1)
    config["mcpServers"].update(json.loads(shown.replace("[full-path-to-dex]", str(dex))))
    (dex / ".mcp.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return dex


def _context(dex: Path) -> doctor.DoctorContext:
    return doctor.DoctorContext(
        vault_root=dex,
        repo_root=dex,
        home=dex.parent,
        now=datetime(2026, 12, 24, tzinfo=timezone.utc),
    )


def test_the_health_check_accepts_the_registered_connector(dex: Path) -> None:
    assert CONNECTOR in doctor._load_mcp_config(_context(dex))["mcpServers"]

    checked = doctor._probe_mcp_registered(_context(dex))

    assert checked.verdict == "OK", checked.detail


def test_the_connector_starts_from_its_registered_entry(dex: Path) -> None:
    entry = doctor._load_mcp_config(_context(dex))["mcpServers"][CONNECTOR]

    started = mcp_stdio_handshake(
        [entry["command"], *entry["args"]],
        cwd=dex,
        env={
            "PATH": os.environ["PATH"],
            "DEX_MCP_LIFECYCLE_DIR": str(dex.parent / "lifecycle"),
            **entry["env"],
        },
        timeout=30,
    )

    assert started.ok, started.error or started.stderr
    assert started.response["result"]["serverInfo"]["name"] == CONNECTOR
