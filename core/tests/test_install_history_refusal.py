"""Intent: setup stops, with nothing changed, in a folder whose Git history is not provably Dex's."""

import inspect
import os
import select
import shutil
import signal
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
INSTALLER = REPO / "install.sh"
OFFICIAL = "https://github.com/davekilleen/dex.git"
MIGRATOR = "core/migrations/v1-to-v2-brain-vault-split.cjs"
ENV = {
    **{key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "DEX_"))},
    **{f"GIT_{who}_{what}": "dex@example.com" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")},
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    # No test may reach the network. Tests that need the official address rewrite it.
    "GIT_ALLOW_PROTOCOL": "file",
    "DEX_INSTALL_NONINTERACTIVE": "1",
}


def _run(*command: object, cwd: Path | None = None, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        env={**ENV, **env},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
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


def _official(work: Path) -> dict[str, str]:
    """Git settings that serve the official address from the stand-in release."""
    config = work.parent / "gitconfig"
    config.write_text(f'[url "{_release(work).as_uri()}"]\n\tinsteadOf = {OFFICIAL}\n', encoding="utf-8")
    return {"GIT_CONFIG_GLOBAL": str(config)}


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


def _own_tag(work: Path) -> Path:
    """A commit that only a local tag still names."""
    folder = _own_branch(work)
    _git(folder, "tag", "-am", "kept", "kept", "mine")
    _git(folder, "branch", "-qD", "mine")
    _git(folder, "reflog", "expire", "--expire=now", "--all")
    return folder


def _own_commit_reset(work: Path) -> Path:
    """Committed, then reset: only the reflog still names the commit."""
    folder = _clone(work)
    _commit(folder)
    _git(folder, "reset", "-q", "--hard", "HEAD~1")
    return folder


def _unreadable_ref(work: Path) -> Path:
    folder = _clone(work)
    (folder / ".git" / "refs" / "heads" / "mine").write_text("not a commit\n", encoding="utf-8")
    return folder


def _detached_without_reflog(work: Path) -> Path:
    """A commit that only a detached HEAD names, in a folder that kept no reflog."""
    folder = _clone(work)
    _git(folder, "switch", "-q", "--detach")
    _commit(folder)
    shutil.rmtree(folder / ".git" / "logs")
    return folder


def _stale_tracking_ref(work: Path) -> Path:
    folder = _notes(work)
    _git(folder, "remote", "add", "origin", OFFICIAL)
    _git(folder, "update-ref", "refs/remotes/origin/release", "HEAD")
    return folder


def _inside_repository(work: Path) -> Path:
    _git(work, "init", "-q")
    return work / "Dex"


def _checkout_inside_repository(work: Path) -> Path:
    _git(work, "init", "-q")
    return _clone(work)


@pytest.fixture(scope="module")
def made_vault(tmp_path_factory) -> Path:
    """An aged, unconverted Dex folder, as the migrator's own tests build it."""
    made = _run("bash", REPO / "scripts" / "make-aged-vault-fixture.sh", TMPDIR=str(tmp_path_factory.mktemp("aged")))
    assert made.returncode == 0, made.stderr
    return Path(made.stdout.rsplit("Fixture ready: ", 1)[1].strip())


def _migrated(vault: Path, work: Path, **env: str) -> Path:
    folder = work / "Dex"
    shutil.copytree(vault, folder, symlinks=True)
    result = _run("node", folder / MIGRATOR, "--auto", cwd=folder, **env)
    assert result.returncode == (75 if env else 0), result.stdout + result.stderr
    return folder


def _converted(work: Path, vault: Path) -> Path:
    return _migrated(vault, work)


def _stopped_after_swap(work: Path, vault: Path) -> Path:
    return _migrated(vault, work, DEX_MIGRATION_STOP_AFTER="P5")


def _stopped_before_swap(work: Path) -> Path:
    """An official download where a conversion began and left only its journal."""
    folder = _clone(work)
    journal = folder / "System" / ".dex" / "migration-v2-state.json"
    journal.parent.mkdir(parents=True)
    journal.write_text('{\n  "status": "phase-complete"\n}\n', encoding="utf-8")
    return folder


def _copied_install(work: Path, vault: Path) -> Path:
    """A converted folder's files, under a Git history the person started."""
    folder = _converted(work, vault)
    (folder / ".git" / "dex-vault-v2").unlink()
    return folder


def _restored_without_archive(work: Path, vault: Path) -> Path:
    """A converted folder restored without the history kept from before the split."""
    folder = _converted(work, vault)
    shutil.rmtree(folder / ".dex" / "pre-split-archive.git")
    return folder


def _zip_rerun(work: Path) -> Path:
    """A ZIP download set up once: a journal and no Git history."""
    folder = _download(work / "zip")
    journal = folder / "System" / ".dex" / "migration-v2-state.json"
    journal.parent.mkdir(parents=True)
    journal.write_text('{\n  "status": "starting"\n}\n', encoding="utf-8")
    return folder


def _broken_git(work: Path) -> Path:
    (work / "notes" / ".git").mkdir(parents=True)
    return _download(work / "notes")


def _linked_git(work: Path, as_link: bool = False) -> Path:
    _git(work, "init", "-q", "--separate-git-dir", work / "history", work / "notes")
    if as_link:
        (work / "notes" / ".git").unlink()
        (work / "notes" / ".git").symlink_to(work / "history")
    return _download(work / "notes")


def _build(build, work: Path, request) -> Path:
    if "vault" in inspect.signature(build).parameters:
        return build(work, request.getfixturevalue("made_vault"))
    return build(work)


def _tools_that_stop_setup(tmp_path: Path) -> str:
    """A PATH on which a setup that got past the check ends at its first tool."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name in ("node", "npm", "npx", "python", "python3", "pip", "pip3", "curl"):
        (stubs / name).write_text("#!/bin/sh\nexit 97\n", encoding="utf-8")
        (stubs / name).chmod(0o755)
    return f"{stubs}{os.pathsep}{ENV['PATH']}"


def _check(folder: Path, work: Path) -> subprocess.CompletedProcess[str]:
    """The folder check alone, as the PowerShell installer asks for it."""
    return _run("bash", INSTALLER, DEX_CHECK_TARGET=str(folder), **_official(work))


def _snapshot(root: Path) -> dict[Path, str | bytes | None]:
    return {
        path: os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
        for path in root.rglob("*")
    }


@pytest.mark.parametrize(
    ("build", "reason"),
    [
        (_notes, "not an untouched copy of Dex"),
        (_own_branch, "not an untouched copy of Dex"),
        (_own_tag, "not an untouched copy of Dex"),
        (_own_commit_reset, "not an untouched copy of Dex"),
        (_unreadable_ref, "not an untouched copy of Dex"),
        (_detached_without_reflog, "not an untouched copy of Dex"),
        (_restored_without_archive, "unfinished or does not match"),
        (_stale_tracking_ref, "not an untouched copy of Dex"),
        (_inside_repository, "inside a larger Git repository"),
        (_checkout_inside_repository, "inside a larger Git repository"),
        (_broken_git, "Git cannot read"),
        (_linked_git, "kept somewhere else"),
        (lambda work: _linked_git(work, as_link=True), "kept somewhere else"),
        (_copied_install, "unfinished or does not match"),
        (_stopped_after_swap, "unfinished or does not match"),
        (_stopped_before_swap, "unfinished or does not match"),
    ],
)
def test_setup_stops_with_nothing_changed(tmp_path: Path, request, build, reason: str) -> None:
    work = tmp_path / "work"
    work.mkdir()
    folder = _build(build, work, request)
    official = _official(work)
    path = _tools_that_stop_setup(tmp_path)
    before = _snapshot(work)

    # Run from inside the folder, as someone who downloaded Dex there would.
    result = _run(
        "bash",
        INSTALLER,
        cwd=folder if folder.is_dir() else work,
        HOME=str(tmp_path),
        PATH=path,
        DEX_INSTALL_DIR=str(folder),
        **official,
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
        _zip_rerun,
        lambda work: work / "new",
    ],
    ids=["downloaded release", "partial clone", "converted install", "ZIP download", "ZIP rerun", "new folder"],
)
def test_setup_accepts_folders_it_already_supported(tmp_path: Path, request, build) -> None:
    work = tmp_path / "work"
    work.mkdir()
    folder = _build(build, work, request)
    _official(work)
    before = _snapshot(work)

    result = _check(folder, work)

    assert (result.returncode, result.stdout) == (0, ""), result.stderr
    assert _snapshot(work) == before


def test_another_download_address_does_not_make_its_history_official(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    fork = _clone(work)
    _commit(fork)
    _git(work, "clone", "-q", fork.as_uri(), work / "from-fork")

    result = _run(
        "bash", INSTALLER, DEX_CHECK_TARGET=str(work / "from-fork"), DEX_INSTALL_REPO=fork.as_uri(), **_official(work)
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "not an untouched copy of Dex" in result.stdout


def test_a_chosen_folder_is_checked_against_one_download(tmp_path: Path) -> None:
    """The guided chooser and the main flow both ask about the same folder."""
    work = tmp_path / "work"
    work.mkdir()
    folder = _clone(work)

    result = _run(
        "bash",
        "-c",
        '. "$1"; dex_stop_on_history "$2"; mv "$3" "$3.gone"; dex_stop_on_history "$2"',
        "bash",
        INSTALLER,
        folder,
        _release(work),
        DEX_INSTALL_LIB_ONLY="1",
        **_official(work),
    )

    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def _run_at_terminal(script: Path, typed: str, cwd: Path, **env: str) -> tuple[int, str]:
    """Runs a script on a real terminal, which its prompts read from."""
    import pty  # Its import fails on Windows, which must still collect this file.

    pid, terminal = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        os.execvpe("bash", ["bash", str(script)], {**ENV, **env})
    os.write(terminal, typed.encode())
    shown = b""
    while select.select([terminal], [], [], 120)[0]:
        try:
            chunk = os.read(terminal, 4096)
        except OSError:  # Linux reports a closed terminal as an error.
            break
        if not chunk:
            break
        shown += chunk
    else:
        os.kill(pid, signal.SIGKILL)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), shown.decode(errors="replace")


def test_guided_setup_refuses_a_notes_folder_instead_of_asking_again(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    folder = _notes(work)
    official = _official(work)
    # Outside a checkout, as a downloaded installer is, so setup asks where to go.
    installer = shutil.copy2(INSTALLER, tmp_path / INSTALLER.name)
    path = _tools_that_stop_setup(tmp_path)
    before = _snapshot(work)

    # Enter at the welcome, then the notes folder at the folder question. It starts
    # outside that folder: setup that never asks takes the folder it started in.
    status, shown = _run_at_terminal(
        installer,
        f"\n{folder}\n",
        cwd=work,
        HOME=str(tmp_path),
        PATH=path,
        CI="",
        DEX_INSTALL_NONINTERACTIVE="",
        **official,
    )

    _, _, after_question = shown.partition("Where should Dex live?")
    assert "not an untouched copy of Dex" in after_question, shown
    assert "set Dex up in a new empty folder" in after_question
    assert status == 1
    assert _snapshot(work) == before
