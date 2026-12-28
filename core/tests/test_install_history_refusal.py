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


def _release(work: Path) -> Path:
    """Stands in for the official download, outside any folder under test."""
    release = work.parent / "release"
    if not release.exists():
        _download(release)
        _git(release, "init", "-q", "-b", "release")
        _git(release, "add", "-A")
        _git(release, "commit", "-qm", "release")
        _git(release, "config", "uploadpack.allowFilter", "true")
    return release


def _clone(work: Path, *options: str) -> Path:
    _git(work, "clone", "-q", *options, _release(work).as_uri(), work / "Dex")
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


def _stale_tracking_ref(work: Path) -> Path:
    folder = _notes(work)
    _git(folder, "remote", "add", "origin", "https://github.com/davekilleen/dex.git")
    _git(folder, "update-ref", "refs/remotes/origin/release", "HEAD")
    return folder


def _inside_repository(work: Path) -> Path:
    _git(work, "init", "-q")
    return work / "Dex"


def _checkout_inside_repository(work: Path) -> Path:
    _git(work, "init", "-q")
    return _clone(work)


def _copied_install(work: Path) -> Path:
    """A converted folder's files, under a Git history the person started."""
    folder = _converted(work)
    (folder / ".git" / "dex-vault-v2").unlink()
    return folder


def _broken_git(work: Path) -> Path:
    (work / "notes" / ".git").mkdir(parents=True)
    return _download(work / "notes")


def _linked_git(work: Path) -> Path:
    _git(work, "init", "-q", "--separate-git-dir", work / "history", work / "notes")
    return _download(work / "notes")


def _converted(work: Path) -> Path:
    folder = _notes(work)
    brain = folder / ".dex" / "brain.git"
    brain.mkdir(parents=True)
    _git(brain, "init", "-q", "--bare")
    _git(folder, "push", "-q", brain, "HEAD:refs/dex/installed")
    for marker, role in ((folder / ".git" / "dex-vault-v2", "vault"), (brain / "dex-brain-v2", "brain")):
        marker.write_text(f'{{\n  "role": "{role}"\n}}\n', encoding="utf-8")
    (folder / "System" / ".dex").mkdir(parents=True)
    (folder / "System" / ".dex" / "topology.json").write_text("{}\n", encoding="utf-8")
    return folder


def _check(tmp_path: Path, folder: Path) -> subprocess.CompletedProcess[str]:
    """The folder check alone, as the PowerShell installer asks for it."""
    return _run(
        "bash", INSTALLER, DEX_CHECK_TARGET=str(folder), DEX_INSTALL_REPO=str(_release(tmp_path / "work"))
    )


def _snapshot(root: Path) -> dict[Path, bytes | None]:
    return {path: path.read_bytes() if path.is_file() else None for path in root.rglob("*")}


@pytest.mark.parametrize(
    ("build", "reason"),
    [
        (_notes, "not an untouched copy of Dex"),
        (_own_branch, "not an untouched copy of Dex"),
        (_stale_tracking_ref, "not an untouched copy of Dex"),
        (_inside_repository, "inside a larger Git repository"),
        (_checkout_inside_repository, "inside a larger Git repository"),
        (_broken_git, "Git cannot read"),
        (_linked_git, "kept somewhere else"),
        (_copied_install, "unfinished or does not match"),
    ],
)
def test_setup_stops_with_nothing_changed(tmp_path: Path, build, reason: str) -> None:
    work = tmp_path / "work"
    work.mkdir()
    folder = build(work)
    release = _release(work)
    before = _snapshot(work)

    result = _run(
        "bash", INSTALLER, HOME=str(tmp_path), DEX_INSTALL_DIR=str(folder), DEX_INSTALL_REPO=str(release)
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert reason in result.stdout
    assert "set Dex up in a new empty folder" in result.stdout
    assert _snapshot(work) == before


@pytest.mark.parametrize(
    "build",
    [
        _clone,
        lambda work: _clone(work, "--filter=blob:none", "--no-checkout"),
        _converted,
        lambda work: _download(work / "zip"),
        lambda work: work / "new",
    ],
    ids=["downloaded release", "partial clone", "converted install", "ZIP download", "new folder"],
)
def test_setup_accepts_folders_it_already_supported(tmp_path: Path, build) -> None:
    work = tmp_path / "work"
    work.mkdir()
    folder = build(work)
    before = _snapshot(work)

    result = _check(tmp_path, folder)

    assert (result.returncode, result.stdout) == (0, ""), result.stderr
    assert _snapshot(work) == before


def test_guided_setup_refuses_a_notes_folder_instead_of_asking_again(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    folder = _notes(work)

    result = _run(
        "bash",
        "-c",
        '. "$1"; dex_read_tty() { REPLY="$CHOSEN"; }; dex_choose_target',
        "bash",
        INSTALLER,
        CHOSEN=str(folder),
        HOME=str(tmp_path),
        DEX_INSTALL_LIB_ONLY="1",
        DEX_INSTALL_REPO=str(_release(work)),
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "not an untouched copy of Dex" in result.stdout
