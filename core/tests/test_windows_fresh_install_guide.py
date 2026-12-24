"""The Windows fresh-install page brings every file that belongs to the person.

Intent: a person whose Windows copy cannot be updated installs a fresh one
"without losing the person's files". The page's copy step lists folders by
name, so a path the ownership map later gives to the person would stay behind
unnoticed. These tests run the step exactly as the page prints it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from core import portable_contract

REPO_ROOT = Path(__file__).resolve().parents[2]
PAGE = REPO_ROOT / "docs" / "windows-fresh-install.md"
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


def _copy_step() -> str:
    lines = PAGE.read_text(encoding="utf-8").splitlines()
    heading = lines.index(COPY_STEP)
    opened = lines.index("```bash", heading)
    return "\n".join(lines[opened + 1 : lines.index("```", opened)])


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


def _write(root: Path, relative: str, content: bytes) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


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


def _run_copy_step(home: Path) -> str:
    result = subprocess.run(
        ["bash", "-c", _copy_step()],
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    return result.stdout


def _contents(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def test_every_personal_file_reaches_the_fresh_copy(folders: tuple[Path, Path]) -> None:
    old, new = folders
    before = _contents(old)

    output = _run_copy_step(old.parent)

    after = _contents(new)
    missing = [name for name in _personal_files() if after.get(name) != before[name]]
    assert missing == []
    assert output == "Copied. Your old folder is untouched.\n"
    assert _contents(old) == before


def test_the_fresh_copy_keeps_its_own_dex_files(folders: tuple[Path, Path]) -> None:
    old, new = folders

    _run_copy_step(old.parent)

    for name in ("06-Resources/Dex_System/Updating_Dex.md", "core/paths.py", ".mcp.json"):
        assert (new / name).read_bytes() == b"new release\n", name


def test_a_folder_the_person_made_is_named_when_it_stays_behind(
    folders: tuple[Path, Path],
) -> None:
    old, _new = folders
    _write(old, "Client work/notes.md", b"mine\n")
    _write(old, ".claude/skills/my-report/SKILL.md", b"mine\n")

    output = _run_copy_step(old.parent)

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

    output = _run_copy_step(old.parent)

    assert output == "Some files were not copied. Your old folder is untouched.\n"
