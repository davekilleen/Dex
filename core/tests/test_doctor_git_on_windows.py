"""Doctor's three Git-backed checks, run with the Git this computer really has.

The Windows install workflow runs this file on a hosted Windows machine, where
it starts Git for Windows; everywhere else it starts the system Git.
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.update import apply_update
from core.utils import doctor

pytestmark = pytest.mark.windows_supported

NO_CHANGED_FILES = "No shipped brain files differ from refs/dex/installed"


def _git(repo: Path, *arguments: str) -> str:
    completed = subprocess.run(
        # A hosted Windows machine converts line endings unless told not to,
        # and the release this stands for is stored with plain ones.
        ["git", "-c", "core.autocrlf=false", "-C", str(repo), *arguments],
        capture_output=True,
        text=True,
        check=True,
    )
    return completed.stdout.strip()


@pytest.fixture
def copy(tmp_path: Path) -> doctor.DoctorContext:
    """An installed copy of Dex with its notes history and its Dex history."""
    root = tmp_path / "Dex"
    (root / "scripts").mkdir(parents=True)
    (root / "System").mkdir()
    (root / "README.md").write_bytes(b"Dex\nsecond line\n")
    (root / "scripts/tool.sh").write_bytes(b"#!/bin/sh\nexit 0\n")
    (root / "scripts/tool.sh").chmod(0o755)
    (root / "windows-endings.txt").write_bytes(b"one\r\ntwo\r\n")
    (root / "package.json").write_bytes(b'{"version":"1.97.37"}\n')
    (root / "System/.installed-files.manifest").write_bytes(
        b"README.md\npackage.json\nscripts/tool.sh\n"
    )

    _git(root, "init", "--quiet")
    _git(root, "config", "user.name", "Doctor Test")
    _git(root, "config", "user.email", "doctor@example.com")
    _git(root, "add", "--all")
    # Windows cannot mark the file executable, so the release records it here.
    _git(root, "update-index", "--chmod=+x", "scripts/tool.sh")
    _git(root, "commit", "--quiet", "-m", "release")
    installed = _git(root, "rev-parse", "HEAD")

    brain = root / ".dex/brain.git"
    brain.parent.mkdir()
    subprocess.run(["git", "init", "--bare", "--quiet", str(brain)], check=True)
    _git(root, f"--git-dir={brain}", "fetch", "--quiet", str(root), f"+{installed}:refs/dex/installed")
    _git(root, f"--git-dir={brain}", "remote", "add", "origin", "https://github.com/davekilleen/Dex.git")
    (brain / "dex-brain-v2").write_text(
        json.dumps({"role": "brain", "installed": installed}) + "\n", encoding="utf-8"
    )
    (root / ".git/dex-vault-v2").write_text('{"role":"vault"}\n', encoding="utf-8")
    (root / "System/.dex").mkdir()
    (root / "System/.dex/topology.json").write_text(
        json.dumps(
            {
                "topology": "brain-vault-split",
                "vaultGitDir": ".git",
                "brainGitDir": ".dex/brain.git",
                "installedRelease": installed,
                "environment": {"DEX_VAULT": str(root.resolve())},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (root / ".gitignore").write_bytes(apply_update._compose_gitignore(b"00-Inbox/\n", root))
    return doctor.DoctorContext(
        vault_root=root,
        repo_root=root,
        home=tmp_path,
        now=datetime(2026, 12, 24, tzinfo=timezone.utc),
    )


def test_a_healthy_copy_reads_ok_on_all_three_checks(copy):
    notes = doctor._probe_vault_git(copy)
    dex = doctor._probe_brain_git(copy)
    changed = doctor._probe_core_drift(copy)

    assert (notes.verdict, notes.detail) == (
        "OK",
        "The local vault history is healthy; no private backup remote configured",
    )
    assert dex.verdict == "OK"
    assert dex.detail.startswith("The Dex brain history is healthy at ")
    assert (changed.verdict, changed.detail) == ("OK", NO_CHANGED_FILES)


def test_an_edited_dex_file_is_named(copy):
    (copy.repo_root / "README.md").write_bytes(b"Dex\nmy own line\n")

    changed = doctor._probe_core_drift(copy)

    assert changed.verdict == "UNKNOWN"
    assert changed.detail.startswith("Modified shipped brain files: README.md;")


def test_windows_line_endings_alone_are_not_an_edit(copy):
    readme = copy.repo_root / "README.md"
    readme.write_bytes(b"Dex\r\nsecond line\r\n")

    assert doctor._probe_core_drift(copy).detail == NO_CHANGED_FILES

    readme.write_bytes(b"Dex\r\nmy own line\r\n")

    assert doctor._probe_core_drift(copy).detail.startswith(
        "Modified shipped brain files: README.md;"
    )


def test_a_script_is_unchanged_where_no_executable_mark_is_stored(copy, monkeypatch):
    script = copy.repo_root / "scripts/tool.sh"
    if os.name != "nt":
        script.chmod(0o644)
        assert doctor._probe_core_drift(copy).detail.startswith(
            "Modified shipped brain files: scripts/tool.sh;"
        )
        monkeypatch.setattr(doctor, "posix_permission_bits_apply", lambda: False)

    assert doctor._probe_core_drift(copy).detail == NO_CHANGED_FILES


def test_a_damaged_history_still_reads_broken(copy):
    (copy.vault_root / ".git/HEAD").unlink()
    _git(
        copy.vault_root,
        f"--git-dir={copy.vault_root / '.dex/brain.git'}",
        "update-ref",
        "-d",
        "refs/dex/installed",
    )

    notes = doctor._probe_vault_git(copy)
    dex = doctor._probe_brain_git(copy)

    assert notes.verdict == "BROKEN"
    assert "cannot be opened" in notes.detail
    assert dex.verdict == "BROKEN"
    assert "cannot resolve its installed release" in dex.detail


def test_a_computer_without_git_reads_as_not_checked(copy, monkeypatch):
    def no_git() -> Path:
        raise RuntimeError("trusted absolute local Git is unavailable")

    monkeypatch.setattr(doctor, "DOCTOR_GIT_CANDIDATES", ())
    monkeypatch.setattr(doctor.local_git, "trusted_git_binary", no_git)

    for probe in (
        doctor._probe_vault_git,
        doctor._probe_brain_git,
        doctor._probe_core_drift,
    ):
        result = probe(copy)
        assert (result.verdict, result.detail) == ("UNKNOWN", doctor.GIT_UNAVAILABLE_DETAIL)


def test_the_windows_runner_reads_git_as_the_other_one_does(copy):
    brain = copy.vault_root / ".dex/brain.git"
    show = [f"--git-dir={brain}", "show", "refs/dex/installed:windows-endings.txt"]

    shown = doctor._windows_git_result(copy, show, None)
    hashed = doctor._windows_git_result(
        copy, ["hash-object", "--no-filters", "--stdin-paths"], "README.md\npackage.json\n"
    )

    assert (shown.returncode, shown.stdout) == (0, "one\ntwo\n")
    assert shown.stdout == doctor._git_file(
        copy, "refs/dex/installed", "windows-endings.txt", git_directory=brain
    )
    assert hashed.stdout.splitlines() == [
        _git(copy.repo_root, "rev-parse", "HEAD:README.md"),
        _git(copy.repo_root, "rev-parse", "HEAD:package.json"),
    ]
