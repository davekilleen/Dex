"""Read Dex's installed release version without contacting a remote."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from core.utils.local_git import git_output

_MAX_BYTES = 1024 * 1024
_COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _read_json(path: Path) -> object:
    if path.is_symlink() or not path.is_file():
        raise ValueError("not a regular file")
    with path.open("rb") as stream:
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError("JSON exceeds size bound")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)


def _version(package: object) -> str | None:
    version = package.get("version") if isinstance(package, dict) else None
    return version if isinstance(version, str) and version else None


def installed_dex_version(vault_root: Path) -> str | None:
    """Prefer the installed split release; fall back to legacy live metadata."""
    try:
        root = Path(vault_root).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    try:
        topology = _read_json(root / "System/.dex/topology.json")
        commit = topology.get("installedRelease") if isinstance(topology, dict) else None
        brain = root / ".dex/brain.git"
        if (
            isinstance(commit, str)
            and _COMMIT.fullmatch(commit)
            and brain.is_dir()
            and not brain.is_symlink()
        ):
            raw = git_output(
                root,
                f"--git-dir={brain}",
                "cat-file", "blob", f"{commit}^{{commit}}:package.json",
                profile="read-only",
                timeout=2.0,
                max_output=_MAX_BYTES,
                local_only=True,
            )
            version = _version(json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object))
            if version is not None:
                return version
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        pass
    try:
        return _version(_read_json(root / "package.json"))
    except (OSError, ValueError, RuntimeError):
        return None
