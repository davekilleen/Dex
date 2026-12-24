"""Configured work-mcp with no live process must not stay silent.

When sibling core Python MCP processes are running and Task Manager is listed
but has no process, preflight and Doctor use the never-spawned next-step voice.
An idle machine with no MCP processes stays quiet so this notice cannot
false-alarm a checkup outside a live session. A sibling counts only when it is
this copy's own server running: a program that merely names the file, or
another Dex copy's server, does not.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.utils import doctor, preflight

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write_core_servers(vault: Path, names: tuple[str, ...]) -> dict[str, Path]:
    mcp_dir = vault / "core" / "mcp"
    mcp_dir.mkdir(parents=True)
    scripts = {}
    servers = {}
    for name in names:
        module = preflight.SERVER_MODULES[name]
        script = mcp_dir / module
        script.write_text("# stub module\n", encoding="utf-8")
        scripts[name] = script
        servers[name] = {
            "command": str(vault / ".venv" / "bin" / "python"),
            "args": [str(script)],
        }
    (vault / ".mcp.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    return scripts


def _ok_servers(names: tuple[str, ...]) -> dict[str, dict[str, str]]:
    return {name: {"status": "ok"} for name in names}


def test_never_spawned_when_siblings_live_and_work_mcp_has_no_process(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    scripts = _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))
    cmdlines = [f"python {scripts['calendar-mcp']}"]

    notice = preflight.never_spawned_work_mcp_result(
        _ok_servers(("work-mcp", "calendar-mcp")),
        cmdlines=cmdlines,
    )

    assert notice == {
        "status": "error",
        "error": preflight.NEVER_SPAWNED_HUMAN_ERROR,
        "humanError": preflight.NEVER_SPAWNED_HUMAN_ERROR,
    }


def _disable_proc_process_table(monkeypatch) -> None:
    original_is_dir = Path.is_dir

    def is_dir(self, *args, **kwargs):
        if str(self) == "/proc":
            return False
        return original_is_dir(self, *args, **kwargs)

    monkeypatch.setattr(preflight.Path, "is_dir", is_dir)


def test_stays_quiet_when_the_process_table_cannot_be_read(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))
    monkeypatch.setattr(preflight, "list_process_cmdlines", lambda: None)

    assert (
        preflight.never_spawned_work_mcp_result(
            _ok_servers(("work-mcp", "calendar-mcp")),
        )
        is None
    )


def test_ps_scan_replaces_undecodable_command_lines_and_still_notices(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    scripts = _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))
    monkeypatch.setattr(preflight, "check_server", lambda _name: {"status": "ok"})
    _disable_proc_process_table(monkeypatch)

    class Result:
        returncode = 0
        stdout = f"python {scripts['calendar-mcp']}\n".encode() + b"\xff not utf8\n"

    monkeypatch.setattr(preflight.subprocess, "run", lambda *_args, **_kwargs: Result())

    health = preflight.run_preflight()
    cmdlines = preflight.list_process_cmdlines()

    assert cmdlines is not None
    assert any("not utf8" in line for line in cmdlines)
    assert health["servers"]["work-mcp"]["humanError"] == preflight.NEVER_SPAWNED_HUMAN_ERROR


def test_ps_scan_stays_quiet_when_command_lines_cannot_be_decoded(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))
    monkeypatch.setattr(preflight, "check_server", lambda _name: {"status": "ok"})
    _disable_proc_process_table(monkeypatch)

    def boom(*_args, **_kwargs):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad")

    monkeypatch.setattr(preflight.subprocess, "run", boom)

    assert preflight.list_process_cmdlines() is None
    health = preflight.run_preflight()
    assert health["servers"]["work-mcp"]["status"] == "ok"
    assert "humanError" not in health["servers"]["work-mcp"]


def test_stays_quiet_when_no_sibling_core_mcp_is_live(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))

    assert (
        preflight.never_spawned_work_mcp_result(
            _ok_servers(("work-mcp", "calendar-mcp")),
            cmdlines=["unrelated helper"],
        )
        is None
    )


def test_stays_quiet_when_work_mcp_process_is_live(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    scripts = _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))
    cmdlines = [
        f"python {scripts['calendar-mcp']}",
        f"python {scripts['work-mcp']}",
    ]

    assert (
        preflight.never_spawned_work_mcp_result(
            _ok_servers(("work-mcp", "calendar-mcp")),
            cmdlines=cmdlines,
        )
        is None
    )


@pytest.mark.parametrize(
    "command",
    [
        "vim {calendar}",
        "grep -rn import {calendar}",
        "bash -c while sleep 1; do :; done # core/mcp/calendar_server.py",
        "/bin/bash -c /usr/bin/python {calendar}",
        "python -m pytest {calendar}",
        "python /opt/tools/lint.py {calendar}",
        "python {calendar}.bak",
    ],
    ids=["editor", "search", "shell-text", "shell-wrapper", "module-run", "argument", "other-file"],
)
def test_stays_quiet_when_a_program_only_names_a_sibling_file(
    tmp_path: Path, monkeypatch, command: str
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    scripts = _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))

    assert (
        preflight.never_spawned_work_mcp_result(
            _ok_servers(("work-mcp", "calendar-mcp")),
            cmdlines=[command.format(calendar=scripts["calendar-mcp"])],
        )
        is None
    )


@pytest.mark.parametrize(
    "command",
    [
        "python /srv/other-dex/core/mcp/calendar_server.py",
        "python /backups{calendar}",
        "python core/mcp/calendar_server.py",
    ],
    ids=["another-copy", "copy-of-this-copy", "relative-path"],
)
def test_stays_quiet_when_a_sibling_is_not_surely_this_copys(
    tmp_path: Path, monkeypatch, command: str
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    scripts = _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))

    assert (
        preflight.never_spawned_work_mcp_result(
            _ok_servers(("work-mcp", "calendar-mcp")),
            cmdlines=[command.format(calendar=scripts["calendar-mcp"])],
        )
        is None
    )


@pytest.mark.parametrize(
    "command",
    [
        "{vault}/.venv/bin/python {calendar}",
        "{vault}/.venv/bin/python -u -X utf8 -Wignore {calendar}",
        "/Library/Frameworks/Python.framework/Versions/3.12/Resources/Python.app"
        "/Contents/MacOS/Python {calendar}",
        "python3.12 {vault}//core/mcp/calendar_server.py",
    ],
    ids=["vault-interpreter", "interpreter-options", "macos-framework", "doubled-slash"],
)
def test_notices_a_sibling_started_the_way_a_chat_app_starts_it(
    tmp_path: Path, monkeypatch, command: str
) -> None:
    vault = tmp_path / "My Dex"
    vault.mkdir()
    monkeypatch.setenv("VAULT_PATH", str(vault))
    scripts = _write_core_servers(vault, ("work-mcp", "calendar-mcp"))

    notice = preflight.never_spawned_work_mcp_result(
        _ok_servers(("work-mcp", "calendar-mcp")),
        cmdlines=[command.format(vault=vault, calendar=scripts["calendar-mcp"])],
    )

    assert notice is not None
    assert notice["humanError"] == preflight.NEVER_SPAWNED_HUMAN_ERROR


@pytest.mark.parametrize(
    "command",
    [
        "node /opt/launcher.mjs {work}",
        "python -S /opt/bootstrap.py {work}",
        "uv run --script={work}",
    ],
    ids=["launcher", "bootstrap", "option-value"],
)
def test_stays_quiet_when_task_manager_might_be_running(
    tmp_path: Path, monkeypatch, command: str
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    scripts = _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))

    assert (
        preflight.never_spawned_work_mcp_result(
            _ok_servers(("work-mcp", "calendar-mcp")),
            cmdlines=[
                f"python {scripts['calendar-mcp']}",
                command.format(work=scripts["work-mcp"]),
            ],
        )
        is None
    )


@pytest.mark.parametrize(
    "work_arguments",
    [["core/mcp/work_server.py"], ["-m", "core.mcp.work_server"]],
    ids=["relative-path", "module"],
)
def test_stays_quiet_when_task_manager_is_not_listed_by_its_full_path(
    tmp_path: Path, monkeypatch, work_arguments: list[str]
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    scripts = _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))
    config_path = tmp_path / ".mcp.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["mcpServers"]["work-mcp"]["args"] = work_arguments
    config_path.write_text(json.dumps(config), encoding="utf-8")

    assert (
        preflight.never_spawned_work_mcp_result(
            _ok_servers(("work-mcp", "calendar-mcp")),
            cmdlines=[f"python {scripts['calendar-mcp']}"],
        )
        is None
    )


def test_another_copys_task_manager_does_not_hide_this_copys_miss(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    scripts = _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))

    notice = preflight.never_spawned_work_mcp_result(
        _ok_servers(("work-mcp", "calendar-mcp")),
        cmdlines=[
            f"python {scripts['calendar-mcp']}",
            "python /srv/other-dex/core/mcp/work_server.py",
        ],
    )

    assert notice is not None
    assert notice["humanError"] == preflight.NEVER_SPAWNED_HUMAN_ERROR


def test_never_spawned_accepts_isolated_entries_without_mcp_json(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    calendar = tmp_path / "core" / "mcp" / "calendar_server.py"
    work = tmp_path / "core" / "mcp" / "work_server.py"
    entries = {
        "work-mcp": {"args": [str(work)]},
        "calendar-mcp": {"args": [str(calendar)]},
    }

    notice = preflight.never_spawned_work_mcp_result(
        _ok_servers(("work-mcp", "calendar-mcp")),
        cmdlines=[f"python {calendar}"],
        entries=entries,
    )

    assert notice is not None
    assert notice["humanError"] == preflight.NEVER_SPAWNED_HUMAN_ERROR
    assert not (tmp_path / ".mcp.json").exists()


def test_does_not_replace_a_missing_script_error(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    scripts = _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))

    assert (
        preflight.never_spawned_work_mcp_result(
            {
                "work-mcp": {
                    "status": "error",
                    "humanError": "Task Manager is missing — dex-core may need reinstalling",
                },
                "calendar-mcp": {"status": "ok"},
            },
            cmdlines=[f"python {scripts['calendar-mcp']}"],
        )
        is None
    )


def test_overlay_is_fresh_and_not_written_to_the_health_cache(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    scripts = _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))
    monkeypatch.setattr(preflight, "check_server", lambda _name: {"status": "ok"})
    monkeypatch.setattr(
        preflight,
        "list_process_cmdlines",
        lambda: [f"python {scripts['calendar-mcp']}"],
    )

    health = preflight.run_preflight()
    cached = json.loads((tmp_path / ".logs" / "mcp-health.json").read_text())

    assert health["servers"]["work-mcp"]["humanError"] == preflight.NEVER_SPAWNED_HUMAN_ERROR
    assert cached["servers"]["work-mcp"]["status"] == "ok"
    assert "humanError" not in cached["servers"]["work-mcp"]


def test_never_spawned_voice_names_the_next_step() -> None:
    message = preflight.NEVER_SPAWNED_HUMAN_ERROR
    assert "listed" in message
    assert "never started" in message
    assert "Start a new session" in message
    assert "Reinstalling Dex will not start it" in message


def test_session_preflight_output_uses_never_spawned_next_step_voice(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    scripts = _write_core_servers(tmp_path, ("work-mcp", "calendar-mcp"))
    monkeypatch.setattr(preflight, "check_server", lambda _name: {"status": "ok"})
    monkeypatch.setattr(
        preflight,
        "list_process_cmdlines",
        lambda: [f"python {scripts['calendar-mcp']}"],
    )

    output = preflight.format_output(preflight.run_preflight())

    assert preflight.NEVER_SPAWNED_HUMAN_ERROR in output
    assert "Start a new session" in output
    assert "Say: 'health check' to investigate" in output


def test_doctor_preflight_queue_reports_never_spawned_work_mcp(
    tmp_path: Path, monkeypatch
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "System").mkdir()
    scripts = _write_core_servers(vault, ("work-mcp", "calendar-mcp"))
    monkeypatch.setattr(preflight, "check_server", lambda _name: {"status": "ok"})
    monkeypatch.setattr(
        preflight,
        "list_process_cmdlines",
        lambda: [f"python {scripts['calendar-mcp']}"],
    )
    context = doctor.DoctorContext(
        vault_root=vault,
        repo_root=REPO_ROOT,
        home=tmp_path / "home",
        now=datetime.now(timezone.utc),
    )
    context.home.mkdir()

    result = doctor._probe_preflight_queue(context)

    assert result.verdict == "BROKEN"
    assert preflight.NEVER_SPAWNED_HUMAN_ERROR in result.detail
