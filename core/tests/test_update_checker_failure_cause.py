"""The update check answers despite Git's own setup probe, and names what failed.

Two intents, both from the same defect report. The check sometimes answered
UNKNOWN on a healthy release, on hosted macOS runs and on a person's Mac alike:
`git init` creates a short-lived symbolic link in a new repository to test for
symlink support, and the checker's live disk guard read that link as hostile
content. And when a check did fail, its result carried only a reason code that
covers dozens of different failures, so nothing said which one had happened.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from core.tests.test_update_checker import (
    _git,
    _init_repo,
    _installed_vault,
    _release,
    _verifier,
    # Autouse fixtures: importing them applies them to this file's tests too.
    deny_external_sockets,
    print_inconclusive_checks,
)
from core.utils import update_verifier as update_verifier_module
from core.utils.update_verifier import (
    STATUS_RELEASE,
    STATUS_SKIPPED,
    STATUS_UNKNOWN,
    EvidenceError,
    GitRunner,
    UpdateVerifier,
)

# The name and target of the link `git init` creates are Git's own: a name of
# seven characters starting with "t", pointing at "testing".
PROBE_NAME = "tprobe0"


def _git_holding_a_symlink_after(subcommand: str, path: Path, release: Path) -> Path:
    """Write a Git that leaves a symbolic link in the repository until released.

    It runs the real Git for every command. After the named subcommand it also
    creates the link `git init` creates, and keeps it until a line arrives on
    the `release` pipe, so the link is certain to exist while the checker polls.
    """
    real_git = shutil.which("git")
    assert real_git is not None
    path.write_text(
        "#!/bin/sh\n"
        f'case " $* " in *" {subcommand} "*) ;; *) exec "{real_git}" "$@" ;; esac\n'
        f'"{real_git}" "$@" || exit\n'
        "repository=; previous=\n"
        "for argument; do\n"
        '  [ "$previous" = --git-dir ] && repository=$argument\n'
        "  previous=$argument\n"
        "done\n"
        '[ -n "$repository" ] || repository=$previous\n'
        f'ln -s testing "$repository/{PROBE_NAME}" || exit\n'
        f'read _ < "{release}"\n'
        f'rm "$repository/{PROBE_NAME}"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


class _PollsWithProbe:
    """Count the checker's polls that find the link, and release Git after some.

    The checker calls its `cancelled` hook once per poll, just before its disk
    guard looks at the cache, which makes the hook a clock for the test: a whole
    poll passes with the link in place before Git is allowed to remove it.
    """

    def __init__(self, state: Path, release: Path, *, release_after: int) -> None:
        self.state = state
        self.release = release
        self.release_after = release_after
        self.count = 0
        self.released = False

    def __call__(self) -> bool:
        if any((cache / "objects.git" / PROBE_NAME).is_symlink() for cache in self.state.glob("objects-quarantine.*")):
            self.count += 1
        if self.count >= self.release_after and not self.released:
            try:
                descriptor = os.open(self.release, os.O_WRONLY | os.O_NONBLOCK)
            except OSError:
                return False
            os.write(descriptor, b"\n")
            os.close(descriptor)
            self.released = True
        return False


def test_check_answers_while_git_init_probe_symlink_is_in_the_new_cache(tmp_path: Path) -> None:
    """The defect: a healthy check was refused when the guard caught `git init`'s probe."""
    vault = _installed_vault(tmp_path / "vault")
    remote = tmp_path / "remote"
    _init_repo(remote)
    tag, _commit = _release(remote, "1.62.0")
    state = tmp_path / "state"
    release = tmp_path / "release"
    os.mkfifo(release)
    polls = _PollsWithProbe(state, release, release_after=2)
    runner = GitRunner(
        git_path=_git_holding_a_symlink_after("init", tmp_path / "git", release),
        allowed_protocol="file",
        cancelled=polls,
    )

    result = _verifier(vault, remote, state, git_runner=runner).check()

    assert result["status"] == STATUS_RELEASE
    assert result["tag"] == tag
    assert polls.count >= 2


def test_symlink_appearing_during_fetch_is_still_refused_and_names_the_step(tmp_path: Path) -> None:
    """The guard keeps watching fetched content, and its refusal says which Git step ran."""
    vault = _installed_vault(tmp_path / "vault")
    remote = tmp_path / "remote"
    _init_repo(remote)
    _release(remote, "1.62.0")
    state = tmp_path / "state"
    release = tmp_path / "release"
    os.mkfifo(release)
    # The guard must end the fetch on the first poll that finds the link. A
    # guard that is off never does, so Git is released after three polls and
    # the assertions below fail instead of the run hanging.
    polls = _PollsWithProbe(state, release, release_after=3)
    runner = GitRunner(
        git_path=_git_holding_a_symlink_after("fetch", tmp_path / "git", release),
        allowed_protocol="file",
        cancelled=polls,
    )

    result = _verifier(vault, remote, state, git_runner=runner).check()

    assert result == {
        "status": STATUS_UNKNOWN,
        "should_notify": False,
        "current_version": "1.61.0",
        "reason": "evidence-invalid",
        "detail": "git fetch: release quarantine contains a symlinked file",
    }
    assert polls.count == 1


def test_failed_git_command_names_step_exit_status_and_gits_own_error(tmp_path: Path) -> None:
    """A reason code alone did not say which command failed or why.

    The line leaves out what the server wrote and the address, the one place
    Git echoes a credential.
    """
    vault = _installed_vault(tmp_path / "vault")
    address = f"https://reader:{'x' * 12}@example.invalid/Dex.git/"
    failing_git = tmp_path / "git"
    failing_git.write_text(
        "#!/bin/sh\n"
        "echo 'remote: Internal Server Error' >&2\n"
        f"echo \"fatal: unable to access '{address}': The requested URL returned error: 500\" >&2\n"
        "exit 128\n",
        encoding="utf-8",
    )
    failing_git.chmod(0o755)

    result = update_verifier_module.prove_latest_release(
        vault,
        "stable",
        state_root=tmp_path / "state",
        git_runner=GitRunner(git_path=failing_git),
        wall_clock_seconds=10.0,
    )

    assert result == {
        "status": STATUS_UNKNOWN,
        "reason": "evidence-invalid",
        "detail": (
            "git ls-remote exited with status 128: "
            "fatal: unable to access '<url>': The requested URL returned error: 500"
        ),
    }


def test_saved_state_names_the_cause_until_a_later_check_can_tell(tmp_path: Path) -> None:
    """A check at session start prints nothing when it fails; the state file is its only trace."""
    vault = _installed_vault(tmp_path / "vault")
    remote = tmp_path / "remote"
    _init_repo(remote)
    _release(remote, "1.62.0")
    state = tmp_path / "state"
    verifier = _verifier(vault, remote, state)
    first = verifier.check()
    assert first["status"] == STATUS_RELEASE
    contradictory_tag, _commit = _release(remote, "1.63.0", package_version="1.62.9")

    failed = verifier.check(force=True)

    cause = "tagged package version contradicts the immutable tag"
    assert failed == {
        "status": STATUS_UNKNOWN,
        "should_notify": False,
        "current_version": "1.61.0",
        "reason": "evidence-invalid",
        "detail": cause,
    }
    saved = json.loads((state / "state.json").read_text())
    assert (saved["last_status"], saved["last_reason"], saved["last_detail"]) == (
        STATUS_UNKNOWN,
        "evidence-invalid",
        cause,
    )

    _git(remote, "tag", "-d", contradictory_tag)
    later = verifier.check(force=True)

    assert later["status"] == STATUS_SKIPPED
    assert "last_detail" not in json.loads((state / "state.json").read_text())


def test_cause_is_one_bounded_printable_line_without_the_home_folder_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cause is saved and returned to callers, so it follows the project's no-PII rule.

    It is also one bounded line, as the release fleet's failure records require
    of the detail they keep.
    """
    vault = _installed_vault(tmp_path / "vault")
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    errors: list[Exception] = [
        PermissionError(13, "Permission denied", str(home / "Library/Caches/Dex/state.json")),
        EvidenceError("first line\nsecond\tline \x1b[31mred"),
        EvidenceError("x" * 400),
    ]

    def fail_with_next_error(*_args, **_kwargs):
        raise errors.pop(0)

    monkeypatch.setattr(UpdateVerifier, "_remote_release_tags", fail_with_next_error)

    details = [
        update_verifier_module.prove_latest_release(
            vault,
            "stable",
            state_root=tmp_path / "state",
            wall_clock_seconds=10.0,
        )["detail"]
        for _ in range(3)
    ]

    assert details == [
        "PermissionError: [Errno 13] Permission denied: '~/Library/Caches/Dex/state.json'",
        "first line second line ?[31mred",
        "x" * 297 + "...",
    ]
