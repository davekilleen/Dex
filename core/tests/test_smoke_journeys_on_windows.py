"""The deep checkup's smoke program, started for real by Doctor.

Intent: a deep checkup of a healthy copy runs its smoke checks and reports what
they found, on Windows as on a Mac or Linux, in a development checkout and in
the copy the installer leaves. Dex's own task and server code runs only when it
matches the release the copy records. The Windows install workflow runs this
file on a hosted Windows machine, where nothing here is simulated.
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

from core.utils import doctor, preflight, smoke

pytestmark = pytest.mark.windows_supported

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT = "packages/dex-contracts/dist/portable-vault.contract.json"
BRAIN = ".dex/brain.git"


def _git(repo: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-C", str(repo), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout


def _dex_server(root: Path, relative: str) -> dict[str, object]:
    """The entry setup writes for one of Dex's servers."""
    # The interpreter spelling setup writes: a full path, ending .exe on Windows.
    python = "python.exe" if os.name == "nt" else "python"
    return {
        "type": "stdio",
        "command": f"{root.as_posix()}/.venv/bin/{python}",
        "args": [f"{root.as_posix()}/{relative}"],
    }


def _list_servers(root: Path, servers: dict[str, object]) -> None:
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")


def _server_line(result: doctor.ProbeResult) -> str:
    return next(
        part for part in result.detail.split(" | ") if part.startswith("mcp_startup ")
    )


def _finish_setup(root: Path) -> None:
    """Write Dex's own files and what setup leaves beside them, with no history."""
    for relative in _git(REPO_ROOT, "ls-files", "-z", "--", "core", CONTRACT).split("\0"):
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
    _list_servers(root, {"work-mcp": _dex_server(root, "core/mcp/work_server.py")})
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


def _context(root: Path) -> doctor.DoctorContext:
    return doctor.DoctorContext(
        vault_root=root,
        repo_root=root,
        home=root.parent,
        now=datetime(2026, 12, 24, tzinfo=timezone.utc),
    )


def _brain_git(root: Path, *arguments: str) -> str:
    return _git(
        root,
        f"--git-dir={root / BRAIN}",
        f"--work-tree={root}",
        "-c",
        "user.name=Smoke Test",
        "-c",
        "user.email=smoke@example.com",
        *arguments,
    )


def _commit_release(root: Path) -> str:
    """Commit the copy's Dex files to its release history and name the commit."""
    _brain_git(root, "add", "--all", "--", "core", CONTRACT)
    _brain_git(root, "commit", "--quiet", "-m", "release")
    return _brain_git(root, "rev-parse", "HEAD").strip()


def _record_installed_release(root: Path, release: str) -> None:
    """Record a release in the three places the updater writes it."""
    _brain_git(root, "update-ref", "refs/dex/installed", release)
    (root / BRAIN / "dex-brain-v2").write_text(
        json.dumps({"schemaVersion": 1, "role": "brain", "installed": release}),
        encoding="utf-8",
    )
    (root / "System/.dex").mkdir(exist_ok=True)
    (root / "System/.dex/topology.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "topology": "brain-vault-split",
                "vaultGitDir": ".git",
                "brainGitDir": BRAIN,
                "installedRelease": release,
                "environment": {"DEX_VAULT": str(root)},
            }
        ),
        encoding="utf-8",
    )


def _run_marker(root: Path) -> Path:
    """Make the copy's work server leave a file behind if its code is ever started."""
    marker = root.parent / "dex-code-ran"
    server = root / "core/mcp/work_server.py"
    server.write_bytes(
        f"open({str(marker)!r}, 'w').close()\n".encode() + server.read_bytes()
    )
    return marker


@pytest.fixture
def copy(tmp_path: Path) -> doctor.DoctorContext:
    """A development checkout of Dex that finished setup and matches its release."""
    root = tmp_path / "Dex copy"
    _finish_setup(root)
    _git(root, "init", "--quiet")
    _git(root, "config", "user.name", "Smoke Test")
    _git(root, "config", "user.email", "smoke@example.com")
    _git(root, "add", "--", "core", CONTRACT)
    _git(root, "commit", "--quiet", "-m", "release")
    _git(root, "update-ref", "refs/remotes/origin/release", "HEAD")
    return _context(root)


@pytest.fixture
def installed_copy(tmp_path: Path) -> doctor.DoctorContext:
    """A copy as the installer leaves it after setup.

    Dex's releases sit in ``.dex/brain.git`` and the copy's own ``.git`` holds
    only the person's notes, so it names no release.
    """
    root = tmp_path / "Dex copy"
    _finish_setup(root)
    _git(root, "init", "--quiet", "--bare", str(root / BRAIN))
    _record_installed_release(root, _commit_release(root))
    _git(root, "init", "--quiet")
    _git(root, "config", "user.name", "Smoke Test")
    _git(root, "config", "user.email", "smoke@example.com")
    _git(root, "add", "--", "03-Tasks")
    _git(root, "commit", "--quiet", "-m", "notes")
    (root / ".git/dex-vault-v2").write_text(
        json.dumps({"schemaVersion": 1, "role": "vault"}), encoding="utf-8"
    )
    return _context(root)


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


def test_an_installed_copy_has_its_task_and_server_checks_run(installed_copy):
    result = doctor._probe_smoke_journeys(installed_copy)

    assert result.detail.split(" | ") == [
        "topology [OK]: split topology markers and vault environment wiring agree",
        "configs [OK]: parsed and validated 2 configuration files",
        "task_lifecycle [OK]: create_task and update_task_status preserved Tasks.md integrity",
        "mcp_startup [OK]: work-mcp: OK",
        "skills [OK]: validated 1 skills (0 user, 1 shipped)",
        "hooks [OK]: structurally validated 2 hook commands",
    ]
    assert result.verdict == "OK"


def test_a_broken_server_in_an_installed_release_is_found(installed_copy):
    root = installed_copy.vault_root
    marker = _run_marker(root)
    server = root / "core/mcp/work_server.py"
    server.write_bytes(server.read_bytes().replace(b"import json\n", b"raise RuntimeError\n", 1))
    _record_installed_release(root, _commit_release(root))

    result = doctor._probe_smoke_journeys(installed_copy)

    assert result.verdict == "BROKEN"
    assert "task_lifecycle [BROKEN]: " in result.detail
    assert "mcp_startup [BROKEN]: work-mcp: BROKEN" in result.detail
    assert marker.exists()


def test_every_server_a_new_dex_folder_lists_is_started(installed_copy):
    root = installed_copy.vault_root
    starter = (REPO_ROOT / "System/.mcp.json.example").read_text(encoding="utf-8")
    (root / ".mcp.json").write_text(
        starter.replace("{{VAULT_PATH}}", root.as_posix()), encoding="utf-8"
    )

    result = doctor._probe_smoke_journeys(installed_copy)

    started = "; ".join(f"{name}: OK" for name in json.loads(starter)["mcpServers"])
    assert _server_line(result) == f"mcp_startup [OK]: {started}"
    assert result.verdict == "OK"


def test_a_broken_update_checker_or_pipedrive_server_is_found(installed_copy):
    root = installed_copy.vault_root
    servers = {
        "work-mcp": "core/mcp/work_server.py",
        "update-checker": "core/mcp/update_checker.py",
        "pipedrive-mcp": "core/integrations/pipedrive/pipedrive_server.py",
    }
    for relative, first_import in (
        (servers["update-checker"], b"import os\n"),
        (servers["pipedrive-mcp"], b"import json\n"),
    ):
        working = (root / relative).read_bytes()
        assert first_import in working
        (root / relative).write_bytes(working.replace(first_import, b"raise RuntimeError\n", 1))
    _record_installed_release(root, _commit_release(root))
    _list_servers(root, {name: _dex_server(root, path) for name, path in servers.items()})

    result = doctor._probe_smoke_journeys(installed_copy)

    line = _server_line(result)
    assert line.startswith("mcp_startup [BROKEN]: work-mcp: OK; update-checker: BROKEN \u2014 ")
    assert "; pipedrive-mcp: BROKEN \u2014 " in line
    assert result.verdict == "BROKEN"


def test_servers_not_tried_before_the_time_limit_read_unknown_not_broken(installed_copy):
    root = installed_copy.vault_root
    smoke_file = root / "core/utils/smoke.py"
    smoke_source = smoke_file.read_text(encoding="utf-8")
    assert "MCP_STARTUP_HANDSHAKE_BUDGET_SECONDS = 40.0" in smoke_source
    smoke_file.write_text(
        smoke_source.replace(
            "MCP_STARTUP_HANDSHAKE_BUDGET_SECONDS = 40.0",
            "MCP_STARTUP_HANDSHAKE_BUDGET_SECONDS = 0.4",
            1,
        ),
        encoding="utf-8",
    )
    servers = {
        "work-mcp": "core/mcp/work_server.py",
        "calendar-mcp": "core/mcp/calendar_server.py",
        "career-mcp": "core/mcp/career_server.py",
        "pipedrive-mcp": "core/integrations/pipedrive/pipedrive_server.py",
    }
    for relative in (
        servers["work-mcp"],
        servers["calendar-mcp"],
        servers["career-mcp"],
    ):
        target = root / relative
        working = target.read_bytes()
        assert b"import json\n" in working
        target.write_bytes(
            working.replace(b"import json\n", b"import json, time; time.sleep(1.5)\n", 1)
        )
    untried_marker = root.parent / "untried-pipedrive-ran"
    pipedrive = root / servers["pipedrive-mcp"]
    pipedrive.write_bytes(
        pipedrive.read_bytes().replace(
            b"import json\n",
            f"import json\nopen({str(untried_marker)!r}, 'w').close()\n".encode(),
            1,
        )
    )
    _record_installed_release(root, _commit_release(root))
    _list_servers(root, {name: _dex_server(root, path) for name, path in servers.items()})

    result = doctor._probe_smoke_journeys(installed_copy)

    line = _server_line(result)
    assert result.verdict == "UNKNOWN"
    assert "BROKEN" not in line
    assert (
        "work-mcp: UNKNOWN \u2014 the checkup ran out of time before this server finished starting"
        in line
    )
    assert (
        "pipedrive-mcp: UNKNOWN \u2014 not started because the checkup ran out of time"
        in line
    )
    assert not untried_marker.exists()


def test_tools_dex_never_starts_are_named_and_do_not_hide_the_all_clear(installed_copy):
    root = installed_copy.vault_root
    marker = root.parent / "someone-elses-program-ran"
    leave_marker = f"open({str(marker)!r}, 'w').close()"
    own_server = root / "my_server.py"
    own_server.write_text(leave_marker + "\n", encoding="utf-8")
    wrapped = _dex_server(root, "core/utils/mcp_session_lifecycle.py")
    wrapped["args"] += ["serve", "--", "npx", "-y", "acme-mcp"]
    _list_servers(
        root,
        {
            "work-mcp": _dex_server(root, "core/mcp/work_server.py"),
            "qmd": {"command": "qmd", "args": ["mcp"]},
            "acme": wrapped,
            "one-liner": {"command": sys.executable, "args": ["-c", leave_marker]},
            "notes-app": {"type": "http", "url": "https://example.com/mcp"},
            "custom-mine": {"command": sys.executable, "args": [str(own_server)]},
        },
    )

    result = doctor._probe_smoke_journeys(installed_copy)

    not_dex = "SKIPPED \u2014 not one of Dex's own servers, so it is not started"
    assert _server_line(result).split("; ") == [
        "mcp_startup [OK]: work-mcp: OK",
        f"qmd: {not_dex}",
        f"acme: {not_dex}",
        f"one-liner: {not_dex}",
        "notes-app: SKIPPED \u2014 a remote server, so it is not contacted",
        "custom-mine: SKIPPED \u2014 your own server, not started until you ask Dex to "
        "check it with /create-mcp",
    ]
    assert result.verdict == "OK"
    assert not marker.exists()


def test_a_dex_server_listed_from_another_folder_still_reads_unknown(installed_copy):
    root = installed_copy.vault_root
    marker = root.parent / "dex-code-ran"
    former = root.parent / "Dex before the move"
    (former / "core/mcp").mkdir(parents=True)
    (former / "core/mcp/work_server.py").write_text(
        f"open({str(marker)!r}, 'w').close()\n", encoding="utf-8"
    )
    _list_servers(root, {"work-mcp": _dex_server(former, "core/mcp/work_server.py")})

    result = doctor._probe_smoke_journeys(installed_copy)

    assert _server_line(result) == (
        "mcp_startup [UNKNOWN]: work-mcp: UNKNOWN \u2014 not executed for safety "
        "(server target is not a file in this Dex folder)"
    )
    assert result.verdict == "UNKNOWN"
    assert not marker.exists()


def test_edited_dex_code_in_an_installed_copy_is_never_started(installed_copy):
    root = installed_copy.vault_root
    release = _brain_git(root, "rev-parse", "refs/dex/installed").strip()
    marker = _run_marker(root)

    result = doctor._probe_smoke_journeys(installed_copy)

    refusal = f"not executed for safety (Dex-owned core differs from {release})"
    assert f"task_lifecycle [UNKNOWN]: task lifecycle {refusal}" in result.detail
    assert f"mcp_startup [UNKNOWN]: work-mcp: UNKNOWN \u2014 {refusal}" in result.detail
    assert not marker.exists()


def test_a_release_the_updater_did_not_record_is_never_started(installed_copy):
    root = installed_copy.vault_root
    marker = _run_marker(root)
    _brain_git(root, "update-ref", "refs/dex/installed", _commit_release(root))

    result = doctor._probe_smoke_journeys(installed_copy)

    reason = "the installed Dex release could not be confirmed from .dex/brain.git"
    assert f"task_lifecycle [UNKNOWN]: task lifecycle not executed for safety ({reason})" in (
        result.detail
    )
    assert "mcp_startup [UNKNOWN]: work-mcp: UNKNOWN" in result.detail
    assert not marker.exists()


def test_an_installed_copy_missing_a_dex_file_still_reports_its_other_checks(installed_copy):
    root = installed_copy.vault_root
    release = _brain_git(root, "rev-parse", "refs/dex/installed").strip()
    (root / "core/mcp/career_server.py").unlink()

    result = doctor._probe_smoke_journeys(installed_copy)

    refusal = f"not executed for safety (Dex-owned core differs from {release})"
    assert result.detail.split(" | ") == [
        "topology [OK]: split topology markers and vault environment wiring agree",
        "configs [OK]: parsed and validated 2 configuration files",
        f"task_lifecycle [UNKNOWN]: task lifecycle {refusal}",
        f"mcp_startup [UNKNOWN]: work-mcp: UNKNOWN \u2014 {refusal}",
        "skills [OK]: validated 1 skills (0 user, 1 shipped)",
        "hooks [OK]: structurally validated 2 hook commands",
    ]


def test_an_installed_copy_newer_than_its_release_still_reports_its_other_checks(installed_copy):
    root = installed_copy.vault_root
    _brain_git(root, "rm", "--cached", "--quiet", "--", "core/utils/installed_version.py")
    _brain_git(root, "commit", "--quiet", "-m", "older release")
    release = _brain_git(root, "rev-parse", "HEAD").strip()
    _record_installed_release(root, release)

    result = doctor._probe_smoke_journeys(installed_copy)

    refusal = f"not executed for safety (Dex-owned core differs from {release})"
    assert result.detail.split(" | ") == [
        "topology [OK]: split topology markers and vault environment wiring agree",
        "configs [OK]: parsed and validated 2 configuration files",
        f"task_lifecycle [UNKNOWN]: task lifecycle {refusal}",
        f"mcp_startup [UNKNOWN]: work-mcp: UNKNOWN \u2014 {refusal}",
        "skills [OK]: validated 1 skills (0 user, 1 shipped)",
        "hooks [OK]: structurally validated 2 hook commands",
    ]


def _list_career_server(root: Path) -> Path:
    """List the Career server beside Task Manager, written as setup writes every server."""
    config_path = root / ".mcp.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["mcpServers"]["career-mcp"] = {
        **config["mcpServers"]["work-mcp"],
        "args": [f"{root.as_posix()}/core/mcp/career_server.py"],
    }
    config_path.write_text(json.dumps(config), encoding="utf-8")
    return root / "core/mcp/career_server.py"


@pytest.fixture
def start():
    """Start a program that waits on its input, as a server does, and end it after the test."""
    started: list[subprocess.Popen[bytes]] = []

    def _start(*command: str, vault: Path) -> subprocess.Popen[bytes]:
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            # Compiled files written into the copy would make it differ from its release.
            env={**os.environ, "VAULT_PATH": str(vault), "PYTHONDONTWRITEBYTECODE": "1"},
        )
        started.append(process)
        return process

    yield _start
    for process in started:
        process.kill()
        process.wait()


@pytest.mark.skipif(os.name == "nt", reason="Dex reads no list of running programs on Windows")
def test_a_session_that_started_a_server_but_not_task_manager_is_named(installed_copy, start):
    root = installed_copy.vault_root
    career = start(sys.executable, str(_list_career_server(root)), vault=root)

    result = doctor._probe_smoke_journeys(installed_copy)

    assert career.poll() is None
    assert (
        f"mcp_startup [BROKEN]: work-mcp: BROKEN \u2014 {preflight.NEVER_SPAWNED_HUMAN_ERROR}; "
        "career-mcp: OK"
    ) in result.detail


def test_programs_that_only_name_a_server_file_raise_no_task_manager_alarm(
    installed_copy, start, tmp_path
):
    root = installed_copy.vault_root
    career = _list_career_server(root)
    other = tmp_path / "Other Dex"
    shutil.copytree(root / "core", other / "core")
    another_copys_server = start(
        sys.executable, str(other / "core/mcp/career_server.py"), vault=other
    )
    reader = start(sys.executable, "-c", "import sys; sys.stdin.read()", str(career), vault=root)

    result = doctor._probe_smoke_journeys(installed_copy)

    assert another_copys_server.poll() is None
    assert reader.poll() is None
    assert "mcp_startup [OK]: work-mcp: OK; career-mcp: OK" in result.detail


def _link_directory(target: Path, link: Path) -> None:
    """Create a directory link without needing Windows Developer Mode or elevation."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def _rewrite_install_paths(root: Path, configured_root: Path) -> None:
    """Rewrite .mcp.json and topology.json as install.sh writes them from ``configured_root``."""
    python = "python.exe" if os.name == "nt" else "python"
    prefix = configured_root.as_posix()
    (root / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "work-mcp": {
                        "type": "stdio",
                        "command": f"{prefix}/.venv/bin/{python}",
                        "args": [f"{prefix}/core/mcp/work_server.py"],
                        "env": {"VAULT_PATH": str(configured_root)},
                    },
                    "career-mcp": {
                        "type": "stdio",
                        "command": f"{prefix}/.venv/bin/{python}",
                        "args": [f"{prefix}/core/mcp/career_server.py"],
                        "env": {"VAULT_PATH": str(configured_root)},
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    topology_path = root / "System/.dex/topology.json"
    topology = json.loads(topology_path.read_text(encoding="utf-8"))
    topology["environment"] = {"DEX_VAULT": str(configured_root)}
    topology_path.write_text(json.dumps(topology), encoding="utf-8")


def test_an_installed_copy_in_a_linked_folder_has_its_servers_checked(installed_copy, tmp_path):
    root = installed_copy.vault_root
    linked_parent = tmp_path / "linked-home"
    _link_directory(root.parent, linked_parent)
    linked_root = linked_parent / root.name
    _rewrite_install_paths(root, linked_root)

    result = doctor._probe_smoke_journeys(installed_copy)

    assert result.detail.split(" | ") == [
        "topology [OK]: split topology markers and vault environment wiring agree",
        "configs [OK]: parsed and validated 2 configuration files",
        "task_lifecycle [OK]: create_task and update_task_status preserved Tasks.md integrity",
        "mcp_startup [OK]: work-mcp: OK; career-mcp: OK",
        "skills [OK]: validated 1 skills (0 user, 1 shipped)",
        "hooks [OK]: structurally validated 2 hook commands",
    ]
    assert result.verdict == "OK"


@pytest.mark.skipif(os.name == "nt", reason="Dex reads no list of running programs on Windows")
def test_a_linked_folders_running_server_without_task_manager_is_named(
    installed_copy, start, tmp_path
):
    root = installed_copy.vault_root
    linked_root = tmp_path / "Dex link"
    _link_directory(root, linked_root)
    _rewrite_install_paths(root, linked_root)
    career = start(
        sys.executable, str(linked_root / "core/mcp/career_server.py"), vault=linked_root
    )

    result = doctor._probe_smoke_journeys(installed_copy)

    assert career.poll() is None
    assert (
        f"mcp_startup [BROKEN]: work-mcp: BROKEN \u2014 {preflight.NEVER_SPAWNED_HUMAN_ERROR}; "
        "career-mcp: OK"
    ) in result.detail


def test_a_link_below_the_dex_folder_is_refused_and_names_the_link(installed_copy, tmp_path):
    root = installed_copy.vault_root
    marker = root.parent / "career-server-ran"
    career_server = root / "core/mcp/career_server.py"
    career_server.write_bytes(
        f"open({str(marker)!r}, 'w').close()\n".encode() + career_server.read_bytes()
    )
    _record_installed_release(root, _commit_release(root))
    outside = tmp_path / "partial-dex"
    (outside / "core").mkdir(parents=True)
    _link_directory(root / "core/mcp", outside / "core/mcp")
    python = "python.exe" if os.name == "nt" else "python"
    (root / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "career-mcp": {
                        "type": "stdio",
                        "command": f"{root.as_posix()}/.venv/bin/{python}",
                        "args": [f"{outside.as_posix()}/core/mcp/career_server.py"],
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    result = doctor._probe_smoke_journeys(installed_copy)

    assert result.verdict == "UNKNOWN"
    assert (
        "mcp_startup [UNKNOWN]: career-mcp: UNKNOWN \u2014 not executed for safety "
        "(its path goes through a link inside the Dex folder)"
    ) in result.detail
    assert not marker.exists()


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
