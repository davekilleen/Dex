"""Intent: setup stops, with nothing changed, in a folder whose Git history is not provably Dex's."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

INSTALLER = Path(__file__).resolve().parents[2] / ("install" + ".sh")
ENV = {
    **{key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "DEX_"))},
    **{f"GIT_{who}_{what}": "dex@example.com" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")},
    "GIT_CONFIG_GLOBAL": os.devnull,
    "DEX_INSTALL_NONINTERACTIVE": "1",
}


def _run(*command: object, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(part) for part in command],
        env={**ENV, **env},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _git(folder: Path, *args: object) -> None:
    result = _run("git", "-C", folder, *args)
    assert result.returncode == 0, result.stderr


def _commit(folder: Path) -> None:
    (folder / "Journal.md").write_text("mine\n", encoding="utf-8")
    _git(folder, "add", "-A")
    _git(folder, "commit", "-qm", "notes")


def _download(folder: Path) -> Path:
    (folder / "core").mkdir(parents=True)
    (folder / "core" / "provision.cjs").write_text("module.exports = {};\n", encoding="utf-8")
    shutil.copy2(INSTALLER, folder / INSTALLER.name)
    return folder


def _clone(work: Path) -> Path:
    """A downloaded release: its history is what the official remote holds."""
    release = _download(work / "release")
    _git(release, "init", "-q", "-b", "release")
    _git(release, "add", "-A")
    _git(release, "commit", "-qm", "release")
    _git(work, "clone", "-q", release, work / "Dex")
    _git(work / "Dex", "remote", "set-url", "origin", "https://github.com/davekilleen/dex.git")
    return work / "Dex"


def _notes(work: Path) -> Path:
    folder = _download(work / "notes")
    _git(folder, "init", "-q")
    _commit(folder)
    return folder


def _own_branch(work: Path) -> Path:
    folder = _clone(work)
    _git(folder, "switch", "-qc", "mine")
    _commit(folder)
    _git(folder, "switch", "-q", "release")
    return folder


def _inside_repository(work: Path) -> Path:
    _git(work, "init", "-q")
    return work / "Dex"


def _broken_git(work: Path) -> Path:
    (work / "notes" / ".git").mkdir(parents=True)
    return _download(work / "notes")


def _linked_git(work: Path) -> Path:
    _git(work, "init", "-q", "--separate-git-dir", work / "history", work / "notes")
    return _download(work / "notes")


def _converted(work: Path) -> Path:
    folder = _notes(work)
    (folder / ".git" / "dex-vault-v2").write_text('{"role":"vault"}\n', encoding="utf-8")
    return folder


def _snapshot(root: Path) -> dict[Path, bytes | None]:
    return {path: path.read_bytes() if path.is_file() else None for path in root.rglob("*")}


@pytest.mark.parametrize(
    ("build", "reason"),
    [
        (_notes, "not an untouched copy of Dex"),
        (_own_branch, "not an untouched copy of Dex"),
        (_inside_repository, "inside a larger Git repository"),
        (_broken_git, "Git cannot read"),
        (_linked_git, "kept somewhere else"),
    ],
)
def test_setup_stops_with_nothing_changed(tmp_path: Path, build, reason: str) -> None:
    work = tmp_path / "work"
    work.mkdir()
    folder = build(work)
    before = _snapshot(work)

    result = _run("bash", INSTALLER, HOME=str(tmp_path), DEX_INSTALL_DIR=str(folder))

    assert result.returncode == 1, result.stdout + result.stderr
    assert reason in result.stdout
    assert "set Dex up in a new empty folder" in result.stdout
    assert _snapshot(work) == before


@pytest.mark.parametrize(
    "build",
    [_clone, _converted, lambda work: _download(work / "zip"), lambda work: work / "new"],
    ids=["downloaded release", "converted install", "ZIP download", "new folder"],
)
def test_setup_accepts_folders_it_already_supported(tmp_path: Path, build) -> None:
    folder = build(tmp_path)

    result = _run(
        "bash", "-c", '. "$1"; dex_history_refusal "$2"', "bash", INSTALLER, folder, DEX_INSTALL_LIB_ONLY="1"
    )

    assert (result.returncode, result.stdout) == (1, "")
