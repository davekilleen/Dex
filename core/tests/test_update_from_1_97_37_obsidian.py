"""Folders on Dex 1.97.37 can take the next release after Obsidian saved settings.

Intent: an update is run by the version already installed, so the only way to
free a 1.97.37 folder is what the next release contains. These tests run the
updater of the published 1.97.37, taken from its tag, against a small release
that carries this checkout's own ``.obsidian`` files.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from core.health import post_update
from core.tests.test_apply_update import (  # noqa: F401 - pytest fixture
    _equip_with_lifecycle_state,
    _retarget_release,
    _verified,
    _write,
    split_release_fixture,
)
from core.update import apply_update

REPO_ROOT = Path(__file__).resolve().parents[2]
OLD_TAG = "v1.97.37"
APP_JSON = ".obsidian/app.json"

# Preview, let a person read it for longer than the backup name's one-second
# clock, then approve: the same calls /dex-update makes.
APPROVE_WITH_INSTALLED_CODE = """
import json, sys, time
from core.lifecycle import service
from core.transaction.engine import PlanRejected
vault, release = sys.argv[1], json.loads(sys.argv[2])
previewed = service.build_and_preview_delivered_release(vault, release)
time.sleep(1.1)
try:
    service.execute_approved_delivered_release(
        vault, previewed["preview"], previewed["approval_token"]
    )
    outcome = "applied"
except PlanRejected as error:
    outcome = str(error)
writes = {w["path"]: w["action"] for w in previewed["preview"]["writes"]}
print(json.dumps({"outcome": outcome, "writes": writes}))
"""


def _old_git(*arguments: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), *arguments], check=True, capture_output=True
    ).stdout


@pytest.fixture(scope="module")
def old_dex(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not _old_git("tag", "--list", OLD_TAG).strip():
        pytest.skip(f"required shipped git tag {OLD_TAG} is unavailable")
    destination = tmp_path_factory.mktemp("dex-1-97-37")
    archive = _old_git("archive", "--format=tar", OLD_TAG, "core", APP_JSON)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as release:
        release.extractall(destination, filter="data")
    return destination


@pytest.fixture
def folder_on_old_dex(
    split_release_fixture: dict[str, object],  # noqa: F811
    old_dex: Path,
) -> dict[str, object]:
    """A folder whose installed release shipped the 1.97.37 Obsidian file."""
    shipped = (old_dex / APP_JSON).read_bytes()
    _retarget_release(split_release_fixture, APP_JSON, shipped, version="1.97.37")
    vault = split_release_fixture["vault"]
    apply_update.apply_verified_release(vault, _verified(split_release_fixture))
    assert (vault / APP_JSON).read_bytes() == shipped
    # Obsidian keeps its window layout beside the settings.
    _write(vault, ".obsidian/workspace.json", b'{"main":{}}')
    return split_release_fixture


def _publish_next(fixture: dict[str, object], obsidian: dict[str, bytes]) -> None:
    release = fixture["release"]
    (release / APP_JSON).unlink()
    for relative, content in obsidian.items():
        _write(release, relative, content)
    _equip_with_lifecycle_state(release, "1.97.39")
    _retarget_release(fixture, "README.md", b"next brain\n", version="1.97.39")


def _obsidian_files_in_this_checkout() -> dict[str, bytes]:
    tracked = _old_git("ls-files", "-z", "--", ".obsidian").decode("utf-8").split("\0")
    return {path: (REPO_ROOT / path).read_bytes() for path in tracked if path}


def _update_with_old_dex(fixture: dict[str, object], old_dex: Path) -> dict[str, object]:
    identity = apply_update._release_identity(_verified(fixture))
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            APPROVE_WITH_INSTALLED_CODE,
            str(fixture["vault"]),
            json.dumps(identity),
        ],
        cwd=old_dex,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.splitlines()[-1])


def _resaved(shipped: bytes) -> bytes:
    """Obsidian writes the same settings without the final newline."""
    return shipped.rstrip(b"\n")


def _edited(shipped: bytes) -> bytes:
    settings = json.loads(shipped)
    settings["userIgnoreFilters"].remove("docs/")
    settings["showLineNumber"] = True
    return json.dumps(settings, indent=2).encode("utf-8")


def test_old_dex_refuses_a_release_that_carries_the_obsidian_file(
    folder_on_old_dex: dict[str, object], old_dex: Path
) -> None:
    """The fault itself, so the tests below cannot pass by accident."""
    vault = folder_on_old_dex["vault"]
    shipped = (old_dex / APP_JSON).read_bytes()
    _write(vault, APP_JSON, _resaved(shipped))
    _publish_next(folder_on_old_dex, {APP_JSON: shipped})

    result = _update_with_old_dex(folder_on_old_dex, old_dex)

    assert "approval does not match the current exact preview" in result["outcome"]
    assert (vault / "README.md").read_bytes() == b"new brain\n"


@pytest.mark.parametrize("change", [_resaved, _edited], ids=["resaved", "edited"])
def test_old_dex_takes_the_next_release_and_leaves_obsidian_settings_alone(
    folder_on_old_dex: dict[str, object], old_dex: Path, change
) -> None:
    vault = folder_on_old_dex["vault"]
    mine = change((old_dex / APP_JSON).read_bytes())
    _write(vault, APP_JSON, mine)
    _publish_next(folder_on_old_dex, _obsidian_files_in_this_checkout())

    result = _update_with_old_dex(folder_on_old_dex, old_dex)

    assert result["outcome"] == "applied"
    assert (vault / "README.md").read_bytes() == b"next brain\n"
    assert (vault / APP_JSON).read_bytes() == mine
    assert sorted(path.name for path in (vault / ".obsidian").iterdir()) == [
        "app.json",
        "workspace.json",
    ]


@pytest.mark.parametrize("uses_obsidian", [True, False])
def test_unedited_copy_goes_and_only_an_obsidian_user_is_told(
    folder_on_old_dex: dict[str, object],
    old_dex: Path,
    capsys: pytest.CaptureFixture[str],
    uses_obsidian: bool,
) -> None:
    """The cost of the fix: the person hears of it once, and is not told twice."""
    vault = folder_on_old_dex["vault"]
    if not uses_obsidian:
        (vault / ".obsidian/workspace.json").unlink()
    _publish_next(folder_on_old_dex, _obsidian_files_in_this_checkout())

    result = _update_with_old_dex(folder_on_old_dex, old_dex)

    assert result["outcome"] == "applied"
    assert result["writes"][APP_JSON] == "delete"
    assert not (vault / APP_JSON).exists()
    assert post_update.main(["--vault", str(vault)]) == 0
    assert ("--hide-dex-folders" in capsys.readouterr().out) is uses_obsidian

    _write(vault, APP_JSON, b"{}")
    assert post_update.main(["--vault", str(vault)]) == 0
    assert "--hide-dex-folders" not in capsys.readouterr().out
