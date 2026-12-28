"""Direct contract and safety tests for the shipped smoke runner."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.utils import release_channel, smoke

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write_valid_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    (vault / "System" / "integrations").mkdir(parents=True)
    (vault / "03-Tasks").mkdir()
    (vault / ".claude").mkdir()
    (vault / "System" / "user-profile.yaml").write_text(
        "name: Smoke User\nanalytics:\n  enabled: false\n",
        encoding="utf-8",
    )
    (vault / "System" / "pillars.yaml").write_text("pillars: []\n", encoding="utf-8")
    (vault / "System" / ".onboarding-complete").write_text("{}\n", encoding="utf-8")
    (vault / "System" / "integrations" / "config.yaml").write_text(
        "enabled:\n  slack: false\nhooks: {}\n",
        encoding="utf-8",
    )
    (vault / "03-Tasks" / "Tasks.md").write_text(
        "# Tasks\n\n- [ ] Existing task ^task-20260711-001\n",
        encoding="utf-8",
    )
    (vault / ".mcp.json").write_text('{"mcpServers": {}}\n', encoding="utf-8")
    (vault / ".claude" / "settings.json").write_text('{"hooks": {}}\n', encoding="utf-8")
    return vault


def _write_fresh_release_vault(tmp_path: Path) -> Path:
    """Materialize shipped surfaces without any onboarding-created state."""
    vault = tmp_path / "fresh-release"
    (vault / "System").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "System" / ".mcp.json.example", vault / "System" / ".mcp.json.example")

    skill = vault / ".claude" / "skills" / "shipped-skill" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(
        "---\nname: shipped-skill\ndescription: Fresh release smoke fixture.\n---\n",
        encoding="utf-8",
    )
    hook = vault / ".claude" / "hooks" / "fresh-release.sh"
    hook.parent.mkdir(parents=True)
    hook.write_text("#!/bin/bash\nexit 0\n", encoding="utf-8")
    hook.chmod(0o755)
    (vault / ".claude" / "settings.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "SessionStart": [
                        {"hooks": [{"command": "bash .claude/hooks/fresh-release.sh"}]}
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    return vault


def _tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        digest.update(relative.encode())
        digest.update(str(stat.S_IMODE(path.stat().st_mode)).encode())
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()


# Hang protection, not a performance budget. The limit also covers the
# preparation before the journey starts, which took over four seconds on a
# loaded CI runner.
JOURNEY_HANG_LIMIT_SECONDS = 45.0


def _definition(
    journey_id: str, timeout: float = JOURNEY_HANG_LIMIT_SECONDS
) -> smoke.JourneyDefinition:
    return smoke.JourneyDefinition(journey_id, timeout)


def _remote_release_ref(channel: str) -> str:
    return f"refs/remotes/{release_channel.release_ref_candidates(channel)[0]}"


def test_topology_journey_checks_combined_split_and_vault_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    combined = tmp_path / "combined"
    (combined / ".git").mkdir(parents=True)
    monkeypatch.setenv("VAULT_PATH", str(combined))
    monkeypatch.setenv("VAULT_ROOT", str(combined))
    monkeypatch.setenv("DEX_VAULT", str(combined))
    result = smoke._journey_topology(combined, tmp_path)
    assert result["verdict"] == "OK"
    assert "combined topology" in result["detail"]

    split = tmp_path / "split"
    (split / ".git").mkdir(parents=True)
    (split / ".dex/brain.git").mkdir(parents=True)
    (split / "System/.dex").mkdir(parents=True)
    (split / ".git/dex-vault-v2").write_text('{"role":"vault"}\n')
    (split / ".dex/brain.git/dex-brain-v2").write_text(
        '{"role":"brain","installed":"abc"}\n'
    )
    (split / "System/.dex/topology.json").write_text(
        '{"topology":"brain-vault-split","vaultGitDir":".git",'
        '"brainGitDir":".dex/brain.git","installedRelease":"abc",'
        f'"environment":{{"DEX_VAULT":{json.dumps(str(split.resolve()))}}}}}\n'
    )
    monkeypatch.setenv("VAULT_PATH", str(split))
    monkeypatch.setenv("VAULT_ROOT", str(split))
    monkeypatch.setenv("DEX_VAULT", str(split))
    result = smoke._journey_topology(split, tmp_path)
    assert result["verdict"] == "OK"
    assert "split topology" in result["detail"]

    monkeypatch.setenv("VAULT_ROOT", str(combined))
    result = smoke._journey_topology(split, tmp_path)
    assert result["verdict"] == "BROKEN"
    assert "VAULT_ROOT" in result["detail"]

    monkeypatch.setenv("VAULT_ROOT", str(split))
    monkeypatch.setenv("DEX_VAULT", str(combined))
    result = smoke._journey_topology(split, tmp_path)
    assert result["verdict"] == "BROKEN"
    assert "DEX_VAULT" in result["detail"]


def test_smoke_registry_adds_topology_without_losing_shipped_journeys() -> None:
    ids = {definition.id for definition in smoke.JOURNEYS}
    assert {"configs", "task_lifecycle", "mcp_startup", "skills", "hooks"} <= ids
    assert "topology" in ids


def test_mcp_handshake_timeout_env_override_changes_effective_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEX_MCP_HANDSHAKE_TIMEOUT", "3.25")

    assert smoke._mcp_handshake_timeout_seconds() == 3.25


@pytest.mark.parametrize("value", [None, "", "invalid", "0", "-1", "nan", "inf"])
def test_mcp_handshake_timeout_invalid_env_falls_back_without_crashing(
    monkeypatch: pytest.MonkeyPatch,
    value: str | None,
) -> None:
    if value is None:
        monkeypatch.delenv("DEX_MCP_HANDSHAKE_TIMEOUT", raising=False)
    else:
        monkeypatch.setenv("DEX_MCP_HANDSHAKE_TIMEOUT", value)

    assert smoke._mcp_handshake_timeout_seconds() == 8.0


def test_mcp_startup_allows_server_taking_three_seconds_to_handshake(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from core.utils import mcp_handshake

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / smoke.MCP_PLAN).write_text(
        json.dumps(
            {
                "state": "OK",
                "entries": [
                    {
                        "name": "work-mcp",
                        "verdict": "EXECUTE",
                        "kind": "builtin",
                        "script": "core/mcp/work_server.py",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    bootstrap = smoke._install_network_guard(tmp_path) / "server_bootstrap.py"
    monkeypatch.setenv("DEX_SMOKE_SERVER_BOOTSTRAP", str(bootstrap))
    observed_timeouts: list[float] = []

    def simulated_slow_handshake(*_args: object, timeout: float, **_kwargs: object):
        observed_timeouts.append(timeout)
        simulated_startup_seconds = 3.23
        if timeout < simulated_startup_seconds:
            return mcp_handshake.MCPHandshakeResult(
                ok=False,
                response=None,
                error=f"initialize response timed out after {timeout:g}s",
                stderr="",
                returncode=None,
            )
        return mcp_handshake.MCPHandshakeResult(
            ok=True,
            response={"jsonrpc": "2.0", "id": 1, "result": {}},
            error=None,
            stderr="",
            returncode=0,
        )

    monkeypatch.setattr(mcp_handshake, "mcp_stdio_handshake", simulated_slow_handshake)

    result = smoke._journey_mcp_startup(vault, tmp_path / "release")

    assert result == {"verdict": "OK", "detail": "work-mcp: OK"}
    assert observed_timeouts == [smoke.HANDSHAKE_TIMEOUT_SECONDS]


def test_mcp_startup_reports_never_spawned_work_mcp_in_existing_voice(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from core.utils import mcp_handshake, preflight

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / smoke.MCP_PLAN).write_text(
        json.dumps(
            {
                "state": "OK",
                "repo_root": str(tmp_path / "copy"),
                "entries": [
                    {
                        "name": "work-mcp",
                        "verdict": "EXECUTE",
                        "kind": "builtin",
                        "script": "core/mcp/work_server.py",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    bootstrap = smoke._install_network_guard(tmp_path) / "server_bootstrap.py"
    monkeypatch.setenv("DEX_SMOKE_SERVER_BOOTSTRAP", str(bootstrap))
    monkeypatch.setattr(
        mcp_handshake,
        "mcp_stdio_handshake",
        lambda *_args, **_kwargs: mcp_handshake.MCPHandshakeResult(
            ok=True,
            response={"jsonrpc": "2.0", "id": 1, "result": {}},
            error=None,
            stderr="",
            returncode=0,
        ),
    )
    monkeypatch.setattr(
        preflight,
        "apply_never_spawned_overlay",
        lambda health, **_kwargs: {
            "servers": {
                "work-mcp": {
                    "status": "error",
                    "humanError": preflight.NEVER_SPAWNED_HUMAN_ERROR,
                }
            }
        },
    )

    result = smoke._journey_mcp_startup(vault, tmp_path / "release")

    assert result == {
        "verdict": "BROKEN",
        "detail": f"work-mcp: BROKEN — {preflight.NEVER_SPAWNED_HUMAN_ERROR}",
    }


def _startup_with_two_live_plan_entries(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    running: list[str],
) -> dict[str, str]:
    """Run the startup journey for a copy at ``tmp_path / "copy"`` beside ``running`` programs."""
    from core.utils import mcp_handshake, preflight

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / smoke.MCP_PLAN).write_text(
        json.dumps(
            {
                "state": "OK",
                "repo_root": str(tmp_path / "copy"),
                "entries": [
                    {
                        "name": "work-mcp",
                        "verdict": "EXECUTE",
                        "script": "core/mcp/work_server.py",
                    },
                    {
                        "name": "calendar-mcp",
                        "verdict": "EXECUTE",
                        "script": "core/mcp/calendar_server.py",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    bootstrap = smoke._install_network_guard(tmp_path) / "server_bootstrap.py"
    monkeypatch.setenv("DEX_SMOKE_SERVER_BOOTSTRAP", str(bootstrap))
    monkeypatch.setattr(
        mcp_handshake,
        "mcp_stdio_handshake",
        lambda *_args, **_kwargs: mcp_handshake.MCPHandshakeResult(
            ok=True,
            response={"jsonrpc": "2.0", "id": 1, "result": {}},
            error=None,
            stderr="",
            returncode=0,
        ),
    )
    monkeypatch.setattr(preflight, "list_process_cmdlines", lambda: running)

    assert not (vault / ".mcp.json").exists()
    return smoke._journey_mcp_startup(vault, tmp_path / "release")


def test_mcp_startup_reports_never_spawned_work_mcp_without_isolated_mcp_json(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from core.utils import preflight

    result = _startup_with_two_live_plan_entries(
        monkeypatch,
        tmp_path,
        [f"python {tmp_path / 'copy' / 'core' / 'mcp' / 'calendar_server.py'}"],
    )

    assert result["verdict"] == "BROKEN"
    assert f"work-mcp: BROKEN — {preflight.NEVER_SPAWNED_HUMAN_ERROR}" in result["detail"]
    assert "calendar-mcp: OK" in result["detail"]


def test_mcp_startup_stays_quiet_about_programs_that_are_not_this_copys_servers(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calendar = tmp_path / "copy" / "core" / "mcp" / "calendar_server.py"

    result = _startup_with_two_live_plan_entries(
        monkeypatch,
        tmp_path,
        [
            "python /srv/other-dex/core/mcp/calendar_server.py",
            "bash -c while sleep 1; do :; done # core/mcp/calendar_server.py",
            f"vim {calendar}",
            f"python -S {tmp_path / 'server_bootstrap.py'} {smoke.RUNNER_ROOT / 'core/mcp/calendar_server.py'}",
        ],
    )

    assert result == {"verdict": "OK", "detail": "work-mcp: OK; calendar-mcp: OK"}


def test_mcp_timeout_budget_ordering_invariant() -> None:
    mcp_startup = next(journey for journey in smoke.JOURNEYS if journey.id == "mcp_startup")

    assert (
        smoke.GLOBAL_TIMEOUT_SECONDS,
        mcp_startup.timeout_seconds,
        smoke.MCP_STARTUP_HANDSHAKE_BUDGET_SECONDS,
        smoke.HANDSHAKE_TIMEOUT_SECONDS,
    ) == (60.0, 45.0, 40.0, 8.0)
    assert (
        smoke.GLOBAL_TIMEOUT_SECONDS
        > mcp_startup.timeout_seconds
        > smoke.MCP_STARTUP_HANDSHAKE_BUDGET_SECONDS
        > smoke.HANDSHAKE_TIMEOUT_SECONDS
    )


def test_mcp_startup_marks_untried_and_cut_short_servers_unknown_when_time_runs_out(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from core.utils import mcp_handshake

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / smoke.MCP_PLAN).write_text(
        json.dumps(
            {
                "state": "OK",
                "entries": [
                    {"name": "work-mcp", "verdict": "EXECUTE", "script": "core/mcp/work_server.py"},
                    {"name": "calendar-mcp", "verdict": "EXECUTE", "script": "core/mcp/calendar_server.py"},
                    {"name": "career-mcp", "verdict": "EXECUTE", "script": "core/mcp/career_server.py"},
                    {"name": "resume-mcp", "verdict": "EXECUTE", "script": "core/mcp/resume_server.py"},
                ],
            }
        ),
        encoding="utf-8",
    )
    bootstrap = smoke._install_network_guard(tmp_path) / "server_bootstrap.py"
    monkeypatch.setenv("DEX_SMOKE_SERVER_BOOTSTRAP", str(bootstrap))
    monkeypatch.setattr(smoke, "MCP_STARTUP_HANDSHAKE_BUDGET_SECONDS", 10.0)
    monkeypatch.setattr(smoke, "HANDSHAKE_TIMEOUT_SECONDS", 8.0)
    monkeypatch.setattr(smoke.os, "sched_getaffinity", lambda _pid: {0}, raising=False)
    monkeypatch.setattr(smoke.os, "cpu_count", lambda: 1)

    now = 100.0
    clock = SimpleNamespace(**vars(time))
    clock.monotonic = lambda: now
    monkeypatch.setattr(smoke, "time", clock)
    attempted: list[tuple[str, float]] = []

    def fake_handshake(command: list[str], *, timeout: float, **_kwargs: object):
        nonlocal now
        script_name = Path(command[-1]).name
        attempted.append((script_name, timeout))
        if script_name == "work_server.py":
            now += 6.0
            return mcp_handshake.MCPHandshakeResult(
                ok=True,
                response={"jsonrpc": "2.0", "id": 1, "result": {}},
                error=None,
                stderr="",
                returncode=0,
            )
        now += timeout
        return mcp_handshake.MCPHandshakeResult(
            ok=False,
            response=None,
            error=f"initialize response timed out after {timeout:g}s",
            stderr="",
            returncode=-15,
        )

    monkeypatch.setattr(mcp_handshake, "mcp_stdio_handshake", fake_handshake)

    result = smoke._journey_mcp_startup(vault, tmp_path / "release")

    assert attempted == [("work_server.py", 8.0), ("calendar_server.py", 4.0)]
    assert result == {
        "verdict": "UNKNOWN",
        "detail": "; ".join(
            [
                "work-mcp: OK",
                "calendar-mcp: UNKNOWN — the checkup ran out of time before this server finished starting",
                "career-mcp: UNKNOWN — not started because the checkup ran out of time",
                "resume-mcp: UNKNOWN — not started because the checkup ran out of time",
            ]
        ),
    }


def test_mcp_startup_keeps_real_timeout_and_crash_broken_under_tight_budget(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from core.utils import mcp_handshake

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / smoke.MCP_PLAN).write_text(
        json.dumps(
            {
                "state": "OK",
                "entries": [
                    {"name": "calendar-mcp", "verdict": "EXECUTE", "script": "core/mcp/calendar_server.py"},
                    {"name": "career-mcp", "verdict": "EXECUTE", "script": "core/mcp/career_server.py"},
                ],
            }
        ),
        encoding="utf-8",
    )
    bootstrap = smoke._install_network_guard(tmp_path) / "server_bootstrap.py"
    monkeypatch.setenv("DEX_SMOKE_SERVER_BOOTSTRAP", str(bootstrap))
    monkeypatch.setattr(smoke, "MCP_STARTUP_HANDSHAKE_BUDGET_SECONDS", 11.0)
    monkeypatch.setattr(smoke, "HANDSHAKE_TIMEOUT_SECONDS", 8.0)
    monkeypatch.setattr(smoke.os, "sched_getaffinity", lambda _pid: {0}, raising=False)
    monkeypatch.setattr(smoke.os, "cpu_count", lambda: 1)

    now = 50.0
    clock = SimpleNamespace(**vars(time))
    clock.monotonic = lambda: now
    monkeypatch.setattr(smoke, "time", clock)

    def fake_handshake(command: list[str], *, timeout: float, **_kwargs: object):
        nonlocal now
        script_name = Path(command[-1]).name
        if script_name == "calendar_server.py":
            now += 8.0
            return mcp_handshake.MCPHandshakeResult(
                ok=False,
                response=None,
                error=f"initialize response timed out after {timeout:g}s",
                stderr="",
                returncode=-15,
                timed_out=True,
            )
        now += 0.2
        return mcp_handshake.MCPHandshakeResult(
            ok=False,
            response=None,
            error="server exited before initialize response (exit 1)",
            stderr="Traceback: SyntaxError",
            returncode=1,
            timed_out=False,
        )

    monkeypatch.setattr(mcp_handshake, "mcp_stdio_handshake", fake_handshake)

    result = smoke._journey_mcp_startup(vault, tmp_path / "release")

    assert result == {
        "verdict": "BROKEN",
        "detail": (
            "calendar-mcp: BROKEN — initialize response timed out after 8s; "
            "career-mcp: BROKEN — server exited before initialize response (exit 1)"
        ),
    }


def test_mcp_startup_runs_servers_side_by_side_and_keeps_listed_order(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from core.utils import mcp_handshake

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / smoke.MCP_PLAN).write_text(
        json.dumps(
            {
                "state": "OK",
                "entries": [
                    {"name": "work-mcp", "verdict": "EXECUTE", "script": "core/mcp/work_server.py"},
                    {"name": "qmd", "verdict": "SKIPPED", "detail": smoke.SKIPPED_NOT_DEX_DETAIL},
                    {"name": "calendar-mcp", "verdict": "EXECUTE", "script": "core/mcp/calendar_server.py"},
                    {"name": "career-mcp", "verdict": "EXECUTE", "script": "core/mcp/career_server.py"},
                    {"name": "resume-mcp", "verdict": "EXECUTE", "script": "core/mcp/resume_server.py"},
                ],
            }
        ),
        encoding="utf-8",
    )
    bootstrap = smoke._install_network_guard(tmp_path) / "server_bootstrap.py"
    monkeypatch.setenv("DEX_SMOKE_SERVER_BOOTSTRAP", str(bootstrap))
    monkeypatch.setattr(smoke.os, "sched_getaffinity", lambda _pid: {0, 1, 2, 3}, raising=False)
    monkeypatch.setattr(smoke.os, "cpu_count", lambda: 4)

    first_wave = threading.Barrier(3)
    work_may_finish = threading.Event()
    completion_order: list[str] = []
    observed_vaults: set[str] = set()
    lock = threading.Lock()

    def concurrent_handshake(command: list[str], *, env: dict[str, str], **_kwargs: object):
        script_name = Path(command[-1]).name
        with lock:
            observed_vaults.add(env["VAULT_PATH"])
        if script_name in {"work_server.py", "calendar_server.py", "career_server.py"}:
            first_wave.wait(timeout=5.0)
        if script_name == "work_server.py":
            assert work_may_finish.wait(timeout=5.0)
        elif script_name == "career_server.py":
            work_may_finish.set()
        with lock:
            completion_order.append(script_name)
        return mcp_handshake.MCPHandshakeResult(
            ok=True,
            response={"jsonrpc": "2.0", "id": 1, "result": {}},
            error=None,
            stderr="",
            returncode=0,
        )

    monkeypatch.setattr(mcp_handshake, "mcp_stdio_handshake", concurrent_handshake)

    result = smoke._journey_mcp_startup(vault, tmp_path / "release")

    assert len(observed_vaults) == 4
    assert completion_order[0] != "work_server.py"
    assert result == {
        "verdict": "OK",
        "detail": (
            "work-mcp: OK; "
            f"qmd: SKIPPED — {smoke.SKIPPED_NOT_DEX_DETAIL}; "
            "calendar-mcp: OK; "
            "career-mcp: OK; "
            "resume-mcp: OK"
        ),
    }


def test_run_smoke_caps_mcp_startup_budget_so_later_journeys_finish_cleanly(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    (vault / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "work-mcp": {
                        "command": sys.executable,
                        "args": [str(repo / "core" / "mcp" / "work_server.py")],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    skill = vault / ".claude" / "skills" / "daily-plan" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: daily-plan\ndescription: Plan the day.\n---\n", encoding="utf-8")

    delay = 0.0
    original_journey_command = smoke._journey_command

    def slow_earlier_journey(journey_id: str, *args: object):
        nonlocal delay
        if journey_id == "topology":
            delay = 45.0
        return original_journey_command(journey_id, *args)

    clock = SimpleNamespace(**vars(time))
    # Only the injected delay spends the shared budget. With the real clock a slow
    # runner's own setup time used up what the later journeys need.
    clock.monotonic = lambda: 1000.0 + delay
    monkeypatch.setattr(smoke, "time", clock)
    monkeypatch.setattr(smoke, "_journey_command", slow_earlier_journey)

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(
            smoke.JourneyDefinition("topology", 5.0),
            smoke.JourneyDefinition("mcp_startup", smoke.MCP_STARTUP_JOURNEY_TIMEOUT_SECONDS),
            smoke.JourneyDefinition("skills", 5.0),
            smoke.JourneyDefinition("hooks", 8.0),
        ),
        global_timeout_seconds=smoke.GLOBAL_TIMEOUT_SECONDS,
    )

    journeys = {item["id"]: item for item in run.report["journeys"]}
    assert run.exit_code == 0
    assert run.harness_failed is False
    assert journeys["mcp_startup"] == {
        "id": "mcp_startup",
        "verdict": "UNKNOWN",
        "detail": "work-mcp: UNKNOWN — not started because the checkup ran out of time",
        "duration_ms": journeys["mcp_startup"]["duration_ms"],
    }
    assert journeys["skills"]["verdict"] == "OK"
    assert journeys["hooks"]["verdict"] == "OFF"


def test_unpacking_the_release_does_not_spend_a_journeys_time_limit(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Intent: the checkup finishes on a slow Windows computer instead of timing out."""
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    # The longest single unpack timed on a hosted Windows runner.
    unpack_seconds = 17.41
    unpacked = 0.0
    original = smoke._materialize_release_core

    def slow_unpack(*args, **kwargs):
        nonlocal unpacked
        unpacked += unpack_seconds
        return original(*args, **kwargs)

    clock = SimpleNamespace(**vars(time))
    clock.monotonic = lambda: 1000.0 + unpacked
    monkeypatch.setattr(smoke, "time", clock)
    monkeypatch.setattr(smoke, "_materialize_release_core", slow_unpack)

    run = smoke.run_smoke(vault_root=vault, repo_root=repo)

    assert run.harness_failed is False
    assert [
        item["detail"] for item in run.report["journeys"] if "timed out" in item["detail"]
    ] == []


def test_internal_smoke_reads_only_the_release_beside_its_own_code(tmp_path: Path) -> None:
    """Intent: a smoke child cannot be pointed at code its parent did not unpack."""
    with pytest.raises(PermissionError, match="escaped the run directory"):
        smoke._internal_release_root(tmp_path / "release")


def _release_repo(tmp_path: Path, *, release_validators: str | None = None) -> Path:
    repo = tmp_path / "release-repo"
    repo.mkdir()
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "--", "core"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
    ).stdout
    for encoded_path in tracked.split(b"\0"):
        if not encoded_path:
            continue
        relative = Path(os.fsdecode(encoded_path))
        source = REPO_ROOT / relative
        if source.is_symlink() or not source.is_file():
            continue
        destination = repo / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    if release_validators is not None:
        (repo / "core" / "utils" / "validators.py").write_text(
            release_validators,
            encoding="utf-8",
        )
    subprocess.run(["git", "init", "--quiet"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Smoke Test"], cwd=repo, check=True)
    subprocess.run(
        ["git", "config", "user.email", "smoke@example.test"],
        cwd=repo,
        check=True,
    )
    subprocess.run(["git", "add", "--", "core"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "--quiet", "-m", "release fixture"], cwd=repo, check=True)
    subprocess.run(
        ["git", "update-ref", _remote_release_ref("stable"), "HEAD"],
        cwd=repo,
        check=True,
    )
    if release_validators is not None:
        shutil.copy2(
            REPO_ROOT / "core" / "utils" / "validators.py",
            repo / "core" / "utils" / "validators.py",
        )
        subprocess.run(
            ["git", "add", "--", "core/utils/validators.py"],
            cwd=repo,
            check=True,
        )
        subprocess.run(
            ["git", "commit", "--quiet", "-m", "head fixture"],
            cwd=repo,
            check=True,
        )
    return repo


def _write_release_channel(repo: Path, channel: str) -> None:
    profile = repo / "System" / "user-profile.yaml"
    profile.parent.mkdir(parents=True, exist_ok=True)
    profile.write_text(f"updates:\n  channel: {channel}\n", encoding="utf-8")


def test_release_repo_fixture_copies_only_git_tracked_source_files(
    monkeypatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source-checkout"
    tracked = source / "core" / "tracked.py"
    tracked.parent.mkdir(parents=True)
    tracked.write_text("TRACKED = True\n", encoding="utf-8")
    external = tmp_path / "external-runtime-artifact.py"
    external.write_text("EXTERNAL = True\n", encoding="utf-8")
    tracked_symlink = source / "core" / "tracked-link.py"
    tracked_symlink.symlink_to(external)
    subprocess.run(["git", "init", "--quiet"], cwd=source, check=True)
    subprocess.run(["git", "config", "user.name", "Smoke Test"], cwd=source, check=True)
    subprocess.run(["git", "config", "user.email", "noreply@example.com"], cwd=source, check=True)
    subprocess.run(
        ["git", "add", "--", "core/tracked.py", "core/tracked-link.py"],
        cwd=source,
        check=True,
    )
    subprocess.run(["git", "commit", "--quiet", "-m", "tracked source"], cwd=source, check=True)
    (source / "core" / "stray-runtime-artifact.py").write_text("STRAY = True\n", encoding="utf-8")
    monkeypatch.setattr("core.tests.test_smoke.REPO_ROOT", source)

    release = _release_repo(tmp_path)

    assert (release / "core" / "tracked.py").is_file()
    assert not (release / "core" / "tracked-link.py").exists()
    assert not (release / "core" / "stray-runtime-artifact.py").exists()


def test_report_schema_exit_zero_and_no_live_write(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    before = _tree_hash(vault)

    run = smoke.run_smoke(vault_root=vault, repo_root=REPO_ROOT)

    assert run.exit_code == 0
    assert run.harness_failed is False
    assert set(run.report) == {"schema_version", "generated_at", "journeys", "summary"}
    assert run.report["schema_version"] == 1
    assert run.report["generated_at"].endswith("+00:00")
    assert [journey["id"] for journey in run.report["journeys"]] == [
        "topology",
        "configs",
        "task_lifecycle",
        "mcp_startup",
        "skills",
        "hooks",
    ]
    verdicts = {journey["id"]: journey["verdict"] for journey in run.report["journeys"]}
    assert verdicts["topology"] == "OFF"
    assert verdicts["configs"] == "OK"
    assert verdicts["mcp_startup"] == "OK"  # empty .mcp.json → OK regardless of the execution gate
    assert verdicts["skills"] == "OFF"
    assert verdicts["hooks"] == "OFF"
    # task_lifecycle executes real code only when HEAD's Dex-owned core matches the
    # installed release ref; otherwise the safety gate reports UNKNOWN. Both are
    # correct — which one occurs depends on repo state (it flips on every release
    # cut, when the release ref is rebuilt to match main), so derive the expected
    # summary instead of hardcoding one state.
    assert verdicts["task_lifecycle"] in {"OK", "UNKNOWN"}
    executed = verdicts["task_lifecycle"] == "OK"
    assert run.report["summary"] == {
        "ok": 3 if executed else 2,
        "broken": 0,
        "unknown": 0 if executed else 1,
        "off": 3,
    }
    for journey in run.report["journeys"]:
        assert set(journey) == {"id", "verdict", "detail", "duration_ms"}
        assert journey["verdict"] in smoke.VERDICTS
        assert isinstance(journey["detail"], str) and journey["detail"]
        assert isinstance(journey["duration_ms"], int) and journey["duration_ms"] >= 0
    assert _tree_hash(vault) == before


def test_manual_install_configs_snapshot_keeps_capability_validator_dependency(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import yaml

    vault = _write_valid_vault(tmp_path)
    (vault / "System" / "user-profile.yaml").write_text(
        "name: Smoke User\n"
        "capabilities:\n"
        "  career:\n"
        "    enabled: false\n"
        "analytics:\n"
        "  enabled: false\n",
        encoding="utf-8",
    )
    for relative in (*smoke.RUNNER_FALLBACK_RELATIVES, Path("core/capabilities.py")):
        destination = vault / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / relative, destination)

    yaml_site_packages = Path(yaml.__file__).resolve().parent.parent
    monkeypatch.setattr(
        smoke.sysconfig,
        "get_paths",
        lambda: {
            "purelib": str(yaml_site_packages),
            "platlib": str(yaml_site_packages),
        },
    )
    monkeypatch.setattr(smoke, "RUNNER_ROOT", vault)

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=vault,
        journey_definitions=(_definition("configs"),),
    )

    journey = run.report["journeys"][0]
    assert {"verdict": journey["verdict"], "detail": journey["detail"]} == {
        "verdict": "OK",
        "detail": "parsed and validated 3 configuration files",
    }


def test_fresh_release_without_onboarding_or_python_packages_has_clean_verdicts(
    monkeypatch,
    tmp_path: Path,
) -> None:
    vault = _write_fresh_release_vault(tmp_path)
    missing_site_packages = str(tmp_path / "missing-site-packages")
    monkeypatch.setattr(
        smoke.sysconfig,
        "get_paths",
        lambda: {"purelib": missing_site_packages, "platlib": missing_site_packages},
    )

    run = smoke.run_smoke(vault_root=vault, repo_root=REPO_ROOT)

    journeys = {journey["id"]: journey for journey in run.report["journeys"]}
    assert run.exit_code == 0
    assert run.harness_failed is False
    assert [journeys[journey_id]["verdict"] for journey_id in ("configs", "task_lifecycle", "mcp_startup")] == [
        "OFF",
        "OFF",
        "OFF",
    ]
    for journey_id in ("configs", "task_lifecycle", "mcp_startup"):
        assert "not set up yet — complete onboarding first" in journeys[journey_id]["detail"]
    assert journeys["skills"]["verdict"] == "UNKNOWN"
    assert "Python packages not installed" in journeys["skills"]["detail"]
    assert journeys["hooks"]["verdict"] == "OK"
    assert all("harness failed" not in journey["detail"] for journey in journeys.values())


def test_skills_journey_counts_skills_custom_as_user_owned(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    shipped = vault / ".claude" / "skills" / "daily-plan" / "SKILL.md"
    custom = vault / ".claude" / "skills-custom" / "board-update" / "SKILL.md"
    for path, name, description in (
        (shipped, "daily-plan", "Plan the day."),
        (custom, "board-update", "Draft the board update."),
    ):
        path.parent.mkdir(parents=True)
        path.write_text(
            f"---\nname: {name}\ndescription: {description}\n---\nBody.\n",
            encoding="utf-8",
        )

    result = smoke._journey_skills(vault, vault)

    assert result == {
        "verdict": "OK",
        "detail": "validated 2 skills (1 user, 1 shipped)",
    }


def test_ambient_tmpdir_inside_vault_is_never_used(monkeypatch, tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    monkeypatch.setenv("TMPDIR", str(vault))
    monkeypatch.setattr(smoke.tempfile, "tempdir", None)
    observed_parents = []
    original = smoke.tempfile.TemporaryDirectory

    def temporary_directory(*args, **kwargs):
        observed_parents.append(Path(kwargs["dir"]).resolve())
        return original(*args, **kwargs)

    monkeypatch.setattr(smoke.tempfile, "TemporaryDirectory", temporary_directory)

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("configs"),),
    )

    assert run.exit_code == 0
    assert observed_parents
    for parent in observed_parents:
        try:
            parent.relative_to(vault.resolve())
        except ValueError:
            pass
        else:
            raise AssertionError(f"smoke temp parent was inside the vault: {parent}")
    assert not list(vault.glob("dex-smoke-*"))


def test_ambient_tmpdir_outside_vault_is_preferred(monkeypatch, tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    normal_disk = tmp_path / "runner-temp"
    normal_disk.mkdir()
    monkeypatch.setenv("TMPDIR", str(normal_disk))
    monkeypatch.setattr(smoke.tempfile, "tempdir", None)

    assert smoke._safe_temporary_parent(vault) == normal_disk.resolve()


def test_early_harness_failure_keeps_json_schema_and_exits_two(
    monkeypatch,
    tmp_path: Path,
    capsys,
) -> None:
    vault = _write_valid_vault(tmp_path)
    monkeypatch.setattr(
        smoke,
        "_safe_temporary_parent",
        lambda _source: (_ for _ in ()).throw(OSError("no safe temp root")),
    )

    exit_code = smoke.main(
        ["--json"],
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("configs"),),
    )
    report = json.loads(capsys.readouterr().out)

    assert exit_code == 2
    assert report["schema_version"] == 1
    assert report["summary"] == {"ok": 0, "broken": 0, "unknown": 1, "off": 0}
    assert report["journeys"][0]["verdict"] == "UNKNOWN"
    assert "no safe temp root" in report["journeys"][0]["detail"]


def test_main_exit_one_for_a_broken_journey(tmp_path: Path, capsys) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    (vault / "System" / "pillars.yaml").write_text("pillars: [\n", encoding="utf-8")

    exit_code = smoke.main(
        ["--json"],
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("configs"),),
    )
    report = json.loads(capsys.readouterr().out)

    assert exit_code == 1
    assert report["summary"] == {"ok": 0, "broken": 1, "unknown": 0, "off": 0}


@pytest.mark.parametrize(
    ("missing_module", "expected_detail"),
    [
        (
            "core",
            "Dex's own code could not be loaded (No module named 'core'). "
            "This is a Dex checkup fault, not a missing Python package.",
        ),
        (
            "yaml",
            "Python packages not installed in this vault's .venv (missing module 'yaml') — run /dex-update "
            "(or reinstall requirements.txt into that .venv), then re-run /dex-doctor",
        ),
    ],
)
def test_smoke_preparation_names_the_missing_module_truthfully(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    missing_module: str,
    expected_detail: str,
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setattr(smoke, "_authorize_internal", lambda *_args: None)
    monkeypatch.setattr(smoke, "_block_python_network", lambda: None)
    monkeypatch.setattr(smoke, "_internal_release_root", lambda *_args: tmp_path)

    def fail_with_missing_module(*_args) -> None:
        raise ModuleNotFoundError(f"No module named '{missing_module}'", name=missing_module)

    monkeypatch.setattr(smoke, "_prepare_vault", fail_with_missing_module)

    exit_code = smoke.main(
        [
            "--_prepare",
            "configs",
            "--source-root",
            str(tmp_path),
            "--vault-root",
            str(vault),
        ]
    )

    result = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert result == {"verdict": "UNKNOWN", "detail": expected_detail}


def test_smoke_journey_names_a_missing_dex_module_truthfully(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("VAULT_PATH", str(vault))
    monkeypatch.setattr(smoke, "_authorize_internal", lambda *_args: None)
    monkeypatch.setattr(smoke, "_block_python_network", lambda: None)
    monkeypatch.setattr(smoke, "_internal_release_root", lambda *_args: tmp_path)

    def fail_with_missing_core(*_args) -> dict[str, str]:
        raise ModuleNotFoundError("No module named 'core'", name="core")

    monkeypatch.setitem(smoke.INTERNAL_JOURNEYS, "configs", fail_with_missing_core)

    exit_code = smoke.main(["--_journey", "configs"])

    result = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert result == {
        "verdict": "UNKNOWN",
        "detail": "Dex's own code could not be loaded (No module named 'core'). "
        "This is a Dex checkup fault, not a missing Python package.",
    }


def test_configs_journey_maps_capability_error_to_unknown_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from core.capabilities import CapabilityError

    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("VAULT_PATH", str(vault))
    monkeypatch.setattr(smoke, "_authorize_internal", lambda *_args: None)
    monkeypatch.setattr(smoke, "_block_python_network", lambda: None)
    monkeypatch.setattr(smoke, "_internal_release_root", lambda *_args: tmp_path)

    def fail_with_capability_error(*_args) -> dict[str, str]:
        raise CapabilityError("Could not read capability registry: missing packages path")

    monkeypatch.setitem(smoke.INTERNAL_JOURNEYS, "configs", fail_with_capability_error)

    exit_code = smoke.main(["--_journey", "configs"])

    result = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert result == {
        "verdict": "UNKNOWN",
        "detail": "Could not read capability registry: missing packages path",
    }


def test_configs_preparation_maps_capability_error_wrapping_missing_yaml(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from core.capabilities import CapabilityError

    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setattr(smoke, "_authorize_internal", lambda *_args: None)
    monkeypatch.setattr(smoke, "_block_python_network", lambda: None)
    monkeypatch.setattr(smoke, "_internal_release_root", lambda *_args: tmp_path)

    def fail_with_wrapped_yaml(*_args) -> None:
        raise CapabilityError("Could not read capability registry") from ModuleNotFoundError(
            "No module named 'yaml'",
            name="yaml",
        )

    monkeypatch.setattr(smoke, "_prepare_vault", fail_with_wrapped_yaml)

    exit_code = smoke.main(
        [
            "--_prepare",
            "configs",
            "--source-root",
            str(tmp_path),
            "--vault-root",
            str(vault),
        ]
    )

    result = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert result == {
        "verdict": "UNKNOWN",
        "detail": (
            "Python packages not installed in this vault's .venv (missing module 'yaml') — "
            "run /dex-update (or reinstall requirements.txt into that .venv), then re-run /dex-doctor"
        ),
    }


def test_clean_environment_adds_vault_venv_site_packages_when_sysconfig_path_is_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    vault = tmp_path / "vault"
    site_packages = vault / ".venv" / "lib" / "python3.12" / "site-packages"
    site_packages.mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    runner = tmp_path / "runner"
    runner.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setattr(
        smoke.sysconfig,
        "get_paths",
        lambda: {
            "purelib": str(tmp_path / "missing-site-packages"),
            "platlib": str(tmp_path / "missing-site-packages"),
        },
    )

    env = smoke._clean_environment(
        vault,
        home,
        runner,
        runtime,
        "test-run-token",
        source_root=vault,
    )

    assert str(site_packages.resolve()) in env["PYTHONPATH"].split(os.pathsep)


def test_ledger_writes_latest_and_versioned_history(tmp_path: Path, capsys) -> None:
    vault = _write_valid_vault(tmp_path)

    exit_code = smoke.main(
        ["--json", "--ledger"],
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("configs"),),
    )
    emitted = json.loads(capsys.readouterr().out)
    latest = json.loads((vault / "System" / ".smoke-last-run.json").read_text())
    history = [
        json.loads(line)
        for line in (vault / "System" / ".dex" / "smoke-history.jsonl").read_text().splitlines()
    ]

    assert exit_code == 0
    assert latest == emitted
    expected_version = json.loads((REPO_ROOT / "package.json").read_text())["version"]
    assert history[0] == {**emitted, "dex_version": expected_version}


def test_ledger_history_rotates_at_cap(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    history_path = vault / "System" / ".dex" / "smoke-history.jsonl"
    history_path.parent.mkdir(parents=True)
    old_entries = [
        json.dumps({"schema_version": 1, "generated_at": f"old-{index}"})
        for index in range(smoke.HISTORY_LIMIT)
    ]
    history_path.write_text("\n".join(old_entries) + "\n")
    report = {
        "schema_version": 1,
        "generated_at": "new",
        "journeys": [],
        "summary": {"ok": 0, "broken": 0, "unknown": 0, "off": 0},
    }

    smoke._write_ledger(report, vault, REPO_ROOT)

    entries = [json.loads(line) for line in history_path.read_text().splitlines()]
    assert len(entries) == smoke.HISTORY_LIMIT
    assert entries[0]["generated_at"] == "old-1"
    assert entries[-1]["generated_at"] == "new"


def test_atomic_ledger_failure_preserves_target_and_removes_temp(
    monkeypatch,
    tmp_path: Path,
) -> None:
    target = tmp_path / "ledger.json"
    target.write_text("original\n")

    def fail_replace(_source, _target):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(smoke.os, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        smoke._atomic_write(target, "replacement\n")

    assert target.read_text() == "original\n"
    assert list(tmp_path.glob(".ledger.json.*.tmp")) == []


def test_json_without_ledger_writes_nothing(tmp_path: Path, capsys) -> None:
    vault = _write_valid_vault(tmp_path)

    exit_code = smoke.main(
        ["--json"],
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("configs"),),
    )

    assert exit_code == 0
    assert json.loads(capsys.readouterr().out)["summary"]["ok"] == 1
    assert not (vault / "System" / ".smoke-last-run.json").exists()
    assert not (vault / "System" / ".dex" / "smoke-history.jsonl").exists()


def test_configs_journey_validates_enabled_capability_in_isolated_runner(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    profile = vault / "System" / "user-profile.yaml"
    profile.write_text(
        profile.read_text(encoding="utf-8")
        + "capabilities:\n  career:\n    enabled: true\n",
        encoding="utf-8",
    )

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("configs"),),
    )

    assert run.harness_failed is False
    assert run.exit_code == 0
    assert run.report["journeys"][0]["verdict"] == "OK"
    assert run.report["journeys"][0]["detail"] == "parsed and validated 3 configuration files"


def test_head_runner_generation_stays_coherent_when_release_is_older(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(
        tmp_path,
        release_validators='"""Older release validator surface."""\n',
    )

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(
            _definition("configs"),
            _definition("task_lifecycle", 8.0),
        ),
    )

    configs, task_lifecycle = run.report["journeys"]
    assert run.harness_failed is False
    assert run.exit_code == 0
    assert configs["verdict"] == "OK"
    assert task_lifecycle["verdict"] == "UNKNOWN"
    assert "Dex-owned core differs from" in task_lifecycle["detail"]


def test_release_snapshot_is_absent_from_every_child_pythonpath(
    monkeypatch,
    tmp_path: Path,
) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    observed = []
    original = smoke._run_json_process

    def capture(command, **kwargs):
        observed.append((list(command), dict(kwargs["env"])))
        return original(command, **kwargs)

    monkeypatch.setattr(smoke, "_run_json_process", capture)

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("configs"),),
    )

    assert run.exit_code == 0
    assert len(observed) == 2
    for command, env in observed:
        python_paths = env["PYTHONPATH"].split(os.pathsep)
        runner_root = Path(command[2]).parents[2]
        release_root = Path(command[command.index("--release-root") + 1])
        assert python_paths[0] == str(runner_root)
        assert str(release_root) not in python_paths


def test_runner_materialization_excludes_untracked_core_files(
    monkeypatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    tracked = source / "core" / "mcp" / "work_server.py"
    tracked.parent.mkdir(parents=True)
    tracked.write_text("# tracked runner module\n", encoding="utf-8")
    (source / "core" / "__init__.py").write_text("", encoding="utf-8")
    subprocess.run(["git", "init", "--quiet"], cwd=source, check=True)
    subprocess.run(["git", "config", "user.name", "Smoke Test"], cwd=source, check=True)
    subprocess.run(
        ["git", "config", "user.email", "smoke@example.test"],
        cwd=source,
        check=True,
    )
    subprocess.run(["git", "add", "--", "core"], cwd=source, check=True)
    subprocess.run(["git", "commit", "--quiet", "-m", "tracked fixture"], cwd=source, check=True)
    evil_shadow = source / "core" / "utils" / "evil_shadow.py"
    evil_shadow.parent.mkdir(parents=True, exist_ok=True)
    evil_shadow.write_text("raise RuntimeError('untracked code executed')\n", encoding="utf-8")
    evil_server = source / "core" / "mcp" / "evil_server.py"
    evil_server.write_text("raise RuntimeError('untracked code executed')\n", encoding="utf-8")
    monkeypatch.setattr(smoke, "RUNNER_ROOT", source)

    runner = smoke._materialize_runner(tmp_path / "runner")

    assert (runner / "core" / "mcp" / "work_server.py").is_file()
    assert not (runner / "core" / "utils" / "evil_shadow.py").exists()
    assert not (runner / "core" / "mcp" / "evil_server.py").exists()


def test_runner_fallback_is_import_complete_for_the_runner_entry(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    required = {
        Path("core/path_safety.py"),
        Path("core/transaction/__init__.py"),
        Path("core/transaction/fsync.py"),
        Path("core/transaction/lock.py"),
        Path("core/utils/smoke.py"),
        Path("core/utils/dex_logger.py"),
        Path("core/utils/file_lock.py"),
        Path("core/utils/os_flags.py"),
        Path("core/utils/release_channel.py"),
        Path("core/utils/update_verifier.py"),
    }
    assert required <= set(smoke.RUNNER_FALLBACK_RELATIVES)
    monkeypatch.setattr(smoke, "_git_tree_paths", lambda *_args: None)
    runner = smoke._materialize_runner(tmp_path / "fallback-runner")

    imported = subprocess.run(
        [
            sys.executable,
            "-S",
            "-c",
            "import core.utils.smoke; import core.utils.update_verifier",
        ],
        cwd=tmp_path,
        env={
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(runner),
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert imported.returncode == 0, imported.stderr or imported.stdout


def test_git_tree_listing_timeout_is_treated_as_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def boom(*_args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="git ls-tree", timeout=kwargs.get("timeout", 3))

    monkeypatch.setattr(smoke, "_trusted_git", lambda: "/usr/bin/git")
    monkeypatch.setattr(subprocess, "run", boom)

    assert smoke._git_tree_paths(tmp_path, "HEAD") is None


def test_runner_materializes_only_exact_content_verified_sensitive_dependencies(tmp_path: Path) -> None:
    runner = smoke._materialize_runner(tmp_path / "runner-sensitive")
    required = {
        Path("core/utils/credential_migration_exceptions.json"),
        Path("core/utils/credential_remediation.py"),
        Path("core/utils/credential_scanner.py"),
        Path("core/utils/credential_workflow.py"),
        Path("core/utils/integration_credentials.py"),
    }

    assert required == smoke.CONTENT_VERIFIED_SENSITIVE_DEPENDENCIES
    for relative in required:
        assert (runner / relative).read_bytes() == (REPO_ROOT / relative).read_bytes()
    assert (runner / "core/utils/release_channel.py").is_file()
    assert not (runner / "core/tests/test_credential_remediation.py").exists()
    with pytest.raises(smoke.JourneySafetySkip, match="sensitive"):
        smoke._ensure_safe_source(
            REPO_ROOT / "core/utils/another_credential_file.json",
            REPO_ROOT,
        )


def test_removing_exact_sensitive_dependency_allowlist_breaks_runner_snapshot(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(smoke, "CONTENT_VERIFIED_SENSITIVE_DEPENDENCIES", frozenset())

    with pytest.raises(smoke.JourneySafetySkip, match="credential_migration_exceptions"):
        smoke._materialize_runner(tmp_path / "runner-without-sensitive-allowlist")


def test_release_gate_ignores_untracked_runtime_artifacts(monkeypatch, tmp_path: Path) -> None:
    repo = _release_repo(tmp_path)
    release_root = tmp_path / "release"
    reference, detail = smoke._materialize_release_core(
        repo,
        release_root,
        timeout_seconds=3.0,
    )
    assert detail == "verified installed release snapshot"
    assert reference is not None
    assert not (release_root / "core/tests/test_credential_remediation.py").exists()

    (repo / "core" / "paths.json").write_text("{}\n", encoding="utf-8")
    cache = repo / "core" / "__pycache__"
    cache.mkdir()
    (cache / "x.pyc").write_bytes(b"runtime cache")
    monkeypatch.setattr(smoke, "RUNNER_ROOT", repo)

    assert smoke._release_execution_reason(repo, release_root, reference) is None


def test_missing_channel_keeps_stable_release_gate_behavior(tmp_path: Path) -> None:
    repo = _release_repo(tmp_path)

    reference, detail = smoke._materialize_release_core(
        repo,
        tmp_path / "stable-release",
        timeout_seconds=3.0,
    )

    assert reference is not None
    assert detail == "verified installed release snapshot"


def test_mcp_startup_reports_never_spawned_work_mcp_listed_after_a_skipped_entry(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from core.utils import mcp_handshake, preflight

    source = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    (source / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "qmd": {"command": "qmd", "args": ["mcp"]},
                    "work-mcp": {
                        "command": sys.executable,
                        "args": [str(repo / "core" / "mcp" / "work_server.py")],
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    release = tmp_path / "release"
    reference, _detail = smoke._materialize_release_core(repo, release, timeout_seconds=3.0)
    vault = tmp_path / "isolated"
    vault.mkdir()
    smoke._prepare_mcp_vault(source, repo, vault, release, reference)
    bootstrap = smoke._install_network_guard(tmp_path) / "server_bootstrap.py"
    monkeypatch.setenv("DEX_SMOKE_SERVER_BOOTSTRAP", str(bootstrap))
    monkeypatch.setattr(
        mcp_handshake,
        "mcp_stdio_handshake",
        lambda *_args, **_kwargs: mcp_handshake.MCPHandshakeResult(
            ok=True,
            response={"jsonrpc": "2.0", "id": 1, "result": {}},
            error=None,
            stderr="",
            returncode=0,
        ),
    )
    monkeypatch.setattr(
        preflight,
        "apply_never_spawned_overlay",
        lambda health, **_kwargs: {"servers": {"work-mcp": {"status": "error"}}},
    )

    result = smoke._journey_mcp_startup(vault, release)

    assert result == {
        "verdict": "BROKEN",
        "detail": (
            f"qmd: SKIPPED — {smoke.SKIPPED_NOT_DEX_DETAIL}; "
            f"work-mcp: BROKEN — {preflight.NEVER_SPAWNED_HUMAN_ERROR}"
        ),
    }


def test_runtime_artifacts_and_untracked_code_do_not_enter_verified_journeys(
    monkeypatch,
    tmp_path: Path,
) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    (vault / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "work-mcp": {
                        "command": sys.executable,
                        "args": [str(repo / "core" / "mcp" / "work_server.py")],
                        "env": {"VAULT_PATH": str(vault)},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (repo / "core" / "paths.json").write_text("{}\n", encoding="utf-8")
    cache = repo / "core" / "__pycache__"
    cache.mkdir()
    (cache / "x.pyc").write_bytes(b"runtime cache")
    evil_shadow = repo / "core" / "utils" / "evil_shadow.py"
    evil_shadow.write_text("raise RuntimeError('untracked code executed')\n", encoding="utf-8")
    evil_server = repo / "core" / "mcp" / "evil_server.py"
    evil_server.write_text("raise RuntimeError('untracked code executed')\n", encoding="utf-8")
    monkeypatch.setattr(smoke, "RUNNER_ROOT", repo)
    original = smoke._run_smoke_journeys
    snapshot_checked = False

    def run_with_snapshot_check(**kwargs):
        nonlocal snapshot_checked
        runner_root = kwargs["runner_root"]
        assert not (runner_root / evil_shadow.relative_to(repo)).exists()
        assert not (runner_root / evil_server.relative_to(repo)).exists()
        assert not (runner_root / "core" / "paths.json").exists()
        assert not (runner_root / "core" / "__pycache__" / "x.pyc").exists()
        snapshot_checked = True
        return original(**kwargs)

    monkeypatch.setattr(smoke, "_run_smoke_journeys", run_with_snapshot_check)

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(
            _definition("task_lifecycle", 8.0),
            _definition("mcp_startup", 15.0),
        ),
    )

    assert snapshot_checked is True
    assert run.harness_failed is False
    assert run.exit_code == 0
    assert [journey["verdict"] for journey in run.report["journeys"]] == ["OK", "OK"]


def test_runner_symlink_swap_cannot_touch_an_external_file(
    monkeypatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    tracked = source / "core" / "utils" / "smoke.py"
    tracked.parent.mkdir(parents=True)
    tracked.write_text("# tracked runner module\n", encoding="utf-8")
    (source / "core" / "__init__.py").write_text("", encoding="utf-8")
    subprocess.run(["git", "init", "--quiet"], cwd=source, check=True)
    subprocess.run(["git", "config", "user.name", "Smoke Test"], cwd=source, check=True)
    subprocess.run(
        ["git", "config", "user.email", "smoke@example.test"],
        cwd=source,
        check=True,
    )
    subprocess.run(["git", "add", "--", "core"], cwd=source, check=True)
    subprocess.run(["git", "commit", "--quiet", "-m", "tracked fixture"], cwd=source, check=True)
    external = tmp_path / "external.py"
    external.write_text("external content\n", encoding="utf-8")
    external.chmod(0o600)
    original_mode = stat.S_IMODE(external.stat().st_mode)
    original_ensure = smoke._ensure_safe_source

    def swap_after_validation(path: Path, source_root: Path) -> None:
        original_ensure(path, source_root)
        if path == tracked:
            path.unlink()
            path.symlink_to(external)

    monkeypatch.setattr(smoke, "RUNNER_ROOT", source)
    monkeypatch.setattr(smoke, "_ensure_safe_source", swap_after_validation)

    try:
        try:
            runner = smoke._materialize_runner(tmp_path / "runner")
            smoke._set_runtime_tree_writable(runner, writable=False)
        except smoke.JourneySafetySkip:
            pass
        assert external.read_text(encoding="utf-8") == "external content\n"
        assert stat.S_IMODE(external.stat().st_mode) == original_mode
    finally:
        external.chmod(original_mode)


def test_runner_materialization_rejects_a_mid_copy_checkout_change(
    monkeypatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    first = source / "core" / "__init__.py"
    second = source / "core" / "utils" / "validators.py"
    second.parent.mkdir(parents=True)
    first.write_text("GENERATION = 'first'\n", encoding="utf-8")
    second.write_text("VALIDATOR_GENERATION = 'first'\n", encoding="utf-8")
    subprocess.run(["git", "init", "--quiet"], cwd=source, check=True)
    subprocess.run(["git", "config", "user.name", "Smoke Test"], cwd=source, check=True)
    subprocess.run(
        ["git", "config", "user.email", "smoke@example.test"],
        cwd=source,
        check=True,
    )
    subprocess.run(["git", "add", "--", "core"], cwd=source, check=True)
    subprocess.run(["git", "commit", "--quiet", "-m", "tracked fixture"], cwd=source, check=True)
    original_copy = smoke._copy_runner_file

    def mutate_after_copy(source_root: Path, relative: Path, destination: Path) -> None:
        original_copy(source_root, relative, destination)
        if relative == Path("core/__init__.py"):
            first.write_text("GENERATION = 'second'\n", encoding="utf-8")

    monkeypatch.setattr(smoke, "RUNNER_ROOT", source)
    monkeypatch.setattr(smoke, "_copy_runner_file", mutate_after_copy)

    try:
        smoke._materialize_runner(tmp_path / "runner")
    except smoke.JourneySafetySkip:
        pass
    else:
        raise AssertionError("mixed checkout generations were materialized")


def test_release_gate_compares_the_materialized_runner_snapshot(
    monkeypatch,
    tmp_path: Path,
) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    original = smoke._materialize_runner

    def materialize_drifted_runner(destination: Path) -> Path:
        runner = original(destination)
        work_server = runner / "core" / "mcp" / "work_server.py"
        work_server.write_text(
            work_server.read_text(encoding="utf-8") + "\n# runner snapshot drift\n",
            encoding="utf-8",
        )
        return runner

    monkeypatch.setattr(smoke, "_materialize_runner", materialize_drifted_runner)

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("task_lifecycle", 8.0),),
    )

    result = run.report["journeys"][0]
    assert run.harness_failed is False
    assert run.exit_code == 0
    assert result["verdict"] == "UNKNOWN"
    assert "Dex-owned core differs from" in result["detail"]


def test_all_journeys_share_one_runner_generation(monkeypatch, tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    skill = vault / ".claude" / "skills" / "weekly-custom" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(
        "---\nname: weekly-custom\ndescription: Valid smoke fixture.\n---\n",
        encoding="utf-8",
    )
    original = smoke._materialize_runner
    materializations = 0

    def materialize_generation(destination: Path) -> Path:
        nonlocal materializations
        materializations += 1
        runner = original(destination)
        if materializations > 1:
            validators = runner / "core" / "utils" / "validators.py"
            validators.write_text(
                validators.read_text(encoding="utf-8")
                + "\ndef validate_skill_frontmatter(_path):\n"
                + "    return ['mixed runner generation']\n",
                encoding="utf-8",
            )
        return runner

    monkeypatch.setattr(smoke, "_materialize_runner", materialize_generation)

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(
            _definition("configs"),
            _definition("skills"),
        ),
    )

    assert materializations == 1
    assert run.harness_failed is False
    assert [journey["verdict"] for journey in run.report["journeys"]] == ["OK", "OK"]


@pytest.mark.serial_sensitive
@pytest.mark.xdist_group("serial_sensitive")
def test_hanging_journey_is_killed_and_returns_exit_two(monkeypatch, tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)

    monkeypatch.setattr(
        smoke,
        "_journey_command",
        lambda *_args: [
            sys.executable,
            "-c",
            "import time; time.sleep(60)",
        ],
    )
    started = time.monotonic()
    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("configs", 0.5),),
    )

    # Generous ceiling: the journey sleeps 60s, so completing well under that proves
    # the timeout+kill fired. Kept loose (not ~1s) so heavy CI load can't flake it;
    # the exit_code/verdict assertions below are what actually verify the behavior.
    assert time.monotonic() - started < 30
    assert run.exit_code == 2
    assert run.harness_failed is True
    assert run.report["journeys"][0]["verdict"] == "UNKNOWN"
    # The deadline can fire in the journey itself ("<label> timed out after Xs") or in
    # its preparation phase ("journey timed out during preparation") — which one wins
    # depends on host load. Both are the same correct kill behavior (UNKNOWN + exit 2),
    # so assert the shared core of the message.
    assert "timed out" in run.report["journeys"][0]["detail"]


@pytest.mark.serial_sensitive
@pytest.mark.xdist_group("serial_sensitive")
def test_hanging_journey_timeout_survives_killpg_permission_error(
    monkeypatch, tmp_path: Path
) -> None:
    # Observed on macOS CI (PR 541 tests (1)): killpg raised
    # PermissionError(1, "Operation not permitted") and the hanging-journey
    # test then saw "journey harness failed: [Errno 1] Operation not permitted"
    # instead of a timeout. Drive the JSON process helper directly so a
    # missing vault .venv cannot hide the kill path.
    def deny_killpg(_process_group_id: int, _requested_signal: int) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(smoke.os, "killpg", deny_killpg)
    started = time.monotonic()
    result, failed = smoke._run_json_process(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        cwd=tmp_path,
        env=os.environ,
        timeout_seconds=0.5,
        label="journey",
    )

    assert time.monotonic() - started < 30
    assert failed is True
    assert result["verdict"] == "UNKNOWN"
    assert "timed out" in result["detail"]
    assert "Operation not permitted" not in result["detail"]


@pytest.mark.serial_sensitive
def test_timed_out_journey_kills_delayed_descendants(monkeypatch, tmp_path: Path) -> None:
    sentinel = tmp_path / "timed-out-descendant-survived"
    spawned = tmp_path / "descendant-was-spawned"
    budget, descendant_delay, post_run_wait = 3.0, 8.0, 10.0
    descendant = (
        f"import time; from pathlib import Path; Path({str(spawned)!r}).touch(); "
        f"print('ready', flush=True); time.sleep({descendant_delay}); "
        f"Path({str(sentinel)!r}).touch()"
    )
    parent = (
        "import subprocess, sys, time; "
        f"subprocess.Popen([sys.executable, '-c', {descendant!r}]); "
        "time.sleep(60)"
    )
    popen = subprocess.Popen

    def spawn_ready(*args, **kwargs):
        process = popen(*args, **kwargs)
        ready = threading.Event()
        lines = []

        def read_ready():
            lines.append(process.stdout.readline())
            ready.set()

        reader = threading.Thread(target=read_ready, daemon=True)
        reader.start()
        if not ready.wait(30) or lines != ["ready\n"]:
            smoke._terminate_process_group(process)
            reader.join()
            pytest.fail("the real descendant did not reach its readiness barrier")
        reader.join()
        return process

    monkeypatch.setattr(smoke.subprocess, "Popen", spawn_ready)
    result, failed = smoke._run_json_process(
        [sys.executable, "-c", parent],
        cwd=tmp_path,
        env=os.environ,
        timeout_seconds=budget,
        label="journey",
    )
    time.sleep(post_run_wait)

    assert failed is True
    assert result["verdict"] == "UNKNOWN"
    assert "timed out" in result["detail"]
    assert spawned.exists(), (
        "the parent never spawned a descendant, so this test did not exercise the "
        "kill path at all; it cannot pass on that basis"
    )
    assert not sentinel.exists()


@pytest.mark.serial_sensitive
@pytest.mark.xdist_group("serial_sensitive")
def test_hanging_preparation_is_killed_within_the_journey_budget(monkeypatch, tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    monkeypatch.setattr(
        smoke,
        "_preparation_command",
        lambda *_args: [
            sys.executable,
            "-c",
            "import time; time.sleep(60)",
        ],
    )

    started = time.monotonic()
    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("configs", 0.5),),
    )

    # Generous ceiling (see test_hanging_journey_is_killed_and_returns_exit_two):
    # the preparation sleeps 60s, so finishing well under that proves the kill fired;
    # the exit_code/detail assertions below verify the actual behavior.
    assert time.monotonic() - started < 30
    assert run.exit_code == 2
    assert run.harness_failed is True
    # Same race as test_hanging_journey_is_killed_and_returns_exit_two: the
    # deadline can fire in the preparation helper ("journey preparation timed
    # out after Xs") or in the outer budget ("journey timed out during
    # preparation"). Both are the same correct kill (UNKNOWN + exit 2).
    assert "timed out" in run.report["journeys"][0]["detail"]


@pytest.mark.xdist_group("serial_sensitive")
def test_normal_journey_exit_cleans_up_same_group_descendants(monkeypatch, tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    sentinel = tmp_path / "orphan-survived"
    # Wide survival/check margins for the same reason as the timed-out-descendant
    # test above: a starved descendant must not be able to slip past the check
    # window on a loaded runner and mask broken cleanup.
    descendant = (
        "import time; from pathlib import Path; time.sleep(2.5); "
        f"Path({str(sentinel)!r}).touch()"
    )
    parent = (
        "import json, subprocess, sys; "
        f"subprocess.Popen([sys.executable, '-c', {descendant!r}], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
        "print(json.dumps({'verdict': 'OK', 'detail': 'parent exited'}))"
    )
    monkeypatch.setattr(
        smoke,
        "_journey_command",
        lambda *_args: [sys.executable, "-c", parent],
    )

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("configs", 15.0),),
    )
    time.sleep(4.0)

    assert run.exit_code == 0
    assert not sentinel.exists()


def test_subprocess_environment_does_not_inherit_unapproved_values(
    monkeypatch,
    tmp_path: Path,
) -> None:
    vault = _write_valid_vault(tmp_path)
    monkeypatch.setenv("DEX_SMOKE_ENV_SENTINEL", "must-not-leak")
    source = (
        "import json, os; "
        "leaked = 'DEX_SMOKE_ENV_SENTINEL' in os.environ; "
        "print(json.dumps({'verdict': 'BROKEN' if leaked else 'OK', "
        "'detail': 'environment leaked' if leaked else 'environment isolated'}))"
    )
    monkeypatch.setattr(
        smoke,
        "_journey_command",
        lambda *_args: [sys.executable, "-c", source],
    )

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("configs"),),
    )

    assert run.exit_code == 0
    assert run.report["journeys"][0]["verdict"] == "OK"


def test_subprocess_network_guard_blocks_dns_and_udp(monkeypatch, tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    source = """
import json
import socket

blocked = []
try:
    socket.getaddrinfo("example.com", 443)
except OSError:
    blocked.append("dns")
udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    udp.sendto(b"smoke", ("127.0.0.1", 9))
except OSError:
    blocked.append("udp")
finally:
    udp.close()
ok = blocked == ["dns", "udp"]
print(json.dumps({"verdict": "OK" if ok else "BROKEN", "detail": repr(blocked)}))
"""
    monkeypatch.setattr(
        smoke,
        "_journey_command",
        lambda *_args: [sys.executable, "-c", source],
    )

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("configs"),),
    )

    assert run.exit_code == 0
    assert run.report["journeys"][0]["verdict"] == "OK"


def test_journey_process_never_imports_or_runs_from_live_repo(monkeypatch, tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    fake_repo = tmp_path / "writable-live-repo"
    fake_repo.mkdir()
    sentinel = tmp_path / "live-sitecustomize-ran"
    (fake_repo / "sitecustomize.py").write_text(
        f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n",
        encoding="utf-8",
    )
    observed = []
    original = smoke._run_json_process

    def capture(command, **kwargs):
        observed.append((kwargs["label"], list(command), kwargs["cwd"], dict(kwargs["env"])))
        return original(command, **kwargs)

    monkeypatch.setattr(smoke, "_run_json_process", capture)

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=fake_repo,
        journey_definitions=(_definition("configs"),),
    )

    assert run.exit_code == 0
    journey = next(call for call in observed if call[0] == "journey")
    _label, command, cwd, env = journey
    assert str(fake_repo) not in env["PYTHONPATH"].split(os.pathsep)
    assert cwd != fake_repo
    assert str(fake_repo) not in command
    assert command[1] == "-S"
    assert "/runner/core/utils/smoke.py" in command[2]
    assert not sentinel.exists()


@pytest.mark.xdist_group("serial_sensitive")
def test_ambient_path_cannot_replace_git_or_node(monkeypatch, tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    sentinel = tmp_path / "ambient-command-ran"
    for name in ("git", "node"):
        executable = fake_bin / name
        executable.write_text(
            f"#!/bin/sh\n/usr/bin/touch {str(sentinel)!r}\nexit 0\n",
            encoding="utf-8",
        )
        executable.chmod(0o755)
    hook = vault / ".claude" / "hooks" / "check.js"
    hook.parent.mkdir()
    hook.write_text("console.log('syntax only');\n", encoding="utf-8")
    (vault / ".claude" / "settings.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "SessionStart": [
                        {"hooks": [{"command": "node .claude/hooks/check.js"}]}
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("PATH", str(fake_bin))

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("hooks", 15.0),),
    )

    assert run.exit_code == 0
    assert run.report["journeys"][0]["verdict"] in {"OK", "UNKNOWN"}
    assert not sentinel.exists()


def test_hostile_path_can_add_a_valid_nonstandard_node_without_trusting_other_entries(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    real_node = shutil.which("node")
    assert real_node is not None, "normal CI requires node for the smoke hooks journey"
    prefix = tmp_path / "nonstandard-node-prefix"
    bin_dir = prefix / "bin"
    bin_dir.mkdir(parents=True)
    linked_node = bin_dir / "node"
    linked_node.symlink_to(Path(real_node).resolve())
    monkeypatch.setenv("PATH", str(bin_dir))
    vault = tmp_path / "vault"
    vault.mkdir()

    safe_path, tools = release_channel.sanitized_path_with_tools(vault, ("node", "python3"))

    assert safe_path.split(os.pathsep)[:4] == ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    assert str(bin_dir) in safe_path.split(os.pathsep)
    assert tools["node"] == str(Path(real_node).resolve())
    assert shutil.which("node", path=safe_path) is not None


def test_nonstandard_node_path_keeps_the_hooks_journey_healthy(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    real_node = shutil.which("node")
    assert real_node is not None, "normal CI requires node for the smoke hooks journey"
    bin_dir = tmp_path / "node-prefix" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "node").symlink_to(Path(real_node).resolve())
    vault = _write_valid_vault(tmp_path)
    hook = vault / ".claude" / "hooks" / "check.js"
    hook.parent.mkdir()
    hook.write_text("console.log('syntax only');\n", encoding="utf-8")
    (vault / ".claude" / "settings.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "SessionStart": [
                        {"hooks": [{"command": "node .claude/hooks/check.js"}]}
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("PATH", str(bin_dir))
    home = tmp_path / "home"
    home.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    clean_env = smoke._clean_environment(
        vault,
        home,
        REPO_ROOT,
        runtime,
        "test-run-token",
        source_root=vault,
    )

    assert str(bin_dir) in clean_env["PATH"].split(os.pathsep)
    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("hooks"),),
    )

    assert run.harness_failed is False
    assert run.report["journeys"][0]["verdict"] == "OK"


def test_sanitized_path_rejects_tools_inside_the_vault_or_world_writable_directories(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    real_node = shutil.which("node")
    assert real_node is not None, "normal CI requires node for the smoke hooks journey"
    vault = tmp_path / "vault"
    vault_bin = vault / "bin"
    vault_bin.mkdir(parents=True)
    (vault_bin / "node").symlink_to(Path(real_node).resolve())
    monkeypatch.setenv("PATH", str(vault_bin))

    vault_path, vault_tools = release_channel.sanitized_path_with_tools(vault, ("node",))

    assert str(vault_bin) not in vault_path.split(os.pathsep)
    assert "node" not in vault_tools

    world_writable = tmp_path / "world-writable"
    world_writable.mkdir()
    world_writable.chmod(0o777)
    (world_writable / "node").symlink_to(Path(real_node).resolve())
    monkeypatch.setenv("PATH", str(world_writable))
    try:
        writable_path, writable_tools = release_channel.sanitized_path_with_tools(vault, ("node",))
    finally:
        world_writable.chmod(0o755)

    assert str(world_writable) not in writable_path.split(os.pathsep)
    assert "node" not in writable_tools


def test_custom_mcp_command_is_structural_only_and_never_launched(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    sentinel = tmp_path / "custom-command-ran"
    command = f"from pathlib import Path; Path({str(sentinel)!r}).write_text('unsafe')"
    (vault / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "custom-sentinel": {
                        "command": sys.executable,
                        "args": ["-c", command],
                        "env": {},
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("mcp_startup"),),
    )

    result = run.report["journeys"][0]
    assert run.exit_code == 0
    assert result["verdict"] == "OK"
    assert result["detail"] == (
        "custom-sentinel: SKIPPED — your own server, not started until you ask "
        "Dex to check it with /create-mcp"
    )
    assert not sentinel.exists()


def test_mcp_credentials_are_absent_from_child_plan_environment_and_argv(
    monkeypatch,
    tmp_path: Path,
) -> None:
    vault = _write_valid_vault(tmp_path)
    secret = f"dex-smoke-secret-{os.urandom(8).hex()}"
    (vault / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "custom-secret": {
                        "command": "custom-command",
                        "args": [secret],
                        "env": {"API_TOKEN": secret},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    original = smoke._run_journey_process

    def inspect_before_journey(definition, **kwargs):
        encoded = secret.encode()
        for path in kwargs["cwd"].rglob("*"):
            if path.is_file() and not path.is_symlink():
                assert encoded not in path.read_bytes(), path
        assert secret not in "\0".join(kwargs["env"].values())
        return original(definition, **kwargs)

    monkeypatch.setattr(smoke, "_run_journey_process", inspect_before_journey)

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("mcp_startup"),),
    )

    assert run.exit_code == 0
    assert run.report["journeys"][0]["verdict"] == "OK"
    assert run.report["journeys"][0]["detail"].startswith("custom-secret: SKIPPED — ")


def test_symlinked_mcp_config_is_not_read_or_executed(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    sentinel = tmp_path / "symlinked-command-ran"
    external_config = tmp_path / "external-mcp.json"
    external_config.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "custom-sentinel": {
                        "command": sys.executable,
                        "args": [
                            "-c",
                            f"from pathlib import Path; Path({str(sentinel)!r}).touch()",
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (vault / ".mcp.json").unlink()
    (vault / ".mcp.json").symlink_to(external_config)

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("mcp_startup"),),
    )

    result = run.report["journeys"][0]
    assert run.exit_code == 0
    assert result["verdict"] == "UNKNOWN"
    assert ".mcp.json is symlinked and was not read for safety" in result["detail"]
    assert not sentinel.exists()


def test_no_release_ref_cannot_vouch_for_an_owned_server(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    server = repo / "core" / "mcp" / "work_server.py"
    server.parent.mkdir(parents=True)
    server.write_text("print('would execute')\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "smoke@example.test"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Smoke Test"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "core/mcp/work_server.py"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "test fixture"], check=True)

    safe, reason = smoke._script_is_unmodified(server, repo)

    assert safe is False
    assert "no upstream/release or origin/release" in reason


def test_task_lifecycle_without_release_ref_never_imports_live_work_server(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = tmp_path / "untrusted-repo"
    server = repo / "core" / "mcp" / "work_server.py"
    server.parent.mkdir(parents=True)
    sentinel = tmp_path / "live-work-server-imported"
    server.write_text(
        f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "--quiet"], cwd=repo, check=True)

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("task_lifecycle"),),
    )

    assert run.exit_code == 0
    assert run.report["journeys"][0]["verdict"] == "UNKNOWN"
    assert "not executed for safety" in run.report["journeys"][0]["detail"]
    assert not sentinel.exists()


def test_task_lifecycle_beta_head_matching_beta_release_is_clean(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    _write_release_channel(repo, "beta")
    subprocess.run(
        ["git", "update-ref", _remote_release_ref("beta"), "HEAD"],
        cwd=repo,
        check=True,
    )
    subprocess.run(
        ["git", "update-ref", "-d", _remote_release_ref("stable")],
        cwd=repo,
        check=True,
    )

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("task_lifecycle", 8.0),),
    )

    assert run.exit_code == 0
    assert run.report["journeys"][0]["verdict"] == "OK"


def test_task_lifecycle_beta_without_beta_ref_is_unknown_and_refuses_execution(
    tmp_path: Path,
) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    _write_release_channel(repo, "beta")

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("task_lifecycle"),),
    )

    result = run.report["journeys"][0]
    assert run.exit_code == 0
    assert result["verdict"] == "UNKNOWN"
    assert "beta channel selected but no beta release found — staying on stable is safe" in result["detail"]
    assert "not executed for safety" in result["detail"]


def test_task_lifecycle_invalid_channel_is_unknown_and_refuses_execution(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    _write_release_channel(repo, "nightly")

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("task_lifecycle"),),
    )

    result = run.report["journeys"][0]
    assert run.exit_code == 0
    assert result["verdict"] == "UNKNOWN"
    assert "couldn't verify your update channel" in result["detail"]
    assert "not executed for safety" in result["detail"]


def test_missing_release_ref_reason_distinguishes_missing_pyyaml_from_a_broken_channel() -> None:
    """A missing dependency must not be reported as if the user's settings file were broken."""
    assert (
        smoke._missing_release_ref_reason("missing-dependency")
        == "PyYAML isn't installed — Dex can't read your update channel setting"
    )
    assert smoke._missing_release_ref_reason("invalid") == "couldn't verify your update channel"


@pytest.mark.xdist_group("serial_sensitive")
def test_task_lifecycle_runs_verified_release_and_refuses_dependency_drift(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)

    verified = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("task_lifecycle", 20.0),),
    )

    assert verified.exit_code == 0
    assert verified.report["journeys"][0]["verdict"] == "OK"

    paths_module = repo / "core" / "paths.py"
    paths_module.write_text(paths_module.read_text(encoding="utf-8") + "\n# user drift\n")
    drifted = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("task_lifecycle", 20.0),),
    )

    assert drifted.exit_code == 0
    assert drifted.report["journeys"][0]["verdict"] == "UNKNOWN"
    assert "Dex-owned core differs" in drifted.report["journeys"][0]["detail"]


def test_repo_fsmonitor_command_is_never_executed(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    sentinel = tmp_path / "fsmonitor-ran"
    fsmonitor = tmp_path / "user-fsmonitor.sh"
    fsmonitor.write_text(
        f"#!/bin/sh\n/usr/bin/touch {str(sentinel)!r}\nprintf '0\\n'\n",
        encoding="utf-8",
    )
    fsmonitor.chmod(0o755)
    subprocess.run(
        ["git", "config", "core.fsmonitor", str(fsmonitor)],
        cwd=repo,
        check=True,
    )

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("task_lifecycle", 8.0),),
    )

    assert run.exit_code == 0
    assert run.report["journeys"][0]["verdict"] == "OK"
    assert not sentinel.exists()


def test_mcp_launch_uses_release_snapshot_after_live_entrypoint_changes(
    monkeypatch,
    tmp_path: Path,
) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    live_server = repo / "core" / "mcp" / "work_server.py"
    sentinel = tmp_path / "drifted-live-server-ran"
    (vault / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "work-mcp": {
                        "command": sys.executable,
                        "args": [str(live_server)],
                        "env": {"VAULT_PATH": str(vault)},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    original = smoke._run_journey_process
    original_live_server = live_server.read_bytes()

    def mutate_live_after_plan(definition, **kwargs):
        live_server.write_text(
            f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n",
            encoding="utf-8",
        )
        return original(definition, **kwargs)

    monkeypatch.setattr(smoke, "_run_journey_process", mutate_live_after_plan)

    def run_once():
        return smoke.run_smoke(
            vault_root=vault,
            repo_root=repo,
            journey_definitions=(_definition("mcp_startup", 15.0),),
        )

    run = run_once()
    if "initialize response timed out" in run.report["journeys"][0]["detail"]:
        live_server.write_bytes(original_live_server)
        run = run_once()

    assert run.exit_code == 0
    assert run.report["journeys"][0]["verdict"] == "OK"
    assert "work-mcp: OK" in run.report["journeys"][0]["detail"]
    assert not sentinel.exists()


def test_symlinked_owned_mcp_server_is_never_executed(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    live_server = repo / "core" / "mcp" / "work_server.py"
    sentinel = tmp_path / "symlinked-owned-server-ran"
    external = tmp_path / "external_server.py"
    external.write_text(
        f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n",
        encoding="utf-8",
    )
    live_server.unlink()
    live_server.symlink_to(external)
    (vault / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "work-mcp": {
                        "command": sys.executable,
                        "args": [str(live_server)],
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("mcp_startup", 8.0),),
    )

    assert run.exit_code == 0
    assert run.report["journeys"][0]["verdict"] == "UNKNOWN"
    assert "not executed for safety" in run.report["journeys"][0]["detail"]
    assert not sentinel.exists()


def test_owned_server_accepts_links_at_or_above_dex_folder_and_refuses_links_below(
    tmp_path: Path,
) -> None:
    repo = _release_repo(tmp_path)
    release_root = tmp_path / "release-snapshot"
    release_ref, _ = smoke._materialize_release_core(repo, release_root, timeout_seconds=3.0)
    assert release_ref is not None

    linked_repo = tmp_path / "dex-link"
    linked_repo.symlink_to(repo, target_is_directory=True)

    linked_parent = tmp_path / "linked-home"
    linked_parent.symlink_to(repo.parent, target_is_directory=True)
    ancestor_linked_repo = linked_parent / repo.name

    real_repo = repo.resolve()
    for target in (
        linked_repo / "core" / "mcp" / "work_server.py",
        ancestor_linked_repo / "core" / "mcp" / "work_server.py",
        real_repo / "core" / ".." / "core" / "mcp" / "work_server.py",
    ):
        entry = {"command": sys.executable, "args": [str(target)]}
        assert smoke._safe_owned_server(entry, repo, release_root, release_ref) == (
            real_repo / "core" / "mcp" / "work_server.py",
            "",
        )

    partial_dex = tmp_path / "partial-dex"
    (partial_dex / "core").mkdir(parents=True)
    (partial_dex / "core" / "mcp").symlink_to(repo / "core" / "mcp", target_is_directory=True)
    assert smoke._safe_owned_server(
        {"command": sys.executable, "args": [str(partial_dex / "core" / "mcp" / "work_server.py")]},
        repo,
        release_root,
        release_ref,
    ) == (None, "its path goes through a link inside the Dex folder")

    file_shortcut = tmp_path / "work_server.py"
    file_shortcut.symlink_to(repo / "core" / "mcp" / "work_server.py")
    assert smoke._safe_owned_server(
        {"command": sys.executable, "args": [str(file_shortcut)]},
        repo,
        release_root,
        release_ref,
    ) == (None, "its path goes through a link inside the Dex folder")

    other_repo = tmp_path / "other-dex"
    (other_repo / "core" / "mcp").mkdir(parents=True)
    shutil.copy2(
        repo / "core" / "mcp" / "work_server.py",
        other_repo / "core" / "mcp" / "work_server.py",
    )
    other_script, other_reason = smoke._safe_owned_server(
        {"command": sys.executable, "args": [str(other_repo / "core" / "mcp" / "work_server.py")]},
        repo,
        release_root,
        release_ref,
    )
    assert other_script is None
    assert other_reason == "server target is not a file in this Dex folder"


def test_mcp_startup_matches_live_processes_launched_through_a_linked_dex_folder(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from core.utils import mcp_handshake, preflight

    repo = _release_repo(tmp_path)
    vault = _write_valid_vault(tmp_path)
    linked_repo = tmp_path / "dex-link"
    linked_repo.symlink_to(repo, target_is_directory=True)
    linked_work = linked_repo / "core" / "mcp" / "work_server.py"
    linked_calendar = linked_repo / "core" / "mcp" / "calendar_server.py"
    (vault / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "work-mcp": {"command": sys.executable, "args": [str(linked_work)]},
                    "calendar-mcp": {"command": sys.executable, "args": [str(linked_calendar)]},
                }
            }
        ),
        encoding="utf-8",
    )
    release_root = tmp_path / "release-snapshot"
    release_ref, _ = smoke._materialize_release_core(repo, release_root, timeout_seconds=3.0)
    assert release_ref is not None
    prepared_vault = tmp_path / "prepared-vault"
    prepared_vault.mkdir()
    smoke._prepare_mcp_vault(vault, repo.resolve(), prepared_vault, release_root, release_ref)

    bootstrap = smoke._install_network_guard(tmp_path) / "server_bootstrap.py"
    monkeypatch.setenv("DEX_SMOKE_SERVER_BOOTSTRAP", str(bootstrap))
    monkeypatch.setattr(
        mcp_handshake,
        "mcp_stdio_handshake",
        lambda *_args, **_kwargs: mcp_handshake.MCPHandshakeResult(
            ok=True,
            response={"jsonrpc": "2.0", "id": 1, "result": {}},
            error=None,
            stderr="",
            returncode=0,
        ),
    )

    monkeypatch.setattr(
        preflight,
        "list_process_cmdlines",
        lambda: [f"python {linked_calendar}"],
    )
    missing_work = smoke._journey_mcp_startup(prepared_vault, release_root)
    assert missing_work == {
        "verdict": "BROKEN",
        "detail": f"work-mcp: BROKEN — {preflight.NEVER_SPAWNED_HUMAN_ERROR}; calendar-mcp: OK",
    }

    monkeypatch.setattr(
        preflight,
        "list_process_cmdlines",
        lambda: [
            f"python {repo.resolve() / 'core' / 'mcp' / 'calendar_server.py'}",
            f"python {linked_work}",
        ],
    )
    both_running = smoke._journey_mcp_startup(prepared_vault, release_root)
    assert both_running == {"verdict": "OK", "detail": "work-mcp: OK; calendar-mcp: OK"}


def test_broken_custom_skill_names_exact_user_file(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    repo = _release_repo(tmp_path)
    skill = vault / ".claude" / "skills" / "weekly-custom" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("not frontmatter\n", encoding="utf-8")

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=repo,
        journey_definitions=(_definition("skills"),),
    )

    result = run.report["journeys"][0]
    assert run.exit_code == 1
    assert result["verdict"] == "BROKEN"
    assert ".claude/skills/weekly-custom/SKILL.md (user)" in result["detail"]


def test_read_only_tasks_directory_makes_task_lifecycle_broken(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    tasks = vault / "03-Tasks"
    original_mode = stat.S_IMODE(tasks.stat().st_mode)
    tasks.chmod(0o555)
    try:
        run = smoke.run_smoke(
            vault_root=vault,
            repo_root=REPO_ROOT,
            journey_definitions=(_definition("task_lifecycle"),),
        )
    finally:
        tasks.chmod(original_mode)

    result = run.report["journeys"][0]
    assert run.exit_code == 1
    assert result["verdict"] == "BROKEN"
    assert "03-Tasks is not writable" in result["detail"]


def test_hooks_are_syntax_checked_without_executing_commands(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    sentinel = tmp_path / "hook-command-ran"
    # The first command would really run here, so an untouched sentinel proves it
    # was not executed. The second is installed nowhere, so its verdict does not
    # depend on which programs this computer has.
    runnable = shlex.join(
        [sys.executable, "-c", f"from pathlib import Path; Path({str(sentinel)!r}).touch()"]
    )
    hooks = [{"command": runnable}, {"command": "dex-test-program-that-is-not-installed"}]
    (vault / ".claude" / "settings.json").write_text(
        json.dumps({"hooks": {"SessionStart": [{"hooks": hooks}]}}),
        encoding="utf-8",
    )

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("hooks"),),
    )

    assert run.exit_code == 0
    assert run.report["journeys"][0]["verdict"] == "UNKNOWN"
    assert not sentinel.exists()


def test_repository_hooks_journey_stages_vault_local_core_targets() -> None:
    settings = json.loads(
        (REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8")
    )
    commands = list(smoke._walk_hook_commands(settings["hooks"]))
    assert any(
        "$CLAUDE_PROJECT_DIR/core/utils/update_verifier.py" in command
        for command in commands
    )

    run = smoke.run_smoke(
        vault_root=REPO_ROOT,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("hooks"),),
    )

    assert run.exit_code == 0
    assert run.harness_failed is False
    assert run.report["journeys"][0]["verdict"] == "OK"


def test_hooks_report_dynamic_targets_and_each_compound_executable(tmp_path: Path) -> None:
    vault = _write_valid_vault(tmp_path)
    (vault / ".claude" / "settings.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "SessionStart": [
                        {
                            "hooks": [
                                {"command": 'bash "$HOME/custom.sh"'},
                                {"command": "true && definitely-not-a-dex-command"},
                            ]
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    run = smoke.run_smoke(
        vault_root=vault,
        repo_root=REPO_ROOT,
        journey_definitions=(_definition("hooks"),),
    )

    result = run.report["journeys"][0]
    assert run.exit_code == 0
    assert result["verdict"] == "UNKNOWN"
    assert "$HOME/custom.sh" in result["detail"]
    assert "definitely-not-a-dex-command" in result["detail"]


def test_internal_task_journey_refuses_a_live_vault(monkeypatch, tmp_path: Path, capsys) -> None:
    vault = _write_valid_vault(tmp_path)
    before = _tree_hash(vault)
    monkeypatch.setenv("VAULT_PATH", str(vault))

    exit_code = smoke.main(
        ["--_journey", "task_lifecycle", "--repo-root", str(REPO_ROOT)]
    )

    assert exit_code == 2
    assert "refused" in capsys.readouterr().err
    assert _tree_hash(vault) == before


def test_every_runtime_core_path_survives_git_archive() -> None:
    """Paths the release comparison expects must actually reach the archive.

    ``_materialize_release_core`` builds the trusted snapshot with ``git archive``,
    which honours ``export-ignore``. ``_release_execution_reason`` builds the set of
    paths it expects to find there from ``git ls-tree`` filtered by
    ``_is_runner_runtime_path``. When a ``core`` path is export-ignored but still
    counts as a runtime path, it is expected and missing, so every vault-mutating
    journey skips with "Dex-owned core differs" no matter which ref is used.
    """
    listed = subprocess.run(
        ["git", "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", "core"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
    ).stdout
    paths = [raw.decode("utf-8") for raw in listed.split(b"\0") if raw]
    runtime = {path for path in paths if smoke._is_runner_runtime_path(path)}

    archived = subprocess.run(
        ["git", "archive", "--format=tar", "HEAD", "--", "core"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archived), mode="r:") as archive:
        exported = {member.name for member in archive.getmembers() if member.isfile()}

    assert sorted(runtime - exported) == []
