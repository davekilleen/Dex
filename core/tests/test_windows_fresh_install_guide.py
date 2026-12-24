"""The Windows install commands work as printed and keep the person's files.

Intent: a person whose Windows copy cannot be updated installs a fresh one
"without losing the person's files". Git for Windows rewrites line endings on
download unless the command says otherwise, and the page's copy step lists
folders by name, so a path the ownership map later gives to the person would
stay behind unnoticed. These tests run the commands exactly as printed.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from core import portable_contract

REPO_ROOT = Path(__file__).resolve().parents[2]
README = REPO_ROOT / "README.md"
PAGE = REPO_ROOT / "docs" / "windows-fresh-install.md"
CHECK_STEP = "## Check that this is your problem"
COPY_STEP = "### 3. Copy your notes and settings across"

# The page tells the person that the fresh copy writes its own.
LEFT_BEHIND_ON_PURPOSE = {".mcp.json"}
# Runtime paths hold machine state, except these, which hold what the person
# and Dex wrote together.
PERSONAL_RUNTIME = {
    "System/Session_Learnings",
    "System/Session_Memory",
    "System/usage_log.md",
    "System/.onboarding-complete",
}
# Blank starters Dex ships beside the live file the person edits.
SHIPPED_STARTERS = {
    "System/user-profile-template.yaml",
    "System/user-profile.example.yaml",
    "System/pillars.example.yaml",
    "System/knowledge-half-life.example.yaml",
    "System/trusted-mcps.example.yaml",
    "System/.mcp.json.example",
    "env.example",
}


def _printed_commands(page: Path, heading: str) -> str:
    lines = page.read_text(encoding="utf-8").splitlines()
    opened = lines.index("```bash", lines.index(heading))
    return "\n".join(lines[opened + 1 : lines.index("```", opened)])


def _paste(commands: str, home: Path) -> str:
    result = subprocess.run(
        ["bash", "-c", commands],
        cwd=home,
        env={"HOME": str(home), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    return result.stdout


def _write(root: Path, relative: str, content: bytes) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


def _personal_files() -> list[str]:
    files = []
    for rule in portable_contract.RULES:
        personal = (
            rule.ownership in {"vault", "seed"} or rule.path in PERSONAL_RUNTIME
        ) and rule.path not in LEFT_BEHIND_ON_PURPOSE | SHIPPED_STARTERS
        if not personal:
            continue
        path = rule.path.replace("*-custom", "my-standup-custom")
        files.append(path if rule.kind == "file" else f"{path}/Zoë's note.md")
    return files


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    old, new = tmp_path / "Dex-old", tmp_path / "Dex"
    for relative in _personal_files():
        _write(old, relative, f"mine: {relative}\r\n".encode())
        if portable_contract.resolve(relative).ownership == "seed":
            _write(new, relative, b"starter\n")
    for root, content in ((old, b"old release\r\n"), (new, b"new release\n")):
        _write(root, "06-Resources/Dex_System/Updating_Dex.md", content)
        _write(root, "core/paths.py", content)
        _write(root, ".mcp.json", content)
    return old, new


def _contents(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def _read(path: Path) -> bytes | None:
    """The file a program finds under this name, or None.

    A Mac's tar stores accented letters in another Unicode form, and a Mac finds
    the file under either form, so a listing's spelling must not be compared.
    """
    return path.read_bytes() if path.is_file() else None


@pytest.fixture
def git_for_windows_home(tmp_path: Path) -> Path:
    """A home folder with Git for Windows' default, and a stand-in for GitHub."""
    official, home = tmp_path / "official", tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(
        "[core]\n\tautocrlf = true\n"
        "[user]\n\tname = Test\n\temail = test@example.com\n"
        f'[url "{official.as_uri()}"]\n'
        "\tinsteadOf = https://github.com/davekilleen/dex.git\n",
        encoding="utf-8",
    )
    _write(official, "install.sh", b"echo installer ran\n")
    _write(official, "version.txt", b"in progress\n")
    commit = "git add . && git -c core.safecrlf=false commit -q -m dex"
    _paste(f"cd '{official}' && git init -q -b main && {commit}", home)
    _write(official, "version.txt", b"released\n")
    _paste(f"cd '{official}' && git checkout -q -b release && {commit} && git checkout -q main", home)
    return home


@pytest.mark.parametrize(
    ("page", "heading"),
    [(README, "**Windows — Git Bash:**"), (PAGE, "### 2. Install a fresh copy")],
    ids=["readme", "fresh-install-page"],
)
def test_install_command_downloads_the_release_unchanged(
    git_for_windows_home: Path, page: Path, heading: str
) -> None:
    output = _paste(_printed_commands(page, heading), git_for_windows_home)

    assert output == "installer ran\n"
    assert (git_for_windows_home / "Dex/version.txt").read_bytes() == b"released\n"


def test_the_page_tells_a_stuck_copy_from_a_healthy_one(folders: tuple[Path, Path]) -> None:
    old, new = folders
    check = _printed_commands(PAGE, CHECK_STEP)

    assert _paste(check, new.parent) == "This page will not help.\n"
    new.rename(new.with_name("Dex-new"))
    old.rename(new)
    assert _paste(check, new.parent) == "Follow this page.\n"


def test_every_personal_file_reaches_the_fresh_copy(folders: tuple[Path, Path]) -> None:
    old, new = folders
    before = _contents(old)

    output = _paste(_printed_commands(PAGE, COPY_STEP), old.parent)

    missing = [name for name in _personal_files() if _read(new / name) != before[name]]
    assert missing == []
    assert output == "Copied. Your old folder is untouched.\n"
    assert _contents(old) == before


def test_the_fresh_copy_keeps_its_own_dex_files(folders: tuple[Path, Path]) -> None:
    old, new = folders

    _paste(_printed_commands(PAGE, COPY_STEP), old.parent)

    for name in ("06-Resources/Dex_System/Updating_Dex.md", "core/paths.py", ".mcp.json"):
        assert (new / name).read_bytes() == b"new release\n", name


def test_a_folder_the_person_made_is_named_when_it_stays_behind(
    folders: tuple[Path, Path],
) -> None:
    old, _new = folders
    _write(old, "Client work/notes.md", b"mine\n")
    _write(old, ".claude/skills/my-report/SKILL.md", b"mine\n")

    output = _paste(_printed_commands(PAGE, COPY_STEP), old.parent)

    assert output.splitlines() == [
        "Copied. Your old folder is untouched.",
        "Only in Dex-old: Client work",
        "Only in Dex-old: .claude/skills/my-report",
    ]


def test_a_file_that_cannot_be_read_is_not_reported_as_copied(
    folders: tuple[Path, Path],
) -> None:
    old, _new = folders
    (old / "03-Tasks/Tasks.md").chmod(0o000)

    output = _paste(_printed_commands(PAGE, COPY_STEP), old.parent)

    assert output == "Some files were not copied. Your old folder is untouched.\n"
