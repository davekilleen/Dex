"""Both installers' own download of Dex under Git for Windows' default settings.

Git for Windows turns ``core.autocrlf`` on when it is installed, which rewrites
text files to CRLF as they are downloaded. Dex compares its own files with the
release byte for byte, so each installer downloads with that conversion off,
for the new folder only. The release these tests download carries no
line-ending rules of its own, as every release before the rules shipped.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.windows_supported

REPO_ROOT = Path(__file__).resolve().parents[2]
BASH_INSTALLER = REPO_ROOT / "install.sh"
POWERSHELL_INSTALLER = REPO_ROOT / "install.ps1"
# The address the PowerShell installer downloads from.
OFFICIAL_ADDRESS = "https://github.com/davekilleen/dex.git"

RELEASED = {
    "core/provision.cjs": b"// released\nmodule.exports = {};\n",
    "install.sh": b"#!/bin/bash\necho released\n",
    "README.md": b"# Dex\n\nreleased\n",
    "00-Inbox/README.md": b"a starter note\n",
}


def _environment(home: Path) -> dict[str, str]:
    """A person's computer: no Git or installer settings but their own."""
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("GIT_", "DEX_")) and key != "XDG_CONFIG_HOME"
    }
    environment.update(HOME=str(home), USERPROFILE=str(home), GIT_CONFIG_NOSYSTEM="1")
    return environment


def _git(cwd: Path, environment: dict[str, str], *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments], cwd=cwd, env=environment, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


@pytest.fixture
def published(tmp_path: Path) -> Path:
    """A stand-in for Dex's release branch, saved with LF as releases are."""
    home = tmp_path / "publisher-home"
    home.mkdir()
    environment = _environment(home)
    source = tmp_path / "published"
    source.mkdir()
    _git(source, environment, "init", "--quiet", "--initial-branch=release")
    for relative, content in RELEASED.items():
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    _git(source, environment, "add", "--all")
    _git(
        source,
        environment,
        "-c",
        "user.name=Release",
        "-c",
        "user.email=release@localhost",
        "-c",
        "core.autocrlf=false",
        "commit",
        "--quiet",
        "-m",
        "release",
    )
    return source


def _windows_default_home(tmp_path: Path, published: Path) -> Path:
    """A home folder whose Git is set the way Git for Windows sets itself.

    The conversion sits in the person's own settings file, so a setting saved
    in a downloaded folder can outrank it. The second entry sends a download
    from the official address to the stand-in release instead.
    """
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_bytes(
        (
            "[core]\n\tautocrlf = true\n"
            f'[url "{published.as_uri()}"]\n\tinsteadOf = {OFFICIAL_ADDRESS}\n'
        ).encode("utf-8")
    )
    return home


def _bash() -> str | None:
    if os.name != "nt":
        return shutil.which("bash")
    # Windows also ships a bash.exe that opens Linux, which cannot run the installer.
    git = shutil.which("git")
    if git is None:
        return None
    for folder in Path(git).resolve().parents:
        candidate = folder / "bin" / "bash.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _powershell() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


def _assert_downloaded_as_released(target: Path, home: Path, settings_before: bytes) -> None:
    for relative, content in RELEASED.items():
        assert (target / relative).read_bytes() == content, relative
    environment = _environment(home)
    assert _git(target, environment, "config", "--local", "--get", "core.autocrlf").strip() == "false"
    # The person's own setting, for every other folder of theirs, is as they left it.
    assert (home / ".gitconfig").read_bytes() == settings_before
    assert _git(home, environment, "config", "--global", "--get", "core.autocrlf").strip() == "true"


def test_a_plain_download_in_this_home_rewrites_the_release(tmp_path: Path, published: Path) -> None:
    """The fault itself, so the installer tests below cannot pass by accident."""
    home = _windows_default_home(tmp_path, published)
    target = tmp_path / "Dex"

    _git(
        tmp_path,
        _environment(home),
        "clone",
        "--quiet",
        "--branch",
        "release",
        "--single-branch",
        OFFICIAL_ADDRESS,
        str(target),
    )

    assert (target / "README.md").read_bytes() == RELEASED["README.md"].replace(b"\n", b"\r\n")


@pytest.mark.skipif(_bash() is None, reason="bash is not installed")
def test_bash_installer_downloads_the_release_as_released(tmp_path: Path, published: Path) -> None:
    home = _windows_default_home(tmp_path, published)
    settings_before = (home / ".gitconfig").read_bytes()
    target = tmp_path / "Documents" / "Dex"
    environment = _environment(home)
    environment.update(
        DEX_INSTALL_LIB_ONLY="1",
        DEX_INSTALL_REPO=published.as_uri(),
        DEX_TEST_INSTALLER=BASH_INSTALLER.as_posix(),
        DEX_TEST_TARGET=target.as_posix(),
    )

    result = subprocess.run(
        [_bash(), "-c", 'set -e\n. "$DEX_TEST_INSTALLER"\ndex_bootstrap_clone "$DEX_TEST_TARGET"\n'],
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    _assert_downloaded_as_released(target, home, settings_before)


@pytest.mark.skipif(_powershell() is None, reason="PowerShell is not installed")
def test_powershell_installer_downloads_the_release_as_released(
    tmp_path: Path, published: Path
) -> None:
    home = _windows_default_home(tmp_path, published)
    settings_before = (home / ".gitconfig").read_bytes()
    target = tmp_path / "Documents" / "Dex"
    environment = _environment(home)
    environment.update(
        DEX_INSTALL_LIB_ONLY="1",
        DEX_TEST_INSTALLER=str(POWERSHELL_INSTALLER),
        DEX_TEST_TARGET=str(target),
    )

    result = subprocess.run(
        [
            _powershell(),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            ". $env:DEX_TEST_INSTALLER; Install-DexRepository -Target $env:DEX_TEST_TARGET | Out-Null",
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    _assert_downloaded_as_released(target, home, settings_before)
