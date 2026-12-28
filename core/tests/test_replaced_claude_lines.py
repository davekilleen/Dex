"""Lines an old installed updater removed from CLAUDE.md are found and offered back.

Intent (DEX-118's reproduction, 28 December 2026): a Dex folder on 1.81.16 with
its own line in CLAUDE.md outside the personal block lost it on updating, with a
copy left in System/backups/pre-split/files/CLAUDE.md. Dex must tell the person
after the update and give the line back, without overwriting or repeating
anything already in their files and without deleting the copy.

The CLAUDE.md files and the release history here are the real published ones.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from core.health import post_update
from core.transaction.snapshot import Snapshot
from core.update import replaced_claude_lines as replaced

REPO = Path(__file__).resolve().parents[2]
OLD = "dist/release/v1.81.16-281202d"
NEW = "dist/release/v1.97.37-3dab986"
# The first published release that keeps typed lines: 1.97.1 to 1.97.8 have no
# dist tag on GitHub, so a fresh checkout cannot fetch one.
GUARDED = "dist/release/v1.97.9-2d16599"
OWN_LINE = "Always reply in British English."


def _git(*args: str, cwd: Path = REPO) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, encoding="utf-8"
    ).stdout


def _shipped(release: str, name: str = "CLAUDE.md") -> str:
    return _git("show", f"{release}:{name}")


@pytest.fixture(scope="module")
def brain(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The private product store a split folder holds: published releases only."""
    store = tmp_path_factory.mktemp("brain") / "brain.git"
    _git("init", "--bare", "--quiet", str(store))
    # A fetch starts background maintenance, whose lock file can vanish while a
    # test is copying this store.
    _git(f"--git-dir={store}", "config", "maintenance.auto", "false")
    for release in (GUARDED, NEW):
        _git(f"--git-dir={store}", "fetch", "--quiet", "--no-tags", str(REPO), release)
        _git(f"--git-dir={store}", "update-ref", f"refs/tags/{release}", "FETCH_HEAD")
    return store


def _write(vault: Path, name: str, text: str) -> Path:
    target = vault / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))
    return target


def _with_own_line(release: str, line: str = OWN_LINE) -> str:
    return _shipped(release) + f"\n{line}\n"


def _updated_folder(tmp_path: Path, brain: Path, *, copy: str | None) -> Path:
    """A folder after the update: the new release's CLAUDE.md, the old copy kept."""
    vault = tmp_path / "vault"
    shutil.copytree(brain, vault / ".dex" / "brain.git")
    _write(vault, "CLAUDE.md", _shipped(NEW))
    _write(vault, "CLAUDE-custom.md", "")
    if copy is not None:
        _write(vault, replaced.PRE_SPLIT_COPY, copy)
    return vault


def _lines(vault: Path) -> list[str]:
    return [line for _, lines in replaced.replaced_lines(vault) for line in lines]


def test_the_line_an_old_update_removed_is_listed_and_nothing_is_touched(
    tmp_path: Path, brain: Path
) -> None:
    vault = _updated_folder(tmp_path, brain, copy=_with_own_line(OLD))
    before = {p: p.read_bytes() for p in vault.rglob("*.md")}

    assert replaced.replaced_lines(vault) == [(replaced.PRE_SPLIT_COPY, (OWN_LINE,))]
    text = replaced.notice(vault)

    assert OWN_LINE in text
    assert "Change nothing before they answer" in text
    assert {p: p.read_bytes() for p in vault.rglob("*.md")} == before


@pytest.mark.parametrize("home", ["CLAUDE.md", "CLAUDE-custom.md"])
def test_a_line_the_person_already_has_is_not_offered_again(
    tmp_path: Path, brain: Path, home: str
) -> None:
    vault = _updated_folder(tmp_path, brain, copy=_with_own_line(OLD))
    with (vault / home).open("a", encoding="utf-8") as handle:
        handle.write(f"\n{OWN_LINE}\n")

    assert replaced.notice(vault) == ""


def test_setup_answers_and_the_personal_block_are_not_listed(
    tmp_path: Path, brain: Path
) -> None:
    old = _shipped(OLD)
    start = old.index("## User Profile")
    end = old.index("---", start)
    profile = (
        "## User Profile\n\n<!-- Updated during onboarding -->\n"
        "**Name:** Sam Rivera\n**Role:** Product Manager\n**Company Size:** 40\n"
        "**Working Style:** casual\n**Pillars:**\n- Growth\n- Hiring\n\n"
        "Call me Sam, never Samuel.\n\n"
    )
    old = old[:start] + profile + old[end:]
    old = old.replace(
        "## USER_EXTENSIONS_END", "Inside the block.\n## USER_EXTENSIONS_END"
    )
    vault = _updated_folder(tmp_path, brain, copy=old)

    assert _lines(vault) == ["Call me Sam, never Samuel."]


def test_an_answer_stops_the_question_but_not_for_later_losses(
    tmp_path: Path, brain: Path
) -> None:
    vault = _updated_folder(tmp_path, brain, copy=_with_own_line(OLD))

    assert replaced.mark_answered(vault) == 1
    assert replaced.notice(vault) == ""
    assert (vault / replaced.PRE_SPLIT_COPY).read_text("utf-8") == _with_own_line(OLD)

    _write(vault, replaced.PRE_SPLIT_COPY, _with_own_line(OLD, "Never book Fridays."))
    assert _lines(vault) == ["Never book Fridays."]


def _update_snapshot(vault: Path, release: str, claude: str) -> None:
    """What the updater of ``release`` saved before applying the next one."""
    _write(vault, "CLAUDE.md", claude)
    _write(vault, "package.json", _shipped(release, "package.json"))
    Snapshot(vault / replaced.TX_ROOT / "20261228T100000-0a1b2c3d" / "snapshot").capture(
        vault, ["package.json", "CLAUDE.md"]
    )
    _write(vault, "CLAUDE.md", _shipped(NEW))


def test_an_already_split_folder_is_helped_from_the_update_snapshot(
    tmp_path: Path, brain: Path
) -> None:
    vault = _updated_folder(tmp_path, brain, copy=None)
    _update_snapshot(vault, OLD, _with_own_line(OLD))

    [(source, lines)] = replaced.replaced_lines(vault)

    assert lines == (OWN_LINE,)
    assert source.startswith("System/.dex/tx/") and (vault / source).is_file()


def test_a_line_removed_under_a_guarded_updater_stays_removed(
    tmp_path: Path, brain: Path
) -> None:
    vault = _updated_folder(tmp_path, brain, copy=None)
    _update_snapshot(vault, GUARDED, _with_own_line(GUARDED))

    assert replaced.notice(vault) == ""


def test_nothing_is_claimed_when_dex_wording_cannot_be_told_apart(
    tmp_path: Path, brain: Path
) -> None:
    vault = _updated_folder(tmp_path, brain, copy=_with_own_line(OLD))
    shutil.rmtree(vault / ".dex")

    assert replaced.notice(vault) == ""


def test_the_post_update_check_says_it_in_the_update_session(
    tmp_path: Path, brain: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    vault = _updated_folder(tmp_path, brain, copy=_with_own_line(OLD))

    post_update.main(["--vault", str(vault)])

    assert OWN_LINE in capsys.readouterr().out


@pytest.mark.skipif(os.name == "nt", reason="the stock hook is run by bash")
def test_the_next_session_says_it(tmp_path: Path, brain: Path) -> None:
    vault = _updated_folder(tmp_path, brain, copy=_with_own_line(OLD))
    _write(
        vault,
        "core/update/replaced_claude_lines.py",
        Path(replaced.__file__).read_text("utf-8"),
    )

    session = subprocess.run(
        ["bash", str(REPO / ".claude/hooks/session-start.sh")],
        cwd=vault,
        env={
            **os.environ,
            "CLAUDE_PROJECT_DIR": str(vault),
            "DEX_PYTHON": sys.executable,
            "DEX_SESSION_CONTEXT_DEDUP_FILE": str(tmp_path / "dedup"),
            "DEX_LAUNCH_AGENTS_DIR": str(tmp_path / "agents"),
            "HOME": str(tmp_path),
        },
        check=True,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )

    assert f"  {OWN_LINE}" in session.stdout.splitlines()
