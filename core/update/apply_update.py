#!/usr/bin/env python3
"""Apply one immutable Dex release without merging Git histories.

The release identity is supplied by the existing bounded release-evidence
flow. This module re-verifies that exact annotated ``dist/release/v*`` tag
against the selected stable/beta channel in the split brain Git store, builds
an ownership-authorized file plan, then delegates every release-tree mutation
to :class:`core.transaction.engine.Transaction`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from time import monotonic as _monotonic
from typing import Any, Callable, Mapping

from core import portable_contract
from core.daily_plans_location import skip_default_daily_plans_seed
from core.lifecycle.catalog import crlf_normalized_sha256
from core.obsidian.preserve_config import (
    content_backup_relative,
    merge_obsidian_json,
    same_settings,
)
from core.path_safety import unsafe_existing_parent
from core.transaction.engine import PlanEntry, Transaction
from core.transaction.fsync import fsync_directory, posix_permission_bits_apply
from core.utils import release_channel
from core.utils.local_git import git_output
from core.utils.os_flags import binary_write_flags

MANIFEST_RELATIVE = "System/.installed-files.manifest"
TOPOLOGY_RELATIVE = Path("System/.dex/topology.json")
BRAIN_RELATIVE = Path(".dex/brain.git")
VAULT_MARKER_RELATIVE = Path(".git/dex-vault-v2")
BRAIN_MARKER_NAME = "dex-brain-v2"
OFFICIAL_REMOTE = re.compile(
    r"^(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)"
    r"davekilleen/Dex(?:\.git)?/?$",
    re.IGNORECASE,
)
RELEASE_TAG = re.compile(
    r"^dist/release/v(?P<version>(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\."
    r"(?:0|[1-9][0-9]*))-(?P<short>[0-9a-f]{7,64})$"
)
USER_EXTENSION_BRAIN_PREFIXES = (
    ".agents/skills/",
    ".claude/skills/",
    ".claude/hooks/",
    ".claude/worktrees/",
)
# Catalog-bound Dex files. An update always writes the shipped copy; they are
# never treated as a user customisation even when the live bytes differ.
BOOKKEEPING_RELATIVES = frozenset(
    {
        "System/.installed-files.manifest",
        "System/.release-catalog.json",
        "core/lifecycle/catalog/bridge-release.json",
        "core/lifecycle/catalog/release-hashes.json",
    }
)
DEX_NEW_SUFFIX = ".dex-new"
FINAL_FETCH_ATTEMPT_BUDGET_SECONDS = 5.0
FINAL_FETCH_RETRY_BACKOFF_SECONDS = 0.1
PRE_DELIVERY_PROOF_RETRY_BACKOFF_SECONDS = 0.1
START_MARKER = re.compile(
    rb"^## USER_EXTENSIONS_START[^\r\n]*(?:\r?\n|$)",
    re.MULTILINE,
)
END_MARKER = re.compile(
    rb"^## USER_EXTENSIONS_END[^\r\n]*(?:\r?\n|$)",
    re.MULTILINE,
)
USER_PROFILE_RELATIVE = Path("System/user-profile.yaml")
USER_PROFILE_HEADING = "## User Profile"
USER_PROFILE_PLACEHOLDER = "Not yet configured"
USER_PROFILE_SECTION = re.compile(
    r"^## User Profile\b.*?(?=^---\s*\r?$)",
    re.MULTILINE | re.DOTALL,
)
_UNCONFIGURED_PROFILE_LABELS = frozenset(
    {
        "",
        "not configured",
        "not yet configured",
    }
)


class UpdateError(RuntimeError):
    """The update could not safely proceed."""


class ReleaseVerificationError(UpdateError):
    """The supplied immutable release identity failed closed verification."""


class CompositionError(UpdateError):
    """A release-owned composed file could not be built without data loss."""


def _extension_block(template: bytes) -> tuple[bytes, bytes]:
    try:
        template.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CompositionError("release CLAUDE.md template is not UTF-8") from error
    starts = tuple(START_MARKER.finditer(template))
    ends = tuple(END_MARKER.finditer(template))
    if len(starts) != 1 or len(ends) != 1 or ends[0].start() < starts[0].end():
        raise CompositionError(
            "release template needs exactly one ordered USER_EXTENSIONS marker pair"
        )
    return template[: starts[0].start()], template[ends[0].end() :]


def _regenerate_claude(template: bytes, custom_content: bytes) -> bytes:
    """Mirror the dependency-free CJS migrator's ``regenerateClaude``."""
    try:
        custom_content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CompositionError("CLAUDE.md composition inputs are not UTF-8") from error
    before, after = _extension_block(template)
    separator = b"\n" if custom_content and not custom_content.endswith(b"\n") else b""
    return before + custom_content + separator + after


def _configured_profile_text(value: object) -> str | None:
    """Return a non-placeholder profile string, or None when unset."""
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if text.casefold() in _UNCONFIGURED_PROFILE_LABELS:
        return None
    return text


def _pillar_names(value: object) -> tuple[str, ...]:
    """Accept the string or ``{name: ...}`` shapes provision already writes."""
    if not isinstance(value, list):
        return ()
    names: list[str] = []
    for item in value:
        if isinstance(item, str):
            name = _configured_profile_text(item)
        elif isinstance(item, dict):
            name = _configured_profile_text(item.get("name"))
        else:
            name = None
        if name:
            names.append(name)
    return tuple(names)


def _read_user_profile(vault_root: Path) -> dict[str, Any] | None:
    """Load ``System/user-profile.yaml`` as a mapping, or None when absent.

    A missing file is a fresh install. A present file that cannot be proved
    as a regular UTF-8 YAML object fails closed so composition cannot replace
    a populated User Profile section with placeholders.
    """
    path = vault_root / USER_PROFILE_RELATIVE
    if not path.exists() and not path.is_symlink():
        return None
    try:
        if path.is_symlink() or not path.is_file():
            raise CompositionError("System/user-profile.yaml is not a regular file")
        raw = path.read_bytes()
    except OSError as error:
        raise CompositionError("System/user-profile.yaml is unreadable") from error
    if not raw.strip():
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CompositionError("System/user-profile.yaml is not UTF-8") from error
    import yaml  # lazy: gitignore composition must import this module without PyYAML

    try:
        parsed = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise CompositionError("System/user-profile.yaml is not valid YAML") from error
    if parsed is None:
        return None
    if not isinstance(parsed, dict):
        raise CompositionError("System/user-profile.yaml is not an object")
    return parsed


def _read_pillar_names(vault_root: Path) -> tuple[str, ...]:
    """Pillar names from ``System/pillars.yaml``, where configured pillars live.

    ``user-profile.yaml`` holds identity fields; the pillars a user actually
    configured are written to ``System/pillars.yaml`` by onboarding. A missing
    or empty file means no pillars. A present file that cannot be proved as a
    regular UTF-8 YAML object fails closed, mirroring ``_read_user_profile``,
    so composition cannot replace configured pillars with placeholders.
    """
    path = vault_root / "System" / "pillars.yaml"
    if not path.exists() and not path.is_symlink():
        return ()
    try:
        if path.is_symlink() or not path.is_file():
            raise CompositionError("System/pillars.yaml is not a regular file")
        raw = path.read_bytes()
    except OSError as error:
        raise CompositionError("System/pillars.yaml is unreadable") from error
    if not raw.strip():
        return ()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CompositionError("System/pillars.yaml is not UTF-8") from error
    import yaml  # lazy: gitignore composition must import this module without PyYAML

    try:
        parsed = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise CompositionError("System/pillars.yaml is not valid YAML") from error
    if parsed is None:
        return ()
    if not isinstance(parsed, dict):
        raise CompositionError("System/pillars.yaml is not an object")
    return _pillar_names(parsed.get("pillars"))


def _profile_from_yaml(
    profile: dict[str, Any],
    fallback_pillars: tuple[str, ...] = (),
) -> dict[str, object] | None:
    """Collect identity fields only when onboarding has actually written them."""
    name = _configured_profile_text(profile.get("name"))
    role = _configured_profile_text(profile.get("role"))
    company_size = _configured_profile_text(profile.get("company_size"))
    working_style = _configured_profile_text(profile.get("working_style"))
    communication = profile.get("communication")
    formality = None
    if isinstance(communication, dict):
        formality = _configured_profile_text(communication.get("formality"))
    pillars = _pillar_names(profile.get("pillars")) or fallback_pillars
    if not any((name, role, company_size, working_style, pillars)):
        return None
    return {
        "name": name or USER_PROFILE_PLACEHOLDER,
        "role": role or USER_PROFILE_PLACEHOLDER,
        "company_size": company_size or USER_PROFILE_PLACEHOLDER,
        "working_style": working_style or formality or USER_PROFILE_PLACEHOLDER,
        "pillars": pillars,
    }


def _render_user_profile_section(profile: dict[str, object]) -> str:
    pillars = profile["pillars"]
    names = pillars if isinstance(pillars, tuple) and pillars else (USER_PROFILE_PLACEHOLDER,)
    pillar_lines = "\n".join(f"- {name}" for name in names)
    return (
        f"{USER_PROFILE_HEADING}\n\n"
        "<!-- Updated during onboarding -->\n"
        f"**Name:** {profile['name']}\n"
        f"**Role:** {profile['role']}\n"
        f"**Company Size:** {profile['company_size']}\n"
        f"**Working Style:** {profile['working_style']}\n"
        f"**Pillars:**\n"
        f"{pillar_lines}\n\n"
    )


def _apply_user_profile(template: bytes, vault_root: Path) -> bytes:
    """Rewrite the release User Profile section from ``user-profile.yaml``.

    The yaml file is the source of truth. An unconfigured or missing profile
    leaves the shipped placeholders untouched. The custom-instructions block
    is not part of this rewrite — markers stay in the template so the
    existing splice can still run.
    """
    profile = _read_user_profile(vault_root)
    overlay = _profile_from_yaml(profile or {}, _read_pillar_names(vault_root))
    if overlay is None:
        return template
    try:
        text = template.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CompositionError("release CLAUDE.md template is not UTF-8") from error
    if USER_PROFILE_HEADING not in text:
        return template
    if USER_PROFILE_SECTION.search(text) is None:
        raise CompositionError(
            "release template User Profile section is missing its closing divider"
        )
    return USER_PROFILE_SECTION.sub(
        _render_user_profile_section(overlay),
        text,
        count=1,
    ).encode("utf-8")


DIRECT_EDIT_LISTING_LIMIT = 40
_DIRECT_EDIT_LINE_WIDTH = 160
# The rescue text shown wherever direct edits block a write (the everyday
# refresh imports it too, so both refusals stay identical). Read by both the
# user and the assisting model, so it teaches classify-before-acting: a named
# line is not always a plain copy (beta-verified 2026-09-06 — a blind append
# resurrects superseded text, duplicates rules already present in older
# wording, and cannot express an edit made inside Dex's own prose).
DIRECT_EDIT_RESCUE_CORE = (
    "carry each line into CLAUDE-custom.md (your protected block) the way it "
    "needs: replace any older version of the same instruction rather than "
    "adding a duplicate, restate an edit made inside Dex's own standard "
    "wording as an instruction in your own words, and copy a line as-is only "
    "when nothing like it is there yet — Dex can do this for you"
)
DIRECT_EDIT_RESCUE = DIRECT_EDIT_RESCUE_CORE + ", then run the update again"


def _listed_direct_edits(lines: tuple[str, ...]) -> str:
    shown = [
        line
        if len(line) <= _DIRECT_EDIT_LINE_WIDTH
        else line[: _DIRECT_EDIT_LINE_WIDTH - 1] + "…"
        for line in lines[:DIRECT_EDIT_LISTING_LIMIT]
    ]
    listing = "\n".join(f"  {line}" for line in shown)
    remaining = len(lines) - len(shown)
    if remaining:
        listing += f"\n  ...and {remaining} more"
    return listing


def _refuse_dropping_direct_edits(
    composed: bytes,
    vault_root: Path,
    release_blob: bytes,
) -> None:
    """Refuse a CLAUDE.md composition that would drop lines edited into it.

    CLAUDE.md is composed from the release template plus CLAUDE-custom.md; the
    live file is never an input, so a line typed straight into CLAUDE.md would
    be silently destroyed by the bytes this module is about to hand back. The
    installed release's expected composition (``compose_current``) is the
    baseline for which live lines are the user's own: a live file that merely
    lags the custom block is fully explained by that baseline and passes, while
    a line explained by neither the baseline nor the new output exists nowhere
    but the user's editor — writing over it is exactly the data loss
    CompositionError promises to prevent.
    """
    live_path = vault_root / "CLAUDE.md"
    if not live_path.is_file():
        return
    try:
        live = live_path.read_bytes()
    except OSError as error:
        raise CompositionError("the current CLAUDE.md is unreadable") from error
    if live == composed:
        return

    # Late import: claude_composition imports this module at load time.
    from core.utils.claude_composition import (
        RecomposeUnavailable,
        compose_current,
        true_user_edits,
    )

    baseline_note = ""
    try:
        baseline = compose_current(vault_root)
    except (RecomposeUnavailable, CompositionError) as error:
        # Fail closed without over-firing: with no provable baseline, a live
        # line only counts as lost when the new output does not carry it.
        baseline = b""
        baseline_note = (
            " (what the installed release's CLAUDE.md should contain could "
            f"not be proved: {error})"
        )
    # A line is lost only when nothing shipped explains it: not the baseline,
    # not the new output, not the incoming raw template (placeholders live
    # there), and not any release template the brain store knows — otherwise
    # a composer behavior change would make old composed output look
    # hand-edited and wedge the update behind a false refusal.
    lost = true_user_edits(
        live, baseline + b"\n" + composed + b"\n" + release_blob, vault_root
    )
    if not lost:
        return
    count = len(lost)
    noun = "line" if count == 1 else "lines"
    raise CompositionError(
        f"rewriting CLAUDE.md would lose {count} {noun} edited directly into "
        f"it{baseline_note}:\n{_listed_direct_edits(lost)}\n"
        f"Rescue: {DIRECT_EDIT_RESCUE}."
    )


def _compose_claude(release_blob: bytes, vault_root: Path, *, check_live: bool = True) -> bytes:
    _extension_block(release_blob)
    templated = _apply_user_profile(release_blob, vault_root)
    custom_path = vault_root / "CLAUDE-custom.md"
    composed = templated
    if custom_path.exists() or custom_path.is_symlink():
        try:
            if custom_path.is_symlink() or not custom_path.is_file():
                raise CompositionError("CLAUDE-custom.md is not a regular file")
            custom_content = custom_path.read_bytes()
        except OSError as error:
            raise CompositionError("CLAUDE-custom.md is unreadable") from error
        if custom_content:
            composed = _regenerate_claude(templated, custom_content)
    if check_live:
        _refuse_dropping_direct_edits(composed, vault_root, release_blob)
    return composed


GITIGNORE_SECTION_BEGIN = "# >>> dex-vault-mode (managed by Dex updates) >>>"
GITIGNORE_SECTION_END = "# <<< dex-vault-mode (managed by Dex updates) <<<"
GITIGNORE_MANAGED_SECTION = re.compile(
    rf"\n*{re.escape(GITIGNORE_SECTION_BEGIN)}.*?{re.escape(GITIGNORE_SECTION_END)}\n?",
    re.DOTALL,
)


def _vault_mode_gitignore_section() -> str:
    """Ignore rules that neutralize the distribution re-include block in a vault.

    The release ships the distribution repository's ``.gitignore``, whose
    "Keep Template Files" negations (``!core/``, ``!docs/`` and friends) exist
    so the development repository tracks its own product files. Inside a split
    vault those same negations leave every brain-owned file un-ignored, so one
    broad ``git add -A`` silently captures hundreds of release files into the
    user's private history — and every later update then dirties them all.

    Because ``.gitignore`` outranks ``.git/info/exclude``, the only reliable
    place to restore vault-side behavior is the end of the file itself
    (last match wins). The section is derived from the ownership contract so
    there is no second path list to drift.

    The distribution file is wrong inside a vault in BOTH directions, so this
    section corrects both. Its negations un-ignore brain-owned product files,
    handled above. Its ignore rules for the PARA folders hide the user's own
    content, handled below with ``VAULT_REGIONS``. Fixing only the first leaves
    ``git add 04-Projects/`` failing, which silently disables any pathspec-based
    staging such as the vault-autocommit hook.
    """
    tops = sorted(
        (rule for rule in portable_contract.RULES
         if rule.ownership == "brain" and "/" not in rule.path),
        key=lambda rule: rule.path,
    )
    vault_children = [
        rule for rule in portable_contract.RULES
        if rule.ownership == "vault" and "/" in rule.path
    ]
    lines = [
        GITIGNORE_SECTION_BEGIN,
        "# This repository is your private vault. The Dex product files below are",
        "# delivered and refreshed by Dex's receipt-backed updates, not tracked",
        "# here. Derived from the ownership contract; edits inside this section",
        "# are replaced on every update.",
    ]
    for top in tops:
        exceptions = sorted(
            (
                rule
                for rule in vault_children
                if rule.path.startswith(f"{top.path}/")
            ),
            key=lambda rule: rule.path,
        )
        if top.kind == "file":
            lines.append(f"/{top.path}")
        elif exceptions:
            lines.append(f"/{top.path}/*")
            emitted_parents: set[str] = set()
            top_depth = len(top.path.split("/"))
            for exception in exceptions:
                segments = exception.path.split("/")
                for depth in range(top_depth + 1, len(segments)):
                    parent = "/".join(segments[:depth])
                    if parent in emitted_parents:
                        continue
                    lines.append(f"!/{parent}/")
                    lines.append(f"/{parent}/*")
                    emitted_parents.add(parent)
                suffix = "/" if exception.kind == "dir" else ""
                lines.append(f"!/{exception.path}{suffix}")
        else:
            lines.append(f"/{top.path}/")

    # The distribution .gitignore also ignores the PARA folders, because in the
    # product repository they hold sample content. Inside a vault they are the
    # user's entire history, and ignoring them is worse than a cosmetic wart:
    # `git add 04-Projects/` fails outright with "The following paths are
    # ignored", so any pathspec-based staging (the vault-autocommit hook)
    # hard-fails and stops committing. Re-include them last so the negation
    # wins, derived from the same contract as the rules above.
    lines.append("# Vault regions are the user's own content and stay tracked.")
    lines.extend(f"!/{region}/" for region in sorted(portable_contract.VAULT_REGIONS))

    # Mirror of the brain-with-vault-children case above. The release also
    # delivers product files INTO vault regions (the Dex_System reference docs
    # under 06-Resources), and those are refreshed by every update, so tracking
    # them puts product churn in the user's private history. Re-ignore them
    # after the region negation, or last-match keeps them tracked. Emitted
    # per file rather than per directory: the contract declares individual
    # files, so a note the user writes alongside them stays theirs.
    brain_in_regions = portable_contract.brain_paths_inside_vault_regions()
    if brain_in_regions:
        lines.append("# Product files delivered inside a vault region stay untracked.")
        lines.extend(f"/{path}" for path in brain_in_regions)

    lines.append(GITIGNORE_SECTION_END)
    return "\n".join(lines)


def _compose_gitignore(release_blob: bytes, vault_root: Path) -> bytes:
    del vault_root  # the section depends only on the ownership contract
    try:
        text = release_blob.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CompositionError("release .gitignore is not UTF-8") from error
    base = GITIGNORE_MANAGED_SECTION.sub("", text).rstrip("\n")
    return f"{base}\n\n{_vault_mode_gitignore_section()}\n".encode("utf-8")


def _compose_obsidian_app_json(template: bytes, vault_root: Path) -> bytes:
    """Merge shipped Obsidian app settings with the user's live file."""
    live = Path(vault_root) / ".obsidian" / "app.json"
    existing = live.read_bytes() if live.is_file() else None
    return merge_obsidian_json(existing, template, filename="app.json")


def _merge_json_value(historic: object, user: object, foundation: object) -> object:
    if isinstance(historic, dict) and isinstance(user, dict) and isinstance(foundation, dict):
        return _merge_json_objects(historic, user, foundation)
    if isinstance(historic, list) and isinstance(user, list):
        extras = [item for item in user if item not in historic]
        base = list(foundation) if isinstance(foundation, list) else list(user)
        for item in extras:
            if item not in base:
                base.append(item)
        return base
    return foundation if user == historic else user


def _merge_json_objects(
    historic: Mapping[str, object],
    user: Mapping[str, object],
    foundation: Mapping[str, object],
) -> dict[str, object]:
    merged = dict(foundation)
    for key, user_value in user.items():
        if key == "version":
            continue
        if key not in historic:
            merged[key] = user_value
            continue
        if user_value == historic[key]:
            continue
        merged[key] = _merge_json_value(historic[key], user_value, foundation.get(key))
    return merged


def _installed_blob(vault_root: Path, relative: str) -> bytes | None:
    """Return the currently installed release bytes for ``relative``, if any."""

    try:
        brain_git, _topology_value, _marker = _topology(Path(vault_root).resolve())
        installed = _brain_text(
            Path(vault_root).resolve(),
            brain_git,
            "rev-parse",
            "--verify",
            "refs/dex/installed^{commit}",
        )
        return _brain_output(
            Path(vault_root).resolve(),
            brain_git,
            "show",
            f"{installed}:{relative}",
        )
    except (OSError, RuntimeError, UpdateError):
        return None


def _compose_json_settings(template: bytes, vault_root: Path, relative: str) -> bytes:
    """Keep user additions in a JSON settings file across a Dex update."""

    live = Path(vault_root) / relative
    if live.is_symlink() or not live.is_file():
        return template
    try:
        foundation_payload = json.loads(template.decode("utf-8"))
        user_payload = json.loads(live.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise CompositionError(f"{relative} is not JSON") from error
    historic_bytes = _installed_blob(vault_root, relative)
    try:
        historic_payload = (
            json.loads(historic_bytes.decode("utf-8")) if historic_bytes is not None else {}
        )
    except (UnicodeDecodeError, json.JSONDecodeError):
        historic_payload = {}
    if not all(
        isinstance(payload, dict)
        for payload in (foundation_payload, user_payload, historic_payload)
    ):
        raise CompositionError(f"{relative} is not an object")
    merged = _merge_json_objects(historic_payload, user_payload, foundation_payload)
    if merged == foundation_payload:
        return template
    return (json.dumps(merged, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _compose_package_json(release_blob: bytes, vault_root: Path, *, preserve_invalid: bool = False) -> bytes:
    """Keep user additions but let the release own every key it defines."""
    live = vault_root / "package.json"
    if not live.is_file() or live.is_symlink():
        return release_blob
    try:
        existing = json.loads(live.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        if preserve_invalid:
            raise CompositionError("package.json is not JSON") from error
        return release_blob
    if not isinstance(existing, dict):
        if preserve_invalid:
            raise CompositionError("package.json is not an object")
        return release_blob
    release = json.loads(release_blob)
    extra = False
    for key, value in existing.items():
        if key not in release:
            release[key] = value
            extra = True
        elif isinstance(value, dict) and isinstance(release[key], dict):
            nested = {name: extra_value for name, extra_value in value.items() if name not in release[key]}
            if nested:
                release[key].update(nested)
                extra = True
    if not extra:
        return release_blob
    return (json.dumps(release, indent=2) + "\n").encode("utf-8")


def _compose_claude_settings(template: bytes, vault_root: Path) -> bytes:
    return _compose_json_settings(template, vault_root, ".claude/settings.json")


def _compose_mcp_json(template: bytes, vault_root: Path) -> bytes:
    return _compose_json_settings(template, vault_root, ".mcp.json")


COMPOSERS: dict[str, Callable[[bytes, Path], bytes]] = {
    "CLAUDE.md": _compose_claude,
    ".gitignore": _compose_gitignore,
    ".obsidian/app.json": _compose_obsidian_app_json,
    "package.json": _compose_package_json,
    ".claude/settings.json": _compose_claude_settings,
    ".mcp.json": _compose_mcp_json,
}


@dataclass(frozen=True)
class TreeEntry:
    path: str
    mode: int
    object_id: str


@dataclass(frozen=True)
class VerifiedReleaseRef:
    tag: str
    tag_object: str
    commit: str
    tree: str
    version: str
    channel: str
    brain_git: Path
    entries: tuple[TreeEntry, ...]


@dataclass(frozen=True)
class UpdatePlan:
    entries: tuple[PlanEntry, ...]
    replaced: tuple[str, ...]
    seeded: tuple[str, ...]
    regenerated: tuple[str, ...]
    pruned: tuple[str, ...]
    kept: tuple[str, ...]
    kept_reasons: tuple[tuple[str, str], ...]
    untouched: tuple[str, ...]


def _read_regular_json(path: Path, description: str) -> dict[str, Any]:
    try:
        if path.is_symlink() or not path.is_file():
            raise UpdateError(f"{description} is not a regular file")
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise UpdateError(f"{description} is unreadable") from error
    if not isinstance(value, dict):
        raise UpdateError(f"{description} is not an object")
    return value


def _brain_output(vault_root: Path, brain_git: Path, *arguments: str) -> bytes:
    return git_output(
        vault_root,
        f"--git-dir={brain_git}",
        *arguments,
        profile="read-only",
    )


def _brain_text(vault_root: Path, brain_git: Path, *arguments: str) -> str:
    try:
        return _brain_output(vault_root, brain_git, *arguments).decode("utf-8").strip()
    except UnicodeDecodeError as error:
        raise ReleaseVerificationError("Git release metadata is not UTF-8") from error


def _tree_entries(vault_root: Path, brain_git: Path, commit: str) -> tuple[TreeEntry, ...]:
    raw = _brain_output(
        vault_root,
        brain_git,
        "ls-tree",
        "-r",
        "-z",
        "--full-tree",
        commit,
    )
    entries: list[TreeEntry] = []
    seen: set[str] = set()
    for record in raw.split(b"\0"):
        if not record:
            continue
        try:
            metadata, raw_path = record.split(b"\t", 1)
            raw_mode, object_type, object_id = metadata.decode("ascii").split(" ")
            relative = raw_path.decode("utf-8")
        except (ValueError, UnicodeDecodeError) as error:
            raise ReleaseVerificationError("release tree contains a malformed entry") from error
        if relative in seen or object_type != "blob" or raw_mode not in {"100644", "100755"}:
            raise ReleaseVerificationError("release tree is ambiguous or contains a symlink/unsupported entry")
        seen.add(relative)
        entries.append(TreeEntry(relative, 0o755 if raw_mode == "100755" else 0o644, object_id))
    return tuple(sorted(entries, key=lambda entry: entry.path))


def _blob(vault_root: Path, brain_git: Path, object_id: str) -> bytes:
    return _brain_output(vault_root, brain_git, "cat-file", "blob", object_id)


def _entry_map(entries: tuple[TreeEntry, ...]) -> dict[str, TreeEntry]:
    return {entry.path: entry for entry in entries}


def _verify_manifest(
    vault_root: Path,
    brain_git: Path,
    entries: tuple[TreeEntry, ...],
) -> None:
    by_path = _entry_map(entries)
    manifest = by_path.get(MANIFEST_RELATIVE)
    if manifest is None:
        raise ReleaseVerificationError("release is missing its installed-files manifest")
    try:
        source = _blob(vault_root, brain_git, manifest.object_id).decode("utf-8")
    except UnicodeDecodeError as error:
        raise ReleaseVerificationError("release manifest is not UTF-8") from error
    paths = source.splitlines()
    if not source.endswith("\n") or "\r" in source or paths != sorted(set(paths)) or set(paths) != set(by_path):
        raise ReleaseVerificationError("release manifest contradicts the exact release tree")


def _recorded_vault_path(topology: dict[str, Any]) -> str | None:
    """Return the vault path the split marker records, if it records one.

    Kept consistent with ``core.lifecycle.engine.recorded_vault_path``: the
    marker has to record *a* path, but the value is runtime state and a moved
    or copied vault legitimately records somewhere else.
    """
    environment = topology.get("environment")
    if not isinstance(environment, dict):
        return None
    recorded = environment.get("DEX_VAULT")
    return recorded if isinstance(recorded, str) and recorded else None


def _relocated_vault(root: Path, topology: dict[str, Any]) -> bool:
    """True when a sound split records a vault path other than this one."""
    recorded = _recorded_vault_path(topology)
    if recorded is None:
        return False
    try:
        return Path(recorded).resolve() != root
    except (OSError, RuntimeError):
        return True


def _topology(vault_root: Path) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    root = Path(vault_root).resolve()
    for relative in (Path(".git"), Path(".dex"), BRAIN_RELATIVE, Path("System"), Path("System/.dex")):
        candidate = root / relative
        if candidate.is_symlink():
            raise UpdateError(f"split update refuses a symlinked {relative.as_posix()}")
    topology = _read_regular_json(root / TOPOLOGY_RELATIVE, "split topology marker")
    vault_marker = _read_regular_json(root / VAULT_MARKER_RELATIVE, "vault Git marker")
    brain_git = root / BRAIN_RELATIVE
    brain_marker = _read_regular_json(brain_git / BRAIN_MARKER_NAME, "brain Git marker")
    # The recorded vault path is deliberately *not* a condition here. It is an
    # absolute path held in runtime state, so any copied, moved, or renamed
    # vault records somewhere else; nothing in this module reads it as a path
    # (every path below derives from ``root``). A relocated vault is therefore
    # sound, and _finalize_release_metadata re-records it on install. Structural
    # damage still fails closed, and each cause now names itself.
    failures: list[str] = []
    if topology.get("topology") != "brain-vault-split":
        failures.append(
            f"{TOPOLOGY_RELATIVE.as_posix()} does not record a brain/vault split"
        )
    if topology.get("vaultGitDir") != ".git":
        failures.append(
            f"{TOPOLOGY_RELATIVE.as_posix()} records vaultGitDir "
            f"{topology.get('vaultGitDir')!r} instead of '.git'"
        )
    if topology.get("brainGitDir") != ".dex/brain.git":
        failures.append(
            f"{TOPOLOGY_RELATIVE.as_posix()} records brainGitDir "
            f"{topology.get('brainGitDir')!r} instead of '.dex/brain.git'"
        )
    if _recorded_vault_path(topology) is None:
        failures.append(
            f"{TOPOLOGY_RELATIVE.as_posix()} records no environment.DEX_VAULT path"
        )
    if vault_marker.get("role") != "vault":
        failures.append(
            f"{VAULT_MARKER_RELATIVE.as_posix()} records role "
            f"{vault_marker.get('role')!r} instead of 'vault'"
        )
    if brain_marker.get("role") != "brain":
        failures.append(
            f"{BRAIN_RELATIVE.as_posix()}/{BRAIN_MARKER_NAME} records role "
            f"{brain_marker.get('role')!r} instead of 'brain'"
        )
    if not brain_git.is_dir():
        failures.append(f"{BRAIN_RELATIVE.as_posix()} is missing or is not a directory")
    if failures:
        raise UpdateError(
            "the brain/vault split topology is incomplete or inconsistent: "
            + "; ".join(failures)
        )
    return brain_git, topology, brain_marker


def _verify_official_origin(vault_root: Path, brain_git: Path) -> None:
    configured = _brain_text(vault_root, brain_git, "config", "--get", "remote.origin.url")
    effective = _brain_text(vault_root, brain_git, "remote", "get-url", "origin")
    if not OFFICIAL_REMOTE.fullmatch(configured) or not OFFICIAL_REMOTE.fullmatch(effective):
        raise ReleaseVerificationError("brain origin is not the effective official Dex repository")


def verify_release_ref(
    vault_root: Path,
    *,
    tag: str,
    tag_object: str,
    commit: str,
    tree: str,
) -> VerifiedReleaseRef:
    """Re-verify one evidence-pinned tag against the selected release channel."""
    root = Path(vault_root).resolve()
    brain_git, _topology_value, _brain_marker = _topology(root)
    _verify_official_origin(root, brain_git)
    match = RELEASE_TAG.fullmatch(tag)
    if match is None:
        raise ReleaseVerificationError("release ref is not an immutable dist/release/v* tag")
    if not re.fullmatch(r"[0-9a-f]{40,64}", tag_object):
        raise ReleaseVerificationError("release tag object identity is malformed")
    if not re.fullmatch(r"[0-9a-f]{40,64}", commit) or not re.fullmatch(r"[0-9a-f]{40,64}", tree):
        raise ReleaseVerificationError("release commit/tree identity is malformed")

    actual_tag_object = _brain_text(root, brain_git, "rev-parse", "--verify", f"refs/tags/{tag}")
    if actual_tag_object != tag_object:
        raise ReleaseVerificationError("immutable release tag object does not match the evidence pin")
    if _brain_text(root, brain_git, "cat-file", "-t", tag_object) != "tag":
        raise ReleaseVerificationError("immutable release tag is not annotated")
    tag_payload = _brain_text(root, brain_git, "cat-file", "tag", tag_object)
    headers: dict[str, str] = {}
    for line in tag_payload.split("\n\n", 1)[0].splitlines():
        if " " not in line:
            continue
        key, value = line.split(" ", 1)
        if key in headers:
            raise ReleaseVerificationError("annotated release tag headers are ambiguous")
        headers[key] = value
    if headers.get("type") != "commit" or headers.get("tag") != tag or headers.get("object") != commit:
        raise ReleaseVerificationError("annotated release tag identity contradicts the evidence pin")
    if not commit.startswith(match.group("short")):
        raise ReleaseVerificationError("immutable tag suffix does not pin the full release commit")
    if _brain_text(root, brain_git, "rev-parse", "--verify", f"{commit}^{{tree}}") != tree:
        raise ReleaseVerificationError("release tree does not match the evidence pin")

    channel = release_channel.read_channel(root)
    if channel not in release_channel.VALID_CHANNELS:
        raise ReleaseVerificationError("the configured update channel is invalid")
    channel_commits = []
    for candidate in release_channel.release_ref_candidates(channel):
        try:
            channel_commits.append(
                _brain_text(
                    root,
                    brain_git,
                    "rev-parse",
                    "--verify",
                    f"refs/remotes/{candidate}^{{commit}}",
                )
            )
        except RuntimeError:
            continue
    if not channel_commits or commit not in channel_commits:
        raise ReleaseVerificationError(f"immutable release is not the pinned target of the {channel} channel")

    entries = _tree_entries(root, brain_git, commit)
    _verify_manifest(root, brain_git, entries)
    package_entry = _entry_map(entries).get("package.json")
    if package_entry is None:
        raise ReleaseVerificationError("release is missing package.json")
    try:
        package = json.loads(_blob(root, brain_git, package_entry.object_id).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ReleaseVerificationError("release package metadata is unreadable") from error
    if not isinstance(package, dict) or package.get("version") != match.group("version"):
        raise ReleaseVerificationError("release package version contradicts the immutable tag")
    return VerifiedReleaseRef(
        tag,
        tag_object,
        commit,
        tree,
        match.group("version"),
        channel,
        brain_git,
        entries,
    )


def _matches_entry(vault_root: Path, entry: TreeEntry, expected: bytes) -> bool:
    target = vault_root / entry.path
    try:
        return (
            not target.is_symlink()
            and target.is_file()
            and target.read_bytes() == expected
            and (
                not posix_permission_bits_apply()
                or (target.stat().st_mode & 0o777) == entry.mode
            )
        )
    except OSError:
        return False


def _is_released_content(live: bytes, released: bytes) -> bool:
    """Whether live bytes are the released ones as Git may have written them.

    Git for Windows, by default, checks text files out with CRLF line endings.
    """
    return (
        live == released
        or crlf_normalized_sha256(live) == hashlib.sha256(released).hexdigest()
    )


def _plan_retired_file_removal(
    vault_root: Path, entry: TreeEntry, released: bytes
) -> PlanEntry | None:
    """Plan the removal of a retired file nobody changed, or ``None`` to keep it.

    Git records only the executable bit, so under umask 002 (Ubuntu's default)
    it installs a 0644 file as 0664. That group-write bit is not an edit. Every
    other permission difference still counts as one. Windows stores none of
    these bits, only a read-only mark, and refuses to delete a file that has it.
    """
    target = vault_root / entry.path
    try:
        if target.is_symlink() or not target.is_file():
            return None
        live = target.read_bytes()
        live_mode = target.stat().st_mode & 0o777
    except OSError:
        return None
    if not _is_released_content(live, released):
        return None
    if posix_permission_bits_apply():
        unedited_mode = live_mode & ~stat.S_IWGRP == entry.mode
    else:
        unedited_mode = bool(live_mode & stat.S_IWRITE)
    if not unedited_mode:
        return None
    # The transaction refuses a deletion whose live mode and bytes are not
    # exactly the planned ones, which would abort the update.
    return PlanEntry(
        entry.path,
        None,
        live_mode,
        expected_current_sha256=hashlib.sha256(live).hexdigest(),
    )


def _keep_existing_with_new_version(
    root: Path,
    relative: str,
    content: bytes,
    mode: int,
    planned: list[PlanEntry],
    kept: list[str],
    kept_reasons: list[tuple[str, str]],
    reason: str,
) -> None:
    """Keep a live file and, when allowed, save Dex's new bytes as ``.dex-new``."""

    sidecar = _maybe_plan_dex_new(root, relative, content, mode, planned)
    kept.append(relative)
    kept_reasons.append(
        (
            relative,
            reason + (f"; new version at {sidecar}" if sidecar is not None else ""),
        )
    )


def _maybe_plan_dex_new(
    root: Path,
    relative: str,
    content: bytes,
    mode: int,
    planned: list[PlanEntry],
) -> str | None:
    """Write Dex's new bytes beside a kept file when the contract allows it."""

    sidecar = f"{relative}{DEX_NEW_SUFFIX}"
    candidate = Path(sidecar)
    if (
        not sidecar
        or candidate.is_absolute()
        or candidate.as_posix() != sidecar
        or any(part in {"", ".", ".."} for part in candidate.parts)
    ):
        return None
    target = root / sidecar
    if target.exists() or target.is_symlink():
        return None
    unsafe = unsafe_existing_parent(root, sidecar)
    if unsafe is not None:
        return None
    verdict = portable_contract.update_write_verdict(sidecar, exists=False)
    if not verdict.allowed:
        return None
    planned.append(PlanEntry(sidecar, content, mode, expected_absent=True))
    return sidecar


def build_update_plan(vault_root: Path, release: VerifiedReleaseRef) -> UpdatePlan:
    """Build a fail-closed release mutation plan from contract verdicts."""
    root = Path(vault_root).resolve()
    installed = _brain_text(root, release.brain_git, "rev-parse", "--verify", "refs/dex/installed^{commit}")
    previous_entries = _tree_entries(root, release.brain_git, installed)
    _verify_manifest(root, release.brain_git, previous_entries)
    previous_by_path = {item.path: item for item in previous_entries}
    target_brain: set[str] = set()
    planned: list[PlanEntry] = []
    replaced: list[str] = []
    seeded: list[str] = []
    regenerated: list[str] = []
    kept: list[str] = []
    kept_reasons: list[tuple[str, str]] = []
    untouched: list[str] = []

    for entry in release.entries:
        target = root / entry.path
        verdict = portable_contract.update_write_verdict(entry.path, exists=target.exists())
        if verdict.action in {"deny", "unclassified-never-write"}:
            raise UpdateError(
                f"release contains a path the ownership contract refuses: {entry.path} [{verdict.action}]"
            )
        if verdict.ownership == "brain":
            target_brain.add(entry.path)
        if skip_default_daily_plans_seed(entry.path, root):
            untouched.append(entry.path)
            continue
        if not verdict.allowed:
            untouched.append(entry.path)
            continue
        content = _blob(root, release.brain_git, entry.object_id)
        composer = COMPOSERS.get(entry.path)
        if composer is not None:
            try:
                if composer is _compose_package_json:
                    content = _compose_package_json(content, root, preserve_invalid=True)
                else:
                    content = composer(content, root)
            except CompositionError as error:
                kept.append(entry.path)
                kept_reasons.append((entry.path, str(error)))
                continue
        if target.is_symlink():
            kept.append(entry.path)
            kept_reasons.append(
                (entry.path, "symlink kept; Dex will not follow or write through it")
            )
            continue
        unsafe_parent = unsafe_existing_parent(root, entry.path)
        if unsafe_parent is not None and unsafe_parent.startswith("symlinked parent "):
            kept.append(entry.path)
            kept_reasons.append(
                (
                    entry.path,
                    f"{unsafe_parent}; Dex will not follow or write through it",
                )
            )
            continue
        if _matches_entry(root, entry, content):
            untouched.append(entry.path)
            continue
        previous_entry = previous_by_path.get(entry.path)
        if entry.path not in BOOKKEEPING_RELATIVES:
            if previous_entry is None and target.exists() and composer is None:
                _keep_existing_with_new_version(
                    root,
                    entry.path,
                    content,
                    entry.mode,
                    planned,
                    kept,
                    kept_reasons,
                    "not in the installed Dex release; left in place",
                )
                continue
            if previous_entry is not None:
                previous_bytes = _blob(
                    root, release.brain_git, previous_entry.object_id
                )
                if not target.exists() and verdict.ownership == "brain":
                    kept.append(entry.path)
                    kept_reasons.append(
                        (entry.path, "missing from the live install; not recreated")
                    )
                    continue
                if (
                    target.exists()
                    and composer is None
                    and target.is_file()
                    and not target.is_symlink()
                    and not _is_released_content(target.read_bytes(), previous_bytes)
                ):
                    _keep_existing_with_new_version(
                        root,
                        entry.path,
                        content,
                        entry.mode,
                        planned,
                        kept,
                        kept_reasons,
                        "customised relative to the installed release",
                    )
                    continue
        if entry.path == ".obsidian/app.json":
            live = target
            if live.is_file():
                current = live.read_bytes()
                if same_settings(current, content):
                    # Obsidian saves without a final newline; formatting alone
                    # is not a reason to rewrite the file or back it up.
                    untouched.append(entry.path)
                    continue
                if current != content:
                    backup_path = content_backup_relative("app.json", current)
                    backup_target = root / backup_path
                    already_saved = (
                        backup_target.is_file()
                        and not backup_target.is_symlink()
                        and backup_target.read_bytes() == current
                    )
                    backup_verdict = portable_contract.update_write_verdict(
                        backup_path, exists=False
                    )
                    if backup_verdict.allowed and not already_saved:
                        planned.append(
                            PlanEntry(
                                backup_path,
                                current,
                                entry.mode,
                                expected_absent=True,
                            )
                        )
        planned.append(PlanEntry(entry.path, content, entry.mode))
        if verdict.ownership == "brain":
            replaced.append(entry.path)
        elif verdict.ownership == "seed":
            seeded.append(entry.path)
        elif verdict.ownership == "generated":
            regenerated.append(entry.path)

    pruned: list[str] = []
    for previous in previous_entries:
        resolution = portable_contract.resolve(previous.path)
        if resolution.ownership != "brain" or previous.path in target_brain:
            continue
        target = root / previous.path
        if not target.exists():
            continue
        unsafe_parent = unsafe_existing_parent(root, previous.path)
        if unsafe_parent is not None and unsafe_parent.startswith("symlinked parent "):
            kept.append(previous.path)
            kept_reasons.append(
                (
                    previous.path,
                    f"{unsafe_parent}; Dex will not follow or write through it",
                )
            )
            continue
        if previous.path.startswith(USER_EXTENSION_BRAIN_PREFIXES):
            kept.append(previous.path)
            kept_reasons.append(
                (
                    previous.path,
                    "user skill, hook, or worktree; not deleted",
                )
            )
            continue
        previous_content = _blob(root, release.brain_git, previous.object_id)
        removal = _plan_retired_file_removal(root, previous, previous_content)
        if removal is not None:
            verdict = portable_contract.update_write_verdict(previous.path, exists=True)
            if not verdict.allowed or verdict.ownership != "brain":
                raise UpdateError(f"ownership contract refuses pruning {previous.path}")
            planned.append(removal)
            pruned.append(previous.path)
        else:
            kept.append(previous.path)

    return UpdatePlan(
        tuple(planned),
        tuple(replaced),
        tuple(seeded),
        tuple(regenerated),
        tuple(pruned),
        tuple(kept),
        tuple(kept_reasons),
        tuple(untouched),
    )


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    data = (json.dumps(value, sort_keys=True, indent=2) + "\n").encode("utf-8")
    temporary = path.parent / f".{path.name}.update-{os.getpid()}"
    descriptor = os.open(
        temporary, binary_write_flags(os.O_WRONLY | os.O_CREAT | os.O_EXCL), 0o600
    )
    try:
        os.write(descriptor, data)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    os.replace(temporary, path)
    fsync_directory(path.parent)


def _finalize_release_metadata(
    vault_root: Path,
    *,
    brain_git: Path,
    commit: str,
    previous_commit: str,
) -> None:
    """Record the installed release, and re-record a relocated vault path.

    This is the one place that legitimately rewrites the split marker, so it is
    where a vault that was copied, moved, or renamed gets its recorded path put
    right — the same routine-staleness repair the lifecycle activation record
    already does. ``_topology`` has re-proved the layout by the time this runs,
    and the existing restore-on-failure covers the extra field.
    """
    root = Path(vault_root).resolve()
    topology_path = vault_root / TOPOLOGY_RELATIVE
    marker_path = brain_git / BRAIN_MARKER_NAME
    topology = _read_regular_json(topology_path, "split topology marker")
    marker = _read_regular_json(marker_path, "brain Git marker")
    previous_topology = dict(topology)
    previous_marker = dict(marker)
    topology["installedRelease"] = commit
    if _relocated_vault(root, topology):
        environment = topology.get("environment")
        if isinstance(environment, dict):
            topology["environment"] = {**environment, "DEX_VAULT": str(root)}
    marker["installed"] = commit
    try:
        _atomic_json(topology_path, topology)
        _atomic_json(marker_path, marker)
        git_output(
            vault_root,
            f"--git-dir={brain_git}",
            "update-ref",
            "refs/dex/installed",
            commit,
            previous_commit,
            profile="mutation",
        )
    except BaseException:
        _atomic_json(topology_path, previous_topology)
        _atomic_json(marker_path, previous_marker)
        raise


def restore_installed_release(vault_root: Path, target_commit: str) -> None:
    """Point the split identity back at ``target_commit``.

    Used when rewinding a delivered release. The live identity must currently
    agree with itself; the value being left is whatever is installed now.
    """
    root = Path(vault_root).resolve()
    brain_git, topology, marker = _topology(root)
    current = _brain_text(
        root, brain_git, "rev-parse", "--verify", "refs/dex/installed^{commit}"
    )
    if topology.get("installedRelease") != current or marker.get("installed") != current:
        raise UpdateError(
            "installed release identity disagrees across the split topology markers"
        )
    if current == target_commit:
        return
    _finalize_release_metadata(
        root,
        brain_git=brain_git,
        commit=target_commit,
        previous_commit=current,
    )


def validated_release_apply_context(
    vault_root: Path,
    release: VerifiedReleaseRef,
) -> str:
    """Return the installed commit after proving a release can replace it.

    This read-only guard is shared by the lifecycle preview and execute routes.
    It deliberately contains no mutation so an approval preview can bind both
    the installed state and the exact immutable target before execution.
    """
    root = Path(vault_root).resolve()
    brain_git, topology, marker = _topology(root)
    if brain_git != release.brain_git:
        raise UpdateError("verified release belongs to a different split brain store")
    previous_commit = _brain_text(root, brain_git, "rev-parse", "--verify", "refs/dex/installed^{commit}")
    if topology.get("installedRelease") != previous_commit or marker.get("installed") != previous_commit:
        raise UpdateError("installed release identity disagrees across the split topology markers")
    if previous_commit == release.commit:
        raise UpdateError("that immutable release is already installed")
    return previous_commit


def apply_verified_release(vault_root: Path, release: VerifiedReleaseRef) -> dict[str, Any]:
    """Apply a verified immutable release through the shared transaction core."""
    root = Path(vault_root).resolve()
    Transaction.resume(root)
    previous_commit = validated_release_apply_context(root, release)
    plan = build_update_plan(root, release)
    transaction = Transaction.begin(root, list(plan.entries), allow_empty=True)
    transaction_result = transaction.run(
        before_commit=lambda: _finalize_release_metadata(
            root,
            brain_git=release.brain_git,
            commit=release.commit,
            previous_commit=previous_commit,
        )
    )
    # Post-commit, best-effort tidy-up shared with the lifecycle service's
    # delivered-release route (issue #433): remove the previous release's
    # activation record so gated operations do not refuse until repaired.
    # See core.lifecycle.bridge.discard_superseded_activation for why the
    # record is removed rather than rewritten and why failure never blocks
    # a committed update.
    from core.lifecycle.bridge import discard_superseded_activation

    discard_superseded_activation(root, release.version)
    return {
        **transaction_result,
        "tag": release.tag,
        "commit": release.commit,
        "version": release.version,
        "channel": release.channel,
        "replaced": list(plan.replaced),
        "seeded": list(plan.seeded),
        "regenerated": list(plan.regenerated),
        "pruned": list(plan.pruned),
        "kept": list(plan.kept),
        "kept_reasons": dict(plan.kept_reasons),
        "untouched": list(plan.untouched),
    }


def _release_identity(release: VerifiedReleaseRef) -> dict[str, str]:
    """Return the closed identity a lifecycle preview must bind to."""
    return {
        "tag": release.tag,
        "tag_object": release.tag_object,
        "commit": release.commit,
        "tree": release.tree,
        "version": release.version,
        "channel": release.channel,
    }


def _is_retryable_public_proof_rejection(evidence: dict[str, object]) -> bool:
    """Accept only closed, sanitized transient public-proof classifications."""
    if set(evidence) == {"status", "reason"}:
        return evidence == {
            "status": "offline",
            "reason": "network-unavailable",
        }
    if set(evidence) == {"status", "reason", "diagnostic"}:
        return evidence == {
            "status": "UNKNOWN",
            "reason": "transient-http-rejection",
            "diagnostic": {"classification": "http-429"},
        }
    return False


def _prove_latest_release_with_bounded_retry(
    root: Path,
    channel: str,
    *,
    state_root: Path | None,
    remote_url: str,
    allow_test_transport: bool,
    git_runner: Any | None,
    wall_clock_seconds: float,
) -> dict[str, object]:
    """Retry one closed transient rejection without extending the proof deadline."""
    from core.utils.update_verifier import prove_latest_release

    initial_budget = max(0.0, wall_clock_seconds)
    proof_deadline = _monotonic() + initial_budget
    evidence: dict[str, object]
    for attempt in (1, 2):
        remaining = (
            initial_budget
            if attempt == 1
            else max(0.0, proof_deadline - _monotonic())
        )
        evidence = prove_latest_release(
            root,
            channel,
            state_root=state_root,
            remote_url=remote_url,
            allow_test_transport=allow_test_transport,
            git_runner=git_runner,
            wall_clock_seconds=remaining,
        )
        if attempt == 2 or not _is_retryable_public_proof_rejection(evidence):
            return evidence
        remaining = max(0.0, proof_deadline - _monotonic())
        if remaining <= PRE_DELIVERY_PROOF_RETRY_BACKOFF_SECONDS:
            return evidence
        time.sleep(PRE_DELIVERY_PROOF_RETRY_BACKOFF_SECONDS)
    raise AssertionError("bounded proof retry loop did not return")


def vault_python_mismatch_message(vault_root: Path) -> str | None:
    """Return a refusal when this vault has a venv this process is not using.

    A system ``python3`` lacks Dex's packages (PyYAML). That used to surface
    as ``channel-invalid``. If the notes folder has no ``.venv`` interpreter,
    this returns None and the rest of the update path continues.
    """
    root = Path(vault_root)
    venv = root / ".venv"
    posix = venv / "bin" / "python"
    windows = venv / "Scripts" / "python.exe"
    if posix.exists():
        interpreter = posix
    elif windows.exists():
        interpreter = windows
    else:
        return None
    try:
        if Path(sys.prefix).resolve() == venv.resolve():
            return None
    except OSError:
        pass
    return (
        "This update must use the notes folder's own Python at "
        + interpreter.as_posix()
        + f". The Python running now is {sys.executable}, which is missing "
        "Dex's packages. That is why the update channel can look invalid. "
        "Run the same command with that vault Python."
    )


def deliver_latest_release(
    vault_root: Path,
    *,
    state_root: Path | None = None,
    remote_url: str | None = None,
    allow_test_transport: bool = False,
    git_runner: Any | None = None,
    wall_clock_seconds: float = 10.0,
) -> dict[str, Any]:
    """Fetch and re-verify one evidence-pinned release without changing vault content.

    This is the read side of delivery. It proves an immutable release in a
    disposable evidence cache, fetches only that exact tag and channel ref into
    Dex's private brain store, then re-proves the fetched bytes. It deliberately
    does not build a transaction or mutate a vault file; the lifecycle service
    must turn this returned identity into the exact user-visible preview.
    """
    from core.utils.update_verifier import (
        CANONICAL_REMOTE_URL,
        STATUS_IDENTITY,
        ExecutionBudget,
        GitRunner,
        OfflineError,
    )

    root = Path(vault_root).resolve()
    mismatch = vault_python_mismatch_message(root)
    if mismatch is not None:
        return {
            "status": "not-delivered",
            "evidence": {
                "status": "UNKNOWN",
                "reason": "python-not-vault-venv",
                "detail": mismatch,
            },
        }
    channel = release_channel.read_channel(root)
    effective_remote = remote_url or CANONICAL_REMOTE_URL
    evidence = _prove_latest_release_with_bounded_retry(
        root,
        channel,
        state_root=state_root,
        remote_url=effective_remote,
        allow_test_transport=allow_test_transport,
        git_runner=git_runner,
        wall_clock_seconds=wall_clock_seconds,
    )
    if evidence.get("status") != STATUS_IDENTITY:
        return {"status": "not-delivered", "evidence": evidence}

    tag = evidence["tag"]
    tag_object = evidence["tag_object"]
    commit = evidence["commit"]
    tree = evidence["tree"]
    if not all(isinstance(value, str) for value in (tag, tag_object, commit, tree)):
        return {"status": "not-delivered", "evidence": {"status": "UNKNOWN", "reason": "identity-malformed"}}

    brain_git, _topology_value, _brain_marker = _topology(root)
    _verify_official_origin(root, brain_git)
    branch = release_channel.release_branch(channel)
    if branch is None:
        if channel == "missing-dependency":
            return {
                "status": "not-delivered",
                "evidence": {
                    "status": "UNKNOWN",
                    "reason": "missing-dependency",
                    "detail": vault_python_mismatch_message(root)
                    or (
                        "This Python is missing PyYAML, so Dex cannot read the "
                        "update channel. Use the notes folder's own Python at "
                        ".venv/bin/python (Windows: .venv\\Scripts\\python.exe)."
                    ),
                },
            }
        return {"status": "not-delivered", "evidence": {"status": "UNKNOWN", "reason": "channel-invalid"}}
    transport = git_runner or GitRunner(allowed_protocol="file" if allow_test_transport else "https")
    for attempt in (1, 2):
        attempt_seconds = min(
            max(0.0, wall_clock_seconds),
            FINAL_FETCH_ATTEMPT_BUDGET_SECONDS,
        )
        transport.use_budget(ExecutionBudget.start(attempt_seconds))
        try:
            transport.run(
                brain_git,
                "fetch",
                "--quiet",
                "--no-tags",
                "--no-write-fetch-head",
                "--no-recurse-submodules",
                effective_remote,
                f"refs/tags/{tag}:refs/tags/{tag}",
                f"+refs/heads/{branch}:refs/remotes/upstream/{branch}",
                network=True,
                max_output_bytes=1024,
            )
            break
        except OfflineError as error:
            if attempt == 2:
                raise OfflineError("final release delivery fetch was unavailable after attempt 2") from error
            time.sleep(FINAL_FETCH_RETRY_BACKOFF_SECONDS)
    release = verify_release_ref(
        root,
        tag=tag,
        tag_object=tag_object,
        commit=commit,
        tree=tree,
    )
    return {"status": "delivered", "release": _release_identity(release)}


def deliver_and_apply_latest_release(
    vault_root: Path,
    **kwargs: Any,
) -> dict[str, Any]:
    """Compatibility shim for the withdrawn unsafe one-step delivery API.

    Version 1.3 exposed this name before its approval-boundary flaw was found.
    Preserve its call shape, but never apply an unseen release: callers receive
    a safe refusal and must use the lifecycle deliver-preview-execute route.
    """
    del vault_root, kwargs
    return {
        "status": "not-delivered",
        "evidence": {
            "status": "deprecated",
            "reason": "use-lifecycle-deliver-preview-execute",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, default=Path.cwd())
    parser.add_argument("--deliver-latest", action="store_true")
    parser.add_argument("--tag")
    parser.add_argument("--tag-object")
    parser.add_argument("--commit")
    parser.add_argument("--tree")
    args = parser.parse_args(argv)
    try:
        if args.deliver_latest:
            if any(value is not None for value in (args.tag, args.tag_object, args.commit, args.tree)):
                parser.error("--deliver-latest cannot be combined with an explicit release identity")
            result = deliver_latest_release(args.vault)
        else:
            if any(value is None for value in (args.tag, args.tag_object, args.commit, args.tree)):
                parser.error("--tag, --tag-object, --commit, and --tree are required without --deliver-latest")
            parser.error(
                "direct release application is retired; core.lifecycle.service "
                "must build and execute the approved preview"
            )
    except (OSError, RuntimeError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, sort_keys=True))
        return 1
    print(json.dumps({"ok": True, **result}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
