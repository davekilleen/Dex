"""Find the CLAUDE.md lines an old installed updater replaced, so Dex can give them back.

An update is run by the updater already installed in the folder, and updaters
before 1.97.8 rebuild CLAUDE.md without looking at what was typed into it. No
release can change that run. What a new release can do is read the copy the old
run left behind and say what is missing:

* the one-time split keeps ``System/backups/pre-split/files/CLAUDE.md``;
* every applied update keeps a snapshot under ``System/.dex/tx/``.

This module never writes CLAUDE.md, CLAUDE-custom.md or either copy. Dex adds
lines to CLAUDE-custom.md only after the person says yes; the one file written
here records which lines they have already answered about.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

PRE_SPLIT_COPY = "System/backups/pre-split/files/CLAUDE.md"
TX_ROOT = "System/.dex/tx"
ANSWERED = "System/.dex/claude-lines-answered.json"
BRAIN_GIT = ".dex/brain.git"
ARCHIVE_MARKER = ".dex/pre-split-archive.git/dex-pre-split-v2-archive.json"

# The first release whose updater refuses to drop a line typed into CLAUDE.md.
# A copy left by that release or a later one cannot hold a line an update lost,
# so anything missing from it was removed on purpose.
FIRST_GUARDED = (1, 97, 8)

_BLOCK = re.compile(
    r"^## USER_EXTENSIONS_START[^\n]*\n.*?^## USER_EXTENSIONS_END[^\n]*$",
    re.DOTALL | re.MULTILINE,
)
# Setup writes these from the person's answers, which live on in
# System/user-profile.yaml, so a changed one is not a line they lost.
_PROFILE_FIELD = re.compile(
    r"^\*\*(?:Name|Role|Company Size|Working Style|Pillars):\*\*"
)
LISTING_LIMIT = 40


def _read(path: Path) -> str | None:
    if path.is_symlink():
        return None
    try:
        return path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return None


def _git(vault: Path, *args: str, stdin: bytes | None = None) -> bytes | None:
    try:
        done = subprocess.run(
            ["git", f"--git-dir={vault / BRAIN_GIT}", *args],
            input=stdin,
            capture_output=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _dex_lines(vault: Path) -> set[str]:
    """Every line any CLAUDE.md in the official release history has held.

    The whole history, not just release tags: an old folder's copy carries the
    wording of the version it was on, and the store has no tag for that one.
    """
    commits = _git(vault, "rev-list", "--all", "--", "CLAUDE.md")
    if not commits:
        return set()
    wanted = b"".join(commit + b":CLAUDE.md\n" for commit in commits.split())
    blobs = _git(vault, "cat-file", "--batch", stdin=wanted)
    if blobs is None:
        return set()
    # The batch headers between blobs are never lines a person typed.
    return {line.rstrip() for line in blobs.decode("utf-8", errors="replace").split("\n")}


def _older_than_guard(version: object) -> bool:
    match = re.match(r"(\d+)\.(\d+)\.(\d+)", str(version))
    return bool(match) and tuple(map(int, match.groups())) < FIRST_GUARDED


def _split_copy(vault: Path) -> Path | None:
    """The pre-split copy, when the folder split from an unguarded release."""
    copy = vault / PRE_SPLIT_COPY
    if not copy.is_file():
        return None
    try:
        marker = json.loads((vault / ARCHIVE_MARKER).read_bytes())
        package = _git(vault, "show", f"{marker['releaseCommit']}:package.json")
        version = json.loads(package or b"")["version"]
    except (OSError, ValueError, KeyError, TypeError):
        # The undo archive may be gone by now. The copy is still the person's.
        return copy
    return copy if _older_than_guard(version) else None


def _update_copies(vault: Path) -> list[Path]:
    """CLAUDE.md as it stood before each update run by an unguarded release."""
    copies: list[Path] = []
    for manifest in sorted((vault / TX_ROOT).glob("*/snapshot/manifest.json")):
        try:
            entries = json.loads(manifest.read_bytes())["entries"]
            stored = {
                entry["relative"]: (manifest.parent / f"{index:06d}.bin", entry["sha256"])
                for index, entry in enumerate(entries)
                if entry["existed"]
            }
            # The update's own package.json says which release was installed.
            package, _ = stored["package.json"]
            if not _older_than_guard(json.loads(package.read_bytes())["version"]):
                continue
            copy, digest = stored["CLAUDE.md"]
            if hashlib.sha256(copy.read_bytes()).hexdigest() == digest:
                copies.append(copy)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return copies


def _own_lines(text: str) -> list[str]:
    """Lines outside the personal block, minus what setup filled in."""
    lines: list[str] = []
    in_profile = in_pillars = False
    for line in _BLOCK.sub("", text.replace("\r\n", "\n")).split("\n"):
        line = line.rstrip()
        if line.startswith("## "):
            in_profile = line == "## User Profile"
            in_pillars = False
        elif line == "---":
            in_profile = in_pillars = False
        if in_profile:
            if _PROFILE_FIELD.match(line):
                in_pillars = line.startswith("**Pillars:**")
                continue
            if in_pillars and line.startswith("- "):
                continue
            in_pillars = False
        if line.strip() and not line.startswith("## USER_EXTENSIONS_"):
            lines.append(line)
    return lines


def _key(line: str) -> str:
    return hashlib.sha256(line.strip().encode("utf-8")).hexdigest()


def _answered(vault: Path) -> set[str]:
    try:
        return set(json.loads((vault / ANSWERED).read_bytes())["lines"])
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def replaced_lines(vault: Path) -> list[tuple[str, tuple[str, ...]]]:
    """(copy holding them, lines) for what an old update took and nobody has back.

    Silent when it cannot tell Dex's wording from the person's: listing shipped
    text as theirs would have Dex copy it over their instructions.
    """
    copies = [copy for copy in (_split_copy(vault), *_update_copies(vault)) if copy]
    if not copies:
        return []
    dex = _dex_lines(vault)
    live = _read(vault / "CLAUDE.md")
    if not dex or live is None:
        return []
    kept = f"{live}\n{_read(vault / 'CLAUDE-custom.md') or ''}".split("\n")
    seen = {line.strip() for line in kept} | {line.strip() for line in dex}
    answered = _answered(vault)
    found: list[tuple[str, tuple[str, ...]]] = []
    for copy in copies:
        lost = []
        for line in _own_lines(_read(copy) or ""):
            if line.strip() in seen or _key(line) in answered:
                continue
            seen.add(line.strip())
            lost.append(line)
        if lost:
            found.append((copy.relative_to(vault).as_posix(), tuple(lost)))
    return found


def mark_answered(vault: Path) -> int:
    """Stop raising the lines listed now; the person has said what to do."""
    keys = {_key(line) for _, lines in replaced_lines(vault) for line in lines}
    if keys:
        target = vault / ANSWERED
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"lines": sorted(_answered(vault) | keys)}), encoding="utf-8"
        )
        temporary.replace(target)
    return len(keys)


def notice(vault: Path) -> str:
    """What Dex is told to tell the person; empty when nothing is missing."""
    found = replaced_lines(vault)
    if not found:
        return ""
    total = sum(len(lines) for _, lines in found)
    noun = "line" if total == 1 else "lines"
    out = [
        f"--- Lines an update removed from CLAUDE.md ({total}) ---",
        "Tell the person this now, before anything else, and show them the lines: "
        f"an earlier Dex update replaced CLAUDE.md, and {total} {noun} of theirs "
        "outside the personal block went with it. A copy is safe.",
    ]
    shown = 0
    for source, lines in found:
        out.append(f"From {source}:")
        for line in lines[: LISTING_LIMIT - shown]:
            out.append(f"  {line}")
        shown += min(len(lines), LISTING_LIMIT - shown)
    if total > shown:
        out.append(f"  ...and {total - shown} more in the copies named above.")
    out += [
        "Ask: \"Shall I give these back?\" Change nothing before they answer.",
        "If yes, add them to CLAUDE-custom.md, which updates keep: replace an "
        "older version of the same instruction rather than adding a second one, "
        "restate an edit to Dex's own wording as an instruction, and copy the "
        "rest as they are. Leave CLAUDE.md and the copies alone.",
        "Once that is done, or if they say no, run "
        "`python3 core/update/replaced_claude_lines.py --vault . --answered` "
        "so Dex stops asking.",
        "---",
    ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, default=Path.cwd())
    parser.add_argument("--answered", action="store_true")
    args = parser.parse_args(argv)
    vault = args.vault.resolve()
    # A Windows console's default code page cannot print every line people write.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.answered:
        mark_answered(vault)
        print("Noted: Dex will not ask about these lines again.")
    elif text := notice(vault):
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
