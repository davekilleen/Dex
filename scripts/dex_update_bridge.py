#!/usr/bin/env python3
"""One-time, pinned bootstrap for Dex lifecycle-era installations.

This is deliberately separate from an installed old Dex's update instructions.
Those releases can safely update the code they already contain, but cannot fetch
new Dex code. The bridge proves one predeclared foundation release and delegates
the topology conversion and release writes to its lifecycle service.
"""

from __future__ import annotations

import argparse
import base64
import difflib
import hashlib
import hmac
import importlib
import inspect
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Iterator, Mapping, Protocol

OFFICIAL_REMOTE = "https://github.com/davekilleen/Dex.git"
_FLEET_FOLLOW_UP_DELIVERY_WALL_CLOCK_SECONDS = 60.0
_PUBLIC_FOUNDATION_FETCH_ATTEMPTS = 2
_PUBLIC_FOUNDATION_FETCH_TOTAL_SECONDS = 90.0
_PUBLIC_FOUNDATION_FETCH_RETRY_DELAY_SECONDS = 0.1
_PUBLIC_FOUNDATION_FETCH_TRANSIENT_MARKERS = (
    "could not resolve host",
    "failed to connect",
    "network is unreachable",
    "connection timed out",
    "connection refused",
    "couldn't connect to server",
    "temporary failure in name resolution",
)
_HEX = re.compile(r"^[0-9a-f]{40}$")
_RELEASE_TAG = re.compile(r"^dist/release/v[0-9]+\.[0-9]+\.[0-9]+-[0-9a-f]{7,40}$")
_APPROVAL_WORD = "APPLY"
_CLEAN_RUNTIME_MARKER = "DEX_UPDATE_BRIDGE_CLEAN_RUNTIME"
_TRUSTED_EXECUTABLE_DIRECTORIES = (Path("/usr/bin"), Path("/bin"), Path("/usr/local/bin"), Path("/opt/homebrew/bin"))
_TOPOLOGY_MIGRATOR_RELATIVE = Path("core/migrations/v1-to-v2-brain-vault-split.cjs")
# The layouts every supported foundation refuses to convert. Closed on purpose:
# the bridge substitutes a refusal that names the failing condition only for
# these, and any other state a foundation reports is passed through untouched.
_UNCONVERTIBLE_TOPOLOGY_STATES = frozenset(
    {"invalid-split", "invalid-combined", "migration-in-progress", "zip-or-manual"}
)
_RECOVER_INTERRUPTED_SPLIT_OPERATION = "recover-interrupted-split"
# Leftovers the scan step (P2) can leave after P1's snapshot. None of these are
# notes, skills, hooks, or other user content.
_INTERRUPTED_SPLIT_RUNTIME_RELATIVES = (
    "System/.dex/migration-v2-state.json",
    "System/.dex/migration-v2-state.json.previous",
    "System/.dex/migration-v2-p3-files.json",
    "System/.dex/held-back-paths.json",
    "System/backups/pre-split",
    "System/migration-report-v2.md",
    ".dex/pre-split-archive.git",
    ".dex/vault-staging.git",
)
_PRE_SPLIT_ARCHIVE_MARKER = "dex-pre-split-v2-archive.json"
_LEGACY_QMD_RECONCILIATION_PURPOSE = "legacy-qmd-reconciliation"
_TRACKED_IGNORE_POLICY_RELATIVE = Path("core/migrations/tracked-ignored-policy.yaml")
_PRESERVATION_TRANSITION_RELATIVE = Path("System/.local-only-preservation-transition.json")
_LEGACY_SHIPPED_SYMLINK_RELATIVE = Path(".pi/agent/extensions/dex")
_LEGACY_SHIPPED_SYMLINK_TARGET = "../../../pi-extensions/dex"
_LEGACY_SHIPPED_SYMLINK_BLOB = "f1c88c92cea996705f982e902bafb758156aef52"
_PACKAGE_RELATIVE = Path("package.json")
_PACKAGE_NAME = "dex-pkm"
# Working-tree identity for a downloaded copy that does not share Git history
# with Dex. These prefixes are Dex-owned product files, not notes or tasks.
_HISTORIC_CORE_PREFIXES = ("core", ".scripts", "scripts")
# A closest-release match is only meaningful when enough Dex-owned files still
# agree with a known tree. A mixed 1.18.1 vault in the field scores ~44% and ~60%.
_HISTORIC_MIN_MATCHED = 8
_HISTORIC_MIN_RATIO = 0.25
_SETTINGS_MERGE_RELATIVES = frozenset(
    {
        "package.json",
        ".mcp.json",
        ".claude/settings.json",
    }
)
_DEX_NEW_SUFFIX = ".dex-new"
_USER_CONTENT_KEEP_PREFIXES = (
    ".agents/skills/",
    ".claude/skills/",
    ".claude/hooks/",
    ".claude/worktrees/",
)
# Files the update engine binds to the installed catalog. They are Dex
# bookkeeping, never user customisation. The previous bytes stay in the
# Git backup tag made before APPLY.
_DEX_BOOKKEEPING_RELATIVES = (
    "System/.installed-files.manifest",
    "System/.release-catalog.json",
    "core/lifecycle/catalog/bridge-release.json",
    "core/lifecycle/catalog/release-hashes.json",
)
_TX_ROOT_RELATIVE = "System/.dex/tx"
_TX_ASIDE_PREFIX = "System/.dex/tx-aside"
_APPLY_UPDATE_RELATIVE = "core/update/apply_update.py"
_FILESYSTEM_RELATIVE = "core/lifecycle/filesystem.py"
_SERVICE_RELATIVE = "core/lifecycle/service.py"
_REWINDABLE_TX_OPERATIONS = frozenset(
    {
        "delivered-release",
        "update",
        "adoption",
        "brain-vault-topology-migration",
        "mcp-registration",
        "conflict-resolution",
    }
)
_FOUNDATION_MAX_ENTRIES_NEEDLE = "DEFAULT_MAX_ENTRIES = 200_000\n"
_FOUNDATION_MAX_ENTRIES_PATCH = "DEFAULT_MAX_ENTRIES = 2_000_000\n"
_FOUNDATION_INVENTORY_RETURN_NEEDLE = (
    "    _catalog, inventory, plan = _inventory_and_plan_models(vault_root)\n"
    "    return _envelope(inventory=inventory.to_dict(), plan=plan.to_dict())\n"
)
_FOUNDATION_INVENTORY_RETURN_PATCH = (
    "    _catalog, inventory, plan = _inventory_and_plan_models(vault_root)\n"
    "    if any(\n"
    "        \"filesystem inventory reached its configured entry bound\" in str(item)\n"
    "        for item in inventory.errors\n"
    "    ):\n"
    "        detail = \"; \".join(str(item) for item in inventory.errors) or (\n"
    "            \"the filesystem inventory is incomplete\"\n"
    "        )\n"
    "        raise PlanRejected(\n"
    "            \"this notes folder has more files than Dex can list in one pass, \"\n"
    "            \"so Dex will not apply an update from a partial list. \"\n"
    "            f\"({detail})\"\n"
    "        )\n"
    "    document = inventory.to_dict()\n"
    "    entries = document.get(\"entries\")\n"
    "    if isinstance(entries, list):\n"
    "        compact = [\n"
    "            entry\n"
    "            for entry in entries\n"
    "            if not (\n"
    "                isinstance(entry, dict)\n"
    "                and entry.get(\"ownership_class\") == \"vault\"\n"
    "                and entry.get(\"kind\") == \"file\"\n"
    "            )\n"
    "        ]\n"
    "        omitted = len(entries) - len(compact)\n"
    "        document[\"entries\"] = compact\n"
    "        if omitted:\n"
    "            document[\"vault_file_entries_omitted\"] = omitted\n"
    "    return _envelope(inventory=document, plan=plan.to_dict())\n"
)
_FOUNDATION_DELIVERED_PREVIEW_NEEDLE = (
    "    previous_commit = apply_update.validated_release_apply_context(root, release)\n"
    "    plan = _bound_release_plan(root, apply_update.build_update_plan(root, release).entries)\n"
)
_FOUNDATION_DELIVERED_PREVIEW_PATCH = (
    "    previous_commit = apply_update.validated_release_apply_context(root, release)\n"
    "    inventory = build_inventory(root)\n"
    "    if any(\n"
    "        \"filesystem inventory reached its configured entry bound\" in str(item)\n"
    "        for item in inventory.errors\n"
    "    ):\n"
    "        detail = \"; \".join(str(item) for item in inventory.errors) or (\n"
    "            \"the filesystem inventory is incomplete\"\n"
    "        )\n"
    "        raise PlanRejected(\n"
    "            \"this notes folder has more files than Dex can list in one pass, \"\n"
    "            \"so Dex will not apply an update from a partial list. \"\n"
    "            f\"({detail})\"\n"
    "        )\n"
    "    plan = _bound_release_plan(root, apply_update.build_update_plan(root, release).entries)\n"
)
_FOUNDATION_PREVIOUS_NEEDLE = (
    "    previous_entries = _tree_entries(root, release.brain_git, installed)\n"
    "    _verify_manifest(root, release.brain_git, previous_entries)\n"
    "    target_brain: set[str] = set()\n"
)
_FOUNDATION_PREVIOUS_PATCH = (
    "    previous_entries = _tree_entries(root, release.brain_git, installed)\n"
    "    _verify_manifest(root, release.brain_git, previous_entries)\n"
    "    previous_by_path = {item.path: item for item in previous_entries}\n"
    "    target_brain: set[str] = set()\n"
)
_FOUNDATION_KEEP_NEEDLE = (
    "        if _matches_entry(root, entry, content):\n"
    "            untouched.append(entry.path)\n"
    "            continue\n"
    "        planned.append(PlanEntry(entry.path, content, entry.mode))\n"
)
_FOUNDATION_KEEP_PATCH = (
    "        if target.is_symlink():\n"
    "            kept.append(entry.path)\n"
    "            kept_reasons.append(\n"
    '                (entry.path, "symlink kept; Dex will not follow or write through it")\n'
    "            )\n"
    "            continue\n"
    "        parent_parts = Path(entry.path).parts[:-1]\n"
    "        symlink_parent = None\n"
    "        current = root\n"
    "        walked = []\n"
    "        for part in parent_parts:\n"
    "            current = current / part\n"
    "            walked.append(part)\n"
    "            if current.is_symlink():\n"
    '                symlink_parent = "/".join(walked)\n'
    "                break\n"
    "            if not current.exists():\n"
    "                break\n"
    "        if symlink_parent is not None:\n"
    "            kept.append(entry.path)\n"
    "            kept_reasons.append(\n"
    "                (\n"
    "                    entry.path,\n"
    '                    "symlinked parent "\n'
    "                    + symlink_parent\n"
    '                    + "; Dex will not follow or write through it",\n'
    "                )\n"
    "            )\n"
    "            continue\n"
    "        if _matches_entry(root, entry, content):\n"
    "            untouched.append(entry.path)\n"
    "            continue\n"
    "        previous_entry = previous_by_path.get(entry.path)\n"
    "        if entry.path in ('package.json', '.claude/settings.json', '.mcp.json') and target.is_file():\n"
    "            try:\n"
    "                previous_json = (\n"
    "                    _blob(root, release.brain_git, previous_entry.object_id)\n"
    "                    if previous_entry is not None else b'{}'\n"
    "                )\n"
    "                if entry.path == 'package.json':\n"
    "                    content = _merge_package_json(content, target.read_bytes(), previous_json)\n"
    "                else:\n"
    "                    content = _merge_json_document(content, target.read_bytes(), previous_json, label=entry.path)\n"
    "            except (OSError, ValueError) as error:\n"
    "                kept.append(entry.path)\n"
    "                kept_reasons.append((entry.path, str(error)))\n"
    "                continue\n"
    "            if _matches_entry(root, entry, content):\n"
    "                untouched.append(entry.path)\n"
    "                continue\n"
    "            composer = True\n"
    "        bookkeeping = entry.path in (\n"
    '            "System/.installed-files.manifest",\n'
    '            "System/.release-catalog.json",\n'
    '            "core/lifecycle/catalog/bridge-release.json",\n'
    '            "core/lifecycle/catalog/release-hashes.json",\n'
    "        )\n"
    "        if not bookkeeping:\n"
    "            sidecar = None\n"
    '            sidecar_relative = entry.path + ".dex-new"\n'
    "            sidecar_path = Path(sidecar_relative)\n"
    "            if (\n"
    "                sidecar_relative\n"
    "                and not sidecar_path.is_absolute()\n"
    "                and sidecar_path.as_posix() == sidecar_relative\n"
    '                and not any(part in {"", ".", ".."} for part in sidecar_path.parts)\n'
    "            ):\n"
    "                sidecar_target = root / sidecar_relative\n"
    "                if not sidecar_target.exists() and not sidecar_target.is_symlink():\n"
    "                    sidecar_verdict = portable_contract.update_write_verdict(\n"
    "                        sidecar_relative, exists=False\n"
    "                    )\n"
    "                    if sidecar_verdict.allowed:\n"
    "                        sidecar = sidecar_relative\n"
    "            if previous_entry is None and target.exists() and composer is None:\n"
    "                if sidecar is not None:\n"
    "                    planned.append(\n"
    "                        PlanEntry(sidecar, content, entry.mode, expected_absent=True)\n"
    "                    )\n"
    "                kept.append(entry.path)\n"
    "                kept_reasons.append(\n"
    "                    (\n"
    "                        entry.path,\n"
    '                        "not in the installed Dex release; left in place"\n'
    '                        + ("; new version at " + sidecar if sidecar else ""),\n'
    "                    )\n"
    "                )\n"
    "                continue\n"
    "            if previous_entry is not None:\n"
    "                previous_bytes = _blob(\n"
    "                    root, release.brain_git, previous_entry.object_id\n"
    "                )\n"
    '                if not target.exists() and verdict.ownership == "brain":\n'
    "                    kept.append(entry.path)\n"
    "                    kept_reasons.append(\n"
    '                        (entry.path, "missing from the live install; not recreated")\n'
    "                    )\n"
    "                    continue\n"
    "                live_customised = (\n"
    "                    target.exists()\n"
    "                    and target.is_file()\n"
    "                    and not target.is_symlink()\n"
    "                    and target.read_bytes() != previous_bytes\n"
    "                )\n"
    "                if live_customised and (\n"
    "                    composer is None or entry.path not in (\n"
    "                        '.obsidian/app.json', 'package.json', '.claude/settings.json', '.mcp.json'\n"
    "                    )\n"
    "                ):\n"
    "                    if sidecar is not None:\n"
    "                        planned.append(\n"
    "                            PlanEntry(\n"
    "                                sidecar, content, entry.mode, expected_absent=True\n"
    "                            )\n"
    "                        )\n"
    "                    kept.append(entry.path)\n"
    "                    kept_reasons.append(\n"
    "                        (\n"
    "                            entry.path,\n"
    '                            "customised relative to the installed release"\n'
    "                            + (\n"
    '                                "; new version at " + sidecar if sidecar else ""\n'
    "                            ),\n"
    "                        )\n"
    "                    )\n"
    "                    continue\n"
    "        planned.append(PlanEntry(entry.path, content, entry.mode))\n"
)
_historic_fetch_store: Path | None = None
_MANIFESTLESS_OMISSION_IDENTITIES = frozenset(
    {
        "af78f3d480b78b5bb558d873b98638c91d532de98f84f8f50e73448a1404b37d",
        "50a3e65dc2d65e6f6b28b30b630e06656d95ddd82f4a68a7152017119b110f90",
    }
)


def _manifestless_omission_identity(relative: str, raw_mode: str, object_id: str) -> str:
    """Return an opaque identity for one exact historical tree entry."""

    record = f"{raw_mode} blob {object_id}\t{relative}".encode()
    return hashlib.sha256(record).hexdigest()


def _manifestless_omission_identities_match(identities: set[str] | frozenset[str]) -> bool:
    """Accept only the complete closed omission set shipped by the pinned trees."""

    return frozenset(identities) == _MANIFESTLESS_OMISSION_IDENTITIES


class BridgeError(RuntimeError):
    """The bridge could not prove it is safe to continue."""


@dataclass(frozen=True)
class ReleasePin:
    """The closed immutable identity of the one bridge foundation release."""

    tag: str
    tag_object: str
    commit: str
    tree: str
    version: str

    def __post_init__(self) -> None:
        if _RELEASE_TAG.fullmatch(self.tag) is None:
            raise BridgeError("foundation tag is not an immutable distribution tag")
        if any(_HEX.fullmatch(value) is None for value in (self.tag_object, self.commit, self.tree)):
            raise BridgeError("foundation release identity is malformed")
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", self.version):
            raise BridgeError("foundation release version is malformed")
        if not self.tag.startswith(f"dist/release/v{self.version}-"):
            raise BridgeError("foundation tag and version disagree")

    def identity(self) -> dict[str, str]:
        return {
            "tag": self.tag,
            "tag_object": self.tag_object,
            "commit": self.commit,
            "tree": self.tree,
            "version": self.version,
            # ``release`` is the Git ref name; lifecycle identities name the
            # user-facing channel as ``stable``.
            "channel": "stable",
        }


# The exact public release selected as the next first hop for historic installs.
# This pin is intentionally in the bridge source:
# discovering a mutable "latest" release would not be a safe bootstrap.
FOUNDATION = ReleasePin(
    tag="dist/release/v1.81.16-281202d",
    tag_object="6abd259c87bf88519fd8b0bfa863cb99b959660f",
    commit="281202dcc10a41540c5f72bd6b47bd7d7dcc776d",
    tree="6725b11a8756b04ba7d6b26399ab90eb75f43af0",
    version="1.81.16",
)


@dataclass(frozen=True)
class LegacyTopologyPin:
    """One immutable legacy tree allowed to use the foundation migrator."""

    tag: str
    tag_object: str
    commit: str
    tree: str


LEGACY_TOPOLOGY_FOUNDATION = LegacyTopologyPin(
    tag="v1.20.1",
    tag_object="3f7338dbe21ec98c015a3c8417d037cdd51b517d",
    commit="9e6f35d3282cb354008a4e7372b1cdb1d469ad3d",
    tree="b781bb94e417b2873d057a5a417d8c666a360bca",
)
_LEGACY_V1201_PACKAGE_SHA256 = "d0f3908ba0f6268d23c182acc1b3ef5b7557b92791635ff315eb6e324529f7ec"
_LEGACY_DORMANT_QMD_ENTRY = {"command": "qmd", "args": ["mcp"]}


@dataclass(frozen=True)
class HistoricReleasePin:
    """One exact published historical tree used by a read-only adapter."""

    tag: str
    tag_object: str
    tag_object_type: str
    commit: str
    tree: str
    version: str
    package_blob: str
    package_sha256: str

    def __post_init__(self) -> None:
        semantic = re.fullmatch(r"v(?P<version>[0-9]+\.[0-9]+\.[0-9]+)", self.tag)
        distribution = _RELEASE_TAG.fullmatch(self.tag)
        if semantic is None and distribution is None:
            raise BridgeError("historic release tag is malformed")
        if semantic is not None and semantic.group("version") != self.version:
            raise BridgeError("historic semantic tag and version disagree")
        if distribution is not None and not self.tag.startswith(f"dist/release/v{self.version}-"):
            raise BridgeError("historic distribution tag and version disagree")
        if self.tag_object_type not in {"commit", "tag"}:
            raise BridgeError("historic tag object type is malformed")
        if any(_HEX.fullmatch(value) is None for value in (self.tag_object, self.commit, self.tree, self.package_blob)):
            raise BridgeError("historic release identity is malformed")
        if not re.fullmatch(r"[0-9a-f]{64}", self.package_sha256):
            raise BridgeError("historic package identity is malformed")


MANIFESTLESS_SEMANTIC_RELEASES = (
    HistoricReleasePin(
        "v1.20.1",
        "3f7338dbe21ec98c015a3c8417d037cdd51b517d",
        "tag",
        "9e6f35d3282cb354008a4e7372b1cdb1d469ad3d",
        "b781bb94e417b2873d057a5a417d8c666a360bca",
        "1.20.1",
        "524e4fc38b6ef0b266776fd52023e41e603fa4a1",
        _LEGACY_V1201_PACKAGE_SHA256,
    ),
    HistoricReleasePin(
        "v1.49.0",
        "930adabf3e88b6534b3c90a9ad386151c1e291e4",
        "commit",
        "930adabf3e88b6534b3c90a9ad386151c1e291e4",
        "0a153375382907fd25a68d7c1845851d0d1f9946",
        "1.49.0",
        "32c22a6a13f1444beb8ce62a30ce6309b70244be",
        "acb472fb40dfb883c32b67fb07834de384154fd19697e90689cf16dfbf47621e",
    ),
    HistoricReleasePin(
        "v1.51.0",
        "c8069c90c1715bc7a10aced19ef95e3657089bfd",
        "commit",
        "c8069c90c1715bc7a10aced19ef95e3657089bfd",
        "8129f1a2d66a6a9d412cb6a3d919af725b160e6f",
        "1.51.0",
        "887ddacba2ff3e99b4293c50b522b112e8e7b8e0",
        "9518a9e1c162dd6ca8cdea484fc8081be2097edeeec2d3807b7b3d77b0283ebb",
    ),
    HistoricReleasePin(
        "v1.52.0",
        "0b843163815dab2bd9d0d4797a70f7c59864e76f",
        "commit",
        "0b843163815dab2bd9d0d4797a70f7c59864e76f",
        "faebf21f5c14dc10a2ac9b28856040425e6a24a8",
        "1.52.0",
        "34227d365e65fde32a61830c0b77cd6331fb3e7b",
        "64faaa5fcc8e1e77c12ed27d1b5f0c4ed5033d3d68029e94d7d9e9bdfc294cce",
    ),
    HistoricReleasePin(
        "v1.53.0",
        "a0bbd82d4a7c825b94c2e5467d3d34f8f2129280",
        "commit",
        "a0bbd82d4a7c825b94c2e5467d3d34f8f2129280",
        "59a50aba122ef8213544dc99ba36fd19cc78b5c1",
        "1.53.0",
        "d21587d1eb2e23562428fa72d4d7fb9e0a586b97",
        "1387699217fcc824db0a24517cc30fbe55ccbb4b24af9fce8eabb7ea886485e3",
    ),
    HistoricReleasePin(
        "v1.54.0",
        "3956d3710645492975d66f8f481c806c72533453",
        "commit",
        "3956d3710645492975d66f8f481c806c72533453",
        "ce724d55e677ef126a5f1ed4aa03f48236379327",
        "1.54.0",
        "113903345c57bf43ad4c2f991af866f0e1183da9",
        "64c64e97a995e7d0570d32b6e5dcb7743ef5394f6eefac09102aea8fe9e45b5d",
    ),
    HistoricReleasePin(
        "v1.55.0",
        "a023581a86b56ef97577513092001ea565832e17",
        "commit",
        "a023581a86b56ef97577513092001ea565832e17",
        "754789c0721bcb9bd82f43055afa8f09be0fda28",
        "1.55.0",
        "2b1c2330ad98ca6ca85fb3319a59d7b6835f8368",
        "ef626306a279cbef8f288f9ffd922d4fdb02c4095efc805df04348229f98cb12",
    ),
    HistoricReleasePin(
        "v1.56.0",
        "69505741999ab493f4f23733e33a9ffb2395c4bf",
        "commit",
        "69505741999ab493f4f23733e33a9ffb2395c4bf",
        "255083281de057f9dd07bdfe2c3e94be1e1de5ce",
        "1.56.0",
        "90bbdde25254fd3a9ceb3c4221337d9b3b39008f",
        "510a898356a7cad6b0efcd07ad49411a9881ae11e9ab3f2e06e08513b672dee0",
    ),
    HistoricReleasePin(
        "v1.57.0",
        "e5220bf72689e4434697aaa06978cac31cc9d5ee",
        "commit",
        "e5220bf72689e4434697aaa06978cac31cc9d5ee",
        "68af3dbebc0cbac8699dfa6d9fecf41b11852785",
        "1.57.0",
        "f6e66582be2bd845ebc6bdf3e7166ada6a4c0d1b",
        "c7478d3a64f1bf05ba6a29d2473fd72fe745d59029e943a267db329976fe09ff",
    ),
    HistoricReleasePin(
        "v1.58.0",
        "b001eb4048d413e1c68213f83b2c3ca2ad818a17",
        "commit",
        "b001eb4048d413e1c68213f83b2c3ca2ad818a17",
        "da2ee15b6490452d85eaf8a7fd883f92b743bea9",
        "1.58.0",
        "d25d36733053bd92f7f6d86fae9e0a887adb0bbc",
        "3e70ba4f05ed921f9015a610348ee6886fed19832b43a9cced2982088b206234",
    ),
    HistoricReleasePin(
        "v1.59.0",
        "f3a4413d6a1bc245250e23b4f5868953620b7237",
        "commit",
        "f3a4413d6a1bc245250e23b4f5868953620b7237",
        "9ecb0a55dd44c16b82a06ac1a02a1ee1a872607e",
        "1.59.0",
        "5cf1c327e9eec8c42d578c3da9bb6520f7b5fe18",
        "3ae65b8c0bdeea9e1c483459f9b902b484f01e04f32cc667fbd6300a8e87cebb",
    ),
    HistoricReleasePin(
        "v1.60.0",
        "6c986d80280e15af26b9cc4412c4578461b916db",
        "commit",
        "6c986d80280e15af26b9cc4412c4578461b916db",
        "6906f751bbb058db9bd4aee01e745459661c7131",
        "1.60.0",
        "7bbc92cdcfc2fd023861fb30d474e129f885913a",
        "c63aab865609555c3904879b4793245b5b67713e250add31273a505dd990c946",
    ),
    HistoricReleasePin(
        "v1.61.0",
        "b7c74d877b2aca4cb70ab343173f444feca612d0",
        "commit",
        "b7c74d877b2aca4cb70ab343173f444feca612d0",
        "0dda073b96be4955312445a089c625cc902738ca",
        "1.61.0",
        "884cf4421e2c3d74a8717f707fd3ac83c4bbc8fb",
        "30056d4dcf5a32208bc12e001b8f5b8c81b38f9499704ed47149569e7a6cdf38",
    ),
)

# Combined-layout trees from before the annotated v1.20.1 tag. Their public
# semantic tags were later deleted. A vault cloned from Dex still matches by
# the closed commit, tree, package blob, working package digest, and ancestry.
# A vault started from a downloaded copy shares no Git history with Dex and
# often has a customised package.json; that shape matches by Dex-owned core
# files plus a package.json that still names this version — never a guessed
# range. v1.0.0 is the package.json identity used from the first commit through
# the changelog 1.13–1.18.0 era. v1.18.1 has two product trees: the original,
# then a later tree that added the Pi extension shortcut while still reporting
# 1.18.1. v1.20.0 is the same combined layout as v1.20.1 with that release's
# package bytes.
PRE_V1201_MANIFESTLESS_RELEASES = (
    HistoricReleasePin(
        "v1.0.0",
        "2148bf67fa42603c487eb0a5b4b781f52fe04dfe",
        "commit",
        "2148bf67fa42603c487eb0a5b4b781f52fe04dfe",
        "b8181b1e308c0a6534a3125cd8aa997ce577d8e3",
        "1.0.0",
        "8ec62ecd6951b869fea6c4437628d6aede8f08fa",
        "d4623f339f32f48f9c8724f33f629428b121ed2c3cee78f2145258bfe1aaf6a4",
    ),
    HistoricReleasePin(
        "v1.18.1",
        "38d7fa49fc54d5bb634667650a7cfe8af8b9000d",
        "commit",
        "38d7fa49fc54d5bb634667650a7cfe8af8b9000d",
        "cc43f7f0b229a90709ee4a6feb796f984688d0f8",
        "1.18.1",
        "4679a8a1dbf2e67b10d0db31d7433994285a9de7",
        "8c67b80d37ac64ad9d4c1ac9f72f58cd22417ef11fdf98af66bd1bbc9f44b68e",
    ),
    HistoricReleasePin(
        "dist/release/v1.18.1-db9382a",
        "db9382adaafc23f38ec9f90f0c9e0d2cd9738d36",
        "commit",
        "db9382adaafc23f38ec9f90f0c9e0d2cd9738d36",
        "228a064993cba1c33a31e4fb43894d5342cd4f37",
        "1.18.1",
        "5bf4773e17a43877d6231575f3361ecc2dcd802a",
        "32a700eeb6e74a7112b178a65c65a06ffb9cca835f570ca9ef5807440612194a",
    ),
    HistoricReleasePin(
        "v1.20.0",
        "9e092f1019f159aa09a014dc2b1a8a65b59afd44",
        "commit",
        "9e092f1019f159aa09a014dc2b1a8a65b59afd44",
        "e32599cba8125c20517e53f554be6b2776d103ff",
        "1.20.0",
        "fc1aec814a7c787453a0b423d0be2064c2656600",
        "f8fcd4b87a7b9b05c9ad1e14c7d58910c2f53c84e8f4f8c12686ea6a1f3f61e1",
    ),
)
_PRE_V1201_MANIFESTLESS_BY_COMMIT = {
    pin.commit: pin for pin in PRE_V1201_MANIFESTLESS_RELEASES
}
# These trees predate the current ownership contract, so unclassified release
# paths stay in place rather than entering the write set.
_PRE_CONTRACT_MANIFESTLESS_COMMITS = frozenset(
    {
        *_PRE_V1201_MANIFESTLESS_BY_COMMIT,
        LEGACY_TOPOLOGY_FOUNDATION.commit,
    }
)
# The Pi extension shortcut first appears on the later 1.18.1 tree.
_SHIPPED_SYMLINK_COMMITS = frozenset(
    {
        PRE_V1201_MANIFESTLESS_RELEASES[2].commit,
        PRE_V1201_MANIFESTLESS_RELEASES[3].commit,
        LEGACY_TOPOLOGY_FOUNDATION.commit,
    }
)
# The later closed two-file omission pair is absent before v1.20.0.
_EMPTY_OMISSION_COMMITS = frozenset(
    {
        PRE_V1201_MANIFESTLESS_RELEASES[0].commit,
        PRE_V1201_MANIFESTLESS_RELEASES[1].commit,
        PRE_V1201_MANIFESTLESS_RELEASES[2].commit,
    }
)


def _all_manifestless_semantic_releases() -> tuple[HistoricReleasePin, ...]:
    return PRE_V1201_MANIFESTLESS_RELEASES + MANIFESTLESS_SEMANTIC_RELEASES


def _manifestless_omission_set(pin: HistoricReleasePin) -> frozenset[str]:
    if pin.commit in _EMPTY_OMISSION_COMMITS:
        return frozenset()
    return _MANIFESTLESS_OMISSION_IDENTITIES


V161_RETIRED_MANIFEST_RELEASE = HistoricReleasePin(
    "dist/release/v1.61.0-774437a",
    "d1325426421fc0228865b2a64c8e780f2b8056ed",
    "tag",
    "774437aadfdb85bf834e2c2e1eacca6488364c18",
    "c3a71ece867e43c88dd30b8166c6087da2b344f2",
    "1.61.0",
    "b5e268bfd8bfe62e3efbe5a141e8dbb020d73609",
    "20d095aedcad0a13bd6b25ea183afcd5d367c438adb082b1044c582fb5c2ebf9",
)
_V161_RETIRED_MANIFEST_BLOB = "feef2bb3dd6756c7c54d76bdfd6128904c87f679"
_V161_RETIRED_MANIFEST_SHA256 = "edf6e98bc16063c47b362280cfa33fd10f075a5d240d5884d5ded5d894cbcc63"
_V161_RETIRED_MANIFEST_PATH_COUNT = 768

# v1.61.0 had two separately published complete-manifest layouts whose
# topology migrator was subsequently retired.  Both are admitted only by this
# full immutable identity; sharing the package payload is not sufficient.
V161_EARLY_RETIRED_MANIFEST_RELEASE = HistoricReleasePin(
    "dist/release/v1.61.0-1ec1387",
    "ce1b502ce499081fc0c006ae3cc195c172618e21",
    "tag",
    "1ec1387011b7ac1369d84271de26eb91c8a60141",
    "b63402413852cb3cedea8c83fd19d514e7d22916",
    "1.61.0",
    "b5e268bfd8bfe62e3efbe5a141e8dbb020d73609",
    "20d095aedcad0a13bd6b25ea183afcd5d367c438adb082b1044c582fb5c2ebf9",
)
_V161_EARLY_RETIRED_MANIFEST_BLOB = "b7e8e2dc52ea468330c3ba54c0e13441cb65d2e3"
_V161_EARLY_RETIRED_MANIFEST_SHA256 = (
    "a8507dbb1fc836dd5882dd7b76ce7c137cef9999ab2e1f7c1b3c980539bced5b"
)
_V161_EARLY_RETIRED_MANIFEST_PATH_COUNT = 765


def _v161_retired_manifest_releases() -> tuple[
    tuple[HistoricReleasePin, str, str, int, tuple[str, ...]], ...
]:
    """Return the closed v1.61 retired-manifest identity set.

    Kept as a function so tests can prove mutations of each pin are rejected.
    """

    return (
        (
            V161_RETIRED_MANIFEST_RELEASE,
            _V161_RETIRED_MANIFEST_BLOB,
            _V161_RETIRED_MANIFEST_SHA256,
            _V161_RETIRED_MANIFEST_PATH_COUNT,
            tuple(sorted(_MANIFESTLESS_OMISSION_IDENTITIES)),
        ),
        (
            V161_EARLY_RETIRED_MANIFEST_RELEASE,
            _V161_EARLY_RETIRED_MANIFEST_BLOB,
            _V161_EARLY_RETIRED_MANIFEST_SHA256,
            _V161_EARLY_RETIRED_MANIFEST_PATH_COUNT,
            (),
        ),
    )

V162_SELF_OMITTING_MANIFEST_RELEASE = HistoricReleasePin(
    "v1.62.0",
    "4913a778452003fcf8dc71a10222d5275ff28d5c",
    "tag",
    "77c4a15a7884080e48b095c8de2c384d01a87883",
    "1bf30a86c151890024040f0e4e1a533be17c5686",
    "1.62.0",
    "2d7f21a72798d4189f042e955e62ee799e90a90c",
    "75bef63d563a7e5062db6ad664ccb65a7581dbfd3d466655d1b3709bbad7ffa5",
)
_V162_SELF_OMITTING_MANIFEST_BLOB = "eb3ac8f377abc98199eaf49c02b638fce5aad69f"
_V162_SELF_OMITTING_MANIFEST_SHA256 = (
    "29dd6a9eccd8d358eda08506ac7d6b574cca78c1dec09c64ad24dd0ec359161d"
)
_V162_SELF_OMITTING_MANIFEST_PATH_COUNT = 987

V175_DEFECTIVE_MANIFEST_RELEASE = HistoricReleasePin(
    "v1.75.0",
    "5e73481519ee9b5fe9a6c3196ee7cabaa0446ee8",
    "commit",
    "5e73481519ee9b5fe9a6c3196ee7cabaa0446ee8",
    "382b92df5b3a14da90e9122956353f589f2fc0b7",
    "1.75.0",
    "1cacd5c174cfc309e855bd54ae96bcf04afa4079",
    "fec3b6816d52f4f08c45f41e19b264b5d7dbc3844defc76186791a7f1d850308",
)
_V175_DEFECTIVE_MANIFEST_OMISSIONS = {
    "core/customization_migration/__init__.py": "9fae2734c7f4e1b42c569f6df73a43ef90fb253e",
    "core/customization_migration/inventory.py": "e96ae8a94544291aa28b37446655df65b76e7741",
    "core/customization_migration/model.py": "ce26945a12d1e68e50ac4d7693b38c3aadb218dc",
    "core/customization_migration/planning.py": "134f4707644842831731042308cba7fc30db55aa",
    "core/customization_migration/references.py": "f4269d559a53d009e69f8f2d0b83293e43105bb4",
    "core/customization_migration/report.py": "6ffee5daffea929af450245f49f75b16293b0f09",
    "core/customization_migration/service.py": "fba73a430cfe6a4537f390f1f5b6423c64c1a074",
    "core/tests/test_customization_assessment.py": "8a339e39e646fccb9f6c9babe64d9b62ccc5b0c6",
    "core/tests/test_customization_assessment_doctor.py": "b15ce6ebff890fa04ea60be3564848c8d4e252b9",
    "core/tests/test_customization_assessment_planning.py": "e29f5d97a506912af85e1c107237faad85f8b44d",
    "core/tests/test_lifecycle_topology_migration.py": "5cb2ae955cc575498284d4a96eb675b33ea3a4ba",
    "docs/customization-migration-threat-model.md": "f8fad1a1b5b5e249f66240fc32fa6c592ebd964f",
    "docs/plans/2026-07-24-customization-migration-mcp.md": "27ec0f3ff56c32bcc7960021f3b534414589272a",
}


@dataclass(frozen=True)
class UnboundJourneySourcePin:
    """One exact semantic source whose journey files predate the catalog bind."""

    release: HistoricReleasePin
    artifacts: tuple[tuple[str, str, str], ...]


V181_UNBOUND_JOURNEY_SOURCE = UnboundJourneySourcePin(
    release=HistoricReleasePin(
        "v1.81.0",
        "0f23787a22aa52afb40878df05e4819f77d179e6",
        "commit",
        "0f23787a22aa52afb40878df05e4819f77d179e6",
        "03e1832add6a27bc6c6dc833bfdba2b6cf7fd524",
        "1.81.0",
        "f54091ab0c0d543c848bb1344b8a0048c067b89f",
        "c4a8d1f0ebab0fb73656027812457f2c8f948e39be13b1eeca4bbcb33742a1bb",
    ),
    artifacts=(
        (
            "System/.installed-files.manifest",
            "1264aba3b8f1cff516caeb277380c09be1973e99",
            "fdd28af603f7575efcfe358472a60d0513b08d2f0f7aecf8395f7a0da27ea8ca",
        ),
        (
            "core/update/journey-protocol-v1.json",
            "d707e5d251a38333bcd2e8c658f543eac5cd75bf",
            "a8a99cc5766f83e9ed4daaac2d3173175736805b486cd028da04ae98b2dc15c0",
        ),
        (
            "scripts/release_fleet.py",
            "4da97ce6837d24a4b837bc3fcc29a30236b71b49",
            "6f44f9a718a066e3964a7a502f8ef0f2fb193214ccc58874f0059bc5af033a19",
        ),
        (
            "scripts/release_fleet_executor.py",
            "b97af897a3be095463ea7c3627b1b46ed0d5931f",
            "e90690babcaba9648b14fbf9cc18b79ff3e98ed92b806aa89855b842baf72205",
        ),
        (
            "scripts/dex_update_bridge.py",
            "16a95863f5ece67c9b700f243451e6b3f18b6dfa",
            "0d40463658d3f760e0f5a24061e1ff642306d1604d3cef8c5d9f89c97f4b7d9b",
        ),
    ),
)


@dataclass(frozen=True)
class ExistingInputTuple:
    """Exact existing inputs that may be replaced in-memory for one child."""

    policy_blob: str
    policy_sha256: str
    transition_blob: str
    transition_sha256: str


_INPUT_A_STALE_BOOTSTRAP = ExistingInputTuple(
    "35fa3d86020fe7b22768c199379508ddb4cef992",
    "4d7d0b4940afd1e0b0891801f75db2dce925ea6893cde82176aa0abe5b4c1872",
    "f76bf2a54600dd4ee8553664c9b9f36c4111e489",
    "f7073cf418c2ea7504f2bf1030d84d5a85be1b90f42f14895959e8318ff34e4e",
)
_INPUT_B_V162_BOOTSTRAP = ExistingInputTuple(
    "b2dfd209e83ecfed1d1f7fcc90be4e3444f08b2e",
    "caf6c54e8172ecc3d8f92a13fb6a739dddb8e9965e24bfa5a6e29d08f412aa5d",
    "8cec307895b102363a85992f5f3f5a2c7b0d3730",
    "31f90404e5898913b14d61a470489ac307abfd6877e313d2d714e2204b3037f7",
)
_INPUT_B_V163_BOOTSTRAP = ExistingInputTuple(
    "b2dfd209e83ecfed1d1f7fcc90be4e3444f08b2e",
    "caf6c54e8172ecc3d8f92a13fb6a739dddb8e9965e24bfa5a6e29d08f412aa5d",
    "cffb865aafcda0d20e66082f9c5eab4323f7b664",
    "d4fe097c6be47b5ca6198fbca412959c9777da2e6cafb863235be73c71a376a9",
)
_INPUT_B_V163_UNTRACK = ExistingInputTuple(
    "b2dfd209e83ecfed1d1f7fcc90be4e3444f08b2e",
    "caf6c54e8172ecc3d8f92a13fb6a739dddb8e9965e24bfa5a6e29d08f412aa5d",
    "91069155a2b5d14409d927af8708556f424740bd",
    "afd7f6338561ecd3597f32552e594f14630028f9ced64755f6dc11249b43d7a4",
)


@dataclass(frozen=True)
class MissingMigratorPin:
    release: HistoricReleasePin
    inputs: ExistingInputTuple


@dataclass(frozen=True)
class HistoricMatchScore:
    """How closely a working tree matches one closed historic Dex product tree."""

    pin_commit: str
    pin_tag: str
    pin_version: str
    checked: int
    matched: int
    different: int
    missing: int

    @property
    def ratio(self) -> float:
        return 0.0 if self.checked == 0 else self.matched / self.checked

    def is_strong(self) -> bool:
        return self.matched >= _HISTORIC_MIN_MATCHED and self.ratio >= _HISTORIC_MIN_RATIO

    def format(self) -> str:
        percent = int(round(self.ratio * 100))
        return (
            f"{self.matched} of {self.checked} Dex-owned files match Dex "
            f"{self.pin_version} ({self.pin_tag}; {percent}%; "
            f"{self.different} customised, {self.missing} missing)"
        )


@dataclass(frozen=True)
class HistoricFileClass:
    """One Dex-owned file's relationship to the closest known historic release."""

    relative: str
    status: str


@dataclass(frozen=True)
class DeliveryHonourReport:
    """What the delivered-release plan will actually overwrite, delete, keep, or merge."""

    pin_version: str
    pin_tag: str
    deletes: tuple[str, ...]
    overwrites: tuple[str, ...]
    new_files: tuple[str, ...]
    kept_with_new: tuple[tuple[str, str], ...]
    kept_without_sidecar: tuple[str, ...]
    kept_not_deleted: tuple[str, ...]
    merged: tuple[str, ...]
    skipped_missing: tuple[str, ...]


@dataclass(frozen=True)
class LegacyTopologyAuthorization:
    """Exact release and input class proven before borrowing the migrator."""

    kind: str
    release: HistoricReleasePin | LegacyTopologyPin
    inputs: ExistingInputTuple | None
    package_state: str
    # Exact historic package.json digest, or None when the file still names
    # this Dex version but has local additions the update must preserve.
    package_digest: str | None = None
    match_score: HistoricMatchScore | None = None


def _historic_pin(
    tag: str,
    tag_object: str,
    commit: str,
    tree: str,
    version: str,
    package_blob: str,
    package_sha256: str,
) -> HistoricReleasePin:
    return HistoricReleasePin(tag, tag_object, "tag", commit, tree, version, package_blob, package_sha256)


MISSING_MIGRATOR_RELEASES = (
    MissingMigratorPin(
        _historic_pin(
            "dist/release/v1.61.0-03c33d3",
            "b278bc51278c5b141dd65883fec920c8cb92d17a",
            "03c33d3c956557d1077ae2606168732a2c05bfb0",
            "f4e950f8266bd770ff99ce59f4b0de02ae8f2e19",
            "1.61.0",
            "b5e268bfd8bfe62e3efbe5a141e8dbb020d73609",
            "20d095aedcad0a13bd6b25ea183afcd5d367c438adb082b1044c582fb5c2ebf9",
        ),
        _INPUT_A_STALE_BOOTSTRAP,
    ),
    MissingMigratorPin(
        _historic_pin(
            "dist/release/v1.61.0-a010533",
            "6ecc9ea45be51d6040466072eeedef9a26dda15f",
            "a010533278912f092e6920447846f2c7b3402abe",
            "3cd446661d70a9f2bc5f9fcd58083efbd2f4b436",
            "1.61.0",
            "b5e268bfd8bfe62e3efbe5a141e8dbb020d73609",
            "20d095aedcad0a13bd6b25ea183afcd5d367c438adb082b1044c582fb5c2ebf9",
        ),
        _INPUT_A_STALE_BOOTSTRAP,
    ),
    MissingMigratorPin(
        _historic_pin(
            "dist/release/v1.61.0-dc7d332",
            "113ea147d484da0c2eb3bd80e35fa934388b095e",
            "dc7d332bed63589982664eca493da925cd1da6ce",
            "75f5fd9ae7baa05ee775093661e258746a18b0fb",
            "1.61.0",
            "b5e268bfd8bfe62e3efbe5a141e8dbb020d73609",
            "20d095aedcad0a13bd6b25ea183afcd5d367c438adb082b1044c582fb5c2ebf9",
        ),
        _INPUT_A_STALE_BOOTSTRAP,
    ),
    MissingMigratorPin(
        _historic_pin(
            "dist/release/v1.62.0-5a4fc2a",
            "e031be627ae35606770cee498f1101f050e75ef6",
            "5a4fc2a5a00f8523c231d840cbe9b2decb9b101e",
            "d51076f79dfac62020f83fa9430defe2ca605201",
            "1.62.0",
            "eefff9e671693d8eba2a1bb97a4f146923542ddf",
            "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        ),
        _INPUT_A_STALE_BOOTSTRAP,
    ),
    MissingMigratorPin(
        _historic_pin(
            "dist/release/v1.62.0-6de410c",
            "5e954b3e10e52a48024b6030d3125d35d4699fb3",
            "6de410cce1b7bb80a4195940092bd5e82d7c32cf",
            "c0d5374d8e0494df461f012458b937fae797d007",
            "1.62.0",
            "eefff9e671693d8eba2a1bb97a4f146923542ddf",
            "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        ),
        _INPUT_A_STALE_BOOTSTRAP,
    ),
    MissingMigratorPin(
        _historic_pin(
            "dist/release/v1.62.0-ba4862f",
            "7157ae8defde2e8698e5b6900bf4c6d9394b16d3",
            "ba4862f55813d34ab7ec6970507dc40e3ef8027f",
            "235168077df9621db3fcddfb677633bdcc946723",
            "1.62.0",
            "eefff9e671693d8eba2a1bb97a4f146923542ddf",
            "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        ),
        _INPUT_A_STALE_BOOTSTRAP,
    ),
    MissingMigratorPin(
        _historic_pin(
            "dist/release/v1.62.0-cebe07b",
            "6b5f8f663c08613d5c8c49308bc1d08326e02a8f",
            "cebe07b23d6ceabf286ad31a24ce1aed23321c29",
            "4ec6aad8d9d162ccc489fbf7a9ff4b37f3e83b95",
            "1.62.0",
            "eefff9e671693d8eba2a1bb97a4f146923542ddf",
            "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        ),
        _INPUT_A_STALE_BOOTSTRAP,
    ),
    MissingMigratorPin(
        _historic_pin(
            "dist/release/v1.62.0-d1ff64c",
            "ff0cd2c781a9689e26b0ba207e408649bf02fff1",
            "d1ff64c7f8938cb81b548bc7238c4cc9dc398a64",
            "feba9f46177dd802b698d5acd60896282b1508ff",
            "1.62.0",
            "eefff9e671693d8eba2a1bb97a4f146923542ddf",
            "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        ),
        _INPUT_A_STALE_BOOTSTRAP,
    ),
    MissingMigratorPin(
        _historic_pin(
            "dist/release/v1.62.0-d5bd522",
            "2abdc01c6a78b1a69eb7484dae151f646c603adc",
            "d5bd522bccc3d17498d3c0c1e437ca0909c975a4",
            "3de9d2ec9884d4c97c471ecbf32236572fb8d496",
            "1.62.0",
            "eefff9e671693d8eba2a1bb97a4f146923542ddf",
            "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        ),
        _INPUT_B_V162_BOOTSTRAP,
    ),
    MissingMigratorPin(
        _historic_pin(
            "dist/release/v1.63.0-6167d6e",
            "041d65c0e5706b191eea172fbe59762f66cbf3c9",
            "6167d6ef82d1607ed65b7b795538eb4ccdb23cbe",
            "c3e961ac5cbef45d762962ecd50b4fafbdece958",
            "1.63.0",
            "036655ee0687f89a309b6ac18e763996e719695c",
            "c7d1e58bfcf635af6703dc519546b12ed7538a34ee298d493b3db373cb495c98",
        ),
        _INPUT_B_V163_UNTRACK,
    ),
    MissingMigratorPin(
        _historic_pin(
            "dist/release/v1.63.0-d1050f4",
            "d4a49d6be2e5bdccf6ceee3cc6f016524e4d02bc",
            "d1050f47598a1625205dc571313dc3d4d08cfcd3",
            "b18cee1e7f61d4873c0748bd48396d7aa9ccd985",
            "1.63.0",
            "036655ee0687f89a309b6ac18e763996e719695c",
            "c7d1e58bfcf635af6703dc519546b12ed7538a34ee298d493b3db373cb495c98",
        ),
        _INPUT_B_V163_BOOTSTRAP,
    ),
    MissingMigratorPin(
        V162_SELF_OMITTING_MANIFEST_RELEASE,
        _INPUT_A_STALE_BOOTSTRAP,
    ),
    MissingMigratorPin(
        _historic_pin(
            "v1.63.0",
            "eff2f060455f186fcd27f5e680825051baf037b7",
            "b5ee55366f3600b79748a9b56e063a9825172a45",
            "a418102a6d8254a14c81575d1d86aea7d28bd6f8",
            "1.63.0",
            "846e23a1dd09c7096784268b234fde7139915575",
            "2f13e9f4f765dbe18a68a6fbe4b58f211eccecd50deba60e45647fdef0b9f6cf",
        ),
        _INPUT_B_V163_BOOTSTRAP,
    ),
)


def historic_missing_migrator_pins() -> dict[str, dict[str, object]]:
    """Return the exact existing-input, missing-migrator failure cohort."""

    return {
        compatibility.release.tag: {
            "kind": "existing-inputs-missing-migrator",
            "role": "installed-source",
            "tag": compatibility.release.tag,
            "tag_object": compatibility.release.tag_object,
            "commit": compatibility.release.commit,
            "tree": compatibility.release.tree,
            "version": compatibility.release.version,
            "package_blob": compatibility.release.package_blob,
            "package_sha256": compatibility.release.package_sha256,
            "policy_blob": compatibility.inputs.policy_blob,
            "policy_sha256": compatibility.inputs.policy_sha256,
            "transition_blob": compatibility.inputs.transition_blob,
            "transition_sha256": compatibility.inputs.transition_sha256,
            "migrator_blob": None,
            "migrator_state": "absent",
            "overwrite_existing_inputs": False,
        }
        for compatibility in MISSING_MIGRATOR_RELEASES
    }


def historic_missing_migrator_for(evidence: Mapping[str, object]) -> str | None:
    """Authorize only one complete exact existing-input failure identity."""

    if not isinstance(evidence, Mapping):
        return None
    supplied = dict(evidence)
    for name, pin in historic_missing_migrator_pins().items():
        if supplied == pin:
            return name
    return None

_NATIVE_MIGRATOR_BLOB = "57da3fa834ed1f9069f0187dd19b3e3e6f5b5580"
_NATIVE_MIGRATOR_SHA256 = "7c825da3c2cb38c7327431f237c3bf95c08f9e47b907555afa37b85cda7ec19f"
_NATIVE_INSTALL_BLOB = "f1ce82fa657786a3b9cae0526a8a8757531f6f39"
NATIVE_MIGRATOR_TRANSPORT_RELEASES = (
    _historic_pin(
        "dist/release/v1.63.0-08ce719",
        "492b56c53dbe469dcac93c7d9a85081026f04132",
        "08ce719d595809808e202fa4a7a5fbc68c1b5257",
        "87467beec1c11e91ff1bc27223d310b32b9b4978",
        "1.63.0",
        "036655ee0687f89a309b6ac18e763996e719695c",
        "c7d1e58bfcf635af6703dc519546b12ed7538a34ee298d493b3db373cb495c98",
    ),
    _historic_pin(
        "dist/release/v1.63.0-2f006c9",
        "25e579ea946e8b493fcec0d2e49aec5cdb9c1141",
        "2f006c95adcb566ee6ce881ffb534628ade49d02",
        "cfe29096d001d08ba77a9a649c9999d40f250c6e",
        "1.63.0",
        "036655ee0687f89a309b6ac18e763996e719695c",
        "c7d1e58bfcf635af6703dc519546b12ed7538a34ee298d493b3db373cb495c98",
    ),
    _historic_pin(
        "dist/release/v1.63.0-9a0660f",
        "d5123c4438c97b5c0e630dddad049f66389d3bc7",
        "9a0660f785b4f6d0c15ab3a77b346bb522e80eb7",
        "d4bc25fed1798db4e362506b60627da4b4fa97ad",
        "1.63.0",
        "036655ee0687f89a309b6ac18e763996e719695c",
        "c7d1e58bfcf635af6703dc519546b12ed7538a34ee298d493b3db373cb495c98",
    ),
    _historic_pin(
        "dist/release/v1.63.0-9dc6e3d",
        "05553ca6f04a2b89a3efbbea9d4901c63b74ae1f",
        "9dc6e3dfafd75b23c40607171787bd028099f6d1",
        "582bef8eebf62d171c63354b5cf4c618f2ac5593",
        "1.63.0",
        "036655ee0687f89a309b6ac18e763996e719695c",
        "c7d1e58bfcf635af6703dc519546b12ed7538a34ee298d493b3db373cb495c98",
    ),
)


def historic_compatibility_pins() -> dict[str, dict[str, object]]:
    """Return the closed installed-source compatibility ledger."""

    pins: dict[str, dict[str, object]] = {}
    for release in _all_manifestless_semantic_releases():
        pins[release.tag] = {
            "kind": "manifestless-missing-migrator",
            "role": "installed-source",
            "tag": release.tag,
            "tag_object": release.tag_object if release.tag_object_type == "tag" else None,
            "commit": release.commit,
            "tree": release.tree,
            "package_blob": release.package_blob,
            "manifest_blob": None,
            "policy_blob": None,
            "transition_blob": None,
            "migrator_blob": None,
            "unexpected_nonregular_paths": (),
        }
        if release.commit in _SHIPPED_SYMLINK_COMMITS:
            pins[release.tag]["shipped_symlink"] = {
                "path": _LEGACY_SHIPPED_SYMLINK_RELATIVE.as_posix(),
                "blob": _LEGACY_SHIPPED_SYMLINK_BLOB,
                "target": _LEGACY_SHIPPED_SYMLINK_TARGET,
            }
    for retired_manifest, manifest_blob, manifest_sha256, manifest_path_count, omission_identities in (
        _v161_retired_manifest_releases()
    ):
        pins[retired_manifest.tag] = {
            "kind": "complete-manifest-retired-paths",
            "role": "installed-source",
            "tag": retired_manifest.tag,
            "tag_object": retired_manifest.tag_object,
            "commit": retired_manifest.commit,
            "tree": retired_manifest.tree,
            "version": retired_manifest.version,
            "package_blob": retired_manifest.package_blob,
            "package_sha256": retired_manifest.package_sha256,
            "manifest_blob": manifest_blob,
            "manifest_sha256": manifest_sha256,
            "manifest_path_count": manifest_path_count,
            "policy_blob": None,
            "transition_blob": None,
            "migrator_blob": None,
            "omission_identities": omission_identities,
            "unexpected_nonregular_paths": (),
        }
    self_omitting = V162_SELF_OMITTING_MANIFEST_RELEASE
    pins[self_omitting.tag] = {
        "kind": "self-omitting-manifest",
        "role": "installed-source",
        "tag": self_omitting.tag,
        "tag_object": self_omitting.tag_object,
        "commit": self_omitting.commit,
        "tree": self_omitting.tree,
        "version": self_omitting.version,
        "package_blob": self_omitting.package_blob,
        "package_sha256": self_omitting.package_sha256,
        "manifest_blob": _V162_SELF_OMITTING_MANIFEST_BLOB,
        "manifest_sha256": _V162_SELF_OMITTING_MANIFEST_SHA256,
        "manifest_path_count": _V162_SELF_OMITTING_MANIFEST_PATH_COUNT,
        "omitted_paths": ("System/.installed-files.manifest",),
        "policy_blob": None,
        "transition_blob": None,
        "migrator_blob": None,
        "unexpected_nonregular_paths": (),
    }
    pins[V175_DEFECTIVE_MANIFEST_RELEASE.tag] = {
        "kind": "incomplete-manifest",
        "role": "installed-source",
        "tag": V175_DEFECTIVE_MANIFEST_RELEASE.tag,
        "tag_object": None,
        "commit": V175_DEFECTIVE_MANIFEST_RELEASE.commit,
        "tree": V175_DEFECTIVE_MANIFEST_RELEASE.tree,
        "package_blob": V175_DEFECTIVE_MANIFEST_RELEASE.package_blob,
        "manifest_blob": "6d2105eb1e33bd007ef8b4e2e77b927508a150f7",
        "manifest_sha256": "6a065ef3bcce45ac8e42d8143a4eb9e3516ea633fd0cbe8c3d2aff10a137ec34",
        "manifest_path_count": 1201,
        "omitted_paths": tuple(_V175_DEFECTIVE_MANIFEST_OMISSIONS),
        "omitted_paths_sha256": "b476b6a35ac869339e93f6451f13f6a09c6622b7be6ba73ee6e82bc404cc567d",
        "policy_blob": "b2dfd209e83ecfed1d1f7fcc90be4e3444f08b2e",
        "transition_blob": "2a016eafa4f2712343c3eea206b5be22259e3362",
        "migrator_blob": "559a870762bd8feb68aac7b6a9f93ec2f99d1efd",
        "unexpected_nonregular_paths": (),
    }
    source = V181_UNBOUND_JOURNEY_SOURCE.release
    pins[source.tag] = {
        "kind": "semantic-no-catalog",
        "role": "installed-source",
        "tag": source.tag,
        "tag_object": None,
        "commit": source.commit,
        "tree": source.tree,
        "package_blob": source.package_blob,
        "catalog_blob": None,
        "manifest_blob": "1264aba3b8f1cff516caeb277380c09be1973e99",
        "manifest_sha256": "fdd28af603f7575efcfe358472a60d0513b08d2f0f7aecf8395f7a0da27ea8ca",
        "manifest_path_count": 1297,
        "policy_blob": "7d1f2b3ace56e12fce2ff01fafe6435cd1b59e59",
        "transition_blob": "4b7ad8ff59d95a5e0af7106cb40f3aafa699400c",
        "migrator_blob": "c73fe7e186abbcd8dc588fa5c94d6244bf156662",
        "unexpected_nonregular_paths": (),
    }
    for release in NATIVE_MIGRATOR_TRANSPORT_RELEASES:
        pins[release.tag] = {
            "kind": "native-migrator-file-transport",
            "role": "installed-source",
            "tag": release.tag,
            "tag_object": release.tag_object,
            "commit": release.commit,
            "tree": release.tree,
            "package_blob": release.package_blob,
            "policy_blob": _INPUT_B_V163_UNTRACK.policy_blob,
            "transition_blob": _INPUT_B_V163_UNTRACK.transition_blob,
            "migrator_blob": _NATIVE_MIGRATOR_BLOB,
            "install_blob": _NATIVE_INSTALL_BLOB,
            "unexpected_nonregular_paths": (),
        }
    return pins


def historic_compatibility_for(evidence: Mapping[str, object]) -> str | None:
    """Authorize only a complete exact installed-source ledger entry."""

    if not isinstance(evidence, Mapping):
        return None
    supplied = dict(evidence)
    for name, pin in historic_compatibility_pins().items():
        if supplied == pin:
            return name
    return None


# v1.20.1 predates the tracked-ignore transition that the topology migrator
# reads before it can even build a preview. This is the complete baseline-v1
# policy first shipped for those historical paths, pinned here by byte hash.
# The compatibility preload exposes it read-only to the verified migrator; it
# never installs these newer release files into the old combined vault.
_LEGACY_TRACKED_IGNORE_POLICY = b"""schema_version: 2
active_baseline_version: 1
baselines:
  - baseline_version: 1
    baseline_count: 27
    paths:
      - path: 00-Inbox/Daily_Plans/README.md
        classification: intentional-seed
      - path: 00-Inbox/Ideas/README.md
        classification: intentional-seed
      - path: 00-Inbox/Meetings/README.md
        classification: intentional-seed
      - path: 00-Inbox/README.md
        classification: intentional-seed
      - path: 01-Quarter_Goals/Quarter_Goals.md
        classification: intentional-seed
      - path: 02-Week_Priorities/Week_Priorities.md
        classification: intentional-seed
      - path: 03-Tasks/Tasks.md
        classification: intentional-seed
      - path: 04-Projects/README.md
        classification: intentional-seed
      - path: 05-Areas/Career/Evidence/README.md
        classification: intentional-seed
      - path: 05-Areas/Companies/README.md
        classification: intentional-seed
      - path: 05-Areas/People/External/README.md
        classification: intentional-seed
      - path: 05-Areas/People/Internal/README.md
        classification: intentional-seed
      - path: 05-Areas/People/README.md
        classification: intentional-seed
      - path: 05-Areas/README.md
        classification: intentional-seed
      - path: 07-Archives/Plans/README.md
        classification: intentional-seed
      - path: 07-Archives/Projects/README.md
        classification: intentional-seed
      - path: 07-Archives/README.md
        classification: intentional-seed
      - path: 07-Archives/Reviews/README.md
        classification: intentional-seed
      - path: System/Dex_Backlog.md
        classification: intentional-seed
      - path: System/Session_Learnings/README.md
        classification: intentional-seed
      - path: System/pillars.yaml
        classification: intentional-seed
      - path: System/usage_log.md
        classification: intentional-seed
      - path: System/user-profile.yaml
        classification: intentional-seed
      - path: System/Beta_Communications/2026-02-04_hardcoded_paths_fix.md
        classification: release-doc
      - path: System/Session_Learnings/2026-01-29.md
        classification: local-only-must-be-untracked
      - path: System/Session_Learnings/2026-01-30.md
        classification: local-only-must-be-untracked
      - path: System/integrations/slack.yaml
        classification: local-only-must-be-untracked
"""
_LEGACY_TRACKED_IGNORE_POLICY_SHA256 = "bf0af119939930fb4d3b466584a3e9392edb66bf61ec09675521c9a5969f3f50"


def _legacy_preload_bytes(
    authorization: LegacyTopologyAuthorization | None = None,
) -> bytes:
    """Build the closed preload for absent or exact defective legacy inputs."""

    policy = base64.b64encode(_LEGACY_TRACKED_IGNORE_POLICY).decode("ascii")
    replace_legacy_policy = authorization is not None and authorization.inputs == _INPUT_A_STALE_BOOTSTRAP
    if authorization is None:
        allowed_pins = MISSING_MIGRATOR_RELEASES
        expected_package_version = None
        expected_package_sha256 = None
        expected_package_state = None
    else:
        allowed_pins = tuple(
            pin
            for pin in MISSING_MIGRATOR_RELEASES
            if authorization.inputs is not None
            and pin.release == authorization.release
            and pin.inputs == authorization.inputs
        )
        if isinstance(authorization.release, HistoricReleasePin):
            expected_package_version = authorization.release.version
            expected_package_sha256 = authorization.package_digest
        else:
            expected_package_version = "1.20.1"
            expected_package_sha256 = (
                _LEGACY_V1201_PACKAGE_SHA256
                if authorization.package_state == "present"
                else None
            )
        expected_package_state = authorization.package_state
    allowed_existing = json.dumps(
        sorted(
            {
                (
                    pin.release.version,
                    pin.release.package_sha256,
                    pin.inputs.policy_sha256,
                    pin.inputs.transition_sha256,
                )
                for pin in allowed_pins
            }
        ),
        separators=(",", ":"),
    )
    return f"""'use strict';
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

if (process.env.GIT_ALLOW_PROTOCOL !== 'https') {{
  throw new Error('Dex update bridge refused an unsafe inherited Git protocol policy.');
}}
// The pinned topology migrator uses only the vault's existing local Git store.
// Replace, rather than widen, the bridge's HTTPS policy inside this one child.
process.env.GIT_ALLOW_PROTOCOL = 'file';

const root = fs.realpathSync(process.cwd());
const shippedLink = path.join(root, '{_LEGACY_SHIPPED_SYMLINK_RELATIVE.as_posix()}');
const shippedLinkParent = path.dirname(shippedLink);
const shippedLinkName = path.basename(shippedLink);
const shippedLinkTarget = '{_LEGACY_SHIPPED_SYMLINK_TARGET}';
const transitionPath = path.join(root, '{_PRESERVATION_TRANSITION_RELATIVE.as_posix()}');
const packagePath = path.join(root, 'package.json');
const inputs = new Map([
  [path.join(root, '{_TRACKED_IGNORE_POLICY_RELATIVE.as_posix()}'), Buffer.from('{policy}', 'base64')],
]);
const allowedExisting = new Set({allowed_existing}.map((values) => values.join(':')));
const expectedPackageVersion = {json.dumps(expected_package_version)};
const expectedPackageDigest = {json.dumps(expected_package_sha256)};
const expectedPackageState = {json.dumps(expected_package_state)};
const replaceLegacyPolicy = {json.dumps(replace_legacy_policy)};
const originalReadFileSync = fs.readFileSync.bind(fs);
const originalReaddirSync = fs.readdirSync.bind(fs);

function regularBytes(candidate, description) {{
  const state = fs.lstatSync(candidate);
  if (!state.isFile() || state.isSymbolicLink()) {{
    throw new Error(`Dex update bridge refused existing legacy compatibility input ${{candidate}} (${{description}} is unsafe).`);
  }}
  return originalReadFileSync(candidate);
}}

function digest(content) {{
  return crypto.createHash('sha256').update(content).digest('hex');
}}

function legacyTransition() {{
  const packageState = fs.lstatSync(packagePath);
  if (!packageState.isFile() || packageState.isSymbolicLink()) {{
    throw new Error(`Dex update bridge refused unsafe legacy package metadata ${{packagePath}}.`);
  }}
  const packageJson = JSON.parse(originalReadFileSync(packagePath, 'utf8'));
  if (
    !packageJson
    || typeof packageJson !== 'object'
    || Array.isArray(packageJson)
    || typeof packageJson.version !== 'string'
    || !/^[0-9]+\\.[0-9]+\\.[0-9]+$/.test(packageJson.version)
  ) {{
    throw new Error(`Dex update bridge refused invalid legacy package version ${{packagePath}}.`);
  }}
  if (
    (expectedPackageState && expectedPackageState !== 'present')
    || (expectedPackageVersion && packageJson.version !== expectedPackageVersion)
    || (expectedPackageDigest && digest(originalReadFileSync(packagePath)) !== expectedPackageDigest)
  ) {{
    throw new Error('Dex update bridge refused changed legacy package identity.');
  }}
  return Buffer.from(`${{JSON.stringify({{
    phase: 'bootstrap-v1',
    release_version: packageJson.version,
    schema_version: 1,
  }})}}\\n`, 'utf8');
}}

function optionalState(candidate) {{
  try {{ return fs.lstatSync(candidate); }} catch (error) {{
    if (error && error.code === 'ENOENT') return null;
    throw error;
  }}
}}

function compatibilityInputs() {{
  const policyPath = [...inputs.keys()][0];
  const suppliedPolicy = [...inputs.values()][0];
  const policyState = optionalState(policyPath);
  const transitionState = optionalState(transitionPath);
  if (!policyState && !transitionState) {{
    return {{policy: suppliedPolicy, transition: legacyTransition()}};
  }}
  if (!policyState || !transitionState) {{
    throw new Error('Dex update bridge refused existing legacy compatibility input: partial tuple.');
  }}
  const packageBytes = regularBytes(packagePath, 'package metadata');
  let packageJson;
  try {{ packageJson = JSON.parse(packageBytes.toString('utf8')); }} catch (error) {{
    throw new Error(`Dex update bridge refused invalid legacy package metadata ${{packagePath}}.`);
  }}
  if (!packageJson || typeof packageJson.version !== 'string') {{
    throw new Error(`Dex update bridge refused invalid legacy package version ${{packagePath}}.`);
  }}
  if (
    (expectedPackageState && expectedPackageState !== 'present')
    || (expectedPackageVersion && packageJson.version !== expectedPackageVersion)
    || (expectedPackageDigest && digest(packageBytes) !== expectedPackageDigest)
  ) {{
    throw new Error('Dex update bridge refused changed legacy package identity.');
  }}
  const policyBytes = regularBytes(policyPath, 'tracked-ignore policy');
  const transitionBytes = regularBytes(transitionPath, 'preservation transition');
  const tuple = [
    packageJson.version,
    digest(packageBytes),
    digest(policyBytes),
    digest(transitionBytes),
  ].join(':');
  if (!allowedExisting.has(tuple)) {{
    throw new Error('Dex update bridge refused an unknown legacy compatibility tuple.');
  }}
  let transitionJson;
  try {{ transitionJson = JSON.parse(transitionBytes.toString('utf8')); }} catch (error) {{
    throw new Error('Dex update bridge refused invalid legacy transition metadata.');
  }}
  if (
    !transitionJson
    || transitionJson.schema_version !== 1
    || !['bootstrap-v1', 'untrack-v1'].includes(transitionJson.phase)
    || typeof transitionJson.release_version !== 'string'
  ) {{
    throw new Error('Dex update bridge refused invalid legacy transition metadata.');
  }}
  const virtualTransition = transitionJson.release_version === packageJson.version
    ? transitionBytes
    : legacyTransition();
  return {{
    policy: replaceLegacyPolicy ? suppliedPolicy : policyBytes,
    transition: virtualTransition,
  }};
}}

let hideShippedLink = false;
let shippedLinkFound = false;
try {{
  const linkState = fs.lstatSync(shippedLink);
  shippedLinkFound = true;
  const resolvedTarget = fs.realpathSync(shippedLink);
  const expectedTarget = path.join(root, 'pi-extensions/dex');
  if (
    !linkState.isSymbolicLink()
    || fs.readlinkSync(shippedLink) !== shippedLinkTarget
    || resolvedTarget !== expectedTarget
    || !fs.lstatSync(expectedTarget).isDirectory()
  ) {{
    throw new Error(`Dex update bridge refused changed legacy release symlink ${{shippedLink}}.`);
  }}
  hideShippedLink = true;
}} catch (error) {{
  if (shippedLinkFound || !error || error.code !== 'ENOENT') throw error;
}}

fs.readFileSync = function dexLegacyCompatibilityRead(candidate, options) {{
  const supplied = Buffer.isBuffer(candidate) ? candidate.toString() : String(candidate);
  const absolute = path.resolve(supplied);
  const suppliedInput = inputs.has(absolute) || absolute === transitionPath;
  if (!suppliedInput) return originalReadFileSync(candidate, options);
  const suppliedInputs = compatibilityInputs();
  const content = absolute === transitionPath
    ? suppliedInputs.transition
    : suppliedInputs.policy;
  const encoding = typeof options === 'string' ? options : options && options.encoding;
  return encoding ? content.toString(encoding) : Buffer.from(content);
}};

fs.readdirSync = function dexLegacyCompatibilityDirectory(directory, options) {{
  const entries = originalReaddirSync(directory, options);
  if (
    hideShippedLink
    && path.resolve(String(directory)) === shippedLinkParent
    && options
    && typeof options === 'object'
    && options.withFileTypes === true
  ) {{
    return entries.filter((entry) => entry.name !== shippedLinkName);
  }}
  return entries;
}};
""".encode()


def _transport_preload_bytes() -> bytes:
    """Build a child-only protocol switch with no filesystem interception."""

    return b"""'use strict';
if (process.env.GIT_ALLOW_PROTOCOL !== 'https') {
  throw new Error('Dex update bridge refused an unsafe inherited Git protocol policy.');
}
process.env.GIT_ALLOW_PROTOCOL = 'file';
"""


class LifecycleService(Protocol):
    def build_and_preview_topology_migration(self, vault_root: str | Path) -> Mapping[str, Any]: ...
    def execute_approved_topology_migration(
        self, vault_root: str | Path, preview: Mapping[str, Any], approved_token: str
    ) -> Mapping[str, Any]: ...
    def build_and_preview_delivered_release(
        self, vault_root: str | Path, release: Mapping[str, Any]
    ) -> Mapping[str, Any]: ...
    def execute_approved_delivered_release(
        self, vault_root: str | Path, preview: Mapping[str, Any], approved_token: str
    ) -> Mapping[str, Any]: ...
    def build_and_preview_mcp_registration(self, vault_root: str | Path) -> Mapping[str, Any]: ...
    def execute_approved_mcp_registration(
        self, vault_root: str | Path, preview: Mapping[str, Any], approved_token: str
    ) -> Mapping[str, Any]: ...


def _optional_qmd_executable() -> Path | None:
    """Return a real optional qmd command without trusting arbitrary locations."""

    discovered = shutil.which("qmd")
    candidates = (
        Path(discovered) if discovered else None,
        Path.home() / ".bun" / "bin" / "qmd",
        Path.home() / ".local" / "bin" / "qmd",
        Path("/usr/local/bin/qmd"),
        Path("/opt/homebrew/bin/qmd"),
    )
    for candidate in candidates:
        if candidate is None:
            continue
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            continue
        if resolved.is_file() and os.access(resolved, os.X_OK):
            return resolved
    return None


def _trusted_executable(name: str) -> Path | None:
    """Find a system-installed executable without consulting caller PATH."""
    for directory in _TRUSTED_EXECUTABLE_DIRECTORIES:
        candidate = directory / name
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            continue
        if resolved.is_file() and os.access(resolved, os.X_OK):
            return resolved
    return None


def _trusted_git_binary() -> Path:
    git = _trusted_executable("git")
    if git is None:
        raise BridgeError("trusted system Git is required for the one-time Dex update bridge")
    return git


def _bridge_environment() -> dict[str, str]:
    """Return the small, non-interactive environment used by the bridge.

    The bridge fetches one public, pinned release; it must never inherit a
    caller's Git repository selection, configuration, credential helpers,
    Python import path, or executable lookup.  The foundation's Node migrator
    inherits this exact environment, so its Git children receive the same
    boundary.
    """
    executable_directories = [str(_trusted_git_binary().parent)]
    node = _trusted_executable("node")
    if node is not None:
        executable_directories.append(str(node.parent))
    executable_directories.extend(str(directory) for directory in _TRUSTED_EXECUTABLE_DIRECTORIES)
    return {
        "PATH": os.pathsep.join(dict.fromkeys(executable_directories)),
        "GCM_INTERACTIVE": "Never",
        "GIT_ALLOW_PROTOCOL": "https",
        "GIT_ASKPASS": "false",
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        # Removing the caller's locale leaves the C locale behind, and a Python
        # that inherits the C locale coerces it (PEP 538) by exporting LC_CTYPE
        # into its own environment -- the scrub would otherwise manufacture the
        # very difference the clean-runtime check then refuses.  Declining the
        # coercion keeps the child's environment exactly what was handed to it;
        # UTF-8 mode then fixes the text encoding without relying on a locale.
        "PYTHONCOERCECLOCALE": "0",
        "PYTHONUTF8": "1",
    }


def _run_git(
    directory: Path,
    *arguments: str,
    timeout_seconds: float = 90.0,
    input_bytes: bytes | None = None,
) -> str:
    """Run a non-interactive Git operation with hooks and non-HTTPS blocked."""
    completed = subprocess.run(
        [
            str(_trusted_git_binary()),
            "--no-replace-objects",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "credential.helper=",
            "-c",
            "core.attributesFile=/dev/null",
            "-c",
            "core.excludesFile=/dev/null",
            "-c",
            "fetch.fsckObjects=true",
            "-c",
            "transfer.fsckObjects=true",
            "-C",
            str(directory),
            *arguments,
        ],
        check=False,
        capture_output=True,
        input=input_bytes,
        env=_bridge_environment(),
        timeout=timeout_seconds,
    )
    if completed.returncode:
        detail = completed.stderr.decode("utf-8", "replace").strip()
        raise BridgeError(detail or "Git could not retrieve the pinned Dex release")
    try:
        return completed.stdout.decode("utf-8").strip()
    except UnicodeDecodeError as error:
        raise BridgeError("Git returned non-text release metadata") from error


def _git_blob_bytes(object_root: Path, object_id: str) -> bytes:
    """Return one Git blob without stripping; package.json diffs need the newline."""

    completed = subprocess.run(
        [
            str(_trusted_git_binary()),
            "--no-replace-objects",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "credential.helper=",
            "-c",
            "core.attributesFile=/dev/null",
            "-c",
            "core.excludesFile=/dev/null",
            "-C",
            str(object_root),
            "cat-file",
            "blob",
            object_id,
        ],
        check=False,
        capture_output=True,
        env=_bridge_environment(),
        timeout=90.0,
    )
    if completed.returncode:
        raise BridgeError("Git could not read a historic Dex product file")
    return completed.stdout


def _fetch_public_foundation_tag(repository: Path, pin: ReleasePin) -> None:
    """Fetch one immutable tag with one bounded retry for closed network failures."""

    arguments = (
        "fetch",
        "--quiet",
        "--no-tags",
        "--no-write-fetch-head",
        "--no-recurse-submodules",
        OFFICIAL_REMOTE,
        f"refs/tags/{pin.tag}:refs/tags/{pin.tag}",
    )
    deadline = time.monotonic() + _PUBLIC_FOUNDATION_FETCH_TOTAL_SECONDS
    for attempt in range(1, _PUBLIC_FOUNDATION_FETCH_ATTEMPTS + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise BridgeError("public foundation fetch exceeded its fixed deadline")
        try:
            _run_git(repository, *arguments, timeout_seconds=remaining)
            return
        except subprocess.TimeoutExpired as error:
            raise BridgeError("public foundation fetch exceeded its fixed deadline") from error
        except BridgeError as error:
            transient = any(
                marker in str(error).lower()
                for marker in _PUBLIC_FOUNDATION_FETCH_TRANSIENT_MARKERS
            )
            if not transient or attempt == _PUBLIC_FOUNDATION_FETCH_ATTEMPTS:
                raise
            remaining = deadline - time.monotonic()
            if remaining <= _PUBLIC_FOUNDATION_FETCH_RETRY_DELAY_SECONDS:
                raise
            time.sleep(_PUBLIC_FOUNDATION_FETCH_RETRY_DELAY_SECONDS)
    raise BridgeError("public foundation fetch exhausted its bounded attempts")


def _assert_equal(actual: str, expected: str, description: str) -> None:
    if actual != expected:
        raise BridgeError(f"pinned foundation {description} did not match")


def _verify_pin(repository: Path, pin: ReleasePin) -> None:
    _assert_equal(
        _run_git(repository, "rev-parse", "--verify", f"refs/tags/{pin.tag}"), pin.tag_object, "annotated tag"
    )
    _assert_equal(_run_git(repository, "rev-parse", "--verify", f"{pin.tag}^{{commit}}"), pin.commit, "commit")
    _assert_equal(_run_git(repository, "rev-parse", "--verify", f"{pin.tag}^{{tree}}"), pin.tree, "tree")


def _regular_sha256(path: Path) -> str | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _matches_historic_release(vault_root: Path, pin: HistoricReleasePin) -> bool:
    """Prove an exact historic base plus its unchanged working package."""

    root = Path(vault_root)
    try:
        tag_object = _run_git(
            root,
            "for-each-ref",
            "--format=%(objectname)",
            f"refs/tags/{pin.tag}",
        )
        if tag_object:
            if (
                tag_object != pin.tag_object
                or _run_git(root, "cat-file", "-t", pin.tag_object)
                != pin.tag_object_type
            ):
                return False
            identity = pin.tag
        else:
            # Historic installations can retain the exact pinned commit while
            # their own old label is pruned. A present but different label is
            # refused above; without one, the closed commit is the identity.
            if _run_git(root, "cat-file", "-t", pin.commit) != "commit":
                return False
            identity = pin.commit
        if (
            _run_git(root, "rev-parse", "--verify", f"{identity}^{{commit}}")
            != pin.commit
            or _run_git(root, "rev-parse", "--verify", f"{identity}^{{tree}}")
            != pin.tree
            or _run_git(
                root,
                "rev-parse",
                "--verify",
                f"{pin.commit}:{_PACKAGE_RELATIVE.as_posix()}",
            )
            != pin.package_blob
            or _regular_sha256(root / _PACKAGE_RELATIVE) != pin.package_sha256
        ):
            return False
        head = _run_git(root, "rev-parse", "--verify", "HEAD^{commit}")
        if _HEX.fullmatch(head) is None:
            return False
        _run_git(root, "merge-base", "--is-ancestor", pin.commit, head)
    except BridgeError:
        return False
    return True


def _matches_historic_package_origin(vault_root: Path, pin: HistoricReleasePin) -> bool:
    """Prove a pre-v1.20.1 origin without consulting a later-deleted tag.

    Public semantic tags in this era were cleaned from GitHub. A vault can
    still report the same package.json identity while its local tag, if any,
    points at a later commit that kept those bytes. Matching therefore uses
    the closed commit, tree, package blob, working digest, and ancestry —
    never a tag name, and never a version range.
    """

    root = Path(vault_root)
    try:
        if _run_git(root, "cat-file", "-t", pin.commit) != "commit":
            return False
        if (
            _run_git(root, "rev-parse", "--verify", f"{pin.commit}^{{tree}}")
            != pin.tree
            or _run_git(
                root,
                "rev-parse",
                "--verify",
                f"{pin.commit}:{_PACKAGE_RELATIVE.as_posix()}",
            )
            != pin.package_blob
            or _regular_sha256(root / _PACKAGE_RELATIVE) != pin.package_sha256
        ):
            return False
        head = _run_git(root, "rev-parse", "--verify", "HEAD^{commit}")
        if _HEX.fullmatch(head) is None:
            return False
        _run_git(root, "merge-base", "--is-ancestor", pin.commit, head)
    except BridgeError:
        return False
    return True


def _bridge_checkout_root() -> Path | None:
    """Return the Dex checkout that contains this script, when it is a Git repo.

    A downloaded rescue file lives in a temp folder named anything except
    ``scripts``. Only treat the parent as Dex when this file is the in-repo
    ``scripts/dex_update_bridge.py`` and that Git store actually contains the
    pinned foundation release, so a planted ``/tmp/scripts`` plus an empty
    ``/tmp/.git`` cannot be used as a Git object store. The topology converter
    Node runs is still never taken from this working tree — see
    ``_patch_foundation_migrator``.
    """

    script = Path(__file__).resolve()
    if script.name != "dex_update_bridge.py" or script.parent.name != "scripts":
        return None
    root = script.parent.parent
    git_directory = root / ".git"
    if git_directory.is_symlink():
        return None
    if not (git_directory.is_dir() or git_directory.is_file()):
        return None
    try:
        if _run_git(root, "cat-file", "-t", FOUNDATION.commit) != "commit":
            return None
        if (
            _run_git(root, "rev-parse", "--verify", f"{FOUNDATION.commit}^{{tree}}")
            != FOUNDATION.tree
        ):
            return None
    except BridgeError:
        return None
    return root


def _git_dir_has_pin(object_root: Path, pin: HistoricReleasePin) -> bool:
    try:
        if _run_git(object_root, "cat-file", "-t", pin.commit) != "commit":
            return False
        return _run_git(object_root, "rev-parse", "--verify", f"{pin.commit}^{{tree}}") == pin.tree
    except BridgeError:
        return False


def _historic_fetch_git_dir() -> Path:
    """Return the process-local store used to prove downloaded-copy trees."""

    global _historic_fetch_store
    if _historic_fetch_store is None:
        parent = Path(tempfile.mkdtemp(prefix="dex-bridge-historic-"))
        store = parent / "objects.git"
        _run_git(parent, "init", "--bare", "--quiet", str(store))
        _historic_fetch_store = store
    return _historic_fetch_store


def _fetch_historic_pin(pin: HistoricReleasePin) -> Path:
    """Fetch one closed historic commit into the isolated object store."""

    store = _historic_fetch_git_dir()
    if _git_dir_has_pin(store, pin):
        return store
    _run_git(
        store,
        "fetch",
        "--quiet",
        "--no-tags",
        "--no-write-fetch-head",
        "--no-recurse-submodules",
        OFFICIAL_REMOTE,
        f"{pin.commit}:refs/dex/historic/{pin.commit}",
    )
    if not _git_dir_has_pin(store, pin):
        raise BridgeError("historic Dex product tree could not be proved after fetch")
    return store


def _historic_object_root(vault_root: Path, pin: HistoricReleasePin) -> Path | None:
    """Return a Git directory that contains this pin's closed tree.

    Prefers the vault, then the checkout that shipped this script (tests and
    developer machines). A downloaded notes folder has neither, so the closed
    commit is fetched from Dex's public history into an isolated store.
    """

    saw_commit = False
    for candidate in (Path(vault_root), _bridge_checkout_root()):
        if candidate is None:
            continue
        if _git_dir_has_pin(candidate, pin):
            return candidate
        try:
            if _run_git(candidate, "cat-file", "-t", pin.commit) == "commit":
                saw_commit = True
        except BridgeError:
            continue
    # The commit exists locally with a different tree: that is a different
    # identity, not a downloaded copy that still needs fetching.
    if saw_commit:
        return None
    try:
        return _fetch_historic_pin(pin)
    except BridgeError:
        return None


def _package_identity(vault_root: Path, pin: HistoricReleasePin) -> str | None:
    """Classify package.json as exact, customised, or not this Dex version."""

    path = Path(vault_root) / _PACKAGE_RELATIVE
    if path.is_symlink() or not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("name") != _PACKAGE_NAME:
        return None
    if payload.get("version") != pin.version:
        return None
    digest = _regular_sha256(path)
    if digest == pin.package_sha256:
        return "exact"
    return "customized"


def _historic_release_paths(vault_root: Path, pin: HistoricReleasePin) -> tuple[str, ...]:
    """Return every path in one closed historic Dex tree."""

    object_root = _historic_object_root(Path(vault_root), pin)
    if object_root is None:
        return ()
    try:
        raw = _run_git(
            object_root,
            "ls-tree",
            "-r",
            "-z",
            "--name-only",
            "--full-tree",
            pin.commit,
        )
    except BridgeError:
        return ()
    return tuple(item for item in raw.split("\0") if item)


_historic_blob_maps: dict[str, dict[str, str]] = {}


def _historic_blob_map(vault_root: Path, pin: HistoricReleasePin) -> dict[str, str]:
    """Map every path in one closed historic Dex tree to its blob id."""

    cached = _historic_blob_maps.get(pin.commit)
    if cached is not None:
        return cached
    object_root = _historic_object_root(Path(vault_root), pin)
    if object_root is None:
        return {}
    try:
        raw = _run_git(
            object_root,
            "ls-tree",
            "-r",
            "-z",
            "--full-tree",
            pin.commit,
        )
    except BridgeError:
        return {}
    mapping: dict[str, str] = {}
    for record in raw.split("\0"):
        if not record:
            continue
        try:
            metadata, relative = record.split("\t", 1)
            raw_mode, object_type, object_id = metadata.split(" ")
        except ValueError:
            continue
        if object_type != "blob" or raw_mode not in {"100644", "100755"}:
            continue
        mapping[relative] = object_id
    _historic_blob_maps[pin.commit] = mapping
    return mapping


def _closest_historic_release(vault_root: Path) -> HistoricReleasePin | None:
    """Identify the closest known Dex even after a completed split.

    Topology authorization returns None when the split migrator is still on
    disk. Delivery still needs the official historic tree so customised files
    are compared against what Dex actually shipped, not against the converted
    notes-folder history.
    """

    authorization = _legacy_topology_authorization(vault_root)
    if (
        authorization is not None
        and isinstance(authorization.release, HistoricReleasePin)
        and authorization.release.commit in _PRE_V1201_MANIFESTLESS_BY_COMMIT
    ):
        return authorization.release
    return _historic_release_from_working_tree(vault_root)


def _historic_release_from_working_tree(vault_root: Path) -> HistoricReleasePin | None:
    """Score package.json and Dex-owned files without requiring the migrator to be absent."""

    root = Path(vault_root)
    package = root / _PACKAGE_RELATIVE
    if package.is_symlink() or not package.is_file():
        return None
    best_score: HistoricMatchScore | None = None
    named: HistoricReleasePin | None = None
    for release in reversed(PRE_V1201_MANIFESTLESS_RELEASES):
        identity = _package_identity(root, release)
        if identity is None:
            continue
        if named is None:
            named = release
        if identity == "exact":
            score = _score_historic_core_files(root, release)
            if score is None or (
                score.missing == 0
                and score.different == 0
                and score.matched == score.checked
            ):
                return release
        score = _score_historic_core_files(root, release)
        if score is None:
            continue
        if score.missing == 0 and score.different == 0 and score.matched == score.checked:
            return release
        if score.is_strong() and (
            best_score is None
            or (score.matched, score.ratio, score.checked)
            > (best_score.matched, best_score.ratio, best_score.checked)
        ):
            best_score = score
    if best_score is not None:
        return _PRE_V1201_MANIFESTLESS_BY_COMMIT[best_score.pin_commit]
    return named


def _historic_core_blobs(object_root: Path, pin: HistoricReleasePin) -> tuple[tuple[str, str], ...]:
    raw = _run_git(
        object_root,
        "ls-tree",
        "-r",
        "-z",
        "--full-tree",
        pin.commit,
        "--",
        *_HISTORIC_CORE_PREFIXES,
    )
    entries: list[tuple[str, str]] = []
    for record in raw.split("\0"):
        if not record:
            continue
        try:
            metadata, relative = record.split("\t", 1)
            raw_mode, object_type, object_id = metadata.split(" ")
        except ValueError:
            raise BridgeError("historic product tree contains a malformed entry")
        if object_type != "blob" or raw_mode not in {"100644", "100755"}:
            continue
        if relative == _PACKAGE_RELATIVE.as_posix():
            continue
        entries.append((relative, object_id))
    return tuple(entries)


def _working_blob_id(vault_root: Path, relative: str) -> str | None:
    """Hash one notes-folder file as it sits on disk. Never run a clean filter.

    Closest-release scoring runs this before APPLY. Git would otherwise honour
    this folder's ``.gitattributes`` and ``filter.*.clean`` rules, which is the
    same command-execution surface Dex's checkup already closes with
    ``hash-object --no-filters``.
    """

    path = Path(vault_root) / relative
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return _run_git(
            Path(vault_root),
            "hash-object",
            "--no-filters",
            "--",
            relative,
        )
    except BridgeError:
        return None


def _score_historic_core_files(
    vault_root: Path, pin: HistoricReleasePin
) -> HistoricMatchScore | None:
    """Count how many Dex-owned files still match one closed historic tree."""

    root = Path(vault_root)
    if _package_identity(root, pin) is None:
        return None
    object_root = _historic_object_root(root, pin)
    if object_root is None:
        return None
    try:
        blobs = _historic_core_blobs(object_root, pin)
    except BridgeError:
        return None
    if not blobs:
        return None
    matched = 0
    different = 0
    missing = 0
    for relative, object_id in blobs:
        working = _working_blob_id(root, relative)
        if working is None:
            missing += 1
        elif working == object_id:
            matched += 1
        else:
            different += 1
    return HistoricMatchScore(
        pin.commit,
        pin.tag,
        pin.version,
        len(blobs),
        matched,
        different,
        missing,
    )


def _matches_historic_core_files(vault_root: Path, pin: HistoricReleasePin) -> bool:
    """Prove a downloaded copy by Dex-owned core files, not Git ancestry."""

    score = _score_historic_core_files(vault_root, pin)
    return (
        score is not None
        and score.missing == 0
        and score.different == 0
        and score.matched == score.checked
    )


def _historic_path_blob_id(
    object_root: Path, pin: HistoricReleasePin, relative: str
) -> str | None:
    try:
        raw = _run_git(
            object_root,
            "ls-tree",
            "-r",
            "--full-tree",
            pin.commit,
            "--",
            relative,
        )
    except BridgeError:
        return None
    for line in raw.splitlines():
        try:
            metadata, path = line.split("\t", 1)
            _raw_mode, object_type, object_id = metadata.split(" ")
        except ValueError:
            continue
        if path == relative and object_type == "blob":
            return object_id
    return None


def _classify_historic_files(
    vault_root: Path, pin: HistoricReleasePin
) -> tuple[HistoricFileClass, ...]:
    """Group Dex-owned files as untouched, customised, missing, or merge."""

    root = Path(vault_root)
    object_root = _historic_object_root(root, pin)
    if object_root is None:
        return ()
    try:
        blobs = _historic_core_blobs(object_root, pin)
    except BridgeError:
        return ()
    classes: list[HistoricFileClass] = []
    seen: set[str] = set()
    for relative, object_id in blobs:
        seen.add(relative)
        working = _working_blob_id(root, relative)
        if working is None:
            classes.append(HistoricFileClass(relative, "missing"))
        elif working == object_id:
            classes.append(HistoricFileClass(relative, "untouched"))
        elif relative in _SETTINGS_MERGE_RELATIVES:
            classes.append(HistoricFileClass(relative, "merge"))
        else:
            classes.append(HistoricFileClass(relative, "customised"))
    for relative in sorted(_SETTINGS_MERGE_RELATIVES):
        if relative in seen:
            continue
        path = root / relative
        historic_id = _historic_path_blob_id(object_root, pin, relative)
        if path.is_symlink():
            continue
        if not path.is_file():
            if historic_id is not None:
                classes.append(HistoricFileClass(relative, "missing"))
            continue
        working = _working_blob_id(root, relative)
        if historic_id is not None and working == historic_id:
            classes.append(HistoricFileClass(relative, "untouched"))
        else:
            classes.append(HistoricFileClass(relative, "merge"))
    return tuple(classes)


def _merge_json_value(historic: object, user: object, foundation: object) -> object:
    """Keep user additions on top of the new Dex product value."""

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


def _merge_json_document(
    foundation: bytes, user: bytes, historic: bytes, *, label: str
) -> bytes:
    """Foundation JSON object plus keys the user added to the historic file."""

    try:
        foundation_payload = json.loads(foundation.decode("utf-8"))
        user_payload = json.loads(user.decode("utf-8"))
        historic_payload = json.loads(historic.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{label} is not JSON") from error
    if not all(
        isinstance(payload, dict)
        for payload in (foundation_payload, user_payload, historic_payload)
    ):
        raise ValueError(f"{label} is not an object")
    merged = _merge_json_objects(historic_payload, user_payload, foundation_payload)
    return (json.dumps(merged, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _merge_package_json(foundation: bytes, user: bytes, historic: bytes) -> bytes:
    """Dex owns its keys; retain extra user keys and object entries."""

    del historic
    release = json.loads(foundation)
    existing = json.loads(user)
    if not isinstance(release, dict) or not isinstance(existing, dict):
        raise ValueError("package.json is not an object")
    extra = False
    for key, value in existing.items():
        if key not in release:
            release[key] = value
            extra = True
        elif isinstance(value, dict) and isinstance(release[key], dict):
            nested = {
                name: extra_value
                for name, extra_value in value.items()
                if name not in release[key]
            }
            if nested:
                release[key].update(nested)
                extra = True
    if not extra:
        return foundation
    return (json.dumps(release, indent=2) + "\n").encode("utf-8")


def _historic_package_bytes(vault_root: Path, pin: HistoricReleasePin) -> bytes | None:
    object_root = _historic_object_root(Path(vault_root), pin)
    if object_root is None:
        return None
    try:
        return _git_blob_bytes(object_root, pin.package_blob)
    except BridgeError:
        return None


def _package_json_diff(vault_root: Path, pin: HistoricReleasePin) -> str | None:
    historic = _historic_package_bytes(vault_root, pin)
    path = Path(vault_root) / _PACKAGE_RELATIVE
    if historic is None or path.is_symlink() or not path.is_file():
        return None
    try:
        current = path.read_text(encoding="utf-8")
        historic_text = historic.decode("utf-8")
    except (OSError, UnicodeError):
        return None
    if current == historic_text:
        return None
    return "".join(
        difflib.unified_diff(
            historic_text.splitlines(keepends=True),
            current.splitlines(keepends=True),
            fromfile="Dex " + pin.version + " package.json",
            tofile="your package.json",
        )
    )


def _historic_bytes_for_relative(
    vault_root: Path, pin: HistoricReleasePin, relative: str
) -> bytes | None:
    object_root = _historic_object_root(Path(vault_root), pin)
    if object_root is None:
        return None
    blob_id = pin.package_blob if relative == _PACKAGE_RELATIVE.as_posix() else _historic_path_blob_id(
        object_root, pin, relative
    )
    if blob_id is None:
        return None
    try:
        return _git_blob_bytes(object_root, blob_id)
    except BridgeError:
        return None


def _emit_file_group(
    title: str,
    relatives: tuple[str, ...],
    output_fn: Callable[[str], None],
) -> None:
    output_fn(title)
    if not relatives:
        output_fn("  none")
        return
    for relative in relatives:
        output_fn(f"  {relative}")


def _emit_customisation_register(
    vault_root: Path,
    authorization: LegacyTopologyAuthorization | None,
    output_fn: Callable[[str], None],
    *,
    write_paths: tuple[str, ...] | None = None,
    honour_report: DeliveryHonourReport | None = None,
) -> None:
    """Show the closest-release score and what happens to each Dex-owned file."""

    pin: HistoricReleasePin | None = None
    if authorization is not None and isinstance(authorization.release, HistoricReleasePin):
        pin = authorization.release
        score = authorization.match_score or _score_historic_core_files(vault_root, pin)
        if score is not None:
            output_fn("Closest known Dex: " + score.format() + ".")
    elif honour_report is not None:
        output_fn(
            "Closest known Dex: "
            + honour_report.pin_version
            + " ("
            + honour_report.pin_tag
            + ")."
        )
    if honour_report is not None:
        if (
            pin is not None
            and authorization is not None
            and authorization.package_digest is None
        ):
            diff = _package_json_diff(vault_root, pin)
            if diff:
                output_fn(
                    "Your package.json still names Dex "
                    + pin.version
                    + " but has local additions. Those additions stay. "
                    "The difference from the Dex "
                    + pin.version
                    + " file is:"
                )
                output_fn(diff)
        return
    if pin is None:
        return
    classes = _classify_historic_files(vault_root, pin)
    by_status: dict[str, list[str]] = {
        "untouched": [],
        "customised": [],
        "merge": [],
        "missing": [],
    }
    for item in classes:
        by_status.setdefault(item.status, []).append(item.relative)
    historic_paths = {item.relative for item in classes}
    new_paths = ()
    if write_paths is not None:
        new_paths = tuple(
            relative
            for relative in write_paths
            if relative not in historic_paths
            and relative not in by_status["customised"]
            and relative not in by_status["merge"]
            and relative not in by_status["missing"]
        )
    _emit_file_group(
        "Files that will update to the new Dex (unchanged from the closest known copy):",
        tuple(by_status["untouched"]),
        output_fn,
    )
    _emit_file_group(
        "Files you customised — Dex will keep your version and will not overwrite them:",
        tuple(by_status["customised"]),
        output_fn,
    )
    _emit_file_group(
        "Settings files Dex will merge so your additions survive:",
        tuple(by_status["merge"]),
        output_fn,
    )
    _emit_file_group(
        "Dex files that are missing here — they will not be recreated:",
        tuple(by_status["missing"]),
        output_fn,
    )
    if write_paths is not None:
        _emit_file_group(
            "New Dex files this update adds:",
            new_paths,
            output_fn,
        )
    if authorization.package_digest is None:
        diff = _package_json_diff(vault_root, pin)
        if diff:
            output_fn(
                "Your package.json still names Dex "
                + pin.version
                + " but has local additions. Those additions stay. "
                "The difference from the Dex "
                + pin.version
                + " file is:"
            )
            output_fn(diff)


def _emit_package_customization(
    vault_root: Path,
    authorization: LegacyTopologyAuthorization | None,
    output_fn: Callable[[str], None],
) -> None:
    """Show a customised package.json in the preview without changing it yet."""

    _emit_customisation_register(vault_root, authorization, output_fn)


def _authorization_for_release(
    release: HistoricReleasePin,
    *,
    identity: str,
    match_score: HistoricMatchScore | None = None,
) -> LegacyTopologyAuthorization:
    return LegacyTopologyAuthorization(
        "absent-inputs",
        release,
        None,
        "present",
        release.package_sha256 if identity == "exact" else None,
        match_score,
    )


_MIGRATOR_WALK_NEEDLE = """function walkVaultEntries(root, contract = portableContract()) {
  const files = [];
  const symlinks = [];
  const embeddedRepositories = [];
  function visit(directory, relativeDirectory) {
    if (relativeDirectory && exists(path.join(directory, '.git'))) {
      embeddedRepositories.push(relativeDirectory);
      return;
    }
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const relative = relativeDirectory ? `${relativeDirectory}/${entry.name}` : entry.name;
      if (
        entry.isDirectory()
        && (
          (!relativeDirectory && ['.git', '.dex'].includes(entry.name))
          || ['node_modules', '.venv'].includes(entry.name)
          || relative === 'System/backups'
          || resolveOrNull(contract, relative)?.ownership === 'runtime'
        )
      ) continue;
      const absolute = path.join(directory, entry.name);
      if (entry.isSymbolicLink()) {
        symlinks.push(relative);
        continue;
      }
      if (entry.isDirectory()) visit(absolute, relative);
      else if (entry.isFile()) files.push(relative);
    }
  }
  visit(root, '');
  return {
    files: files.sort(),
    symlinks: symlinks.sort(),
    embeddedRepositories: embeddedRepositories.sort(),
  };
}"""
_MIGRATOR_WALK_PATCH = """function shouldSkipWalk(relative, entryName, relativeDirectory, contract) {
  if (!relativeDirectory && ['.git', '.dex'].includes(entryName)) return true;
  if (['node_modules', '.venv', 'venv', '.virtualenv'].includes(entryName)) return true;
  if (relative === 'System/backups' || relative === '.tmp' || relative === '.claude/worktrees') return true;
  if (resolveOrNull(contract, relative)?.ownership === 'runtime') return true;
  return false;
}

function loadPathListFromEnv(name) {
  const fromFile = process.env[name];
  if (!fromFile) return null;
  if (!exists(fromFile) || fs.lstatSync(fromFile).isSymbolicLink()) return null;
  const payload = JSON.parse(fs.readFileSync(fromFile, 'utf8'));
  if (!Array.isArray(payload)) return null;
  return [...new Set(payload.map((value) => String(value)))].sort();
}

function releaseOwnedPathSet(root, releaseRef = null) {
  const fromEnv = loadPathListFromEnv('DEX_RELEASE_PATHS_FILE');
  if (fromEnv) return new Set(fromEnv);
  const gitDirectory = path.join(root, '.git');
  const refs = [];
  if (releaseRef) refs.push(releaseRef);
  try {
    refs.push(findReleaseRef(root, gitDirectory).ref);
  } catch {
    // The vault may not have official Dex history; env or contract fallback applies.
  }
  for (const ref of refs) {
    const listed = gitDir(
      root,
      gitDirectory,
      ['ls-tree', '-r', '--name-only', '-z', ref],
      { encoding: null, allowFailure: true },
    );
    if (listed.status === 0) {
      return new Set(listed.stdout.toString('utf8').split('\\0').filter(Boolean));
    }
  }
  return null;
}

function walkVaultEntries(root, contract = portableContract()) {
  const files = [];
  const symlinks = [];
  const embeddedRepositories = [];
  const skippedTrees = [];
  function visit(directory, relativeDirectory) {
    if (relativeDirectory && exists(path.join(directory, '.git'))) {
      embeddedRepositories.push(relativeDirectory);
      return;
    }
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const relative = relativeDirectory ? `${relativeDirectory}/${entry.name}` : entry.name;
      if (entry.isDirectory() && shouldSkipWalk(relative, entry.name, relativeDirectory, contract)) {
        if (relative === 'System/backups' || relative === '.tmp' || relative === '.claude/worktrees' || ['node_modules', '.venv', 'venv', '.virtualenv'].includes(entry.name)) {
          skippedTrees.push(relative);
        }
        continue;
      }
      const absolute = path.join(directory, entry.name);
      if (entry.isSymbolicLink()) {
        if (shouldSkipWalk(relative, entry.name, relativeDirectory, contract)) {
          skippedTrees.push(relative);
          continue;
        }
        symlinks.push(relative);
        continue;
      }
      if (entry.isDirectory()) visit(absolute, relative);
      else if (entry.isFile()) files.push(relative);
    }
  }
  visit(root, '');
  return {
    files: files.sort(),
    symlinks: symlinks.sort(),
    embeddedRepositories: embeddedRepositories.sort(),
    skippedTrees: [...new Set(skippedTrees)].sort(),
  };
}"""
_MIGRATOR_REFUSE_NEEDLE = """  if (state.analysis.symlinkPaths.length > 0) {
    throw new Error(
      `P2 refused symlinked vault entries: ${state.analysis.symlinkPaths.join(', ')}. `
      + 'Move or delete these symlinked entries, knowing that the targets are not touched, then run the migrator again; nothing has been changed by this refusal.',
    );
  }"""
_MIGRATOR_REFUSE_PATCH = """  if ((state.analysis.symlinkPaths || []).length > 0) {
    console.log(
      `P2 kept ${state.analysis.symlinkPaths.length} shortcut${state.analysis.symlinkPaths.length === 1 ? '' : 's'} in place and will not follow or write through them.`,
    );
  }"""
_MIGRATOR_SKIP_REASON_NEEDLE = (
    "    reason: 'symlink refused; migration will not follow it',"
)
_MIGRATOR_SKIP_REASON_PATCH = (
    "    reason: 'symlink kept; Dex will not follow or write through it',"
)
_MIGRATOR_BRAIN_NEEDLE = """    } else if (resolution.ownership === 'brain') {
      brainFiles.push(relative);"""
_MIGRATOR_BRAIN_PATCH = """    } else if (resolution.ownership === 'brain' && owned && !owned.has(relative)) {
      vaultFiles.push(relative);
      unclassifiedVaultFiles.push(relative);
    } else if (resolution.ownership === 'brain') {
      brainFiles.push(relative);"""
_MIGRATOR_PLAN_NEEDLE = """function analyzeMigrationPlan(root) {
  const contract = portableContract();
  const trackedIgnore = loadTrackedIgnoreState(root);
  const localOnly = new Set(trackedIgnore.localOnlyPaths);
  const entries = walkVaultEntries(root, contract);
  const secretFindings = scanForSecrets(root, contract);"""
_MIGRATOR_PLAN_PATCH = """function analyzeMigrationPlan(root, releaseRef = null) {
  const contract = portableContract();
  const trackedIgnore = loadTrackedIgnoreState(root);
  const localOnly = new Set(trackedIgnore.localOnlyPaths);
  const entries = walkVaultEntries(root, contract);
  const owned = releaseOwnedPathSet(root, releaseRef);
  const secretFindings = scanForSecrets(root, contract);"""
_MIGRATOR_PLAN_SKIPPED_NEEDLE = """    symlinkPaths: entries.symlinks,
    embeddedRepositories: entries.embeddedRepositories,
  };
}"""
_MIGRATOR_PLAN_SKIPPED_PATCH = """    symlinkPaths: entries.symlinks,
    embeddedRepositories: entries.embeddedRepositories,
    skippedTrees: entries.skippedTrees,
  };
}"""
_MIGRATOR_SKIPPED_TREES_NEEDLE = """  skippedPaths.push(...entries.embeddedRepositories.map((relative) => ({
    path: relative,
    reason: `your project ${relative} has its own version history and stays untouched; Dex will not version it`,
  })));"""
_MIGRATOR_SKIPPED_TREES_PATCH = """  skippedPaths.push(...entries.embeddedRepositories.map((relative) => ({
    path: relative,
    reason: `your project ${relative} has its own version history and stays untouched; Dex will not version it`,
  })));
  skippedPaths.push(...(entries.skippedTrees || []).map((relative) => ({
    path: relative,
    reason: 'local excluded tree; Dex does not scan, follow, replace, or delete it',
  })));"""
_MIGRATOR_REPORT_NEEDLE = (
    "    `- ${modified.length} shipped ${modified.length === 1 ? 'file has' : 'files have'} your own edits. Dex only listed them; it did not replace them.`,"
)
_MIGRATOR_REPORT_PATCH = """    modified.length === 0 && !report.mergeBase && loadPathListFromEnv('DEX_CUSTOMISED_PATHS_FILE') === null
      ? '- This copy does not share Dex Git history, so this report cannot count edited shipped files from Git. Customised Dex files are listed in the rescue preview, and any listed below came from that comparison.'
      : `- ${modified.length} shipped ${modified.length === 1 ? 'file has' : 'files have'} your own edits. Dex only listed them; it did not replace them.`,"""
_MIGRATOR_MODIFIED_NEEDLE = """  if (tags.length === 0) return { backupTag: null, mergeBase: null, paths: [] };"""
_MIGRATOR_MODIFIED_PATCH = """  // The bridge compares the live files against the verified installed release.
  // Take the same comparison before and after it creates the backup tag.
  const fromEnv = loadPathListFromEnv('DEX_CUSTOMISED_PATHS_FILE');
  if (fromEnv !== null) {
    return { backupTag: tags[0] || null, mergeBase: null, paths: fromEnv };
  }
  if (tags.length === 0) return { backupTag: null, mergeBase: null, paths: [] };"""
_MIGRATOR_ANALYZE_CALLS = (
    (
        "...analyzeMigrationPlan(root),",
        "...analyzeMigrationPlan(root, state.preflight && state.preflight.releaseRef),",
    ),
    (
        "...state.analysis, ...analyzeMigrationPlan(root) };",
        "...state.analysis, ...analyzeMigrationPlan(root, state.preflight && state.preflight.releaseRef) };",
    ),
)


def _rewrite_pinned_migrator(content: bytes) -> bytes:
    """Teach the pinned 1.81.16 migrator to keep shortcuts and Dex-owned files only."""

    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise BridgeError("foundation topology migrator is not UTF-8") from error
    replacements = (
        (_MIGRATOR_WALK_NEEDLE, _MIGRATOR_WALK_PATCH),
        (_MIGRATOR_REFUSE_NEEDLE, _MIGRATOR_REFUSE_PATCH),
        (_MIGRATOR_SKIP_REASON_NEEDLE, _MIGRATOR_SKIP_REASON_PATCH),
        (_MIGRATOR_PLAN_NEEDLE, _MIGRATOR_PLAN_PATCH),
        (_MIGRATOR_SKIPPED_TREES_NEEDLE, _MIGRATOR_SKIPPED_TREES_PATCH),
        (_MIGRATOR_BRAIN_NEEDLE, _MIGRATOR_BRAIN_PATCH),
        (_MIGRATOR_PLAN_SKIPPED_NEEDLE, _MIGRATOR_PLAN_SKIPPED_PATCH),
        (_MIGRATOR_REPORT_NEEDLE, _MIGRATOR_REPORT_PATCH),
        (_MIGRATOR_MODIFIED_NEEDLE, _MIGRATOR_MODIFIED_PATCH),
    )
    for needle, patch in replacements:
        if needle not in text:
            raise BridgeError("foundation topology migrator no longer has a keep insertion point")
        if text.count(needle) != 1:
            raise BridgeError("foundation topology migrator keep insertion point is ambiguous")
        text = text.replace(needle, patch, 1)
    replaced_calls = 0
    for needle, patch in _MIGRATOR_ANALYZE_CALLS:
        count = text.count(needle)
        if count:
            text = text.replace(needle, patch)
            replaced_calls += count
    if replaced_calls < 1:
        raise BridgeError("foundation topology migrator no longer has analyzeMigrationPlan calls")
    return text.encode("utf-8")


def _patch_foundation_migrator(content: bytes) -> bytes:
    """Keep shortcuts and Dex-owned files on the pinned 1.81.16 migrator.

    ``content`` is the closed v1.81.16 converter from the disposable
    foundation checkout. Rewrite those bytes in memory. Never substitute a
    working-tree ``.cjs`` from beside this script: Git object identity of
    v1.81.16 is not a validated source of the JavaScript Node runs, and a
    planted converter that already contains the keep-symlink marker would
    otherwise pass the later digest (which hashes the file after the swap).
    """

    if b"P2 refused symlinked vault entries" not in content:
        return content
    return _rewrite_pinned_migrator(content)


def _patch_foundation_filesystem(content: bytes) -> bytes:
    """Raise the pinned 1.81.16 inventory ceiling so a large notes folder can finish."""

    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise BridgeError("foundation inventory walker is not UTF-8") from error
    if _FOUNDATION_MAX_ENTRIES_NEEDLE not in text:
        if _FOUNDATION_MAX_ENTRIES_PATCH in text:
            return content
        raise BridgeError(
            "foundation inventory walker no longer has the entry-bound insertion point"
        )
    if text.count(_FOUNDATION_MAX_ENTRIES_NEEDLE) != 1:
        raise BridgeError("foundation inventory walker entry-bound insertion point is ambiguous")
    return text.replace(
        _FOUNDATION_MAX_ENTRIES_NEEDLE, _FOUNDATION_MAX_ENTRIES_PATCH, 1
    ).encode("utf-8")


def _patch_foundation_service(content: bytes) -> bytes:
    """Refuse a partial inventory on the pinned 1.81.16 update preview and APPLY."""

    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise BridgeError("foundation update service is not UTF-8") from error
    replacements = (
        (_FOUNDATION_INVENTORY_RETURN_NEEDLE, _FOUNDATION_INVENTORY_RETURN_PATCH),
        (_FOUNDATION_DELIVERED_PREVIEW_NEEDLE, _FOUNDATION_DELIVERED_PREVIEW_PATCH),
    )
    for needle, patch in replacements:
        if needle not in text:
            if patch in text:
                continue
            raise BridgeError(
                "foundation update service no longer has the incomplete-inventory insertion point"
            )
        if text.count(needle) != 1:
            raise BridgeError(
                "foundation update service incomplete-inventory insertion point is ambiguous"
            )
        text = text.replace(needle, patch, 1)
    return text.encode("utf-8")


def _patch_foundation_apply_update(content: bytes) -> bytes:
    """Teach the pinned 1.81.16 planner to keep customised and missing files."""

    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise BridgeError("foundation update planner is not UTF-8") from error
    if _FOUNDATION_PREVIOUS_NEEDLE not in text or _FOUNDATION_KEEP_NEEDLE not in text:
        raise BridgeError("foundation update planner no longer has the keep insertion point")
    if text.count(_FOUNDATION_PREVIOUS_NEEDLE) != 1 or text.count(_FOUNDATION_KEEP_NEEDLE) != 1:
        raise BridgeError("foundation update planner keep insertion point is ambiguous")
    patched = text.replace(_FOUNDATION_PREVIOUS_NEEDLE, _FOUNDATION_PREVIOUS_PATCH, 1)
    patched = patched.replace(_FOUNDATION_KEEP_NEEDLE, _FOUNDATION_KEEP_PATCH, 1)
    # The downloaded bridge is self-contained; install the same composition
    # functions into the pinned planner so the ordinary second hop can use them.
    helpers = "\n\n".join(
        inspect.getsource(helper)
        for helper in (_merge_json_value, _merge_json_objects, _merge_json_document, _merge_package_json)
    )
    marker = "COMPOSERS: dict[str, Callable[[bytes, Path], bytes]] = {"
    if patched.count(marker) != 1:
        raise BridgeError("foundation update planner composer insertion point is ambiguous")
    patched = patched.replace(marker, "from typing import Mapping\n\n" + helpers + "\n\n" + marker, 1)
    return patched.encode("utf-8")


def _compose_settings_json(
    foundation: bytes,
    vault_root: Path,
    pin: HistoricReleasePin,
    relative: str,
    composition_error: type[Exception],
) -> bytes:
    user_path = Path(vault_root) / relative
    if user_path.is_symlink():
        raise composition_error(f"customised {relative} could not be compared")
    if not user_path.is_file():
        return foundation
    historic = _historic_bytes_for_relative(vault_root, pin, relative) or b"{}\n"
    try:
        return _merge_json_document(
            foundation, user_path.read_bytes(), historic, label=relative
        )
    except (OSError, ValueError) as error:
        raise composition_error(f"customised {relative} could not be merged") from error


def _user_content_keep_path(relative: str) -> bool:
    return relative.startswith(_USER_CONTENT_KEEP_PREFIXES)


def _dex_new_plan_entry(
    entry: Any,
    vault_root: Path,
    contract: Any,
) -> Any | None:
    """Return a sidecar write of Dex's new bytes, or None when that write is refused."""

    sidecar = f"{entry.relative}{_DEX_NEW_SUFFIX}"
    candidate = Path(sidecar)
    if (
        not sidecar
        or candidate.is_absolute()
        or candidate.as_posix() != sidecar
        or any(part in {"", ".", ".."} for part in candidate.parts)
    ):
        return None
    root = Path(vault_root)
    target = root / sidecar
    if target.exists() or target.is_symlink():
        return None
    unsafe = _unsafe_existing_parent(root, sidecar)
    if unsafe is not None:
        return None
    try:
        verdict = contract.update_write_verdict(sidecar, exists=False)
    except Exception:
        return None
    if not getattr(verdict, "allowed", False):
        return None
    try:
        return replace(entry, relative=sidecar, expected_absent=True)
    except TypeError:
        return replace(entry, relative=sidecar)


def _keep_with_new_version(
    entry: Any,
    vault_root: Path,
    contract: Any,
    planned: list[Any],
    kept: list[str],
    kept_reasons: list[tuple[str, str]],
    reason: str,
) -> None:
    sidecar_entry = None
    if entry.content is not None:
        sidecar_entry = _dex_new_plan_entry(entry, vault_root, contract)
        if sidecar_entry is not None:
            planned.append(sidecar_entry)
    kept.append(entry.relative)
    kept_reasons.append(
        (
            entry.relative,
            reason
            + (
                f"; new version at {sidecar_entry.relative}"
                if sidecar_entry is not None
                else ""
            ),
        )
    )


def _honour_report_from_plan(
    plan: Any,
    vault_root: Path,
    pin: HistoricReleasePin,
) -> DeliveryHonourReport:
    root = Path(vault_root)
    deletes: list[str] = []
    overwrites: list[str] = []
    new_files: list[str] = []
    merged: list[str] = []
    kept_with_new: list[tuple[str, str]] = []
    kept_without_sidecar: list[str] = []
    kept_not_deleted: list[str] = []
    skipped_missing: list[str] = []
    sidecars = {
        entry.relative: entry
        for entry in plan.entries
        if entry.relative.endswith(_DEX_NEW_SUFFIX) and entry.content is not None
    }
    live_writes = [
        entry
        for entry in plan.entries
        if not entry.relative.endswith(_DEX_NEW_SUFFIX)
    ]
    for entry in live_writes:
        if entry.content is None:
            deletes.append(entry.relative)
            continue
        if entry.relative in _SETTINGS_MERGE_RELATIVES:
            merged.append(entry.relative)
            continue
        target = root / entry.relative
        if target.is_symlink():
            continue
        if target.is_file():
            overwrites.append(entry.relative)
        else:
            new_files.append(entry.relative)
    for relative, reason in getattr(plan, "kept_reasons", ()):
        if "missing from the live install" in reason:
            skipped_missing.append(relative)
            continue
        sidecar = f"{relative}{_DEX_NEW_SUFFIX}"
        if sidecar in sidecars or "; new version at " in reason:
            kept_with_new.append((relative, sidecar))
        elif "not deleted" in reason:
            kept_not_deleted.append(relative)
        elif "customised" in reason or "not in the closest known Dex" in reason:
            kept_without_sidecar.append(relative)
    return DeliveryHonourReport(
        pin.version,
        pin.tag,
        tuple(deletes),
        tuple(overwrites),
        tuple(new_files),
        tuple(kept_with_new),
        tuple(kept_without_sidecar),
        tuple(kept_not_deleted),
        tuple(merged),
        tuple(skipped_missing),
    )


def _emit_delivery_honour_report(
    report: DeliveryHonourReport | None,
    output_fn: Callable[[str], None],
) -> None:
    if report is None:
        return
    output_fn(
        "This update was compared against Dex "
        + report.pin_version
        + " ("
        + report.pin_tag
        + ")."
    )
    _emit_file_group(
        f"This update will overwrite {len(report.overwrites)} files that still match that Dex:",
        report.overwrites,
        output_fn,
    )
    if report.new_files:
        output_fn(
            f"This update will add {len(report.new_files)} new Dex files."
        )
    _emit_file_group(
        f"This update will delete {len(report.deletes)} Dex files that the new Dex no longer ships:",
        report.deletes,
        output_fn,
    )
    _emit_file_group(
        "Files you customised — kept, with Dex's new version saved beside them as .dex-new"
        f" ({len(report.kept_with_new)}):",
        tuple(f"{live} → {sidecar}" for live, sidecar in report.kept_with_new),
        output_fn,
    )
    if report.kept_without_sidecar:
        _emit_file_group(
            "Files you customised — kept (Dex's new version could not be saved beside them)"
            f" ({len(report.kept_without_sidecar)}):",
            report.kept_without_sidecar,
            output_fn,
        )
    if report.kept_not_deleted:
        _emit_file_group(
            "Files this update will not delete (your skills, or files the old Dex did not ship)"
            f" ({len(report.kept_not_deleted)}):",
            report.kept_not_deleted,
            output_fn,
        )
    if report.merged:
        _emit_file_group(
            f"Settings files Dex will merge so your additions survive ({len(report.merged)}):",
            report.merged,
            output_fn,
        )


def _filter_customised_delivery_plan(
    plan: Any,
    vault_root: Path,
    pin: HistoricReleasePin,
    update_plan_type: type,
    *,
    contract: Any | None = None,
) -> Any:
    """Keep customised files, skip missing files, and patch the next planner.

    Overwrite only files that still match the official historic release.
    Never delete user skill folders or files that release did not ship.
    Customised files stay in place; Dex's new bytes are written beside them
    as ``.dex-new`` when the ownership contract allows it.
    """

    if contract is None:
        from core import portable_contract as contract
    root = Path(vault_root)
    historic_blobs = _historic_blob_map(root, pin)
    classes = _classify_historic_files(root, pin)
    skip_missing = {item.relative for item in classes if item.status == "missing"}
    skip: set[str] = set()
    planned: list[Any] = []
    kept = list(getattr(plan, "kept", ()))
    kept_reasons = list(getattr(plan, "kept_reasons", ()))
    for entry in plan.entries:
        relative = entry.relative
        if relative in skip_missing and entry.content is not None:
            kept.append(relative)
            kept_reasons.append((relative, "missing from the live install; not recreated"))
            skip.add(relative)
            continue
        if relative == _APPLY_UPDATE_RELATIVE and entry.content is not None:
            planned.append(
                replace(entry, content=_patch_foundation_apply_update(entry.content))
            )
            continue
        if relative == _FILESYSTEM_RELATIVE and entry.content is not None:
            planned.append(
                replace(entry, content=_patch_foundation_filesystem(entry.content))
            )
            continue
        if relative == _SERVICE_RELATIVE and entry.content is not None:
            planned.append(
                replace(entry, content=_patch_foundation_service(entry.content))
            )
            continue
        if relative in _DEX_BOOKKEEPING_RELATIVES and entry.content is not None:
            planned.append(entry)
            continue
        unsafe = _unsafe_existing_parent(root, relative)
        if unsafe is not None and unsafe.startswith("symlinked parent "):
            planned.append(entry)
            continue
        target = root / relative
        if entry.content is None:
            if _user_content_keep_path(relative) or relative not in historic_blobs:
                kept.append(relative)
                kept_reasons.append(
                    (
                        relative,
                        "user skill or file the closest known Dex did not ship; not deleted",
                    )
                )
                skip.add(relative)
                continue
            planned.append(entry)
            continue
        if relative in _SETTINGS_MERGE_RELATIVES:
            planned.append(entry)
            continue
        if target.is_symlink():
            planned.append(entry)
            continue
        if not target.exists():
            planned.append(entry)
            continue
        if not target.is_file():
            planned.append(entry)
            continue
        historic_id = historic_blobs.get(relative)
        live_id = _working_blob_id(root, relative)
        if historic_id is not None and live_id == historic_id:
            planned.append(entry)
            continue
        reason = (
            "customised relative to the closest known Dex"
            if historic_id is not None
            else "not in the closest known Dex; left in place"
        )
        _keep_with_new_version(
            entry, root, contract, planned, kept, kept_reasons, reason
        )
        skip.add(relative)
    def remaining(items: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(item for item in items if item not in skip)

    return update_plan_type(
        tuple(planned),
        remaining(getattr(plan, "replaced", ())),
        remaining(getattr(plan, "seeded", ())),
        remaining(getattr(plan, "regenerated", ())),
        remaining(getattr(plan, "pruned", ())),
        tuple(kept),
        tuple(kept_reasons),
        plan.untouched,
    )


def _unsafe_existing_parent(vault_root: Path, relative: str) -> str | None:
    """Describe the first symlink or non-directory parent, without following it."""

    candidate = Path(relative)
    if (
        not relative
        or candidate.is_absolute()
        or candidate.as_posix() != relative
        or any(part in {"", ".", ".."} for part in candidate.parts)
    ):
        return f"unsafe relative path {relative!r}"
    root = Path(vault_root)
    try:
        root_metadata = root.lstat()
    except OSError as error:
        return f"vault root metadata is unavailable ({error.__class__.__name__})"
    if stat.S_ISLNK(root_metadata.st_mode) or not stat.S_ISDIR(root_metadata.st_mode):
        return "vault root is not a real directory"
    current = root
    traversed: list[str] = []
    for part in candidate.parts[:-1]:
        current /= part
        traversed.append(part)
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            return None
        except OSError as error:
            return f"parent {'/'.join(traversed)} is unavailable ({error.__class__.__name__})"
        if stat.S_ISLNK(metadata.st_mode):
            return f"symlinked parent {'/'.join(traversed)}"
        if not stat.S_ISDIR(metadata.st_mode):
            return f"non-directory parent {'/'.join(traversed)}"
    return None


def _filter_symlinked_parent_delivery_plan(
    plan: Any,
    vault_root: Path,
    update_plan_type: type,
) -> Any:
    """Keep shipped files whose parent is a user-kept shortcut, and never write them."""

    skip: set[str] = set()
    planned: list[Any] = []
    kept = list(getattr(plan, "kept", ()))
    kept_reasons = list(getattr(plan, "kept_reasons", ()))
    for entry in plan.entries:
        unsafe = _unsafe_existing_parent(Path(vault_root), entry.relative)
        if unsafe is not None and unsafe.startswith("symlinked parent "):
            kept.append(entry.relative)
            kept_reasons.append(
                (
                    entry.relative,
                    f"{unsafe}; Dex will not follow or write through it",
                )
            )
            skip.add(entry.relative)
            continue
        planned.append(entry)

    def remaining(items: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(item for item in items if item not in skip)

    return update_plan_type(
        tuple(planned),
        remaining(getattr(plan, "replaced", ())),
        remaining(getattr(plan, "seeded", ())),
        remaining(getattr(plan, "regenerated", ())),
        remaining(getattr(plan, "pruned", ())),
        tuple(kept),
        tuple(kept_reasons),
        plan.untouched,
    )


def _emit_symlinked_parent_keeps(
    service: LifecycleService,
    output_fn: Callable[[str], None],
) -> None:
    keeps = tuple(
        path
        for path, _reason in getattr(service, "symlinked_parent_keeps", ())
        if isinstance(path, str) and path
    )
    if not keeps:
        return
    _emit_file_group(
        "Files under a shortcut you kept — Dex will not overwrite them or follow the shortcut:",
        keeps,
        output_fn,
    )


def _matches_existing_inputs(vault_root: Path, pin: MissingMigratorPin) -> bool:
    root = Path(vault_root)
    try:
        if (
            _run_git(
                root,
                "rev-parse",
                "--verify",
                f"{pin.release.commit}:{_TRACKED_IGNORE_POLICY_RELATIVE.as_posix()}",
            )
            != pin.inputs.policy_blob
            or _run_git(
                root,
                "rev-parse",
                "--verify",
                f"{pin.release.commit}:{_PRESERVATION_TRANSITION_RELATIVE.as_posix()}",
            )
            != pin.inputs.transition_blob
        ):
            return False
    except BridgeError:
        return False
    return (
        _regular_sha256(root / _TRACKED_IGNORE_POLICY_RELATIVE) == pin.inputs.policy_sha256
        and _regular_sha256(root / _PRESERVATION_TRANSITION_RELATIVE) == pin.inputs.transition_sha256
    )


def _native_transport_release(vault_root: Path) -> HistoricReleasePin | None:
    """Return one of four exact native-migrator transport pins, or nothing."""

    root = Path(vault_root)
    for pin in NATIVE_MIGRATOR_TRANSPORT_RELEASES:
        if not _matches_historic_release(root, pin):
            continue
        try:
            if (
                _run_git(
                    root,
                    "rev-parse",
                    "--verify",
                    f"{pin.commit}:{_TOPOLOGY_MIGRATOR_RELATIVE.as_posix()}",
                )
                != _NATIVE_MIGRATOR_BLOB
                or _run_git(
                    root,
                    "rev-parse",
                    "--verify",
                    f"{pin.commit}:{_TRACKED_IGNORE_POLICY_RELATIVE.as_posix()}",
                )
                != _INPUT_B_V163_UNTRACK.policy_blob
                or _run_git(
                    root,
                    "rev-parse",
                    "--verify",
                    f"{pin.commit}:{_PRESERVATION_TRANSITION_RELATIVE.as_posix()}",
                )
                != _INPUT_B_V163_UNTRACK.transition_blob
            ):
                continue
        except BridgeError:
            continue
        if (
            _regular_sha256(root / _TOPOLOGY_MIGRATOR_RELATIVE) == _NATIVE_MIGRATOR_SHA256
            and _regular_sha256(root / _TRACKED_IGNORE_POLICY_RELATIVE) == _INPUT_B_V163_UNTRACK.policy_sha256
            and _regular_sha256(root / _PRESERVATION_TRANSITION_RELATIVE) == _INPUT_B_V163_UNTRACK.transition_sha256
        ):
            return pin
    return None


def exact_unbound_journey_source(
    repository: Path,
    tag: str,
    pin: UnboundJourneySourcePin = V181_UNBOUND_JOURNEY_SOURCE,
) -> str | None:
    """Resolve only the exact catalog-less v1.81 semantic source commit."""

    if tag != pin.release.tag:
        return None
    root = Path(repository)
    try:
        if (
            _run_git(root, "rev-parse", "--verify", f"refs/tags/{tag}") != pin.release.tag_object
            or _run_git(root, "cat-file", "-t", pin.release.tag_object) != "commit"
            or _run_git(root, "rev-parse", "--verify", f"{tag}^{{commit}}") != pin.release.commit
            or _run_git(root, "rev-parse", "--verify", f"{tag}^{{tree}}") != pin.release.tree
            or _run_git(root, "ls-tree", "-z", tag, "--", "System/.release-catalog.json")
        ):
            return None
        for relative, blob, _sha256 in pin.artifacts:
            if _run_git(root, "rev-parse", "--verify", f"{tag}:{relative}") != blob:
                return None
    except BridgeError:
        return None
    return pin.release.commit


def _legacy_topology_authorization(
    vault_root: Path,
    pin: LegacyTopologyPin = LEGACY_TOPOLOGY_FOUNDATION,
) -> LegacyTopologyAuthorization | None:
    """Return the exact legacy release and input class proved at this instant."""

    root = Path(vault_root)
    git_directory = root / ".git"
    if (
        git_directory.is_symlink()
        or not git_directory.is_dir()
        or (root / _TOPOLOGY_MIGRATOR_RELATIVE).exists()
        or (root / _TOPOLOGY_MIGRATOR_RELATIVE).is_symlink()
    ):
        return None
    package = root / _PACKAGE_RELATIVE
    if package.exists() or package.is_symlink():
        absent_inputs = (
            _TRACKED_IGNORE_POLICY_RELATIVE,
            _PRESERVATION_TRANSITION_RELATIVE,
            _TOPOLOGY_MIGRATOR_RELATIVE,
        )
        for release in PRE_V1201_MANIFESTLESS_RELEASES:
            if _matches_historic_package_origin(root, release) and all(
                not (root / relative).exists() and not (root / relative).is_symlink()
                for relative in absent_inputs
            ):
                return _authorization_for_release(
                    release,
                    identity="exact",
                    match_score=_score_historic_core_files(root, release),
                )
        # Newest-first so a later product tree is not mistaken for an earlier
        # one whose Dex-owned files are a subset of it. Exact still wins;
        # otherwise the strongest meaningful closest match is enough.
        best_score: HistoricMatchScore | None = None
        for release in reversed(PRE_V1201_MANIFESTLESS_RELEASES):
            identity = _package_identity(root, release)
            if identity is None or not all(
                not (root / relative).exists() and not (root / relative).is_symlink()
                for relative in absent_inputs
            ):
                continue
            score = _score_historic_core_files(root, release)
            if score is None:
                continue
            if score.missing == 0 and score.different == 0 and score.matched == score.checked:
                return _authorization_for_release(
                    release, identity=identity, match_score=score
                )
            if score.is_strong() and (
                best_score is None
                or (score.matched, score.ratio, score.checked)
                > (best_score.matched, best_score.ratio, best_score.checked)
            ):
                best_score = score
        if best_score is not None:
            winner = _PRE_V1201_MANIFESTLESS_BY_COMMIT[best_score.pin_commit]
            return _authorization_for_release(
                winner, identity="best-match", match_score=best_score
            )
        for release in MANIFESTLESS_SEMANTIC_RELEASES:
            if _matches_historic_release(root, release) and all(
                not (root / relative).exists() and not (root / relative).is_symlink() for relative in absent_inputs
            ):
                return LegacyTopologyAuthorization(
                    "absent-inputs",
                    release,
                    None,
                    "present",
                    release.package_sha256,
                )
        for retired_manifest, _blob, _sha256, _path_count, _omissions in _v161_retired_manifest_releases():
            if _matches_historic_release(root, retired_manifest) and all(
                not (root / relative).exists() and not (root / relative).is_symlink()
                for relative in absent_inputs
            ):
                return LegacyTopologyAuthorization(
                    "absent-inputs",
                    retired_manifest,
                    None,
                    "present",
                    retired_manifest.package_sha256,
                )
        for compatibility in MISSING_MIGRATOR_RELEASES:
            if _matches_historic_release(root, compatibility.release) and _matches_existing_inputs(root, compatibility):
                return LegacyTopologyAuthorization(
                    "existing-inputs",
                    compatibility.release,
                    compatibility.inputs,
                    "present",
                    compatibility.release.package_sha256,
                )
    try:
        tag_object = _run_git(
            root,
            "for-each-ref",
            "--format=%(objectname)",
            f"refs/tags/{pin.tag}",
        )
        if tag_object:
            if tag_object != pin.tag_object:
                return None
            if _run_git(root, "cat-file", "-t", pin.tag_object) != "tag":
                return None
            identity = pin.tag
        else:
            # Historic installers retained their own release tag but could
            # prune older tag labels. The pinned commit remains a safe proof
            # only when its object type, commit identity, tree, and ancestry
            # all match the closed v1.20.1 foundation.
            if _run_git(root, "cat-file", "-t", pin.commit) != "commit":
                return None
            identity = pin.commit
        if _run_git(root, "rev-parse", "--verify", f"{identity}^{{commit}}") != pin.commit:
            return None
        if _run_git(root, "rev-parse", "--verify", f"{identity}^{{tree}}") != pin.tree:
            return None
        head = _run_git(root, "rev-parse", "--verify", "HEAD^{commit}")
        if _HEX.fullmatch(head) is None:
            return None
        _run_git(root, "merge-base", "--is-ancestor", pin.commit, head)
    except BridgeError:
        return None
    if package.exists() or package.is_symlink():
        if _regular_sha256(package) != _LEGACY_V1201_PACKAGE_SHA256:
            return None
        package_state = "present"
    else:
        package_state = "absent"
    return LegacyTopologyAuthorization(
        "absent-inputs",
        pin,
        None,
        package_state,
    )


def _supported_legacy_topology(
    vault_root: Path,
    pin: LegacyTopologyPin = LEGACY_TOPOLOGY_FOUNDATION,
) -> bool:
    """Prove the exact legacy base allowed to borrow the foundation migrator."""

    return _legacy_topology_authorization(vault_root, pin) is not None


def _archive_has_exact_v1201_origin(
    vault_root: Path,
    pin: LegacyTopologyPin = LEGACY_TOPOLOGY_FOUNDATION,
) -> bool:
    """Prove a completed split still originated at the exact v1.20.1 tree."""

    archive = Path(vault_root) / ".dex" / "pre-split-archive.git"
    if archive.is_symlink() or not archive.is_dir():
        return False
    try:
        marker = _regular_json(
            archive / _PRE_SPLIT_ARCHIVE_MARKER,
            "pre-split archive marker",
        )
        if (
            set(marker)
            != {"schemaVersion", "migrationId", "preSplitHead", "releaseCommit"}
            or marker.get("schemaVersion") != 1
            or not isinstance(marker.get("migrationId"), str)
            or not marker["migrationId"]
            or marker.get("releaseCommit") != pin.commit
        ):
            return False
        pre_split_head = marker.get("preSplitHead")
        if not isinstance(pre_split_head, str) or _HEX.fullmatch(pre_split_head) is None:
            return False
        tag_object = _run_git(
            archive,
            "for-each-ref",
            "--format=%(objectname)",
            f"refs/tags/{pin.tag}",
        )
        if tag_object:
            if tag_object != pin.tag_object:
                return False
            if _run_git(archive, "cat-file", "-t", pin.tag_object) != "tag":
                return False
            identity = pin.tag
        else:
            # A completed split may preserve the exact release commit while
            # pruning its old label. Accept only the same closed object, tree,
            # and ancestry proof used before the split.
            if _run_git(archive, "cat-file", "-t", pin.commit) != "commit":
                return False
            identity = pin.commit
        if (
            _run_git(archive, "rev-parse", "--verify", f"{identity}^{{commit}}")
            != pin.commit
            or _run_git(archive, "rev-parse", "--verify", f"{identity}^{{tree}}")
            != pin.tree
        ):
            return False
        head = _run_git(archive, "rev-parse", "--verify", "HEAD^{commit}")
        if head != pre_split_head:
            return False
        _run_git(archive, "merge-base", "--is-ancestor", pin.commit, head)
    except BridgeError:
        return False
    return True


def acquire_foundation_source(pin: ReleasePin = FOUNDATION) -> tuple[tempfile.TemporaryDirectory[str], Path]:
    """Fetch only the pinned foundation tag into a disposable source checkout."""
    temporary = tempfile.TemporaryDirectory(prefix="dex-update-bridge-")
    root = Path(temporary.name)
    bare = root / "evidence.git"
    source = root / "foundation"
    try:
        _run_git(root, "init", "--bare", "--quiet", str(bare))
        _fetch_public_foundation_tag(bare, pin)
        _verify_pin(bare, pin)
        # A linked worktree keeps the verified objects in the disposable bare
        # evidence store. It avoids opening the local ``file`` transport, which
        # this bridge deliberately blocks for every network-facing Git call.
        _run_git(bare, "worktree", "add", "--quiet", "--detach", str(source), pin.tag)
        _verify_pin(source, pin)
    except Exception:
        temporary.cleanup()
        raise
    return temporary, source


def _validate_vault(vault_root: Path) -> Path:
    supplied = Path(vault_root).expanduser()
    if ".." in supplied.parts:
        raise BridgeError("Dex vault path must not contain parent-directory traversal")
    # ``resolve()`` follows links, so it is only safe after every component of
    # the path supplied by the caller has been checked.  Otherwise a symlinked
    # root would appear to be an ordinary target directory by the time the
    # lifecycle service sees it.
    lexical = Path(os.path.abspath(supplied))
    path_component = Path(lexical.anchor)
    for component in lexical.parts[1:]:
        path_component /= component
        if path_component.is_symlink():
            raise BridgeError("Dex vault path contains a symlink")
    root = lexical.resolve()
    if not root.is_dir():
        raise BridgeError("Dex vault is not a safe directory")
    if (root / ".git").is_symlink() or not (root / ".git").exists():
        raise BridgeError("Dex vault does not have a safe Git history")
    if (root / "System").is_symlink() or not (root / "System").is_dir():
        raise BridgeError("Dex vault does not have a safe System directory")
    for private_parent in (".venv", ".dex"):
        candidate = root / private_parent
        if candidate.is_symlink():
            raise BridgeError(f"Dex vault {private_parent} must not be a symlink")
        if candidate.exists() and not candidate.is_dir():
            raise BridgeError(f"Dex vault {private_parent} must be a directory")
    return root


def _installed_python(vault_root: Path) -> Path | None:
    """Return Dex's already-created POSIX virtualenv interpreter, if present.

    The foundation lifecycle service needs the same runtime dependencies that
    the historical Dex installer already put in ``.venv``.  The bridge never
    downloads Python packages at update time.  This is deliberately a POSIX
    seam; Windows vaults never need this bridge (they are created post-foundation).
    """
    venv = vault_root / ".venv"
    if venv.is_symlink() or (venv.exists() and not venv.is_dir()):
        return None
    candidate = venv / "bin" / "python"
    config = venv / "pyvenv.cfg"
    # POSIX venvs normally expose Python as a symlink to the system interpreter;
    # executing that entrypoint is what makes its dependency site-packages
    # available, so reject only a missing/non-executable resolved target.
    if not candidate.exists() or not candidate.resolve().is_file() or not os.access(candidate, os.X_OK):
        return None
    if config.is_symlink() or not config.is_file():
        return None
    return candidate


def _running_in_selected_runtime(interpreter: Path) -> bool:
    """Prove this process was launched through the selected vault virtualenv.

    Virtualenv Python binaries may be symlinks to the host binary, so comparing
    resolved executables would accept a host-Python invocation.  Preserve the
    invocation path and require the virtualenv's runtime prefixes as well.
    """
    selected_prefix = interpreter.parent.parent
    return (
        os.path.abspath(sys.executable) == str(interpreter)
        and os.path.abspath(sys.prefix) == str(selected_prefix)
        and os.path.abspath(sys.exec_prefix) == str(selected_prefix)
    )


# The values a Python that inherits the C locale may coerce it to (PEP 538).
_LOCALE_COERCION_VALUES = frozenset({"C.UTF-8", "C.utf8", "UTF-8"})

# The operating system and the interpreter both add variables to the child
# *after* execve, so they can be present in a genuinely clean relaunch and are
# properties of the selected runtime rather than of the caller.  Each entry
# names a variable that carries no repository, credential, import path, or
# executable-lookup influence, paired with the values the platform may inject.
_INTERPRETER_INJECTED_VARIABLES: dict[str, Callable[[str], bool]] = {
    # macOS framework builds launch a virtualenv Python through a stub.
    "__PYVENV_LAUNCHER__": lambda _value: True,
    # CoreFoundation stamps the account's text encoding into any process it
    # touches, including one started from a completely empty environment.
    "__CF_USER_TEXT_ENCODING": lambda _value: True,
    # A Python left in the C locale coerces it and exports the result; the
    # bridge declines that coercion, so accept only its exact outcomes.
    "LC_CTYPE": lambda value: value in _LOCALE_COERCION_VALUES,
}


def _observed_clean_environment() -> dict[str, str]:
    """Return the caller-attributable environment of this process.

    Platform-injected variables are dropped so that a clean relaunch is never
    mistaken for a dirty one; everything else, including any injected name
    carrying an unexpected value, is reported exactly as it stands.
    """
    return {
        key: value
        for key, value in os.environ.items()
        if not _INTERPRETER_INJECTED_VARIABLES.get(key, lambda _value: False)(value)
    }


def _runtime_reentry_diagnostic(interpreter: Path, environment: Mapping[str, str]) -> str:
    """Name exactly why the relaunched process still isn't the closed runtime."""
    observed = _observed_clean_environment()
    problems: list[str] = []
    unexpected = sorted(set(observed) - set(environment))
    if unexpected:
        problems.append("unexpected environment variables appeared: " + ", ".join(unexpected))
    changed = sorted(key for key in environment if observed.get(key) != environment[key])
    if changed:
        problems.append("environment variables disagree: " + ", ".join(changed))
    if os.path.abspath(sys.executable) != str(interpreter):
        problems.append(
            f"the running Python is {os.path.abspath(sys.executable)} instead of {interpreter}"
        )
    selected_prefix = str(interpreter.parent.parent)
    if os.path.abspath(sys.prefix) != selected_prefix or os.path.abspath(sys.exec_prefix) != selected_prefix:
        problems.append(
            f"the running Python reports prefix {os.path.abspath(sys.prefix)} "
            f"instead of the vault virtualenv {selected_prefix}"
        )
    if not problems:
        problems.append("no difference could be identified")
    return "; ".join(problems)


def _reexec_in_installed_runtime(vault_root: Path, argv: list[str]) -> None:
    """Enter one clean process before loading any foundation code.

    The installed venv can resolve to the same binary as the invoking Python,
    but running it by its venv path still selects the installed dependencies.
    Never trust a caller-supplied runtime marker: it is accepted only when the
    complete environment already equals the closed runtime environment and the
    running Python identifies as the selected vault virtualenv.  The marker can
    never grant a dirty runtime — when it is present but the runtime still is
    not clean, a second relaunch would reproduce the same state exactly, so the
    bridge stops with a diagnostic instead of relaunching itself forever.
    """
    interpreter = _installed_python(vault_root)
    if interpreter is None:
        raise BridgeError("Dex's installed virtualenv is required for the one-time update bridge")
    environment = _bridge_environment()
    environment[_CLEAN_RUNTIME_MARKER] = "1"
    if os.environ.get(_CLEAN_RUNTIME_MARKER) == "1":
        if _observed_clean_environment() == environment and _running_in_selected_runtime(interpreter):
            return
        raise BridgeError(
            "the installed Dex runtime could not be entered cleanly, so the bridge "
            "stopped instead of relaunching endlessly: "
            + _runtime_reentry_diagnostic(interpreter, environment)
            + f" (if {_CLEAN_RUNTIME_MARKER} was set in your shell, unset it and re-run;"
            " otherwise your vault is untouched and this whole line is what the Dex"
            " team needs to fix it)"
        )
    print(
        "Relaunching inside Dex's installed runtime...",
        file=sys.stderr,
        flush=True,
    )
    os.execve(
        str(interpreter),
        [str(interpreter), str(Path(__file__).resolve()), *argv],
        environment,
    )


class _FoundationLifecycleService:
    """Bind a verified foundation migrator to one legacy lifecycle call.

    The foundation service normally launches the migrator shipped inside the
    vault. v1.20.1 predates that file, while four exact v1.63 release trees
    shipped a migrator that rewrites a user-owned profile. For only those exact
    immutable bases, this adapter lets the same lifecycle
    preview/approval/execute path launch the migrator from the already-verified
    disposable foundation checkout. No bridge file is copied into the vault
    and unknown layouts stay fail-closed.
    """

    def __init__(
        self,
        service: ModuleType,
        engine: ModuleType,
        apply_update: ModuleType,
        source: Path,
    ) -> None:
        self._service = service
        self._engine = engine
        self._apply_update = apply_update
        self._source = Path(source).resolve()
        self.symlinked_parent_keeps: tuple[tuple[str, str], ...] = ()
        self.delivery_honour_report: DeliveryHonourReport | None = None
        self._migrator = self._source / _TOPOLOGY_MIGRATOR_RELATIVE
        engine_relative = getattr(engine, "TOPOLOGY_MIGRATOR_RELATIVE", None)
        if not isinstance(engine_relative, Path) or engine_relative != _TOPOLOGY_MIGRATOR_RELATIVE:
            raise BridgeError("pinned foundation topology migrator path changed")
        if (
            self._migrator.is_symlink()
            or not self._migrator.is_file()
            or not self._migrator.resolve().is_relative_to(self._source)
        ):
            raise BridgeError("pinned foundation topology migrator is missing or unsafe")
        original_migrator = self._migrator.read_bytes()
        patched_migrator = _patch_foundation_migrator(original_migrator)
        if patched_migrator != original_migrator:
            os.chmod(self._migrator, 0o644)
            self._migrator.write_bytes(patched_migrator)
        self._migrator_sha256 = hashlib.sha256(self._migrator.read_bytes()).hexdigest()
        self._migrator_input_env: dict[str, str] = {}
        if hashlib.sha256(_LEGACY_TRACKED_IGNORE_POLICY).hexdigest() != _LEGACY_TRACKED_IGNORE_POLICY_SHA256:
            raise BridgeError("pinned legacy tracked-ignore policy changed")
        compatibility = Path(
            tempfile.mkdtemp(
                prefix="dex-v1201-compat-",
                dir=self._source.parent,
            )
        )
        self._preload = compatibility / "read-only-inputs.cjs"
        with self._preload.open("xb") as handle:
            handle.write(_legacy_preload_bytes())
            handle.flush()
            os.fsync(handle.fileno())
        self._preload.chmod(0o400)
        self._preload_sha256 = hashlib.sha256(self._preload.read_bytes()).hexdigest()
        self._authorization_preloads: dict[
            LegacyTopologyAuthorization,
            tuple[Path, str],
        ] = {}
        self._transport_preload = compatibility / "file-transport-only.cjs"
        with self._transport_preload.open("xb") as handle:
            handle.write(_transport_preload_bytes())
            handle.flush()
            os.fsync(handle.fileno())
        self._transport_preload.chmod(0o400)
        self._transport_preload_sha256 = hashlib.sha256(self._transport_preload.read_bytes()).hexdigest()
        if not callable(getattr(engine, "topology_state", None)) or not callable(
            getattr(engine, "_migrator_command", None)
        ):
            raise BridgeError("pinned foundation topology engine is incomplete")
        if not callable(getattr(apply_update, "_tree_entries", None)) or not callable(
            getattr(apply_update, "_verify_manifest", None)
        ):
            raise BridgeError("pinned foundation release planner is incomplete")

    def _verify_compatibility_runtime(self) -> None:
        if (
            self._migrator.is_symlink()
            or not self._migrator.is_file()
            or self._migrator.resolve().parent != (self._source / _TOPOLOGY_MIGRATOR_RELATIVE.parent).resolve()
            or hashlib.sha256(self._migrator.read_bytes()).hexdigest() != self._migrator_sha256
        ):
            raise BridgeError("pinned foundation topology migrator changed after verification")
        if (
            self._preload.is_symlink()
            or not self._preload.is_file()
            or not self._preload.resolve().is_relative_to(self._source.parent.resolve())
            or hashlib.sha256(self._preload.read_bytes()).hexdigest() != self._preload_sha256
        ):
            raise BridgeError("pinned legacy compatibility preload changed after verification")
        for authorization_preload, expected_sha256 in self._authorization_preloads.values():
            if (
                authorization_preload.is_symlink()
                or not authorization_preload.is_file()
                or not authorization_preload.resolve().is_relative_to(self._source.parent.resolve())
                or hashlib.sha256(authorization_preload.read_bytes()).hexdigest()
                != expected_sha256
            ):
                raise BridgeError("bound legacy compatibility preload changed after verification")
        if (
            self._transport_preload.is_symlink()
            or not self._transport_preload.is_file()
            or not self._transport_preload.resolve().is_relative_to(self._source.parent.resolve())
            or hashlib.sha256(self._transport_preload.read_bytes()).hexdigest() != self._transport_preload_sha256
        ):
            raise BridgeError("pinned transport compatibility preload changed after verification")

    def _preload_for_authorization(
        self,
        authorization: LegacyTopologyAuthorization,
    ) -> Path:
        existing = self._authorization_preloads.get(authorization)
        if existing is not None:
            return existing[0]
        content = _legacy_preload_bytes(authorization)
        sha256 = hashlib.sha256(content).hexdigest()
        preload = self._preload.parent / f"read-only-inputs-{sha256[:16]}.cjs"
        try:
            with preload.open("xb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            preload.chmod(0o400)
        except FileExistsError as error:
            if (
                preload.is_symlink()
                or not preload.is_file()
                or hashlib.sha256(preload.read_bytes()).hexdigest() != sha256
            ):
                raise BridgeError("bound legacy compatibility preload identity collided") from error
        self._authorization_preloads[authorization] = (preload, sha256)
        self._verify_compatibility_runtime()
        return preload

    def _bind_migrator_inputs(self, vault_root: Path, pin: HistoricReleasePin) -> None:
        """Point the pinned migrator at the proved release's path lists."""

        payload_dir = self._preload.parent
        release_paths = list(_historic_release_paths(vault_root, pin))
        customised = [
            item.relative for item in _classify_historic_files(vault_root, pin) if item.status == "customised"
        ]
        release_file = payload_dir / "release-paths.json"
        custom_file = payload_dir / "customised-paths.json"
        release_file.write_text(json.dumps(release_paths) + "\n", encoding="utf-8")
        custom_file.write_text(json.dumps(customised) + "\n", encoding="utf-8")
        os.environ["DEX_RELEASE_PATHS_FILE"] = str(release_file)
        os.environ["DEX_CUSTOMISED_PATHS_FILE"] = str(custom_file)
        self._migrator_input_env = {
            "DEX_RELEASE_PATHS_FILE": str(release_file),
            "DEX_CUSTOMISED_PATHS_FILE": str(custom_file),
        }

    @contextmanager
    def _topology_source(self) -> Iterator[None]:
        self._verify_compatibility_runtime()
        original_state = self._engine.topology_state
        original_command = self._engine._migrator_command
        authorized_roots: dict[Path, LegacyTopologyAuthorization] = {}
        transport_roots: dict[Path, HistoricReleasePin] = {}
        previous_input_env = {
            key: os.environ.get(key) for key in ("DEX_RELEASE_PATHS_FILE", "DEX_CUSTOMISED_PATHS_FILE")
        }

        def topology_state(vault_root: Path) -> str:
            state = original_state(vault_root)
            root = Path(vault_root).resolve()
            candidate = root / _TOPOLOGY_MIGRATOR_RELATIVE
            if state == "combined":
                native = _native_transport_release(root)
                if native is not None:
                    transport_roots[root] = native
            if state == "invalid-combined" and not candidate.exists() and not candidate.is_symlink():
                authorization = _legacy_topology_authorization(root)
                if authorization is not None:
                    authorized_roots[root] = authorization
                    return "combined"
            if state in _UNCONVERTIBLE_TOPOLOGY_STATES:
                # The pinned foundation refuses each of these with one sentence
                # that names none of its conditions, which is an hour in its
                # source for anyone who hits it. Refuse here instead, naming the
                # condition that actually stopped the run. Deliberately a closed
                # list of the states the foundation already refuses: any state
                # not named here still passes through to the foundation exactly
                # as before.
                raise BridgeError(
                    f"{_topology_refusal_detail(root, state)} — Dex will not "
                    "guess how to convert it, and nothing was changed"
                )
            return state

        def migrator_command(vault_root: Path, mode: str) -> list[str]:
            root = Path(vault_root).resolve()
            candidate = root / _TOPOLOGY_MIGRATOR_RELATIVE
            authorization = authorized_roots.get(root)
            if authorization is not None:
                if (
                    candidate.exists()
                    or candidate.is_symlink()
                    or mode not in {"--dry-run", "--auto", "--resume", "--restore"}
                    or _legacy_topology_authorization(root) != authorization
                ):
                    raise BridgeError("pinned legacy topology identity changed after authorization")
                if isinstance(authorization.release, HistoricReleasePin):
                    self._bind_migrator_inputs(root, authorization.release)
                self._verify_compatibility_runtime()
                node = _trusted_executable("node")
                if node is None:
                    raise BridgeError("trusted system Node.js is required for the foundation topology migrator")
                preload = self._preload_for_authorization(authorization)
                return [
                    str(node),
                    "--require",
                    str(preload),
                    str(self._migrator),
                    mode,
                ]
            command = original_command(vault_root, mode)
            native = transport_roots.get(root)
            if native is None:
                return command
            if (
                mode not in {"--dry-run", "--auto", "--resume", "--restore"}
                or _native_transport_release(root) != native
                or len(command) != 3
                or Path(command[1]).resolve() != candidate.resolve()
                or command[2] != mode
            ):
                raise BridgeError("pinned native migrator transport identity changed")
            trusted_node = _trusted_executable("node")
            if trusted_node is None or Path(command[0]).resolve() != trusted_node:
                raise BridgeError("pinned native migrator selected an untrusted Node.js")
            self._verify_compatibility_runtime()
            self._bind_migrator_inputs(root, native)
            return [
                command[0],
                "--require",
                str(self._transport_preload),
                str(self._migrator),
                command[2],
            ]

        self._engine.topology_state = topology_state
        self._engine._migrator_command = migrator_command
        try:
            yield
        finally:
            self._engine.topology_state = original_state
            self._engine._migrator_command = original_command
            for key, value in previous_input_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    @contextmanager
    def _legacy_delivery_source(self) -> Iterator[None]:
        """Let the planner read the one exact pre-manifest legacy release.

        Historic sources can have no manifest, one incomplete manifest, or one
        exact early manifest that still names two retired entries. The
        foundation planner correctly refuses those shapes for a modern target.
        For only the already-pinned installed trees, this read adapter omits
        closed entry identities. The lifecycle transaction remains the sole
        writer; omitted legacy paths stay in place as user-controlled/unmanaged
        content.
        """

        original_tree_entries = self._apply_update._tree_entries
        original_verify_manifest = self._apply_update._verify_manifest
        original_composers = getattr(self._apply_update, "COMPOSERS", None)
        original_build_plan = getattr(self._apply_update, "build_update_plan", None)
        composition_error = getattr(self._apply_update, "CompositionError", RuntimeError)
        authorized_legacy_signatures: dict[tuple[tuple[str, int, str], ...], tuple[str, str]] = {}
        manifestless_by_commit = {
            pin.commit: pin for pin in _all_manifestless_semantic_releases()
        }
        release_error = getattr(
            self._apply_update,
            "ReleaseVerificationError",
            RuntimeError,
        )
        contract_violation = getattr(
            self._apply_update.portable_contract,
            "ContractViolation",
            RuntimeError,
        )
        tree_entry = getattr(self._apply_update, "TreeEntry", None)
        if not callable(tree_entry):
            raise BridgeError("pinned foundation release entry type is unavailable")

        def signature(entries: tuple[Any, ...]) -> tuple[tuple[str, int, str], ...]:
            return tuple((entry.path, entry.mode, entry.object_id) for entry in entries)

        def legacy_tree_entries(
            vault_root: Path,
            brain_git: Path,
            commit: str,
        ) -> tuple[Any, ...]:
            manifestless = manifestless_by_commit.get(commit)
            defective = V175_DEFECTIVE_MANIFEST_RELEASE if commit == V175_DEFECTIVE_MANIFEST_RELEASE.commit else None
            retired_manifest_identity = next(
                (
                    identity
                    for identity in _v161_retired_manifest_releases()
                    if commit == identity[0].commit
                ),
                None,
            )
            retired_manifest = (
                retired_manifest_identity[0] if retired_manifest_identity is not None else None
            )
            self_omitting = (
                V162_SELF_OMITTING_MANIFEST_RELEASE
                if commit == V162_SELF_OMITTING_MANIFEST_RELEASE.commit
                else None
            )
            pin = manifestless or defective or retired_manifest or self_omitting
            if pin is None:
                return original_tree_entries(vault_root, brain_git, commit)
            if _run_git(Path(brain_git), "rev-parse", "--verify", f"{commit}^{{tree}}") != pin.tree:
                raise BridgeError("installed historic release tree changed before delivery")
            if retired_manifest_identity is not None:
                (
                    retired_manifest,
                    retired_manifest_blob,
                    retired_manifest_sha256,
                    retired_manifest_path_count,
                    retired_manifest_omission_identities,
                ) = retired_manifest_identity
                try:
                    if (
                        _run_git(
                            Path(brain_git),
                            "rev-parse",
                            "--verify",
                            "refs/dex/installed^{commit}",
                        )
                        != retired_manifest.commit
                        or _run_git(Path(brain_git), "cat-file", "-t", retired_manifest.commit)
                        != "commit"
                        or _run_git(
                            Path(brain_git),
                            "rev-parse",
                            "--verify",
                            f"{retired_manifest.commit}:{_PACKAGE_RELATIVE.as_posix()}",
                        )
                        != retired_manifest.package_blob
                        or _run_git(
                            Path(brain_git),
                            "rev-parse",
                            "--verify",
                            f"{retired_manifest.commit}:System/.installed-files.manifest",
                        )
                        != retired_manifest_blob
                    ):
                        raise release_error("historic retired-manifest identity changed")
                except BridgeError as error:
                    raise release_error("historic retired-manifest identity changed") from error
            if self_omitting is not None:
                try:
                    if (
                        _run_git(
                            Path(brain_git),
                            "rev-parse",
                            "--verify",
                            "refs/dex/installed^{commit}",
                        )
                        != self_omitting.commit
                        or _run_git(
                            Path(brain_git),
                            "rev-parse",
                            "--verify",
                            f"{self_omitting.commit}:System/.installed-files.manifest",
                        )
                        != _V162_SELF_OMITTING_MANIFEST_BLOB
                    ):
                        raise release_error("historic self-omitting manifest identity changed")
                except BridgeError as error:
                    raise release_error(
                        "historic self-omitting manifest identity changed"
                    ) from error
            raw = self._apply_update._brain_output(
                vault_root,
                brain_git,
                "ls-tree",
                "-r",
                "-z",
                "--full-tree",
                commit,
            )
            entries: list[Any] = []
            seen: set[str] = set()
            omitted: set[str] = set()
            for record in raw.split(b"\0"):
                if not record:
                    continue
                try:
                    metadata, raw_path = record.split(b"\t", 1)
                    raw_mode, object_type, object_id = metadata.decode("ascii").split(" ")
                    relative = raw_path.decode("utf-8")
                except (ValueError, UnicodeDecodeError) as error:
                    raise release_error("legacy release tree contains a malformed entry") from error
                if relative in seen or object_type != "blob":
                    raise release_error("legacy release tree is ambiguous")
                seen.add(relative)
                if raw_mode == "120000":
                    if (
                        manifestless is None
                        or manifestless.commit not in _SHIPPED_SYMLINK_COMMITS
                        or relative != _LEGACY_SHIPPED_SYMLINK_RELATIVE.as_posix()
                        or object_id != _LEGACY_SHIPPED_SYMLINK_BLOB
                        or self._apply_update._brain_output(
                            vault_root,
                            brain_git,
                            "cat-file",
                            "blob",
                            object_id,
                        )
                        != _LEGACY_SHIPPED_SYMLINK_TARGET.encode()
                    ):
                        raise release_error("historic release contains an unknown symlink")
                    continue
                if raw_mode not in {"100644", "100755"}:
                    raise release_error("historic release contains an unsupported entry")
                if defective is not None and relative in _V175_DEFECTIVE_MANIFEST_OMISSIONS:
                    if raw_mode != "100644" or object_id != _V175_DEFECTIVE_MANIFEST_OMISSIONS[relative]:
                        raise release_error("historic defective-manifest omission changed")
                    omitted.add(relative)
                    continue
                omission_identity = _manifestless_omission_identity(relative, raw_mode, object_id)
                if (
                (
                    (manifestless is not None and omission_identity in _manifestless_omission_set(manifestless))
                    or (
                        retired_manifest_identity is not None
                        and omission_identity in retired_manifest_omission_identities
                    )
                )
                ):
                    omitted.add(omission_identity)
                    continue
                if manifestless is None and retired_manifest is None:
                    entries.append(
                        tree_entry(
                            relative,
                            0o755 if raw_mode == "100755" else 0o644,
                            object_id,
                        )
                    )
                    continue
                if retired_manifest is not None:
                    try:
                        self._apply_update.portable_contract.resolve(relative)
                    except contract_violation as error:
                        raise release_error(
                            "historic release contains an unknown unclassified path"
                        ) from error
                    entries.append(
                        tree_entry(
                            relative,
                            0o755 if raw_mode == "100755" else 0o644,
                            object_id,
                        )
                    )
                    continue
                try:
                    self._apply_update.portable_contract.resolve(relative)
                except contract_violation as error:
                    # Retired release paths that the current contract does not
                    # own stay in place for pre-contract combined trees. Later
                    # pins have only the two closed omissions.
                    if manifestless.commit in _PRE_CONTRACT_MANIFESTLESS_COMMITS:
                        continue
                    raise release_error("historic release contains an unknown unclassified path") from error
                entries.append(
                    tree_entry(
                        relative,
                        0o755 if raw_mode == "100755" else 0o644,
                        object_id,
                    )
                )
            if defective is not None and omitted != set(_V175_DEFECTIVE_MANIFEST_OMISSIONS):
                raise release_error("historic release omission set changed")
            if manifestless is not None and frozenset(omitted) != _manifestless_omission_set(
                manifestless
            ):
                raise release_error("historic manifestless omission set changed")
            if retired_manifest_identity is not None:
                if omitted != set(retired_manifest_omission_identities):
                    raise release_error("historic retired-manifest omission set changed")
                complete = original_tree_entries(vault_root, brain_git, commit)
                original_verify_manifest(vault_root, brain_git, complete)
                by_path = {entry.path: entry for entry in complete}
                manifest_entry = by_path.get("System/.installed-files.manifest")
                if (
                    len(complete) != retired_manifest_path_count
                    or manifest_entry is None
                    or manifest_entry.object_id != retired_manifest_blob
                    or hashlib.sha256(
                        self._apply_update._brain_output(
                            vault_root,
                            brain_git,
                            "cat-file",
                            "blob",
                            manifest_entry.object_id,
                        )
                    ).hexdigest()
                    != retired_manifest_sha256
                ):
                    raise release_error("historic retired-manifest identity changed")
            result = tuple(sorted(entries, key=lambda entry: entry.path))
            if self_omitting is not None:
                by_path = {entry.path: entry for entry in result}
                manifest_entry = by_path.get("System/.installed-files.manifest")
                if manifest_entry is None:
                    raise release_error("historic self-omitting manifest identity changed")
                manifest_bytes = self._apply_update._brain_output(
                    vault_root,
                    brain_git,
                    "cat-file",
                    "blob",
                    manifest_entry.object_id,
                )
                try:
                    manifest_text = manifest_bytes.decode("utf-8")
                except UnicodeDecodeError as error:
                    raise release_error(
                        "historic self-omitting manifest identity changed"
                    ) from error
                manifest_paths = manifest_text.splitlines()
                expected_paths = set(by_path) - {"System/.installed-files.manifest"}
                if (
                    len(result) != _V162_SELF_OMITTING_MANIFEST_PATH_COUNT + 1
                    or manifest_entry.object_id != _V162_SELF_OMITTING_MANIFEST_BLOB
                    or hashlib.sha256(manifest_bytes).hexdigest()
                    != _V162_SELF_OMITTING_MANIFEST_SHA256
                    or not manifest_text.endswith("\n")
                    or "\r" in manifest_text
                    or manifest_paths != sorted(set(manifest_paths))
                    or len(manifest_paths) != _V162_SELF_OMITTING_MANIFEST_PATH_COUNT
                    or set(manifest_paths) != expected_paths
                ):
                    raise release_error("historic self-omitting manifest identity changed")
            authorized_legacy_signatures[signature(result)] = (
                pin.commit,
                (
                    "manifestless"
                    if manifestless is not None
                    else "retired-manifest"
                    if retired_manifest is not None
                    else "self-omitting-manifest"
                    if self_omitting is not None
                    else "incomplete-manifest"
                ),
            )
            return result

        def verify_manifest(
            vault_root: Path,
            brain_git: Path,
            entries: tuple[Any, ...],
        ) -> None:
            authorization = authorized_legacy_signatures.get(signature(entries))
            if authorization is None:
                original_verify_manifest(vault_root, brain_git, entries)
                return
            installed = _run_git(
                Path(brain_git),
                "rev-parse",
                "--verify",
                "refs/dex/installed^{commit}",
            )
            if installed != authorization[0]:
                raise release_error("historic installed release identity changed")
            try:
                original_verify_manifest(vault_root, brain_git, entries)
            except release_error:
                if authorization[1] not in {
                    "manifestless",
                    "retired-manifest",
                    "self-omitting-manifest",
                }:
                    raise

        def compose_package(foundation: bytes, vault_root: Path) -> bytes:
            pin = _closest_historic_release(vault_root)
            if pin is None or pin.commit not in _PRE_V1201_MANIFESTLESS_BY_COMMIT:
                return foundation
            identity = _package_identity(Path(vault_root), pin)
            if identity == "exact":
                return foundation
            if identity is None:
                return foundation
            historic = _historic_package_bytes(vault_root, pin)
            user_path = Path(vault_root) / _PACKAGE_RELATIVE
            if historic is None or user_path.is_symlink() or not user_path.is_file():
                raise composition_error("customised package.json could not be compared")
            try:
                return _merge_package_json(foundation, user_path.read_bytes(), historic)
            except (OSError, ValueError) as error:
                raise composition_error("customised package.json could not be merged") from error

        def compose_settings(relative: str) -> Callable[[bytes, Path], bytes]:
            def composer(foundation: bytes, vault_root: Path) -> bytes:
                pin = _closest_historic_release(vault_root)
                if pin is None or pin.commit not in _PRE_V1201_MANIFESTLESS_BY_COMMIT:
                    return foundation
                return _compose_settings_json(
                    foundation,
                    vault_root,
                    pin,
                    relative,
                    composition_error,
                )

            return composer

        def wrapped_build_plan(vault_root: Path, release: Any) -> Any:
            plan = original_build_plan(vault_root, release)
            pin = _closest_historic_release(vault_root)
            if pin is not None and pin.commit in _PRE_V1201_MANIFESTLESS_BY_COMMIT:
                plan = _filter_customised_delivery_plan(
                    plan,
                    Path(vault_root),
                    pin,
                    type(plan),
                    contract=getattr(self._apply_update, "portable_contract", None),
                )
                self.delivery_honour_report = _honour_report_from_plan(
                    plan, Path(vault_root), pin
                )
            plan = _filter_symlinked_parent_delivery_plan(
                plan,
                Path(vault_root),
                type(plan),
            )
            self.symlinked_parent_keeps = tuple(
                (relative, reason)
                for relative, reason in getattr(plan, "kept_reasons", ())
                if "symlinked parent " in reason
            )
            if pin is not None and self.delivery_honour_report is not None:
                self.delivery_honour_report = _honour_report_from_plan(
                    plan, Path(vault_root), pin
                )
            return plan

        self._apply_update._tree_entries = legacy_tree_entries
        self._apply_update._verify_manifest = verify_manifest
        if callable(original_build_plan):
            self._apply_update.build_update_plan = wrapped_build_plan
        if isinstance(original_composers, dict):
            composers = dict(original_composers)
            composers[_PACKAGE_RELATIVE.as_posix()] = compose_package
            composers[".claude/settings.json"] = compose_settings(".claude/settings.json")
            composers[".mcp.json"] = compose_settings(".mcp.json")
            self._apply_update.COMPOSERS = composers
        try:
            yield
        finally:
            self._apply_update._tree_entries = original_tree_entries
            self._apply_update._verify_manifest = original_verify_manifest
            if callable(original_build_plan):
                self._apply_update.build_update_plan = original_build_plan
            if isinstance(original_composers, dict):
                self._apply_update.COMPOSERS = original_composers

    def build_and_preview_topology_migration(
        self,
        vault_root: str | Path,
    ) -> Mapping[str, Any]:
        with self._topology_source():
            return self._service.build_and_preview_topology_migration(vault_root)

    def execute_approved_topology_migration(
        self,
        vault_root: str | Path,
        preview: Mapping[str, Any],
        approved_token: str,
    ) -> Mapping[str, Any]:
        with self._topology_source():
            return self._service.execute_approved_topology_migration(
                vault_root,
                preview,
                approved_token,
            )

    def restore_topology_migration(self, vault_root: str | Path) -> Mapping[str, Any]:
        """The pinned v1.81.16 lifecycle refuses ``--restore``.

        Leftover-scan undo and ``--rollback`` reset to the Git backup tag
        instead. This method stays so an older caller still gets one plain
        sentence rather than the foundation's unsupported-mode error.
        """

        del vault_root
        raise BridgeError(
            "the pinned foundation cannot undo a half-finished split; "
            "Dex rolls back to the Git backup tag instead"
        )

    def deliver_latest_release(
        self,
        vault_root: str | Path,
        *,
        remote_url: str | None = None,
        allow_test_transport: bool = False,
    ) -> Mapping[str, Any]:
        if remote_url is not None or allow_test_transport:
            if remote_url is None or not allow_test_transport:
                raise BridgeError(
                    "test release transport requires an explicit local cache"
                )
            return self._apply_update.deliver_latest_release(
                Path(vault_root),
                remote_url=remote_url,
                allow_test_transport=True,
                wall_clock_seconds=_FLEET_FOLLOW_UP_DELIVERY_WALL_CLOCK_SECONDS,
            )
        return self._service._envelope(
            **self._apply_update.deliver_latest_release(
                Path(vault_root),
                wall_clock_seconds=_FLEET_FOLLOW_UP_DELIVERY_WALL_CLOCK_SECONDS,
            )
        )

    def build_and_preview_delivered_release(
        self,
        vault_root: str | Path,
        release: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        with self._legacy_delivery_source():
            return self._service.build_and_preview_delivered_release(
                vault_root,
                release,
            )

    def execute_approved_delivered_release(
        self,
        vault_root: str | Path,
        preview: Mapping[str, Any],
        approved_token: str,
    ) -> Mapping[str, Any]:
        with self._legacy_delivery_source():
            return self._service.execute_approved_delivered_release(
                vault_root,
                preview,
                approved_token,
            )

    def _v1201_origin_is_proven(self, vault_root: Path) -> bool:
        root = Path(vault_root).resolve()
        authorization = _legacy_topology_authorization(root)
        return (
            authorization is not None
            and authorization.release == LEGACY_TOPOLOGY_FOUNDATION
        ) or _archive_has_exact_v1201_origin(root)

    def _compatibility_mcp_registration(
        self,
        vault_root: Path,
    ) -> tuple[Mapping[str, Any], list[Any]] | None:
        """Build one exact approved transaction for v1.20.1's dormant qmd entry."""

        root = Path(vault_root).resolve()
        if not self._v1201_origin_is_proven(root) or _optional_qmd_executable() is not None:
            return None
        target = root / ".mcp.json"
        if target.is_symlink() or not target.is_file():
            return None
        try:
            current = target.read_bytes()
            existing = json.loads(current.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(existing, dict):
            return None
        servers = existing.get("mcpServers")
        if (
            not isinstance(servers, dict)
            or servers.get("qmd") != _LEGACY_DORMANT_QMD_ENTRY
        ):
            return None

        required = (
            "_mcp_registration_preview",
            "_transaction_preview_document",
            "_preview_transaction",
            "_execute_approved_transaction",
            "_canonical",
            "_envelope",
            "PlanEntry",
        )
        if any(getattr(self._service, name, None) is None for name in required):
            raise BridgeError(
                "pinned foundation MCP compatibility transaction API is incomplete"
            )
        expected_parameters = {
            "_mcp_registration_preview": ("vault_root",),
            "_transaction_preview_document": (
                "vault_root",
                "plan",
                "purpose",
                "operation",
            ),
            "_preview_transaction": (
                "vault_root",
                "plan",
                "purpose",
                "operation",
            ),
            "_execute_approved_transaction": (
                "vault_root",
                "plan",
                "purpose",
                "approved_token",
                "operation",
                "before_commit",
                "bind_intent",
            ),
            "_canonical": ("value",),
            "_envelope": ("values",),
            "PlanEntry": (
                "relative",
                "content",
                "mode",
                "expected_current_sha256",
                "expected_absent",
            ),
        }
        for name, parameters in expected_parameters.items():
            try:
                actual = tuple(inspect.signature(getattr(self._service, name)).parameters)
            except (TypeError, ValueError) as error:
                raise BridgeError(
                    "pinned foundation MCP compatibility transaction API is unreadable"
                ) from error
            if actual != parameters:
                raise BridgeError(
                    "pinned foundation MCP compatibility transaction API changed"
                )
        normal_preview, normal_plan = self._service._mcp_registration_preview(root)
        if normal_preview is None:
            updated = dict(existing)
            action = "remove-dormant-qmd"
        else:
            if len(normal_plan) != 1 or normal_plan[0].content is None:
                raise BridgeError("pinned foundation MCP registration plan is malformed")
            try:
                updated = json.loads(normal_plan[0].content.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise BridgeError(
                    "pinned foundation MCP registration plan is malformed"
                ) from error
            action = "add-current-and-remove-dormant-qmd"
        updated_servers = updated.get("mcpServers")
        if (
            not isinstance(updated_servers, dict)
            or updated_servers.get("qmd") != _LEGACY_DORMANT_QMD_ENTRY
        ):
            raise BridgeError("dormant qmd registration changed during preview")
        updated_servers = dict(updated_servers)
        del updated_servers["qmd"]
        updated = dict(updated)
        updated["mcpServers"] = updated_servers
        content = (json.dumps(updated, indent=2, ensure_ascii=False) + "\n").encode(
            "utf-8"
        )
        plan = [
            self._service.PlanEntry(
                ".mcp.json",
                content,
                mode=target.stat().st_mode & 0o777,
                expected_current_sha256=hashlib.sha256(current).hexdigest(),
            )
        ]
        transaction = self._service._transaction_preview_document(
            root,
            plan,
            purpose=_LEGACY_QMD_RECONCILIATION_PURPOSE,
            # Immutable v1.81.0 recognizes only this path-level transport
            # operation. The narrower logical purpose and bridge eligibility
            # gates enforce the separately ratified legacy exception.
            operation="mcp-registration",
        )
        preview = {
            "purpose": _LEGACY_QMD_RECONCILIATION_PURPOSE,
            "registration": {
                "config_path": ".mcp.json",
                "server_name": "customization-migration-mcp",
                "action": action,
            },
            "compatibility": {
                "server_name": "qmd",
                "action": "remove-dormant-legacy-registration",
            },
            "writes": transaction["writes"],
        }
        return (
            self._service._envelope(
                needed=True,
                preview=preview,
                approval_token=hashlib.sha256(
                    self._service._canonical(preview)
                ).hexdigest(),
            ),
            plan,
        )

    def build_and_preview_mcp_registration(
        self,
        vault_root: str | Path,
    ) -> Mapping[str, Any]:
        compatibility = self._compatibility_mcp_registration(Path(vault_root))
        if compatibility is not None:
            return compatibility[0]
        return self._service.build_and_preview_mcp_registration(vault_root)

    def execute_approved_mcp_registration(
        self,
        vault_root: str | Path,
        preview: Mapping[str, Any],
        approved_token: str,
    ) -> Mapping[str, Any]:
        compatibility = self._compatibility_mcp_registration(Path(vault_root))
        if compatibility is not None:
            expected, plan = compatibility
            expected_preview = expected.get("preview")
            expected_token = expected.get("approval_token")
            try:
                supplied = self._service._canonical(dict(preview))
                canonical_expected = self._service._canonical(expected_preview)
            except (TypeError, ValueError) as error:
                raise BridgeError(
                    "legacy MCP compatibility preview is not canonical JSON"
                ) from error
            if (
                not isinstance(approved_token, str)
                or not isinstance(expected_token, str)
                or not hmac.compare_digest(supplied, canonical_expected)
                or not hmac.compare_digest(approved_token, expected_token)
            ):
                raise BridgeError(
                    "legacy MCP compatibility approval does not match the current exact preview"
                )
            transaction = self._service._preview_transaction(
                vault_root,
                plan,
                purpose=_LEGACY_QMD_RECONCILIATION_PURPOSE,
                operation="mcp-registration",
            )
            executed = self._service._execute_approved_transaction(
                vault_root,
                plan,
                purpose=_LEGACY_QMD_RECONCILIATION_PURPOSE,
                operation="mcp-registration",
                approved_token=str(transaction["approval_token"]),
            )
            return self._service._envelope(receipt=executed["receipt"])
        return self._service.execute_approved_mcp_registration(
            vault_root,
            preview,
            approved_token,
        )


def _load_lifecycle_service(source: Path) -> LifecycleService:
    """Import only the verified foundation release's lifecycle service."""
    if not (source / "core" / "lifecycle" / "service.py").is_file():
        raise BridgeError("pinned foundation release has no lifecycle service")
    for name in tuple(sys.modules):
        if name == "core" or name.startswith("core."):
            del sys.modules[name]
    sys.path.insert(0, str(source))
    try:
        module: ModuleType = importlib.import_module("core.lifecycle.service")
    except Exception as error:  # noqa: BLE001
        raise BridgeError(f"pinned foundation lifecycle service could not start: {error}") from error
    required = (
        "build_and_preview_topology_migration",
        "execute_approved_topology_migration",
        "deliver_latest_release",
        "build_and_preview_delivered_release",
        "execute_approved_delivered_release",
        "build_and_preview_mcp_registration",
        "execute_approved_mcp_registration",
    )
    if any(not callable(getattr(module, name, None)) for name in required):
        raise BridgeError("pinned foundation lifecycle service is incomplete")
    try:
        engine = importlib.import_module("core.lifecycle.engine")
    except Exception as error:  # noqa: BLE001
        raise BridgeError(f"pinned foundation topology engine could not start: {error}") from error
    try:
        apply_update = importlib.import_module("core.update.apply_update")
    except Exception as error:  # noqa: BLE001
        raise BridgeError(f"pinned foundation release planner could not start: {error}") from error
    return _FoundationLifecycleService(module, engine, apply_update, source)


def _approved_preview(
    prompt: str,
    preview: Mapping[str, Any],
    approval_token: object,
    *,
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], None],
    upon_refusal: str = "no change was made",
) -> tuple[Mapping[str, Any], str]:
    if not isinstance(approval_token, str) or not approval_token:
        raise BridgeError("lifecycle preview did not return an approval token")
    output_fn(json.dumps(preview, indent=2, sort_keys=True))
    try:
        answer = input_fn(f"{prompt} Type {_APPROVAL_WORD} to continue: ")
    except EOFError as error:
        # A closed or exhausted stdin is the ordinary shape of a deliberate
        # dry run, and every other refusal here is one plain sentence. Without
        # this, the designed gate raised a traceback instead.
        raise BridgeError(
            f"{upon_refusal} because no approval could be read — "
            "this run had no answer available on standard input, so the "
            f"gate that asks you to type {_APPROVAL_WORD} could not be answered"
        ) from error
    if answer != _APPROVAL_WORD:
        raise BridgeError(f"{upon_refusal} because the displayed preview was not approved")
    return preview, approval_token


def _fetch_foundation_into_brain(vault_root: Path, pin: ReleasePin) -> None:
    """Fetch one pinned release into the private brain; no vault file is written.

    The public release branch is allowed to advance after the foundation ships.
    Only the closed immutable tag identifies the first hop.  Once verified, its
    exact commit becomes the private release ref consumed by lifecycle.
    """
    brain = vault_root / ".dex" / "brain.git"
    if brain.is_symlink() or not brain.is_dir():
        raise BridgeError("topology conversion did not create a safe Dex brain store")
    _fetch_public_foundation_tag(brain, pin)
    _verify_pin(brain, pin)
    _run_git(
        brain,
        "update-ref",
        "refs/remotes/upstream/release",
        pin.commit,
    )
    _assert_equal(
        _run_git(brain, "rev-parse", "--verify", "refs/remotes/upstream/release^{commit}"),
        pin.commit,
        "private foundation release ref",
    )


def _regular_json(path: Path, description: str) -> dict[str, Any]:
    try:
        if path.is_symlink() or not path.is_file():
            raise BridgeError(f"{description} is not a regular file")
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise BridgeError(f"{description} is unreadable") from error
    if not isinstance(value, dict):
        raise BridgeError(f"{description} is not an object")
    return value


def _optional_json(path: Path) -> dict[str, Any] | None:
    """Read a regular JSON object, or None — for classification, never a gate."""
    try:
        if path.is_symlink() or not path.is_file():
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _recorded_vault_path(topology: Mapping[str, Any]) -> str | None:
    """Return the vault path the split marker records, if it records one."""
    environment = topology.get("environment")
    if not isinstance(environment, Mapping):
        return None
    recorded = environment.get("DEX_VAULT")
    return recorded if isinstance(recorded, str) and recorded else None


def _split_layout_failures(vault_root: Path) -> tuple[str, ...]:
    """Name every structural condition a recorded split layout fails.

    Read-only. This exists so a refusal can say which condition failed instead
    of asking the reader to work through Dex's source. The recorded vault path
    is not one of these conditions; only its absence is.
    """
    root = Path(vault_root)
    vault_git = root / ".git"
    brain_git = root / ".dex" / "brain.git"
    topology = _optional_json(root / "System" / ".dex" / "topology.json")
    vault_marker = _optional_json(vault_git / "dex-vault-v2")
    brain_marker = _optional_json(brain_git / "dex-brain-v2")
    if not topology or topology.get("topology") != "brain-vault-split":
        return ("System/.dex/topology.json does not record a brain/vault split",)
    failures: list[str] = []
    if topology.get("vaultGitDir") != ".git":
        failures.append(
            "System/.dex/topology.json records vaultGitDir "
            f"{topology.get('vaultGitDir')!r} instead of '.git'"
        )
    if topology.get("brainGitDir") != ".dex/brain.git":
        failures.append(
            "System/.dex/topology.json records brainGitDir "
            f"{topology.get('brainGitDir')!r} instead of '.dex/brain.git'"
        )
    if _recorded_vault_path(topology) is None:
        failures.append("System/.dex/topology.json records no environment.DEX_VAULT path")
    system_dex = root / "System" / ".dex"
    if system_dex.is_symlink():
        failures.append("System/.dex is a symbolic link, which Dex refuses to follow")
    if vault_git.is_symlink():
        failures.append(".git is a symbolic link, which Dex refuses to follow")
    elif not vault_git.is_dir():
        failures.append(".git is missing or is not a directory")
    if brain_git.is_symlink():
        failures.append(".dex/brain.git is a symbolic link, which Dex refuses to follow")
    elif not brain_git.is_dir():
        failures.append(".dex/brain.git is missing or is not a directory")
    if not vault_marker:
        failures.append(".git/dex-vault-v2 is missing or unreadable")
    elif vault_marker.get("role") != "vault":
        failures.append(
            f".git/dex-vault-v2 records role {vault_marker.get('role')!r} instead of 'vault'"
        )
    if not brain_marker:
        failures.append(".dex/brain.git/dex-brain-v2 is missing or unreadable")
    elif brain_marker.get("role") != "brain":
        failures.append(
            ".dex/brain.git/dex-brain-v2 records role "
            f"{brain_marker.get('role')!r} instead of 'brain'"
        )
    return tuple(failures)


def _topology_refusal_detail(vault_root: Path, state: str) -> str:
    """Say in one clause why this exact layout cannot be converted.

    Kept in step with ``core.lifecycle.engine.topology_refusal_detail``. It has
    to live here as well because the bridge delegates to a pinned foundation
    release whose own refusal names none of its conditions and cannot be changed
    after the fact. Only paths the user already owns appear here.
    """
    root = Path(vault_root)
    if state == "invalid-split":
        return (
            "this vault records the separated brain/vault layout, but "
            + "; ".join(_split_layout_failures(root))
        )
    if state == "migration-in-progress":
        migration_state = _optional_json(
            root / "System" / ".dex" / "migration-v2-state.json"
        )
        if migration_state and migration_state.get("status") != "complete":
            return (
                "System/.dex/migration-v2-state.json records an earlier "
                f"separation that stopped at {migration_state.get('status')!r} "
                "and was never finished"
            )
        leftovers = [
            relative
            for relative in (".dex/pre-split-archive.git", ".dex/vault-staging.git")
            if (root / relative).exists()
        ]
        return (
            "an earlier separation left "
            + " and ".join(leftovers)
            + " behind, so Dex cannot tell finished work from unfinished work"
        )
    if state == "zip-or-manual":
        return (
            "this folder has no .git directory, so it is a copied or downloaded "
            "folder rather than an install Dex can update in place"
        )
    if state == "invalid-combined":
        detail = (
            "this folder has a .git directory but no separation tool at "
            f"{_TOPOLOGY_MIGRATOR_RELATIVE.as_posix()}, and its Dex release is "
            "not one of the historic layouts this bridge knows how to start from"
        )
        closest: HistoricMatchScore | None = None
        for release in reversed(PRE_V1201_MANIFESTLESS_RELEASES):
            score = _score_historic_core_files(root, release)
            if score is None:
                continue
            if closest is None or (score.matched, score.ratio, score.checked) > (
                closest.matched,
                closest.ratio,
                closest.checked,
            ):
                closest = score
        if closest is not None:
            detail += ". Closest known Dex scored " + closest.format()
            if not closest.is_strong():
                detail += ", which is too weak to start from"
        return detail
    return f"the current layout is {state}"


def _repair_relocated_split(vault_root: Path) -> bool:
    """Re-record the vault path of a structurally sound split that was moved.

    The recorded path is an absolute path held in local runtime state, so a
    vault that was copied, moved, or renamed records somewhere else. Nothing
    reads that value as a path — every check derives its paths from the vault
    root it was given — so the record is a consistency note, and a relocated
    vault is sound rather than damaged.

    The pinned foundation this bridge delegates to shipped before that was
    understood and refuses on the mismatch, so the record is put right here,
    before the foundation ever sees it. Only that one field changes, only when
    every structural condition passes, and the surrounding markers are left
    exactly as they are.
    """
    root = Path(vault_root).resolve()
    relative = "System/.dex/topology.json"
    if _unsafe_existing_parent(root, relative) is not None:
        return False
    target = root / relative
    try:
        if stat.S_ISLNK(target.lstat().st_mode):
            return False
    except OSError:
        return False
    topology = _optional_json(target)
    if not topology or topology.get("topology") != "brain-vault-split":
        return False
    if _split_layout_failures(root):
        return False
    recorded = _recorded_vault_path(topology)
    if recorded is None:
        return False
    try:
        if Path(recorded).resolve() == root:
            return False
    except (OSError, RuntimeError):
        pass
    environment = topology.get("environment")
    if not isinstance(environment, dict):
        return False
    rewritten = dict(topology)
    rewritten["environment"] = {**environment, "DEX_VAULT": str(root)}
    data = (json.dumps(rewritten, sort_keys=True, indent=2) + "\n").encode("utf-8")
    temporary = target.parent / f".{target.name}.relocated-{os.getpid()}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(temporary, flags, 0o600)
    try:
        os.write(descriptor, data)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    os.replace(temporary, target)
    directory = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    _progress(
        "This vault has moved since Dex last recorded where it lives; "
        f"re-recording it as {root} and continuing."
    )
    return True


def _validate_completed_foundation(vault_root: Path, pin: ReleasePin) -> None:
    """Prove every durable split marker agrees with the installed pin."""
    brain = vault_root / ".dex" / "brain.git"
    paths = {
        ".git": vault_root / ".git",
        ".dex": vault_root / ".dex",
        ".dex/brain.git": brain,
        "System/.dex": vault_root / "System" / ".dex",
    }
    for relative, path in paths.items():
        if path.is_symlink() or not path.is_dir():
            raise BridgeError(f"completed bridge has an unsafe {relative} directory")

    topology = _regular_json(vault_root / "System" / ".dex" / "topology.json", "split topology marker")
    vault_marker = _regular_json(vault_root / ".git" / "dex-vault-v2", "vault Git marker")
    brain_marker = _regular_json(brain / "dex-brain-v2", "brain Git marker")
    # The recorded vault path is deliberately not a condition: see
    # _repair_relocated_split. Everything structural still fails closed, and
    # each cause now names itself rather than leaving the reader to guess.
    disagreements = list(_split_layout_failures(vault_root))
    if topology.get("installedRelease") != pin.commit:
        disagreements.append(
            "System/.dex/topology.json records installedRelease "
            f"{topology.get('installedRelease')!r} instead of the pinned "
            f"foundation {pin.commit}"
        )
    if brain_marker.get("installed") != pin.commit:
        disagreements.append(
            ".dex/brain.git/dex-brain-v2 records installed "
            f"{brain_marker.get('installed')!r} instead of the pinned "
            f"foundation {pin.commit}"
        )
    if disagreements:
        raise BridgeError(
            "completed bridge markers do not agree with the pinned foundation: "
            + "; ".join(disagreements)
        )


def _foundation_is_installed(vault_root: Path, pin: ReleasePin) -> bool:
    """Check the local installed ref without fetching or consulting a channel.

    This is deliberately safe to call before topology conversion: an old vault
    simply has no private brain store yet, whereas a completed bridge can
    resume offline even if the public stable channel has advanced.
    """
    brain = vault_root / ".dex" / "brain.git"
    dex_root = vault_root / ".dex"
    if dex_root.is_symlink() or brain.is_symlink():
        raise BridgeError("Dex private code store must not contain a symlink")
    if not dex_root.exists() or not brain.exists():
        return False
    if not dex_root.is_dir() or not brain.is_dir():
        raise BridgeError("Dex private code store is not a safe directory")
    try:
        installed = _run_git(brain, "rev-parse", "--verify", "refs/dex/installed^{commit}")
    except BridgeError:
        return False
    if installed != pin.commit:
        return False
    _validate_completed_foundation(vault_root, pin)
    return True


def _completed_bridge_result(
    pin: ReleasePin,
    mcp_registration_receipt: Mapping[str, Any],
) -> dict[str, object]:
    return {
        "foundation": pin.identity(),
        "topology_receipt": {"skipped": "foundation-already-installed"},
        "delivery_receipt": {"skipped": "foundation-already-installed"},
        "mcp_registration_receipt": dict(mcp_registration_receipt),
    }


def _complete_mcp_registration(
    vault_root: Path,
    service: LifecycleService,
    *,
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], None],
) -> Mapping[str, Any]:
    registration = service.build_and_preview_mcp_registration(vault_root)
    if registration.get("needed") is False:
        if registration.get("preview") is not None or registration.get("approval_token") is not None:
            raise BridgeError("foundation returned a malformed completed MCP registration")
        return {"skipped": "mcp-already-registered"}

    registration_preview = registration.get("preview")
    if registration.get("needed") is not True or not isinstance(
        registration_preview,
        Mapping,
    ):
        raise BridgeError("foundation could not produce an MCP registration preview")
    compatibility = registration_preview.get("compatibility")
    prompt = (
        "Dex will remove the dormant optional qmd entry associated with this v1.20-compatible install while keeping the current customization migration server registered."
        if compatibility
        == {
            "server_name": "qmd",
            "action": "remove-dormant-legacy-registration",
        }
        else "Dex will add the current customization migration server to your MCP configuration."
    )
    registration_preview, registration_token = _approved_preview(
        prompt,
        registration_preview,
        registration.get("approval_token"),
        input_fn=input_fn,
        output_fn=output_fn,
    )
    return service.execute_approved_mcp_registration(
        vault_root,
        registration_preview,
        registration_token,
    )


def _progress(message: str) -> None:
    """Narrate long-running read-only stages on stderr.

    The bridge can legitimately work for minutes between approvals (building
    the exact preview reads every release file); a user watching a silent
    terminal cannot tell working from wedged, so every long stage announces
    itself.  Approval previews and results stay on stdout unchanged.
    """
    print(message, file=sys.stderr, flush=True)


def _preview_write_paths(preview: Mapping[str, Any]) -> tuple[str, ...]:
    writes = preview.get("writes")
    if not isinstance(writes, list):
        return ()
    paths: list[str] = []
    for item in writes:
        if not isinstance(item, Mapping):
            continue
        relative = item.get("path", item.get("relative"))
        if isinstance(relative, str) and relative:
            paths.append(relative)
    return tuple(paths)


def _preview_approval_token(preview: Mapping[str, Any]) -> str:
    """Return the canonical approval token for one bridge-owned preview."""

    return hashlib.sha256(
        (
            json.dumps(
                preview,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
        ).encode("utf-8")
    ).hexdigest()


def _leftover_p2_journal_shape(vault_root: Path) -> dict[str, Any] | None:
    """Return the leftover P2-starting journal without checking notes.

    The real 1.18 rescue that typed APPLY, made a backup tag, finished the
    snapshot (P1), and then stopped at the scan (P2) leaves exactly this
    shape: status ``starting``, phase ``P2``, lastCompleted ``P1``, with a
    ``backup-before-dex-update-*`` tag present. Whether that tag still
    matches HEAD is a separate check — see ``_interrupted_p2_starting_state``.
    """

    root = Path(vault_root)
    journal = _optional_json(root / "System" / ".dex" / "migration-v2-state.json")
    if journal is None:
        return None
    last_completed = journal.get("lastCompleted")
    if (
        journal.get("status") != "starting"
        or journal.get("phase") != "P2"
        or last_completed != "P1"
    ):
        return None
    if (root / ".dex" / "brain.git").exists() or (root / ".dex" / "brain.git").is_symlink():
        return None
    topology = _optional_json(root / "System" / ".dex" / "topology.json")
    if topology and topology.get("topology") == "brain-vault-split":
        return None
    tag = _latest_backup_tag(root)
    if tag is None:
        return None
    return {
        "status": "starting",
        "phase": "P2",
        "lastCompleted": "P1",
        "backup_tag": tag,
    }


def _interrupted_p2_starting_state(vault_root: Path) -> dict[str, Any] | None:
    """Return leftover P2 only when undoing it cannot change notes.

    Explicit ``--rollback`` already refuses a changed HEAD or tracked files.
    Automatic leftover-scan recovery must use the same gate: a preview that
    says notes are not changed cannot then rewind them.
    """

    state = _leftover_p2_journal_shape(vault_root)
    if state is None:
        return None
    try:
        if not _rollback_preview(vault_root)["allowed"]:
            return None
    except BridgeError:
        return None
    return state


def _recover_interrupted_split_preview(state: Mapping[str, Any]) -> dict[str, Any]:
    """Describe the APPLY-gated undo of a leftover P2-starting split."""

    tag = state["backup_tag"]
    return {
        "preview_version": 1,
        "operation": _RECOVER_INTERRUPTED_SPLIT_OPERATION,
        "status": state["status"],
        "phase": state["phase"],
        "lastCompleted": state["lastCompleted"],
        "backup_tag": tag,
        "apply_will": (
            f"Clear leftover scan files from the attempt that made backup "
            f"tag {tag}, then show the usual split preview and wait for "
            "APPLY again. This undo only runs when that backup still matches "
            "HEAD and tracked files are unchanged. Shortcuts stay in place; "
            "Dex will not follow them or write through them. Skills, hooks, "
            "and .claude/worktrees stay on the user side. Your notes are not "
            "changed by this undo."
        ),
    }


def _symlinked_parent_reason(vault_root: Path, relative: str) -> str | None:
    """Return the unsafe-parent sentence when a shortcut sits above this path."""

    unsafe = _unsafe_existing_parent(Path(vault_root), relative)
    if unsafe is not None and unsafe.startswith("symlinked parent "):
        return unsafe
    return None


def _remove_unfollowed_runtime_path(vault_root: Path, relative: str) -> None:
    """Delete one Dex leftover path without following a shortcut."""

    if _symlinked_parent_reason(vault_root, relative) is not None:
        return
    path = Path(vault_root) / relative
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    except OSError as error:
        raise BridgeError(
            f"could not clear leftover split file {path.as_posix()}"
        ) from error
    try:
        if stat.S_ISLNK(info.st_mode):
            return
        if stat.S_ISREG(info.st_mode):
            path.unlink()
        elif stat.S_ISDIR(info.st_mode):
            shutil.rmtree(path)
    except OSError as error:
        raise BridgeError(
            f"could not clear leftover split file {path.as_posix()}"
        ) from error


def _clear_interrupted_split_runtime(vault_root: Path) -> None:
    """Remove leftover split-runtime files. Never follows shortcuts."""

    root = Path(vault_root)
    for relative in _INTERRUPTED_SPLIT_RUNTIME_RELATIVES:
        _remove_unfollowed_runtime_path(root, relative)
    state_directory = root / "System" / ".dex"
    try:
        if (
            state_directory.is_dir()
            and not state_directory.is_symlink()
            and not any(state_directory.iterdir())
        ):
            state_directory.rmdir()
    except OSError:
        pass


def _latest_backup_tag(vault_root: Path) -> str | None:
    try:
        tags = _run_git(
            Path(vault_root),
            "tag",
            "--list",
            "backup-before-dex-update-*",
            "--sort=-creatordate",
        )
    except BridgeError:
        return None
    for line in tags.splitlines():
        candidate = line.strip()
        if candidate:
            return candidate
    return None


def _tree_blob_entries(root: Path, treeish: str) -> tuple[tuple[str, str, str], ...]:
    """Return ``(mode, blob, relative)`` for every blob in a commit or tree."""

    raw = _run_git(root, "ls-tree", "-r", "-z", "--full-tree", treeish)
    entries: list[tuple[str, str, str]] = []
    for record in _nul_paths(raw):
        try:
            metadata, relative = record.split("\t", 1)
            mode, object_type, object_id = metadata.split(" ")
        except ValueError as error:
            raise BridgeError("backup tag tree contains a malformed entry") from error
        if (
            object_type != "blob"
            or mode not in {"100644", "100755", "120000"}
            or not _HEX.fullmatch(object_id)
            or not relative
            or relative.startswith("/")
            or ".." in Path(relative).parts
            or Path(relative).parts[0] == ".git"
        ):
            raise BridgeError("backup tag tree contains an entry Dex will not restore")
        entries.append((mode, object_id, relative))
    return tuple(entries)


def _unlink_worktree_leaf_unfollowed(root: Path, relative: str) -> None:
    """Delete a regular file. Leave shortcuts and real directories in place."""

    if _symlinked_parent_reason(root, relative) is not None:
        return
    path = Path(root) / relative
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    except OSError as error:
        raise BridgeError(
            f"could not clear leftover tracked file {path.as_posix()}"
        ) from error
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return
    try:
        path.unlink()
    except OSError as error:
        raise BridgeError(
            f"could not clear leftover tracked file {path.as_posix()}"
        ) from error


def _ensure_unfollowed_parents(root: Path, relative: str) -> None:
    """Create parent folders for a restore path without following shortcuts."""

    current = Path(root)
    for part in Path(relative).parts[:-1]:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            try:
                current.mkdir()
            except OSError as error:
                raise BridgeError(
                    f"could not recreate folder {current.as_posix()} while restoring"
                ) from error
            continue
        except OSError as error:
            raise BridgeError(
                f"could not recreate folder {current.as_posix()} while restoring"
            ) from error
        if stat.S_ISLNK(info.st_mode):
            raise BridgeError(
                f"shortcut {current.as_posix()} stays in place; Dex will not "
                "follow it or write through it"
            )
        if not stat.S_ISDIR(info.st_mode):
            raise BridgeError(
                f"could not recreate folder {current.as_posix()} while restoring"
            )


def _write_worktree_blob_unfollowed(
    root: Path,
    relative: str,
    mode: str,
    data: bytes,
) -> None:
    """Write one restored blob without Git clean or smudge filters."""

    if _symlinked_parent_reason(root, relative) is not None:
        return
    path = Path(root) / relative
    try:
        if stat.S_ISLNK(path.lstat().st_mode):
            return
    except FileNotFoundError:
        pass
    except OSError as error:
        raise BridgeError(f"could not restore {path.as_posix()}") from error
    _ensure_unfollowed_parents(root, relative)
    _unlink_worktree_leaf_unfollowed(root, relative)
    if path.exists():
        raise BridgeError(f"could not restore {path.as_posix()} over an existing folder")
    if mode == "120000":
        try:
            os.symlink(os.fsdecode(data), path)
        except OSError as error:
            raise BridgeError(f"could not restore shortcut {path.as_posix()}") from error
        return
    permission = 0o755 if mode == "100755" else 0o644
    temporary = path.parent / f".{path.name}.dex-undo-{os.getpid()}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = None
    try:
        descriptor = os.open(temporary, flags, permission)
        view = memoryview(data)
        while view:
            view = view[os.write(descriptor, view) :]
        os.fsync(descriptor)
        os.close(descriptor)
        descriptor = None
        os.replace(temporary, path)
        os.chmod(path, permission)
    except OSError as error:
        raise BridgeError(f"could not restore {path.as_posix()}") from error
    finally:
        if descriptor is not None:
            os.close(descriptor)
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _rollback_preview(root: Path) -> dict[str, Any]:
    """Only the scan-before-conversion state is eligible for CLI rollback."""
    state = _leftover_p2_journal_shape(root)
    vault_marker = root / ".git/dex-vault-v2"
    if state is None or vault_marker.exists() or vault_marker.is_symlink():
        raise BridgeError("rollback is only for a split interrupted at P2 before converting the vault")
    tag = state["backup_tag"]
    commit = _run_git(root, "rev-parse", "--verify", f"{tag}^{{commit}}")
    head = _run_git(root, "rev-parse", "--verify", "HEAD")
    entries = {path: (mode, blob) for mode, blob, path in _tree_blob_entries(root, commit)}
    index: dict[str, tuple[str, str]] = {}
    for record in _nul_paths(_run_git(root, "ls-files", "--stage", "-z")):
        metadata, path = record.split("\t", 1)
        mode, blob, stage = metadata.split(" ")
        if stage != "0":
            raise BridgeError("rollback refused because the Git index contains unresolved changes")
        index[path] = (mode, blob)
    changed = {path for path in entries.keys() | index.keys() if entries.get(path) != index.get(path)}
    for path, (mode, blob) in entries.items():
        target = root / path
        if _unsafe_existing_parent(root, path) is not None or _git_index_mode(target) != mode:
            changed.add(path)
            continue
        if mode == "120000":
            data = os.fsencode(os.readlink(target))
        else:
            data = target.read_bytes()
        header = f"blob {len(data)}\0".encode()
        if hashlib.sha1(header + data).hexdigest() != blob:
            changed.add(path)
    cleanup = []
    for relative in _INTERRUPTED_SPLIT_RUNTIME_RELATIVES:
        target = root / relative
        if _unsafe_existing_parent(root, relative) is None and not target.is_symlink():
            if target.is_file() or target.is_dir():
                cleanup.append(relative)
    tracked_cleanup = [path for path in entries if any(path == item or path.startswith(item + "/") for item in cleanup)]
    return {
        "operation": "rollback-interrupted-split",
        "backup_tag": tag,
        "backup_commit": commit,
        "head": head,
        "changed_tracked_paths": sorted(changed),
        "delete_paths_and_all_their_contents": cleanup,
        "tracked_paths_inside_cleanup": sorted(tracked_cleanup),
        "allowed": head == commit and not changed and not tracked_cleanup,
    }


def _rollback_from_cli(root: Path, *, dry_run: bool) -> Mapping[str, Any]:
    preview = _rollback_preview(root)
    if dry_run:
        return preview
    if not preview["allowed"]:
        print(json.dumps(preview, indent=2, sort_keys=True))
        raise BridgeError(
            "rollback refused: tracked files or commits changed since the backup, or cleanup includes tracked files; nothing was deleted"
        )
    _approved_preview(
        "Rollback will permanently delete the listed leftovers, including any pre-split safety copy. "
        "Do not approve if you need those files.",
        preview,
        _preview_approval_token(preview),
        input_fn=input,
        output_fn=print,
    )
    if _rollback_preview(root) != preview:
        raise BridgeError("rollback preview changed; nothing was deleted. Run the preview again")
    # HEAD, index and tracked bytes already match the backup. Do not reset
    # them at all: a note edited after the check must not be overwritten.
    for relative in preview["delete_paths_and_all_their_contents"]:
        _remove_unfollowed_runtime_path(root, relative)
    return {"rolled_back_to": preview["backup_tag"]}


def _rollback_incomplete_update(
    vault_root: Path,
    service: LifecycleService,
    *,
    output_fn: Callable[[str], None] = print,
) -> Mapping[str, Any]:
    """Clear leftover scan files when the backup still matches this folder.

    The pinned v1.81.16 lifecycle refuses ``--restore``, and a leftover scan
    (status starting, step P2) has no pre-split Git archive — that archive
    is only created later. This undo is the bridge's. It uses the same
    dirty-tree check as explicit ``--rollback``: if HEAD or tracked files
    changed since the backup, it refuses instead of rewinding notes.
    """

    # v1.81.16 cannot restore. Callers still pass the lifecycle service so
    # this signature stays stable; leftover Dex scan files are the undo.
    _ = service
    root = Path(vault_root)
    preview = _rollback_preview(root)
    if not preview["allowed"]:
        raise BridgeError(
            "leftover-scan undo refused: tracked files or commits changed "
            "since the backup; nothing was changed"
        )
    # HEAD, index and tracked bytes already match the backup. Do not reset
    # them: a note edited after the check must not be overwritten.
    _clear_interrupted_split_runtime(root)
    tag = preview["backup_tag"]
    output_fn(f"Cleared leftover scan files. The backup tag {tag} is unchanged.")
    return {"rolled_back_to": tag}


def _nul_paths(raw: str) -> tuple[str, ...]:
    return tuple(path for path in raw.split("\0") if path)


def _git_index_mode(path: Path) -> str | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(info.st_mode):
        return "120000"
    if stat.S_ISREG(info.st_mode):
        return "100755" if info.st_mode & 0o111 else "100644"
    return None


def _hash_worktree_path_without_filters(root: Path, relative: str, mode: str) -> str:
    if mode == "120000":
        target = os.fsencode(os.readlink(Path(root) / relative))
        return _run_git(
            root,
            "hash-object",
            "--no-filters",
            "-w",
            "--stdin",
            input_bytes=target,
        )
    return _run_git(
        root,
        "hash-object",
        "--no-filters",
        "-w",
        "--",
        relative,
    )


def _stage_all_without_clean_filters(root: Path) -> None:
    """Stage every path as it sits on disk. Never run a worktree clean filter.

    Do not ask Git whether a path is dirty. ``status`` and ``ls-files
    --modified`` both convert worktree bytes through ``filter.*.clean``,
    including on racily-clean tracked files, before APPLY's backup tag exists.
    """

    tracked = _nul_paths(_run_git(root, "ls-files", "-z"))
    others = _nul_paths(
        _run_git(root, "ls-files", "-z", "--others", "--exclude-standard")
    )
    deleted: list[str] = []
    records: list[str] = []
    seen: set[str] = set()
    for relative in tracked:
        mode = _git_index_mode(Path(root) / relative)
        if mode is None:
            deleted.append(relative)
            continue
        blob = _hash_worktree_path_without_filters(root, relative, mode)
        records.append(f"{mode} {blob}\t{relative}")
        seen.add(relative)
    if deleted:
        _run_git(root, "update-index", "--force-remove", "--", *deleted)
    for relative in others:
        if relative in seen:
            continue
        mode = _git_index_mode(Path(root) / relative)
        if mode is None:
            continue
        blob = _hash_worktree_path_without_filters(root, relative, mode)
        records.append(f"{mode} {blob}\t{relative}")
    if records:
        _run_git(
            root,
            "update-index",
            "--add",
            "--index-info",
            input_bytes=("\n".join(records) + "\n").encode("utf-8"),
        )


def _backup_vault_before_write(
    vault_root: Path, output_fn: Callable[[str], None]
) -> str | None:
    """Commit outstanding work and tag a rollback point before the first write."""

    root = Path(vault_root)
    tag = "backup-before-dex-update-" + time.strftime("%Y%m%d-%H%M%S")
    try:
        _stage_all_without_clean_filters(root)
        cached = _nul_paths(_run_git(root, "diff", "--cached", "--name-only", "-z"))
        if cached:
            tree = _run_git(root, "write-tree")
            parent = _run_git(root, "rev-parse", "--verify", "HEAD")
            commit = _run_git(
                root,
                "-c",
                "user.name=Dex",
                "-c",
                "user.email=dex-bridge@local",
                "commit-tree",
                tree,
                "-p",
                parent,
                "-m",
                "Auto-save before Dex update",
            )
            _run_git(
                root,
                "update-ref",
                "-m",
                "Auto-save before Dex update",
                "HEAD",
                commit,
            )
    except BridgeError:
        output_fn(
            "Could not save uncommitted notes as a Git commit; tagging the current history instead."
        )
    try:
        _run_git(root, "tag", tag)
    except BridgeError:
        output_fn(
            f"Could not create Git tag {tag}; the update's own snapshot is still the undo path."
        )
        return None
    output_fn(f"Saved a rollback point as Git tag {tag}.")
    return tag


def _pin_blob_bytes(object_root: Path, commit: str, relative: str) -> bytes | None:
    """Return one blob from a pinned commit, or None when that path is absent."""

    if not _HEX.fullmatch(commit):
        raise BridgeError("foundation commit is not a safe identity")
    try:
        blob_id = _run_git(object_root, "rev-parse", "--verify", f"{commit}:{relative}")
    except BridgeError:
        return None
    if not _HEX.fullmatch(blob_id):
        return None
    return _git_blob_bytes(object_root, blob_id)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _regular_file_bytes(path: Path) -> bytes | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None


def _repair_shipped_bytes(
    vault_root: Path,
    pin: ReleasePin,
    relative: str,
) -> bytes | None:
    """Return the bytes this repair will write for one Dex-owned path."""

    brain = Path(vault_root) / ".dex" / "brain.git"
    shipped = _pin_blob_bytes(brain, pin.commit, relative)
    if shipped is None:
        return None
    if relative == _APPLY_UPDATE_RELATIVE:
        return _patch_foundation_apply_update(shipped)
    if relative == _FILESYSTEM_RELATIVE:
        return _patch_foundation_filesystem(shipped)
    if relative == _SERVICE_RELATIVE:
        return _patch_foundation_service(shipped)
    return shipped


_DEX_REPAIR_RELATIVES = _DEX_BOOKKEEPING_RELATIVES + (
    _APPLY_UPDATE_RELATIVE,
    _FILESYSTEM_RELATIVE,
    _SERVICE_RELATIVE,
)


def _bookkeeping_overwrite_items(
    vault_root: Path,
    pin: ReleasePin,
) -> tuple[dict[str, str], ...]:
    """Return Dex bookkeeping and planner files whose live bytes are not the shipped pin."""

    root = Path(vault_root)
    items: list[dict[str, str]] = []
    for relative in _DEX_REPAIR_RELATIVES:
        if _symlinked_parent_reason(root, relative) is not None:
            continue
        shipped = _repair_shipped_bytes(root, pin, relative)
        if shipped is None:
            continue
        live = _regular_file_bytes(root / relative)
        if live == shipped:
            continue
        items.append(
            {
                "path": relative,
                "current_sha256": _sha256_hex(live) if live is not None else "",
                "shipped_sha256": _sha256_hex(shipped),
            }
        )
    return tuple(items)


def _tx_journal_is_finished(journal: Path) -> bool:
    last = None
    try:
        raw = journal.read_bytes()
    except OSError:
        return False
    for line in raw.splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            return False
        if not isinstance(record, dict):
            return False
        last = record.get("event")
    return last in {"COMMITTED", "ROLLED-BACK"}


def _tx_should_move_aside(journal: Path) -> bool:
    """Move leftover preview, refused, and bookkeeping folders. Keep rewind receipts."""

    last = None
    operation = None
    try:
        raw = journal.read_bytes()
    except OSError:
        return True
    for line in raw.splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            return True
        if not isinstance(record, dict):
            return True
        event = record.get("event")
        payload = record.get("payload")
        if event == "BEGIN" and isinstance(payload, dict):
            named = payload.get("operation")
            if isinstance(named, str) and named:
                operation = named
        last = event
    if last == "COMMITTED" and operation in _REWINDABLE_TX_OPERATIONS:
        return False
    return True


def _interrupted_tx_names(vault_root: Path) -> tuple[str, ...]:
    """Return leftover update-folder names under System/.dex/tx/."""

    root = Path(vault_root)
    tx_root = root / _TX_ROOT_RELATIVE
    try:
        info = tx_root.lstat()
    except FileNotFoundError:
        return ()
    except OSError as error:
        raise BridgeError("could not read leftover update folders") from error
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        return ()
    names: list[str] = []
    try:
        with os.scandir(tx_root) as iterator:
            children = sorted(iterator, key=lambda entry: entry.name)
    except OSError as error:
        raise BridgeError("could not list leftover update folders") from error
    for child in children:
        if child.name.startswith("."):
            continue
        try:
            metadata = child.stat(follow_symlinks=False)
        except OSError:
            continue
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            continue
        journal = Path(child.path) / "journal.jsonl"
        try:
            journal_info = journal.lstat()
        except FileNotFoundError:
            names.append(child.name)
            continue
        except OSError:
            names.append(child.name)
            continue
        if stat.S_ISLNK(journal_info.st_mode) or not stat.S_ISREG(journal_info.st_mode):
            names.append(child.name)
            continue
        if _tx_should_move_aside(journal):
            names.append(child.name)
    return tuple(names)


def _bookkeeping_repair_preview(
    vault_root: Path,
    pin: ReleasePin,
    *,
    aside_stamp: str,
) -> dict[str, Any]:
    overwrites = _bookkeeping_overwrite_items(vault_root, pin)
    tx_aside = tuple(
        {
            "from": f"{_TX_ROOT_RELATIVE}/{name}",
            "to": f"{_TX_ASIDE_PREFIX}/{aside_stamp}/{name}",
        }
        for name in _interrupted_tx_names(vault_root)
    )
    return {
        "operation": "repair-foundation-bookkeeping",
        "foundation": pin.identity(),
        "overwrites": [dict(item) for item in overwrites],
        "tx_aside": [dict(item) for item in tx_aside],
    }


def _move_unfollowed_directory(root: Path, source_relative: str, dest_relative: str) -> None:
    """Move one real directory. Never follow a shortcut. Never delete."""

    if _symlinked_parent_reason(root, source_relative) is not None:
        return
    if _unsafe_existing_parent(root, dest_relative) is not None:
        raise BridgeError(
            f"cannot move leftover update folder {source_relative} aside safely"
        )
    source = Path(root) / source_relative
    dest = Path(root) / dest_relative
    try:
        info = source.lstat()
    except FileNotFoundError:
        return
    except OSError as error:
        raise BridgeError(
            f"could not move leftover update folder {source_relative}"
        ) from error
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        return
    _ensure_unfollowed_parents(root, dest_relative)
    if dest.exists() or dest.is_symlink():
        raise BridgeError(
            f"leftover update folder aside path already exists: {dest_relative}"
        )
    try:
        os.rename(source, dest)
    except OSError as error:
        raise BridgeError(
            f"could not move leftover update folder {source_relative} aside"
        ) from error


def _apply_bookkeeping_repair(
    vault_root: Path,
    pin: ReleasePin,
    preview: Mapping[str, Any],
) -> None:
    root = Path(vault_root)
    for item in preview.get("overwrites", ()):
        if not isinstance(item, Mapping):
            raise BridgeError("bookkeeping repair preview is malformed")
        relative = item.get("path")
        if not isinstance(relative, str) or relative not in _DEX_REPAIR_RELATIVES:
            raise BridgeError("bookkeeping repair preview names an unsafe path")
        shipped = _repair_shipped_bytes(root, pin, relative)
        if shipped is None or _sha256_hex(shipped) != item.get("shipped_sha256"):
            raise BridgeError(
                f"shipped Dex bookkeeping for {relative} changed after the preview"
            )
        _write_worktree_blob_unfollowed(root, relative, "100644", shipped)
    for item in preview.get("tx_aside", ()):
        if not isinstance(item, Mapping):
            raise BridgeError("bookkeeping repair preview is malformed")
        source = item.get("from")
        dest = item.get("to")
        if (
            not isinstance(source, str)
            or not isinstance(dest, str)
            or not source.startswith(_TX_ROOT_RELATIVE + "/")
            or not dest.startswith(_TX_ASIDE_PREFIX + "/")
        ):
            raise BridgeError("bookkeeping repair preview names an unsafe update folder")
        _move_unfollowed_directory(root, source, dest)


def _emit_bookkeeping_repair_report(
    preview: Mapping[str, Any],
    output_fn: Callable[[str], None],
) -> None:
    overwrites = tuple(
        item["path"]
        for item in preview.get("overwrites", ())
        if isinstance(item, Mapping) and isinstance(item.get("path"), str)
    )
    tx_aside = tuple(
        f"{item['from']} → {item['to']}"
        for item in preview.get("tx_aside", ())
        if isinstance(item, Mapping)
        and isinstance(item.get("from"), str)
        and isinstance(item.get("to"), str)
    )
    output_fn(
        "This notes folder is already on Dex "
        + str(preview.get("foundation", {}).get("version", FOUNDATION.version))
        + ". Dex will now put its own bookkeeping files and update planner "
        "back to the copy that keeps your customised files."
    )
    _emit_file_group(
        "Dex-owned bookkeeping and update-planner files this repair will overwrite"
        f" ({len(overwrites)}):",
        overwrites,
        output_fn,
    )
    _emit_file_group(
        "Leftover preview or refused update folders Dex will move aside, not delete"
        f" ({len(tx_aside)}):",
        tx_aside,
        output_fn,
    )


def _repair_foundation_bookkeeping(
    vault_root: Path,
    pin: ReleasePin = FOUNDATION,
    *,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
    quiet_if_current: bool = False,
) -> Mapping[str, Any]:
    """Rewrite catalog-bound Dex files on a vault already at the foundation pin."""

    root = _validate_vault(vault_root)
    _repair_relocated_split(root)
    if not _foundation_is_installed(root, pin):
        raise BridgeError(
            "this notes folder is not yet on Dex "
            f"v{pin.version}; run the rescue without --repair-bookkeeping first"
        )
    aside_stamp = time.strftime("%Y%m%d-%H%M%S")
    preview = _bookkeeping_repair_preview(root, pin, aside_stamp=aside_stamp)
    if not preview["overwrites"] and not preview["tx_aside"]:
        if not quiet_if_current:
            output_fn(
                "Dex-owned bookkeeping and the update planner already match v"
                + pin.version
                + ". Nothing to repair."
            )
        return {"repair": "already-current", "preview": preview}
    _emit_bookkeeping_repair_report(preview, output_fn)
    preview, _token = _approved_preview(
        "Dex will overwrite only those Dex-owned bookkeeping and update-planner "
        "files and move leftover preview or refused update folders aside. Notes, "
        "skills, hooks, and shortcuts stay where they are.",
        preview,
        _preview_approval_token(preview),
        input_fn=input_fn,
        output_fn=output_fn,
    )
    _backup_vault_before_write(root, output_fn)
    _apply_bookkeeping_repair(root, pin, preview)
    output_fn(
        "Dex-owned bookkeeping and the update planner now match v"
        + pin.version
        + ". The previous copies are in the Git backup tag. "
        "Run /dex-update next using this notes folder's own Python at "
        ".venv/bin/python — not system python3."
    )
    return {"repair": "applied", "preview": preview}


def run_bridge(
    vault_root: Path,
    service: LifecycleService,
    *,
    pin: ReleasePin = FOUNDATION,
    fetch_foundation: Callable[[Path, ReleasePin], None] = _fetch_foundation_into_brain,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> Mapping[str, Any]:
    """Run the approved rescue steps through the foundation service."""
    root = _validate_vault(vault_root)
    # Before the read-only notice below, because a vault that has moved gets one
    # line of local runtime state put right and says so. Idempotent, silent, and
    # a no-op for every vault that has not moved; main() has normally done it
    # already, and this covers callers that enter here directly.
    _repair_relocated_split(root)
    _progress("Checking this Dex install (read-only)...")
    # This local ref is the authoritative resume marker. Check it before
    # importing/calling lifecycle code or attempting any network operation: a
    # completed bridge must work offline and must not be disturbed merely
    # because the stable channel has subsequently advanced.
    if _foundation_is_installed(root, pin):
        repair = _repair_foundation_bookkeeping(
            root,
            pin,
            input_fn=input_fn,
            output_fn=output_fn,
            quiet_if_current=True,
        )
        completed = _completed_bridge_result(
            pin,
            _complete_mcp_registration(
                root,
                service,
                input_fn=input_fn,
                output_fn=output_fn,
            ),
        )
        return {**completed, "bookkeeping_repair": dict(repair)}

    authorization = _legacy_topology_authorization(root)
    _emit_customisation_register(root, authorization, output_fn)
    leftover = _leftover_p2_journal_shape(root)
    if leftover is not None:
        rollback = _rollback_preview(root)
        if not rollback["allowed"]:
            raise BridgeError(
                "the last split stopped at the scan step, but tracked files "
                "or commits changed since the backup. Nothing was changed. "
                "Run with --rollback --dry-run to see the list."
            )
        recovery_preview = _recover_interrupted_split_preview(leftover)
        _approved_preview(
            "The last split stopped at the scan step after the snapshot. "
            "Typing APPLY clears leftover scan files from that attempt "
            "(only because the backup still matches this notes folder), "
            "then continues with a fresh split preview.",
            recovery_preview,
            _preview_approval_token(recovery_preview),
            input_fn=input_fn,
            output_fn=output_fn,
        )
        if _rollback_preview(root) != rollback:
            raise BridgeError(
                "leftover-scan preview changed; nothing was changed. "
                "Run the rescue again"
            )
        _rollback_incomplete_update(root, service, output_fn=output_fn)
        if _interrupted_p2_starting_state(root) is not None:
            raise BridgeError(
                "the stuck split was not cleared; Dex stopped without "
                "changing your notes"
            )
    backed_up = False

    def ensure_backup() -> None:
        nonlocal backed_up
        if backed_up:
            return
        _backup_vault_before_write(root, output_fn)
        backed_up = True

    topology = service.build_and_preview_topology_migration(root)
    preview = topology.get("preview")
    # Foundation v1.80.5 calls a completed conversion ``post-split`` and still
    # returns a read-only status document. Older service shapes used
    # ``brain-vault-split`` with no preview. Neither has an approval token, so
    # neither is an operation the bridge may repeat.
    if topology.get("topology") in {"brain-vault-split", "post-split"} and topology.get("approval_token") is None:
        topology_receipt: Mapping[str, Any] = {"skipped": "already-brain-vault-split"}
    else:
        if not isinstance(preview, Mapping):
            raise BridgeError("foundation could not produce a topology preview")
        preview, token = _approved_preview(
            "Dex will first separate its code from your notes.",
            preview,
            topology.get("approval_token"),
            input_fn=input_fn,
            output_fn=output_fn,
        )
        ensure_backup()
        # Older converters include backup-derived details in their report.
        # Only a report the person has seen and approved may reach execution.
        refreshed = service.build_and_preview_topology_migration(root)
        refreshed_preview = refreshed.get("preview")
        refreshed_token = refreshed.get("approval_token")
        if not isinstance(refreshed_preview, Mapping) or not isinstance(refreshed_token, str) or not refreshed_token:
            raise BridgeError("Dex could not verify the split report after the backup step")
        if refreshed_preview != preview:
            preview, token = _approved_preview(
                "The split report changed after the backup step. Review the updated report before continuing.",
                refreshed_preview,
                refreshed_token,
                input_fn=input_fn,
                output_fn=output_fn,
                upon_refusal="the split did not start",
            )
        elif refreshed_token != token:
            raise BridgeError("the split approval no longer matches the displayed report; the split did not start")
        try:
            topology_receipt = service.execute_approved_topology_migration(root, preview, token)
        except BridgeError as error:
            tag = _latest_backup_tag(root)
            hint = (
                " Run this rescue again to continue, or run it with --rollback"
                + (f" to return to {tag}." if tag else ".")
            )
            raise BridgeError(f"{error}{hint}") from error

    # This fetch touches only Dex's private code store. The following preview is
    # still the sole authority for every vault-content write.
    _progress(f"Fetching pinned Dex release v{pin.version} (network; this can take a minute)...")
    fetch_foundation(root, pin)
    _progress(
        "Building the exact update preview — nothing is written yet. "
        "This reads every release file and can take a few minutes on a large vault..."
    )
    delivery = service.build_and_preview_delivered_release(root, pin.identity())
    release_preview = delivery.get("preview")
    if not isinstance(release_preview, Mapping):
        raise BridgeError("foundation could not produce a delivered-release preview")
    _emit_customisation_register(
        root,
        authorization if authorization is not None else _legacy_topology_authorization(root),
        output_fn,
        write_paths=_preview_write_paths(release_preview),
        honour_report=getattr(service, "delivery_honour_report", None),
    )
    _emit_delivery_honour_report(
        getattr(service, "delivery_honour_report", None),
        output_fn,
    )
    _emit_symlinked_parent_keeps(service, output_fn)
    release_preview, release_token = _approved_preview(
        f"Dex will now install verified foundation v{pin.version}.",
        release_preview,
        delivery.get("approval_token"),
        input_fn=input_fn,
        output_fn=output_fn,
    )
    ensure_backup()
    delivery_receipt = service.execute_approved_delivered_release(root, release_preview, release_token)

    mcp_registration_receipt = _complete_mcp_registration(
        root,
        service,
        input_fn=input_fn,
        output_fn=output_fn,
    )

    return {
        "foundation": pin.identity(),
        "topology_receipt": dict(topology_receipt),
        "delivery_receipt": dict(delivery_receipt),
        "mcp_registration_receipt": dict(mcp_registration_receipt),
    }


def _own_this_process_logging() -> None:
    """Keep imported Dex code's logging out of the bridge's own output.

    The bridge's stderr is a user-facing surface: every stage it narrates, and
    every way it can stop, is a plain sentence written with ``print``. It uses
    no logger of its own. The pinned foundation release it imports does, and
    warned through the root logger as a side effect of being imported, which put
    ``VAULT_PATH not set — falling back to cwd()`` in front of the bridge's first
    check, where it is both alarming and irrelevant. That release cannot be
    changed after the fact.

    An entry point is the right place to decide where log output goes, so this
    one decides: attaching a handler to the root logger stops Python's
    last-resort handler writing library records to stderr. No bridge diagnostic
    travels this way, so none is suppressed.
    """
    logging.getLogger().addHandler(logging.NullHandler())


def main(argv: list[str] | None = None) -> int:
    _own_this_process_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, default=Path.cwd(), help="old Dex vault (defaults to current directory)")
    parser.add_argument(
        "--rollback",
        action="store_true",
        help="clear an interrupted P2 scan after preview and approval (never reset tracked files)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="list rollback changes and cleanup targets without deleting anything (requires --rollback)",
    )
    parser.add_argument(
        "--repair-bookkeeping",
        action="store_true",
        help=(
            "on a notes folder already at v1.81.16, rewrite Dex-owned catalog "
            "bookkeeping files to the shipped copy and move leftover update "
            "folders aside"
        ),
    )
    args = parser.parse_args(argv)
    if args.rollback and args.repair_bookkeeping:
        parser.error("--rollback and --repair-bookkeeping cannot be used together")
    if args.dry_run and not args.rollback:
        parser.error("--dry-run requires --rollback")
    if sys.platform.startswith("win"):
        parser.error(
            "this one-time bridge is for Dex vaults created before v1.80 on macOS or Linux. "
            "A Dex installed on Windows does not need it: run /dex-update instead. "
            "A pre-v1.80 vault cannot be moved to Windows with this tool; start from a fresh "
            "Windows install and copy your notes across."
        )
    try:
        _trusted_git_binary()
        vault = _validate_vault(args.vault)
        if args.rollback:
            result = _rollback_from_cli(vault, dry_run=args.dry_run)
            if not args.dry_run:
                print("The interrupted split leftovers listed in the preview were cleared.")
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0
        # Put a moved vault's recorded location right before anything reads it:
        # the resume check below and the pinned foundation both compare it, and
        # both shipped before relocation was understood as routine.
        _repair_relocated_split(vault)
        # A completed bridge has all durable state locally.  Check before
        # selecting the old virtualenv or downloading source so resuming it is
        # genuinely offline and independent of a later stable-channel change.
        if _foundation_is_installed(vault, FOUNDATION):
            _reexec_in_installed_runtime(
                vault,
                sys.argv[1:] if argv is None else argv,
            )
            loaded = _load_lifecycle_service(vault)
            if args.repair_bookkeeping:
                result = _repair_foundation_bookkeeping(vault, FOUNDATION)
            else:
                result = run_bridge(vault, loaded)
        else:
            _reexec_in_installed_runtime(vault, sys.argv[1:] if argv is None else argv)
            temporary, source = acquire_foundation_source()
            try:
                loaded = _load_lifecycle_service(source)
                if args.repair_bookkeeping:
                    result = _repair_foundation_bookkeeping(vault, FOUNDATION)
                else:
                    result = run_bridge(vault, loaded)
            finally:
                temporary.cleanup()
    except (BridgeError, EOFError, OSError, RuntimeError) as error:
        # EOFError belongs here as a backstop: every approval gate converts it
        # into a plain BridgeError sentence, and no gate may ever be able to
        # reach the user as a traceback instead.
        print(f"Dex update bridge stopped safely: {error}", file=sys.stderr)
        return 1
    if args.repair_bookkeeping:
        print("Bookkeeping repair finished. Run /dex-update next using .venv/bin/python — not system python3.")
    else:
        print(
            "Stage one of two is complete: this Dex install is now on foundation "
            f"v{FOUNDATION.version}, a release from 4 August 2026. Run /dex-update "
            "next to come up to the current release — that is an ordinary update "
            "and you can repeat it whenever you like. Use this notes folder's "
            "own Python at .venv/bin/python, not system python3."
        )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
