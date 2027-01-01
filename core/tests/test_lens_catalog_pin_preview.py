"""Contributor workflow from the Lens catalogue drift in batches #964 and #966."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.lens_catalog_sources import SkillSourceError, resolve_skill_source

ROOT = Path(__file__).resolve().parents[2]
PREVIEW = ROOT / "scripts/preview-lens-skill-pins.py"
REGISTRY = Path("core/lens-catalog/registry.json")
BEFORE_IMPROVE_EDIT = "ce7178c10bca490625d2bb93a553ee752d84df71^"
FIRST_STALE = "e108a0136e0f8f234f89d1695b6f6052dcfb1787"
FIRST_REPAIR = "a99957713187f8c2c7bd3bc2c269b054f3af08f3"
SECOND_STALE = "c2f3aaac608e7b037a913815c6f8536f666977ff"
SECOND_REPAIR = "3a44f6e0758473980b0de47fa74da010309829a4"


def _git(root: Path, *args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", "-c", f"core.hooksPath={os.devnull}", *args], cwd=root, input=stdin, check=True, capture_output=True
    ).stdout


def _blob(revision: str, path: Path) -> bytes:
    return _git(ROOT, "show", f"{revision}:{path.as_posix()}")


def _skill(name: str) -> Path:
    return Path(".claude/skills") / name / "SKILL.md"


def _skills_at(root: Path, revision: str, *names: str) -> None:
    for name in names:
        path = _skill(name)
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(_blob(revision, path))


def _checkout(root: Path, registry_at: str, *original_skills: tuple[str, str]) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "core.autocrlf", "false")
    (root / REGISTRY).parent.mkdir(parents=True)
    (root / REGISTRY).write_bytes(_blob(registry_at, REGISTRY))
    for name, revision in original_skills:
        _skills_at(root, revision, name)
    _git(root, "add", "--", ".")
    _git(root, "config", "user.name", "Dex Test")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "-c", "commit.gpgSign=false", "commit", "-qm", "Before skill edit")


def _preview(root: Path, *names: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run([sys.executable, str(PREVIEW), *names], cwd=root, capture_output=True)


def _sources(root: Path) -> dict:
    return {entry["id"]: entry["source"] for entry in json.loads((root / REGISTRY).read_bytes())["entries"]}


@pytest.mark.parametrize(
    ("stale", "repair", "original_skills"),
    [
        pytest.param(
            FIRST_STALE,
            FIRST_REPAIR,
            (("dex-improve", BEFORE_IMPROVE_EDIT), ("dex-obsidian-setup", f"{FIRST_STALE}^")),
            id="batch-964",
        ),
        pytest.param(SECOND_STALE, SECOND_REPAIR, (("dex-obsidian-setup", FIRST_REPAIR),), id="batch-966"),
    ],
)
def test_previews_historical_pin_repairs_without_accepting_them(
    tmp_path: Path, stale: str, repair: str, original_skills: tuple[tuple[str, str], ...]
) -> None:
    names = tuple(name for name, _ in original_skills)
    _checkout(tmp_path, stale, *original_skills)
    _skills_at(tmp_path, stale, *names)
    _git(tmp_path, "add", "--", _skill(names[0]).as_posix())
    status_before = _git(tmp_path, "status", "--porcelain")

    result = _preview(tmp_path, *names)

    assert result.returncode == 0, result.stderr.decode()
    assert result.stdout.startswith(b"--- a/core/lens-catalog/registry.json\n")
    assert (tmp_path / REGISTRY).read_bytes() == _blob(stale, REGISTRY)
    assert _git(tmp_path, "status", "--porcelain") == status_before
    for name in names:
        with pytest.raises(SkillSourceError, match="bytes do not match the authoritative sha256 or byte_size"):
            resolve_skill_source(_sources(tmp_path)[name], tmp_path)

    _git(tmp_path, "apply", "-", stdin=result.stdout)

    assert (tmp_path / REGISTRY).read_bytes() == _blob(repair, REGISTRY)
    for name in names:
        resolve_skill_source(_sources(tmp_path)[name], tmp_path)
    matching = _preview(tmp_path, *names)
    assert matching.returncode == 0, matching.stderr.decode()
    assert matching.stdout == b""


def test_leaves_the_other_changed_skill_out_of_the_diff(tmp_path: Path) -> None:
    _checkout(tmp_path, FIRST_STALE, ("dex-improve", BEFORE_IMPROVE_EDIT), ("dex-obsidian-setup", f"{FIRST_STALE}^"))
    _skills_at(tmp_path, FIRST_STALE, "dex-improve", "dex-obsidian-setup")
    unrequested = _sources(tmp_path)["dex-obsidian-setup"]

    result = _preview(tmp_path, "dex-improve")

    assert result.returncode == 0, result.stderr.decode()
    _git(tmp_path, "apply", "-", stdin=result.stdout)
    sources = _sources(tmp_path)
    resolve_skill_source(sources["dex-improve"], tmp_path)
    assert sources["dex-obsidian-setup"] == unrequested


@pytest.mark.parametrize(
    ("name", "original_skills", "expected"),
    [
        ("dex-obsidian-setup", (), "not tracked"),
        ("dex-obsidian-setup", (("dex-obsidian-setup", SECOND_STALE),), "unchanged from HEAD"),
        ("career-coach", (), "not an active skill"),
    ],
    ids=["untracked", "unchanged-stale", "dormant"],
)
def test_does_not_preview_ineligible_skill(
    tmp_path: Path, name: str, original_skills: tuple[tuple[str, str], ...], expected: str
) -> None:
    _checkout(tmp_path, SECOND_STALE, *original_skills)
    _skills_at(tmp_path, SECOND_STALE, "dex-obsidian-setup")

    result = _preview(tmp_path, name)

    assert result.returncode != 0
    assert result.stdout == b""
    assert name in result.stderr.decode()
    assert expected in result.stderr.decode()
