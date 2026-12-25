"""A release's own line-ending rules.

Git for Windows converts text files to CRLF as it downloads them unless the
downloaded tree says otherwise. Dex compares its own files with the release
byte for byte, so a release must carry rules that keep those files as
released, and those rules must leave a person's own files alone.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from core import portable_contract

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSER_PATH = REPO_ROOT / "scripts" / "compose-release-gitattributes.py"

LF_TEXT = b"first line\nsecond line\n"
CRLF_TEXT = b"first line\r\nsecond line\r\n"
MIXED_TEXT = b"first line\r\nsecond line\nthird line\r\n"
# A NUL byte makes Git treat the file as binary whatever its name is.
BINARY = b"\x00\x01first\r\nsecond\n\x00"

# Files Dex owns, from every kind of place a release keeps them.
RELEASE_OWNED_FILES = (
    "core/paths.py",
    "core/lifecycle/catalog/release-hashes.json",
    ".scripts/lib/entity-pages.cjs",
    "docs/Dex_System/Updating_Dex.md",
    "packages/dex-contracts/dist/paths.contract.json",
    ".claude/skills/daily-plan/SKILL.md",
    ".claude/skills/_available/capabilities/career/skills/career-coach/SKILL.md",
    ".agents/skills/daily-plan/SKILL.md",
    "System/.installed-files.manifest",
    "System/.release-catalog.json",
    "System/.release-evidence-profile.json",
    "System/README.md",
    "06-Resources/Dex_System/Updating_Dex.md",
    ".obsidian/app.json",
    "README.md",
    "install.sh",
    "package.json",
)

# A person's own areas that sit inside the folders the rules cover.
PERSONAL_FILES_INSIDE_COVERED_FOLDERS = (
    ".claude/skills-custom/my-skill/SKILL.md",
    ".claude/skills/standup-custom/SKILL.md",
    ".agents/skills/standup-custom/SKILL.md",
    "core/mcp-custom/my_server.py",
    "core/mcp-premium/licensed_server.py",
)

# A person's files elsewhere, some right beside a file Dex owns and some with
# the same name as one.
PERSONAL_NOTES = (
    "00-Inbox/Ideas/an idea.md",
    "04-Projects/Launch/plan.md",
    "04-Projects/Launch/README.md",
    "04-Projects/Launch/package.json",
    "05-Areas/People/External/Sam_Rivera.md",
    "06-Resources/Dex_System/my own guide.md",
    "06-Resources/install.sh",
    ".obsidian/workspace.json",
    ".cursor/rules/my-rule.mdc",
    "CLAUDE.md",
    "CLAUDE-custom.md",
    "System/user-profile.yaml",
    "System/pillars.yaml",
    "Side work/README.md",
)


def _composer():
    spec = importlib.util.spec_from_file_location("compose_release_gitattributes", COMPOSER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _release_rules() -> bytes:
    source = (REPO_ROOT / ".gitattributes").read_bytes().decode("utf-8")
    return _composer().release_rules(source).encode("utf-8")


def _git_env(home: Path) -> dict[str, str]:
    """Git as a person's computer runs it: no settings but their own."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("GIT_") and key != "XDG_CONFIG_HOME"
    }
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
    )
    return env


def _git(cwd: Path, env: dict[str, str], *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments], cwd=cwd, env=env, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def _home(tmp_path: Path, *, autocrlf: str) -> Path:
    """A home folder whose own Git settings carry this line-ending conversion.

    The setting sits in the person's settings file, where Git for Windows'
    default sits, so a downloaded folder's own setting or rules can outrank it.
    """
    home = tmp_path / f"home-autocrlf-{autocrlf}"
    home.mkdir(exist_ok=True)
    (home / ".gitconfig").write_bytes(f"[core]\n\tautocrlf = {autocrlf}\n".encode("ascii"))
    return home


def _write(root: Path, files: dict[str, bytes]) -> None:
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def _published_release(tmp_path: Path, *, with_rules: bool) -> tuple[Path, dict[str, bytes]]:
    """A stand-in release branch, committed the way the release build commits it."""
    files = {relative: LF_TEXT for relative in RELEASE_OWNED_FILES}
    files[".claude/skills/anthropic-canvas-design/canvas-fonts/sample.ttf"] = BINARY
    files["00-Inbox/README.md"] = LF_TEXT
    if with_rules:
        files[".gitattributes"] = _release_rules()
    source = tmp_path / ("release-with-rules" if with_rules else "release-without-rules")
    source.mkdir()
    env = _git_env(_home(tmp_path, autocrlf="false"))
    _git(source, env, "init", "--quiet", "--initial-branch=release")
    _write(source, files)
    _git(source, env, "add", "--all")
    _git(source, env, "commit", "--quiet", "-m", "release")
    return source, files


def _download_with_windows_defaults(tmp_path: Path, source: Path, name: str) -> Path:
    target = tmp_path / name
    _git(
        tmp_path,
        _git_env(_home(tmp_path, autocrlf="true")),
        "clone",
        "--quiet",
        "--branch",
        "release",
        "--single-branch",
        source.as_uri(),
        str(target),
    )
    return target


def test_plain_download_with_windows_defaults_keeps_release_owned_files_as_released(
    tmp_path: Path,
) -> None:
    source, files = _published_release(tmp_path, with_rules=True)

    downloaded = _download_with_windows_defaults(tmp_path, source, "Dex")

    for relative in (*RELEASE_OWNED_FILES, ".gitattributes"):
        assert (downloaded / relative).read_bytes() == files[relative], relative
    binary = ".claude/skills/anthropic-canvas-design/canvas-fonts/sample.ttf"
    assert (downloaded / binary).read_bytes() == BINARY


def test_same_download_without_the_rules_rewrites_release_owned_files(tmp_path: Path) -> None:
    """The fault the rules cure, so the test above cannot pass by accident."""
    source, _files = _published_release(tmp_path, with_rules=False)

    downloaded = _download_with_windows_defaults(tmp_path, source, "Dex")

    for relative in RELEASE_OWNED_FILES:
        assert (downloaded / relative).read_bytes() == CRLF_TEXT, relative


def _history_round_trip(tmp_path: Path, name: str, rules: bytes | None) -> dict[str, bytes]:
    """Save a person's files in Git history, lose them, and bring them back."""
    env = _git_env(_home(tmp_path, autocrlf="true"))
    vault = tmp_path / name
    vault.mkdir()
    _git(vault, env, "init", "--quiet")
    if rules is not None:
        (vault / ".gitattributes").write_bytes(rules)
    contents = (LF_TEXT, CRLF_TEXT, MIXED_TEXT)
    personal = {
        f"{relative}.{index}": content
        for relative in (*PERSONAL_FILES_INSIDE_COVERED_FOLDERS, *PERSONAL_NOTES)
        for index, content in enumerate(contents)
    }
    _write(vault, personal)
    _git(vault, env, "add", "--all")
    _git(vault, env, "commit", "--quiet", "-m", "notes")
    for relative in personal:
        (vault / relative).unlink()
    _git(vault, env, "checkout", "--quiet", "--", ".")
    return {relative: (vault / relative).read_bytes() for relative in personal}


def test_personal_files_inside_covered_folders_come_back_from_history_byte_for_byte(
    tmp_path: Path,
) -> None:
    restored = _history_round_trip(tmp_path, "vault", _release_rules())

    for relative in PERSONAL_FILES_INSIDE_COVERED_FOLDERS:
        for index, content in enumerate((LF_TEXT, CRLF_TEXT, MIXED_TEXT)):
            assert restored[f"{relative}.{index}"] == content, f"{relative}.{index}"


def test_rules_change_nothing_about_how_git_keeps_personal_notes(tmp_path: Path) -> None:
    with_rules = _history_round_trip(tmp_path, "vault-with-rules", _release_rules())
    without_rules = _history_round_trip(tmp_path, "vault-without-rules", None)

    for relative in PERSONAL_NOTES:
        for index in range(3):
            key = f"{relative}.{index}"
            assert with_rules[key] == without_rules[key], key


def _sample_path(rule: portable_contract.Rule) -> str:
    path = rule.path.replace("*", "example")
    return f"{path}/note.md" if rule.kind == "dir" else path


@pytest.mark.parametrize(
    "rule",
    [rule for rule in portable_contract.RULES if rule.ownership in {"vault", "seed"}],
    ids=lambda rule: rule.rule_id,
)
def test_rules_never_convert_a_path_the_ownership_contract_gives_the_person(
    tmp_path: Path, rule: portable_contract.Rule
) -> None:
    env = _git_env(_home(tmp_path, autocrlf="true"))
    vault = tmp_path / "vault"
    vault.mkdir()
    _git(vault, env, "init", "--quiet")
    (vault / ".gitattributes").write_bytes(_release_rules())

    reported = _git(vault, env, "check-attr", "text", "--", _sample_path(rule)).strip()

    assert reported.rsplit(": ", 1)[1] in {"unspecified", "unset"}, reported


def test_composer_keeps_development_only_rules_out_of_a_release(tmp_path: Path) -> None:
    env = _git_env(_home(tmp_path, autocrlf="false"))
    release = tmp_path / "release"
    release.mkdir()
    _git(release, env, "init", "--quiet")
    (release / ".gitattributes").write_bytes(_release_rules())
    development = tmp_path / "development"
    development.mkdir()
    _git(development, env, "init", "--quiet")
    (development / ".gitattributes").write_bytes((REPO_ROOT / ".gitattributes").read_bytes())

    def attribute(root: Path, name: str, path: str) -> str:
        return _git(root, env, "check-attr", name, "--", path).strip().rsplit(": ", 1)[1]

    assert attribute(development, "export-ignore", "pyproject.toml") == "set"
    assert attribute(release, "export-ignore", "pyproject.toml") == "unspecified"
    assert attribute(development, "merge", "CHANGELOG.md") == "union"
    assert attribute(release, "merge", "CHANGELOG.md") == "unspecified"
    assert attribute(release, "eol", "core/paths.py") == "lf"


@pytest.mark.parametrize(
    "source",
    [
        "core/** text=auto eol=lf\n",
        "# >>> release rules\ncore/** text=auto eol=lf\n",
        "# <<< release rules\ncore/** text=auto eol=lf\n# >>> release rules\n",
        "# >>> release rules\n# >>> release rules\ncore/** text=auto eol=lf\n# <<< release rules\n",
        "# >>> release rules\n# only a comment\n.claude/skills-custom/** -text\n# <<< release rules\n",
    ],
    ids=["no-markers", "unclosed", "reversed", "opened-twice", "forces-nothing-to-lf"],
)
def test_composer_refuses_a_source_without_one_usable_block(source: str) -> None:
    composer = _composer()

    with pytest.raises(composer.CompositionError):
        composer.release_rules(source)


def test_composer_rewrites_the_file_it_is_given(tmp_path: Path) -> None:
    target = tmp_path / ".gitattributes"
    target.write_bytes((REPO_ROOT / ".gitattributes").read_bytes())

    result = subprocess.run(
        [sys.executable, str(COMPOSER_PATH), str(target)], capture_output=True, text=True, timeout=30
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert target.read_bytes() == _release_rules()
