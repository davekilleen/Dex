"""The deep checkup's smoke program, started for real by Doctor.

Intent: a deep checkup of a healthy copy runs its smoke checks and reports what
they found, on Windows as on a Mac or Linux. The Windows install workflow runs
this file on a hosted Windows machine, where nothing here is simulated.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.utils import doctor, smoke

pytestmark = pytest.mark.windows_supported

REPO_ROOT = Path(__file__).resolve().parents[2]


def _git(repo: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-C", str(repo), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout


@pytest.fixture
def copy(tmp_path: Path) -> doctor.DoctorContext:
    """A copy of Dex that finished setup and matches its release."""
    root = tmp_path / "Dex copy"
    contract = "packages/dex-contracts/dist/portable-vault.contract.json"
    for relative in _git(REPO_ROOT, "ls-files", "-z", "--", "core", contract).split("\0"):
        if relative and (REPO_ROOT / relative).is_file():
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / relative, root / relative)

    (root / "System").mkdir()
    (root / "System/.onboarding-complete").write_text("{}\n", encoding="utf-8")
    (root / "System/user-profile.yaml").write_text("name: Smoke User\n", encoding="utf-8")
    (root / "System/pillars.yaml").write_text(
        "pillars:\n  - id: growth\n    name: Growth\n    description: Grow the business\n",
        encoding="utf-8",
    )
    (root / "03-Tasks").mkdir()
    (root / "03-Tasks/Tasks.md").write_text(
        "# Tasks\n\n- [ ] Existing task ^task-20260711-001\n", encoding="utf-8"
    )
    # The interpreter spelling setup writes: a full path, ending .exe on Windows.
    python = "python.exe" if os.name == "nt" else "python"
    (root / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "work-mcp": {
                        "type": "stdio",
                        "command": f"{root.as_posix()}/.venv/bin/{python}",
                        "args": [f"{root.as_posix()}/core/mcp/work_server.py"],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    skill = root / ".claude/skills/daily-plan/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: daily-plan\ndescription: Plan the day.\n---\n", encoding="utf-8")
    hooks = root / ".claude/hooks"
    hooks.mkdir()
    (hooks / "session-start.sh").write_bytes(b"#!/bin/bash\necho hello\n")
    (hooks / "session-start.sh").chmod(0o755)
    (hooks / "injector.cjs").write_bytes(b"console.log('hello');\n")
    (root / ".claude/settings.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "SessionStart": [
                        {
                            "hooks": [
                                {"command": 'bash "$CLAUDE_PROJECT_DIR"/.claude/hooks/session-start.sh'},
                                {"command": 'node "$CLAUDE_PROJECT_DIR"/.claude/hooks/injector.cjs'},
                            ]
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    _git(root, "init", "--quiet")
    _git(root, "config", "user.name", "Smoke Test")
    _git(root, "config", "user.email", "smoke@example.com")
    _git(root, "add", "--", "core")
    _git(root, "commit", "--quiet", "-m", "release")
    _git(root, "update-ref", "refs/remotes/origin/release", "HEAD")
    return doctor.DoctorContext(
        vault_root=root,
        repo_root=root,
        home=tmp_path,
        now=datetime(2026, 12, 24, tzinfo=timezone.utc),
    )


def test_a_healthy_copy_passes_every_smoke_check(copy):
    result = doctor._probe_smoke_journeys(copy)

    assert result.detail.split(" | ") == [
        "topology [OK]: combined topology is intact and remains on the merge updater path",
        "configs [OK]: parsed and validated 2 configuration files",
        "task_lifecycle [OK]: create_task and update_task_status preserved Tasks.md integrity",
        "mcp_startup [OK]: work-mcp: OK",
        "skills [OK]: validated 1 skills (0 user, 1 shipped)",
        "hooks [OK]: structurally validated 2 hook commands",
    ]
    assert result.verdict == "OK"


def test_a_broken_hook_and_a_broken_setting_are_named(copy):
    (copy.vault_root / ".claude/hooks/session-start.sh").write_bytes(b"#!/bin/bash\nif true; then\n")
    (copy.vault_root / "System/pillars.yaml").write_text("pillars: none\n", encoding="utf-8")

    result = doctor._probe_smoke_journeys(copy)

    assert result.verdict == "BROKEN"
    assert "configs [BROKEN]: System/pillars.yaml: " in result.detail
    assert "hooks [BROKEN]: " in result.detail
    assert "session-start.sh" in result.detail


def test_an_event_loop_starts_while_connections_stay_blocked():
    source = """
import asyncio, socket
from core.utils import smoke
smoke._block_python_network()
asyncio.run(asyncio.sleep(0))
listener = socket.create_server(("127.0.0.1", 0))
with socket.socket() as client:
    try:
        client.connect(listener.getsockname())
    except OSError as error:
        print(error)
"""
    completed = subprocess.run(
        [sys.executable, "-c", source],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.stdout.strip() == "network disabled during Dex smoke tests", completed.stderr


@pytest.mark.skipif(os.name != "nt", reason="junctions exist only on Windows")
def test_a_junction_inside_the_program_is_refused(tmp_path):
    import _winapi

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "work_server.py").write_text("print('outside')\n", encoding="utf-8")
    source = tmp_path / "source"
    (source / "core").mkdir(parents=True)
    _winapi.CreateJunction(str(outside), str(source / "core/mcp"))

    with pytest.raises(smoke.JourneySafetySkip, match="is linked"):
        smoke._copy_runner_file(
            source, Path("core/mcp/work_server.py"), tmp_path / "runner/work_server.py"
        )
