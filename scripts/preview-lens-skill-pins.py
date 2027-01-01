#!/usr/bin/env python3
"""Print a reviewable Dex Lens registry patch for named, edited active skills."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.lens_catalog_discovery import SKILL_ID
from core.lens_catalog_sources import HEX_SHA256, SkillSourceError, require_release_file
from core.utils.local_git import git_result

REGISTRY = "core/lens-catalog/registry.json"
SOURCE_BLOCK = re.compile(r'("source"\s*:\s*)(\{[^{}]*\})')
PIN_VALUE = re.compile(r'("(sha256|byte_size)"\s*:\s*)(?:"[0-9a-f]{64}"|[0-9]+)')


def _propose_pins(root: Path, entries: list[dict], names: list[str]) -> dict[str, dict]:
    proposed = {}
    for name in dict.fromkeys(names):
        matches = [entry for entry in entries if entry.get("id") == name]
        if len(matches) != 1:
            raise SkillSourceError(f"expected one registry entry for {name!r}, found {len(matches)}")
        entry = matches[0]
        source = entry.get("source")
        path = f".claude/skills/{name}/SKILL.md"
        if (
            not SKILL_ID.fullmatch(name)
            or name.startswith("anthropic-")
            or entry.get("availability") != "active"
            or entry.get("capability_class") != "active-skill"
            or not isinstance(source, dict)
            or source.get("kind") != "active-skill"
            or source.get("path") != path
        ):
            raise SkillSourceError(f"{name!r} is not an active skill with a canonical source in the registry")
        if (
            set(source) != {"kind", "path", "sha256", "byte_size"}
            or not isinstance(source["sha256"], str)
            or not HEX_SHA256.fullmatch(source["sha256"])
            or type(source["byte_size"]) is not int
            or source["byte_size"] < 0
        ):
            raise SkillSourceError(f"{name!r} has a malformed source pin; review the registry entry by hand")

        payload = require_release_file(root, path, context=f"skill {name!r}").read_bytes()
        pins = {"sha256": hashlib.sha256(payload).hexdigest(), "byte_size": len(payload)}
        if all(source[field] == value for field, value in pins.items()):
            continue
        changed = git_result(
            root,
            "diff",
            "--quiet",
            "--no-ext-diff",
            "--no-textconv",
            "HEAD",
            "--",
            path,
            profile="read-only",
            local_only=True,
        )
        if changed.returncode == 0:
            raise SkillSourceError(f"{name!r} has a stale pin but its skill file is unchanged from HEAD")
        if changed.returncode != 1:
            raise SkillSourceError(
                f"cannot compare {name!r} with HEAD: {changed.stderr.decode(errors='replace').strip()}"
            )
        source.update(pins)
        proposed[path] = pins
    return proposed


def _preview(root: Path, names: list[str]) -> str:
    if not (root / ".git").exists():
        raise SkillSourceError("run this command from the root of a Dex Core Git checkout")
    original = require_release_file(root, REGISTRY, context="Lens registry").read_text(encoding="utf-8")
    registry = json.loads(original)
    if (
        not isinstance(registry, dict)
        or type(registry.get("registry_version")) is not int
        or registry["registry_version"] != 1
    ):
        raise SkillSourceError(f"{REGISTRY} has an unsupported registry version")
    entries = registry.get("entries")
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise SkillSourceError(f"{REGISTRY} entries must be an array of objects")
    proposed = _propose_pins(root, entries, names)
    if not proposed:
        return ""

    def replace_source(match: re.Match[str]) -> str:
        block = match[2]
        path = json.loads(block).get("path")
        if not isinstance(path, str) or path not in proposed:
            return match[0]
        return match[1] + PIN_VALUE.sub(lambda pin: pin[1] + json.dumps(proposed[path][pin[2]]), block)

    # The registry is authored text with mixed escaping. Preserve it rather than reserializing the whole file.
    updated = SOURCE_BLOCK.sub(replace_source, original)
    if json.loads(updated) != registry:
        raise SkillSourceError(f"cannot isolate the requested source pins in {REGISTRY}; review the entries by hand")
    return "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=f"a/{REGISTRY}",
            tofile=f"b/{REGISTRY}",
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skills", metavar="SKILL_ID", nargs="+", help="registry ID, such as dex-improve")
    args = parser.parse_args()
    try:
        patch = _preview(Path.cwd(), args.skills)
    except (
        SkillSourceError,
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        RuntimeError,
        subprocess.TimeoutExpired,
    ) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    sys.stdout.buffer.write(patch.encode("utf-8"))


if __name__ == "__main__":
    main()
