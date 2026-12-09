"""Focused contracts for the one-time lifecycle-era updater bridge."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import venv
from collections import namedtuple
from pathlib import Path
from types import ModuleType

import pytest

from core.lifecycle import service as lifecycle_service
from core.transaction.engine import PlanRejected
from scripts import dex_update_bridge as bridge

BRIDGE_SOURCE = Path(bridge.__file__).resolve()


class _Service:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def build_and_preview_topology_migration(self, vault_root: Path):
        self.calls.append("topology-preview")
        return {"preview": {"step": "topology"}, "approval_token": "topology-token"}

    def execute_approved_topology_migration(self, vault_root: Path, preview, approved_token: str):
        self.calls.append(f"topology-execute:{approved_token}")
        assert preview == {"step": "topology"}
        return {"receipt": "topology"}

    def build_and_preview_delivered_release(self, vault_root: Path, release):
        self.calls.append("release-preview")
        assert release == bridge.FOUNDATION.identity()
        return {"preview": {"step": "release"}, "approval_token": "release-token"}

    def execute_approved_delivered_release(self, vault_root: Path, preview, approved_token: str):
        self.calls.append(f"release-execute:{approved_token}")
        assert preview == {"step": "release"}
        return {"receipt": "release"}

    def build_and_preview_mcp_registration(self, vault_root: Path):
        self.calls.append("mcp-preview")
        return {
            "needed": True,
            "preview": {"step": "mcp-registration"},
            "approval_token": "mcp-token",
        }

    def execute_approved_mcp_registration(
        self,
        vault_root: Path,
        preview,
        approved_token: str,
    ):
        self.calls.append(f"mcp-execute:{approved_token}")
        assert preview == {"step": "mcp-registration"}
        return {"receipt": "mcp-registration"}



class _SplitService(_Service):
    def build_and_preview_topology_migration(self, vault_root: Path):
        self.calls.append("topology-preview")
        return {
            "topology": "post-split",
            "preview": {"status": "already complete"},
            "approval_token": None,
        }


def _vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    (vault / ".git").mkdir(parents=True)
    (vault / ".dex" / "brain.git").mkdir(parents=True)
    (vault / "System").mkdir()
    return vault


def _completed_vault(tmp_path: Path) -> Path:
    vault = _vault(tmp_path)
    (vault / "System" / ".dex").mkdir()
    (vault / "System" / ".dex" / "topology.json").write_text(
        '{"topology":"brain-vault-split","vaultGitDir":".git",'
        '"brainGitDir":".dex/brain.git","installedRelease":"'
        + bridge.FOUNDATION.commit
        + '","environment":{"DEX_VAULT":"'
        + str(vault)
        + '"}}\n',
        encoding="utf-8",
    )
    (vault / ".git" / "dex-vault-v2").write_text('{"role":"vault"}\n', encoding="utf-8")
    (vault / ".dex" / "brain.git" / "dex-brain-v2").write_text(
        '{"role":"brain","installed":"' + bridge.FOUNDATION.commit + '"}\n',
        encoding="utf-8",
    )
    return vault


def _foundation_topology_adapter(
    tmp_path: Path,
) -> tuple[bridge._FoundationLifecycleService, ModuleType, Path, Path]:
    source = tmp_path / "foundation"
    migrator = source / bridge._TOPOLOGY_MIGRATOR_RELATIVE
    migrator.parent.mkdir(parents=True)
    migrator.write_text("'use strict';\n", encoding="utf-8")
    vault = _vault(tmp_path)
    engine = ModuleType("test_foundation_engine")
    engine.TOPOLOGY_MIGRATOR_RELATIVE = bridge._TOPOLOGY_MIGRATOR_RELATIVE

    def original_state(_vault_root: Path) -> str:
        return "invalid-combined"

    def original_command(_vault_root: Path, _mode: str) -> list[str]:
        raise RuntimeError("vault migrator was rejected")

    def original_run(vault_root: Path, mode: str):
        return subprocess.run(
            engine._migrator_command(vault_root, mode),
            cwd=vault_root,
            capture_output=True,
            text=True,
            check=False,
        )

    engine.topology_state = original_state
    engine._migrator_command = original_command
    engine._run_topology_migrator = original_run
    apply_update = ModuleType("test_foundation_apply_update")
    apply_update._tree_entries = lambda *_arguments: ()
    apply_update._verify_manifest = lambda *_arguments: None
    apply_update.portable_contract = ModuleType("test_portable_contract")
    apply_update.portable_contract.ContractViolation = RuntimeError
    apply_update.TreeEntry = tuple
    apply_update.deliver_latest_release = lambda vault_root, **_kwargs: {
        "status": "delivered",
        "vault": str(vault_root),
    }

    class Service:
        @staticmethod
        def _envelope(**values: object) -> dict[str, object]:
            return {"api_version": "1.0.0", **values}

        def build_and_preview_topology_migration(self, vault_root: Path):
            state = engine.topology_state(vault_root)
            return {
                "topology": state,
                "command": (
                    engine._migrator_command(vault_root, "--dry-run")
                    if state == "combined"
                    else None
                ),
            }

        def execute_approved_topology_migration(
            self,
            vault_root: Path,
            _preview,
            _approved_token: str,
        ):
            state = engine.topology_state(vault_root)
            return {
                "topology": state,
                "commands": [
                    engine._migrator_command(vault_root, "--auto"),
                    engine._migrator_command(vault_root, "--resume"),
                ],
            }

        def build_and_preview_delivered_release(self, vault_root: Path, release):
            return {"vault": str(vault_root), "release": release}

        def deliver_latest_release(self, vault_root: Path):
            return {"status": "delivered", "vault": str(vault_root)}

        def execute_approved_delivered_release(
            self,
            vault_root: Path,
            preview,
            approved_token: str,
        ):
            return {
                "vault": str(vault_root),
                "preview": preview,
                "approval_token": approved_token,
            }

    return (
        bridge._FoundationLifecycleService(
            Service(),
            engine,
            apply_update,
            source,
        ),
        engine,
        vault,
        migrator,
    )


def test_foundation_pin_is_closed_and_uses_only_the_release_channel() -> None:
    assert bridge.FOUNDATION.identity() == {
        "tag": "dist/release/v1.81.16-281202d",
        "tag_object": "6abd259c87bf88519fd8b0bfa863cb99b959660f",
        "commit": "281202dcc10a41540c5f72bd6b47bd7d7dcc776d",
        "tree": "6725b11a8756b04ba7d6b26399ab90eb75f43af0",
        "version": "1.81.16",
        "channel": "stable",
    }


def test_foundation_fetch_survives_public_release_channel_advancing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The immutable first hop must still work after its follow-up is public."""

    vault = _vault(tmp_path)
    pin = bridge.FOUNDATION
    follow_up_commit = "b17ef028ce3fa8ec3ea3973688b9d392e4166a17"
    calls: list[tuple[str, ...]] = []
    private_release_ref = follow_up_commit

    def run_git(
        _directory: Path,
        *arguments: str,
        timeout_seconds: float = 90.0,
    ) -> str:
        del timeout_seconds
        nonlocal private_release_ref
        calls.append(arguments)
        if arguments == (
            "update-ref",
            "refs/remotes/upstream/release",
            pin.commit,
        ):
            private_release_ref = pin.commit
            return ""
        if arguments == ("rev-parse", "--verify", f"refs/tags/{pin.tag}"):
            return pin.tag_object
        if arguments == ("rev-parse", "--verify", f"{pin.tag}^{{commit}}"):
            return pin.commit
        if arguments == ("rev-parse", "--verify", f"{pin.tag}^{{tree}}"):
            return pin.tree
        if arguments == (
            "rev-parse",
            "--verify",
            "refs/remotes/upstream/release^{commit}",
        ):
            return private_release_ref
        return ""

    monkeypatch.setattr(bridge, "_run_git", run_git)

    bridge._fetch_foundation_into_brain(vault, pin)

    fetch = next(arguments for arguments in calls if arguments[0] == "fetch")
    assert "+refs/heads/release:refs/remotes/upstream/release" not in fetch
    assert (
        "update-ref",
        "refs/remotes/upstream/release",
        pin.commit,
    ) in calls


def test_public_foundation_fetch_retries_one_closed_network_failure_then_succeeds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcomes: list[bridge.BridgeError | None] = [
        bridge.BridgeError(
            "fatal: unable to access the public release: Could not resolve host: github.com"
        ),
        None,
    ]
    calls: list[tuple[str, ...]] = []
    timeouts: list[float] = []
    sleeps: list[float] = []

    def run_git(
        _directory: Path,
        *arguments: str,
        timeout_seconds: float = 90.0,
    ) -> str:
        calls.append(arguments)
        timeouts.append(timeout_seconds)
        outcome = outcomes.pop(0)
        if outcome is not None:
            raise outcome
        return ""

    monkeypatch.setattr(bridge, "_run_git", run_git)
    monkeypatch.setattr(bridge.time, "sleep", sleeps.append)

    bridge._fetch_public_foundation_tag(tmp_path, bridge.FOUNDATION)

    assert len(calls) == 2
    assert calls[0] == calls[1]
    assert calls[0][-2:] == (
        bridge.OFFICIAL_REMOTE,
        f"refs/tags/{bridge.FOUNDATION.tag}:refs/tags/{bridge.FOUNDATION.tag}",
    )
    assert 0 < timeouts[1] <= timeouts[0] <= bridge._PUBLIC_FOUNDATION_FETCH_TOTAL_SECONDS
    assert sleeps == [bridge._PUBLIC_FOUNDATION_FETCH_RETRY_DELAY_SECONDS]


def test_public_foundation_fetch_preserves_transient_error_when_retry_delay_exceeds_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failure = bridge.BridgeError("connection timed out")
    calls: list[tuple[str, ...]] = []
    sleeps: list[float] = []
    monotonic = iter((100.0, 100.0, 189.95, 190.0))

    def run_git(
        _directory: Path,
        *arguments: str,
        timeout_seconds: float = 90.0,
    ) -> str:
        del timeout_seconds
        calls.append(arguments)
        raise failure

    monkeypatch.setattr(bridge, "_run_git", run_git)
    monkeypatch.setattr(bridge.time, "monotonic", lambda: next(monotonic))
    monkeypatch.setattr(bridge.time, "sleep", sleeps.append)

    with pytest.raises(bridge.BridgeError) as raised:
        bridge._fetch_public_foundation_tag(tmp_path, bridge.FOUNDATION)

    assert raised.value is failure
    assert len(calls) == 1
    assert sleeps == []


def test_public_foundation_fetch_stops_after_two_closed_network_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcomes = iter(
        (
            bridge.BridgeError("temporary failure in name resolution"),
            bridge.BridgeError("connection timed out"),
        )
    )
    calls: list[tuple[str, ...]] = []
    sleeps: list[float] = []

    def run_git(
        _directory: Path,
        *arguments: str,
        timeout_seconds: float = 90.0,
    ) -> str:
        del timeout_seconds
        calls.append(arguments)
        raise next(outcomes)

    monkeypatch.setattr(bridge, "_run_git", run_git)
    monkeypatch.setattr(bridge.time, "sleep", sleeps.append)

    with pytest.raises(bridge.BridgeError, match="^connection timed out$"):
        bridge._fetch_public_foundation_tag(tmp_path, bridge.FOUNDATION)

    assert len(calls) == 2
    assert sleeps == [bridge._PUBLIC_FOUNDATION_FETCH_RETRY_DELAY_SECONDS]


def test_public_foundation_fetch_does_not_retry_non_network_git_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []
    sleeps: list[float] = []

    def run_git(
        _directory: Path,
        *arguments: str,
        timeout_seconds: float = 90.0,
    ) -> str:
        del timeout_seconds
        calls.append(arguments)
        raise bridge.BridgeError("fatal: repository not found")

    monkeypatch.setattr(bridge, "_run_git", run_git)
    monkeypatch.setattr(bridge.time, "sleep", sleeps.append)

    with pytest.raises(bridge.BridgeError, match="^fatal: repository not found$"):
        bridge._fetch_public_foundation_tag(tmp_path, bridge.FOUNDATION)

    assert len(calls) == 1
    assert sleeps == []


def test_both_public_foundation_fetch_sites_use_the_bounded_retry_helper(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    helper_calls: list[tuple[Path, bridge.ReleasePin]] = []

    def fetch_public_foundation_tag(repository: Path, pin: bridge.ReleasePin) -> None:
        helper_calls.append((repository, pin))

    def run_git(_directory: Path, *arguments: str) -> str:
        if arguments == ("rev-parse", "--verify", f"refs/tags/{bridge.FOUNDATION.tag}"):
            return bridge.FOUNDATION.tag_object
        if arguments == ("rev-parse", "--verify", f"{bridge.FOUNDATION.tag}^{{commit}}"):
            return bridge.FOUNDATION.commit
        if arguments == ("rev-parse", "--verify", f"{bridge.FOUNDATION.tag}^{{tree}}"):
            return bridge.FOUNDATION.tree
        if arguments == (
            "rev-parse",
            "--verify",
            "refs/remotes/upstream/release^{commit}",
        ):
            return bridge.FOUNDATION.commit
        return ""

    monkeypatch.setattr(bridge, "_fetch_public_foundation_tag", fetch_public_foundation_tag)
    monkeypatch.setattr(bridge, "_run_git", run_git)

    temporary, _source = bridge.acquire_foundation_source()
    try:
        bridge._fetch_foundation_into_brain(_vault(tmp_path), bridge.FOUNDATION)
    finally:
        temporary.cleanup()

    assert [(repository.name, pin) for repository, pin in helper_calls] == [
        ("evidence.git", bridge.FOUNDATION),
        ("brain.git", bridge.FOUNDATION),
    ]


def test_legacy_topology_pin_is_closed_to_exact_v1201_release() -> None:
    assert bridge.LEGACY_TOPOLOGY_FOUNDATION == bridge.LegacyTopologyPin(
        tag="v1.20.1",
        tag_object="3f7338dbe21ec98c015a3c8417d037cdd51b517d",
        commit="9e6f35d3282cb354008a4e7372b1cdb1d469ad3d",
        tree="b781bb94e417b2873d057a5a417d8c666a360bca",
    )


def _write_v1201_archive_marker(
    archive: Path,
    pin: bridge.LegacyTopologyPin,
    head: str,
) -> None:
    (archive / bridge._PRE_SPLIT_ARCHIVE_MARKER).write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "migrationId": "2026-08-03T00:00:00.000Z",
                "preSplitHead": head,
                "releaseCommit": pin.commit,
            }
        )
        + "\n",
        encoding="utf-8",
    )


def test_completed_split_proves_v1201_only_from_exact_archive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault = _vault(tmp_path)
    archive = vault / ".dex" / "pre-split-archive.git"
    archive.mkdir()
    pin = bridge.LEGACY_TOPOLOGY_FOUNDATION
    head = "f" * 40
    _write_v1201_archive_marker(archive, pin, head)
    values = {
        (
            "for-each-ref",
            "--format=%(objectname)",
            f"refs/tags/{pin.tag}",
        ): pin.tag_object,
        ("cat-file", "-t", pin.tag_object): "tag",
        ("rev-parse", "--verify", f"{pin.tag}^{{commit}}"): pin.commit,
        ("rev-parse", "--verify", f"{pin.tag}^{{tree}}"): pin.tree,
        ("rev-parse", "--verify", "HEAD^{commit}"): head,
        ("merge-base", "--is-ancestor", pin.commit, head): "",
    }
    ancestry_ok = True

    def run_git(root: Path, *arguments: str) -> str:
        if root != archive:
            pytest.fail("only the verified archive may be inspected")
        if arguments[0] == "merge-base" and not ancestry_ok:
            raise bridge.BridgeError("not an ancestor")
        return values[arguments]

    monkeypatch.setattr(bridge, "_run_git", run_git)

    assert bridge._archive_has_exact_v1201_origin(vault) is True

    values[("rev-parse", "--verify", f"{pin.tag}^{{tree}}")] = "0" * 40
    assert bridge._archive_has_exact_v1201_origin(vault) is False


def test_completed_split_accepts_exact_pinned_commit_when_archive_tag_was_pruned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault = _vault(tmp_path)
    archive = vault / ".dex" / "pre-split-archive.git"
    archive.mkdir()
    pin = bridge.LEGACY_TOPOLOGY_FOUNDATION
    head = "f" * 40
    _write_v1201_archive_marker(archive, pin, head)
    values = {
        (
            "for-each-ref",
            "--format=%(objectname)",
            f"refs/tags/{pin.tag}",
        ): "",
        ("cat-file", "-t", pin.commit): "commit",
        ("rev-parse", "--verify", f"{pin.commit}^{{commit}}"): pin.commit,
        ("rev-parse", "--verify", f"{pin.commit}^{{tree}}"): pin.tree,
        ("rev-parse", "--verify", "HEAD^{commit}"): head,
        ("merge-base", "--is-ancestor", pin.commit, head): "",
    }
    ancestry_ok = True

    def run_git(root: Path, *arguments: str) -> str:
        if root != archive:
            pytest.fail("only the verified archive may be inspected")
        if arguments[0] == "merge-base" and not ancestry_ok:
            raise bridge.BridgeError("not an ancestor")
        return values[arguments]

    monkeypatch.setattr(bridge, "_run_git", run_git)

    assert bridge._archive_has_exact_v1201_origin(vault) is True

    values[("rev-parse", "--verify", f"{pin.commit}^{{tree}}")] = "0" * 40
    assert bridge._archive_has_exact_v1201_origin(vault) is False
    values[("rev-parse", "--verify", f"{pin.commit}^{{tree}}")] = pin.tree
    values[("cat-file", "-t", pin.commit)] = "blob"
    assert bridge._archive_has_exact_v1201_origin(vault) is False
    values[("cat-file", "-t", pin.commit)] = "commit"
    ancestry_ok = False
    assert bridge._archive_has_exact_v1201_origin(vault) is False

    marker = json.loads(
        (archive / bridge._PRE_SPLIT_ARCHIVE_MARKER).read_text(encoding="utf-8")
    )
    marker["releaseCommit"] = "0" * 40
    (archive / bridge._PRE_SPLIT_ARCHIVE_MARKER).write_text(
        json.dumps(marker) + "\n",
        encoding="utf-8",
    )
    assert bridge._archive_has_exact_v1201_origin(vault) is False


def test_exact_v1201_bridge_reconciles_dormant_qmd_in_approved_mcp_transaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    adapter._service = lifecycle_service
    subprocess.run(["git", "init", "--quiet"], cwd=vault, check=True)
    subprocess.run(["git", "config", "user.name", "Dex Tests"], cwd=vault, check=True)
    subprocess.run(
        ["git", "config", "user.email", "tests@example.com"],
        cwd=vault,
        check=True,
    )
    original = {
        "mcpServers": {
            "qmd": {"command": "qmd", "args": ["mcp"]},
            "user-server": {
                "type": "http",
                "url": "https://example.com/mcp",
            },
        },
        "userSetting": {"preserve": True},
    }
    (vault / ".mcp.json").write_text(
        json.dumps(original, indent=2) + "\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", ".mcp.json"], cwd=vault, check=True)
    subprocess.run(
        ["git", "commit", "--quiet", "-m", "legacy MCP config"],
        cwd=vault,
        check=True,
    )
    monkeypatch.setattr(
        adapter,
        "_v1201_origin_is_proven",
        lambda _root: True,
        raising=False,
    )
    monkeypatch.setattr(
        bridge,
        "_optional_qmd_executable",
        lambda: None,
        raising=False,
    )

    registration = adapter.build_and_preview_mcp_registration(vault)

    assert registration["needed"] is True
    assert registration["preview"]["registration"]["action"] == (
        "add-current-and-remove-dormant-qmd"
    )
    assert registration["preview"]["purpose"] == "legacy-qmd-reconciliation"
    assert registration["preview"]["compatibility"] == {
        "action": "remove-dormant-legacy-registration",
        "server_name": "qmd",
    }
    receipt = adapter.execute_approved_mcp_registration(
        vault,
        registration["preview"],
        registration["approval_token"],
    )
    assert receipt["receipt"]["purpose"] == "legacy-qmd-reconciliation"
    updated = json.loads((vault / ".mcp.json").read_text(encoding="utf-8"))
    assert "qmd" not in updated["mcpServers"]
    assert "customization-migration-mcp" in updated["mcpServers"]
    assert updated["mcpServers"]["user-server"] == original["mcpServers"]["user-server"]
    assert updated["userSetting"] == original["userSetting"]


def _configured_v1201_compatibility_adapter(
    tmp_path: Path,
) -> tuple[bridge._FoundationLifecycleService, Path, dict[str, object]]:
    adapter, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    adapter._service = lifecycle_service
    subprocess.run(["git", "init", "--quiet"], cwd=vault, check=True)
    subprocess.run(["git", "config", "user.name", "Dex Tests"], cwd=vault, check=True)
    subprocess.run(
        ["git", "config", "user.email", "tests@example.com"],
        cwd=vault,
        check=True,
    )
    original: dict[str, object] = {
        "mcpServers": {
            "qmd": {"command": "qmd", "args": ["mcp"]},
            "user-server": {"type": "http", "url": "https://example.com/mcp"},
        },
        "userSetting": {"preserve": True},
    }
    (vault / ".mcp.json").write_text(
        json.dumps(original, indent=2) + "\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", ".mcp.json"], cwd=vault, check=True)
    subprocess.run(
        ["git", "commit", "--quiet", "-m", "legacy MCP config"],
        cwd=vault,
        check=True,
    )
    return adapter, vault, original


def test_completed_split_archive_proof_builds_v1201_compatibility_preview(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter, vault, _original = _configured_v1201_compatibility_adapter(tmp_path)
    archive = vault / ".dex" / "pre-split-archive.git"
    archive.mkdir()
    pin = bridge.LEGACY_TOPOLOGY_FOUNDATION
    head = "f" * 40
    _write_v1201_archive_marker(archive, pin, head)
    values = {
        (
            "for-each-ref",
            "--format=%(objectname)",
            f"refs/tags/{pin.tag}",
        ): "",
        ("cat-file", "-t", pin.commit): "commit",
        ("rev-parse", "--verify", f"{pin.commit}^{{commit}}"): pin.commit,
        ("rev-parse", "--verify", f"{pin.commit}^{{tree}}"): pin.tree,
        ("rev-parse", "--verify", "HEAD^{commit}"): head,
        ("merge-base", "--is-ancestor", pin.commit, head): "",
    }
    monkeypatch.setattr(bridge, "_legacy_topology_authorization", lambda _root: None)
    monkeypatch.setattr(
        bridge,
        "_run_git",
        lambda root, *arguments: (
            values[arguments]
            if root == archive
            else pytest.fail("only the verified archive may be inspected")
        ),
    )
    monkeypatch.setattr(bridge, "_optional_qmd_executable", lambda: None)

    registration = adapter.build_and_preview_mcp_registration(vault)

    assert registration["needed"] is True
    assert registration["preview"]["registration"]["action"] == (
        "add-current-and-remove-dormant-qmd"
    )
    assert registration["preview"]["compatibility"]["action"] == (
        "remove-dormant-legacy-registration"
    )


@pytest.mark.parametrize("mutation", ["unrelated", "qmd-changed", "qmd-removed"])
def test_v1201_compatibility_refuses_configuration_changed_after_preview(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
) -> None:
    adapter, vault, _original = _configured_v1201_compatibility_adapter(tmp_path)
    monkeypatch.setattr(adapter, "_v1201_origin_is_proven", lambda _root: True)
    monkeypatch.setattr(bridge, "_optional_qmd_executable", lambda: None)
    registration = adapter.build_and_preview_mcp_registration(vault)
    config = vault / ".mcp.json"
    changed = json.loads(config.read_text(encoding="utf-8"))
    if mutation == "unrelated":
        changed["userSetting"]["changed_after_preview"] = True
    elif mutation == "qmd-changed":
        changed["mcpServers"]["qmd"]["args"] = ["serve"]
    else:
        del changed["mcpServers"]["qmd"]
    config.write_text(json.dumps(changed, indent=2) + "\n", encoding="utf-8")
    changed_bytes = config.read_bytes()

    with pytest.raises(
        (bridge.BridgeError, PlanRejected),
        match="approval does not match",
    ):
        adapter.execute_approved_mcp_registration(
            vault,
            registration["preview"],
            registration["approval_token"],
        )

    assert config.read_bytes() == changed_bytes


@pytest.mark.parametrize("tamper", ["compatibility", "writes", "token"])
def test_v1201_compatibility_refuses_tampered_approval(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tamper: str,
) -> None:
    adapter, vault, _original = _configured_v1201_compatibility_adapter(tmp_path)
    monkeypatch.setattr(adapter, "_v1201_origin_is_proven", lambda _root: True)
    monkeypatch.setattr(bridge, "_optional_qmd_executable", lambda: None)
    registration = adapter.build_and_preview_mcp_registration(vault)
    preview = json.loads(json.dumps(registration["preview"]))
    token = registration["approval_token"]
    if tamper == "compatibility":
        preview["compatibility"]["action"] = "keep-registration"
    elif tamper == "writes":
        preview["writes"][0]["sha256"] = "0" * 64
    else:
        token = "0" * 64
    config = vault / ".mcp.json"
    before = config.read_bytes()

    with pytest.raises(bridge.BridgeError, match="approval does not match"):
        adapter.execute_approved_mcp_registration(vault, preview, token)

    assert config.read_bytes() == before


def test_v1201_compatibility_refuses_changed_private_foundation_signature(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter, vault, _original = _configured_v1201_compatibility_adapter(tmp_path)
    monkeypatch.setattr(adapter, "_v1201_origin_is_proven", lambda _root: True)
    monkeypatch.setattr(bridge, "_optional_qmd_executable", lambda: None)
    monkeypatch.setattr(
        lifecycle_service,
        "_canonical",
        lambda value, unexpected=None: b"changed private signature",
    )
    config = vault / ".mcp.json"
    before = config.read_bytes()

    with pytest.raises(bridge.BridgeError, match="transaction API changed"):
        adapter.build_and_preview_mcp_registration(vault)

    assert config.read_bytes() == before


def test_v1201_bridge_keeps_changed_qmd_registration_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    adapter._service = lifecycle_service
    subprocess.run(["git", "init", "--quiet"], cwd=vault, check=True)
    subprocess.run(["git", "config", "user.name", "Dex Tests"], cwd=vault, check=True)
    subprocess.run(
        ["git", "config", "user.email", "tests@example.com"],
        cwd=vault,
        check=True,
    )
    changed_qmd = {"command": "qmd", "args": ["serve", "--changed"]}
    (vault / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"qmd": changed_qmd}}, indent=2) + "\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", ".mcp.json"], cwd=vault, check=True)
    subprocess.run(
        ["git", "commit", "--quiet", "-m", "changed MCP config"],
        cwd=vault,
        check=True,
    )
    monkeypatch.setattr(
        adapter,
        "_v1201_origin_is_proven",
        lambda _root: True,
        raising=False,
    )
    monkeypatch.setattr(
        bridge,
        "_optional_qmd_executable",
        lambda: None,
        raising=False,
    )

    registration = adapter.build_and_preview_mcp_registration(vault)
    assert registration["preview"]["registration"]["action"] == "add-only"
    assert "compatibility" not in registration["preview"]

    adapter.execute_approved_mcp_registration(
        vault,
        registration["preview"],
        registration["approval_token"],
    )
    updated = json.loads((vault / ".mcp.json").read_text(encoding="utf-8"))
    assert updated["mcpServers"]["qmd"] == changed_qmd


def test_v1201_bridge_preserves_exact_qmd_registration_when_qmd_is_installed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    adapter._service = lifecycle_service
    subprocess.run(["git", "init", "--quiet"], cwd=vault, check=True)
    subprocess.run(["git", "config", "user.name", "Dex Tests"], cwd=vault, check=True)
    subprocess.run(
        ["git", "config", "user.email", "tests@example.com"],
        cwd=vault,
        check=True,
    )
    qmd = tmp_path / "bin" / "qmd"
    qmd.parent.mkdir()
    qmd.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    qmd.chmod(0o755)
    exact_qmd = {"command": "qmd", "args": ["mcp"]}
    (vault / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"qmd": exact_qmd}}, indent=2) + "\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", ".mcp.json"], cwd=vault, check=True)
    subprocess.run(
        ["git", "commit", "--quiet", "-m", "working qmd config"],
        cwd=vault,
        check=True,
    )
    monkeypatch.setattr(
        adapter,
        "_v1201_origin_is_proven",
        lambda _root: True,
        raising=False,
    )
    monkeypatch.setattr(bridge, "_optional_qmd_executable", lambda: qmd)

    registration = adapter.build_and_preview_mcp_registration(vault)
    assert registration["preview"]["registration"]["action"] == "add-only"
    assert "compatibility" not in registration["preview"]

    adapter.execute_approved_mcp_registration(
        vault,
        registration["preview"],
        registration["approval_token"],
    )
    updated = json.loads((vault / ".mcp.json").read_text(encoding="utf-8"))
    assert updated["mcpServers"]["qmd"] == exact_qmd


def test_legacy_topology_requires_exact_tag_commit_tree_and_current_ancestry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault = _vault(tmp_path)
    pin = bridge.LEGACY_TOPOLOGY_FOUNDATION
    values = {
        (
            "for-each-ref",
            "--format=%(objectname)",
            f"refs/tags/{pin.tag}",
        ): pin.tag_object,
        ("cat-file", "-t", pin.tag_object): "tag",
        ("rev-parse", "--verify", f"{pin.tag}^{{commit}}"): pin.commit,
        ("rev-parse", "--verify", f"{pin.tag}^{{tree}}"): pin.tree,
        ("rev-parse", "--verify", "HEAD^{commit}"): "f" * 40,
        ("merge-base", "--is-ancestor", pin.commit, "f" * 40): "",
    }
    monkeypatch.setattr(
        bridge,
        "_run_git",
        lambda _root, *arguments: values[arguments],
    )

    assert bridge._supported_legacy_topology(vault) is True

    values[("rev-parse", "--verify", f"{pin.tag}^{{tree}}")] = "0" * 40
    assert bridge._supported_legacy_topology(vault) is False


def test_legacy_topology_accepts_exact_pinned_commit_when_old_tag_was_pruned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault = _vault(tmp_path)
    pin = bridge.LEGACY_TOPOLOGY_FOUNDATION
    head = "f" * 40
    values = {
        (
            "for-each-ref",
            "--format=%(objectname)",
            f"refs/tags/{pin.tag}",
        ): "",
        ("cat-file", "-t", pin.commit): "commit",
        ("rev-parse", "--verify", f"{pin.commit}^{{commit}}"): pin.commit,
        ("rev-parse", "--verify", f"{pin.commit}^{{tree}}"): pin.tree,
        ("rev-parse", "--verify", "HEAD^{commit}"): head,
        ("merge-base", "--is-ancestor", pin.commit, head): "",
    }
    monkeypatch.setattr(
        bridge,
        "_run_git",
        lambda _root, *arguments: values[arguments],
    )

    assert bridge._supported_legacy_topology(vault) is True

    values[("rev-parse", "--verify", f"{pin.commit}^{{tree}}")] = "0" * 40
    assert bridge._supported_legacy_topology(vault) is False


def test_foundation_service_uses_verified_migrator_for_exact_legacy_topology_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, engine, vault, migrator = _foundation_topology_adapter(tmp_path)
    original_state = engine.topology_state
    original_command = engine._migrator_command
    authorization = bridge.LegacyTopologyAuthorization(
        "absent-inputs",
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        None,
        "absent",
    )
    monkeypatch.setattr(
        bridge,
        "_legacy_topology_authorization",
        lambda _root: authorization,
    )
    monkeypatch.setattr(
        bridge,
        "_trusted_executable",
        lambda name: Path("/trusted/node") if name == "node" else None,
    )

    preview = service.build_and_preview_topology_migration(vault)
    executed = service.execute_approved_topology_migration(
        vault,
        {"approved": True},
        "token",
    )

    command_prefix = [
        "/trusted/node",
        "--require",
        str(service._preload_for_authorization(authorization)),
        str(migrator),
    ]
    assert preview == {
        "topology": "combined",
        "command": [*command_prefix, "--dry-run"],
    }
    assert executed == {
        "topology": "combined",
        "commands": [
            [*command_prefix, "--auto"],
            [*command_prefix, "--resume"],
        ],
    }
    assert not (vault / bridge._TOPOLOGY_MIGRATOR_RELATIVE).exists()
    assert engine.topology_state is original_state
    assert engine._migrator_command is original_command


def test_combined_copy_outside_the_native_transport_pins_keeps_the_standard_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, engine, vault, _foundation_migrator = _foundation_topology_adapter(tmp_path)
    shipped = vault / bridge._TOPOLOGY_MIGRATOR_RELATIVE
    shipped.parent.mkdir(parents=True, exist_ok=True)
    shipped.write_text("'use strict';\n", encoding="utf-8")
    node = Path("/trusted/node")
    monkeypatch.setattr(
        bridge,
        "_trusted_executable",
        lambda name: node if name == "node" else None,
    )
    monkeypatch.setattr(bridge, "_legacy_topology_authorization", lambda _root: None)
    monkeypatch.setattr(bridge, "_native_transport_release", lambda _root: None)
    engine.topology_state = lambda _root: "combined"
    engine._migrator_command = lambda vault_root, mode: [
        str(node),
        str((Path(vault_root) / bridge._TOPOLOGY_MIGRATOR_RELATIVE).resolve()),
        mode,
    ]

    preview = service.build_and_preview_topology_migration(vault)

    assert preview == {
        "topology": "combined",
        "command": [str(node), str(shipped.resolve()), "--dry-run"],
    }


def test_verified_legacy_migrator_gets_only_scoped_local_git_transport(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, engine, vault, migrator = _foundation_topology_adapter(tmp_path)
    subprocess.run(["git", "init", "--quiet", str(vault)], check=True)
    migrator.write_text(
        """'use strict';
const { spawnSync } = require('node:child_process');
const path = require('node:path');
const result = spawnSync(
  'git',
  [
    '-c',
    'protocol.file.allow=always',
    'clone',
    '--bare',
    path.join(process.cwd(), '.git'),
    path.join(process.cwd(), '.dex', 'transport-proof.git'),
  ],
  { encoding: 'utf8' },
);
if (result.status !== 0) {
  process.stderr.write(result.stderr || result.stdout);
  process.exit(result.status || 1);
}
const network = spawnSync(
  'git',
  ['ls-remote', 'https://example.invalid/dex.git'],
  { encoding: 'utf8' },
);
if (
  network.status === 0
  || !String(network.stderr).includes("transport 'https' not allowed")
) {
  process.stderr.write(network.stderr || network.stdout || 'HTTPS was not blocked');
  process.exit(network.status || 1);
}
""",
        encoding="utf-8",
    )
    service = bridge._FoundationLifecycleService(
        service._service,
        engine,
        service._apply_update,
        service._source,
    )

    class RunningService:
        @staticmethod
        def build_and_preview_topology_migration(vault_root: Path):
            assert engine.topology_state(vault_root) == "combined"
            return engine._run_topology_migrator(vault_root, "--dry-run")

    service._service = RunningService()
    authorization = bridge.LegacyTopologyAuthorization(
        "absent-inputs",
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        None,
        "absent",
    )
    monkeypatch.setattr(
        bridge,
        "_legacy_topology_authorization",
        lambda _root: authorization,
    )
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "https")
    parent_environment = bridge._bridge_environment()
    parent_attempt = subprocess.run(
        [
            "git",
            "-c",
            "protocol.file.allow=always",
            "clone",
            "--bare",
            str(vault / ".git"),
            str(vault / ".dex" / "parent-transport-proof.git"),
        ],
        check=False,
        capture_output=True,
        text=True,
        env=parent_environment,
    )

    assert parent_attempt.returncode != 0
    assert "transport 'file' not allowed" in parent_attempt.stderr
    assert parent_environment["GIT_ALLOW_PROTOCOL"] == "https"
    assert parent_environment["GIT_CONFIG_GLOBAL"] == os.devnull

    result = service.build_and_preview_topology_migration(vault)

    assert result.returncode == 0, result.stderr
    assert (vault / ".dex" / "transport-proof.git").is_dir()
    assert os.environ["GIT_ALLOW_PROTOCOL"] == "https"


def test_foundation_service_keeps_unknown_or_ambiguous_topology_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    monkeypatch.setattr(bridge, "_legacy_topology_authorization", lambda _root: None)
    monkeypatch.setattr(
        bridge,
        "_trusted_executable",
        lambda _name: pytest.fail("unknown topology must not select Node"),
    )

    # Still fail-closed, and no Node was selected — the monkeypatched
    # _trusted_executable above fails the test if it ever is. The refusal now
    # names the condition instead of leaving the reader to guess which of the
    # layout checks tripped.
    with pytest.raises(bridge.BridgeError) as refusal:
        service.build_and_preview_topology_migration(vault)
    assert bridge._TOPOLOGY_MIGRATOR_RELATIVE.as_posix() in str(refusal.value)
    assert "nothing was changed" in str(refusal.value)


def test_foundation_service_does_not_bypass_an_unsafe_vault_migrator(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _engine, vault, migrator = _foundation_topology_adapter(tmp_path)
    candidate = vault / bridge._TOPOLOGY_MIGRATOR_RELATIVE
    candidate.parent.mkdir(parents=True)
    candidate.symlink_to(migrator)
    monkeypatch.setattr(
        bridge,
        "_legacy_topology_authorization",
        lambda _root: pytest.fail("unsafe migrator must be rejected before authorization"),
    )

    # Still fail-closed, and authorization was never attempted — the
    # monkeypatched _legacy_topology_authorization above fails the test if it is.
    with pytest.raises(bridge.BridgeError) as refusal:
        service.build_and_preview_topology_migration(vault)
    assert bridge._TOPOLOGY_MIGRATOR_RELATIVE.as_posix() in str(refusal.value)


def test_foundation_service_refuses_migrator_changed_after_verification(
    tmp_path: Path,
) -> None:
    service, _engine, vault, migrator = _foundation_topology_adapter(tmp_path)
    migrator.write_text("'use strict';\n// changed\n", encoding="utf-8")

    with pytest.raises(bridge.BridgeError, match="changed after verification"):
        service.build_and_preview_topology_migration(vault)


def test_foundation_restore_does_not_pass_restore_to_the_engine(
    tmp_path: Path,
) -> None:
    service, engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    called: list[str] = []

    def capture(_vault_root: Path, mode: str) -> list[str]:
        called.append(mode)
        raise AssertionError("engine must not run --restore")

    engine._migrator_command = capture
    engine._run_topology_migrator = capture

    with pytest.raises(bridge.BridgeError, match="rolls back to the Git backup tag"):
        service.restore_topology_migration(vault)

    assert called == []


def test_legacy_preload_supplies_absent_read_only_inputs_without_vault_writes(
    tmp_path: Path,
) -> None:
    service, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the compatibility preload test")
    (vault / "package.json").write_text(
        '{"name":"dex-pkm","version":"1.49.0"}\n',
        encoding="utf-8",
    )
    script = """
const fs = require('node:fs');
const path = require('node:path');
const root = process.cwd();
const policy = fs.readFileSync(path.join(root, 'core/migrations/tracked-ignored-policy.yaml'), 'utf8');
const transition = fs.readFileSync(path.join(root, 'System/.local-only-preservation-transition.json'), 'utf8');
process.stdout.write(JSON.stringify({policy, transition}));
"""

    result = subprocess.run(
        [node, "--require", str(service._preload), "--eval", script],
        cwd=vault,
        check=True,
        capture_output=True,
        text=True,
        env=bridge._bridge_environment(),
    )
    supplied = json.loads(result.stdout)

    assert supplied["policy"].encode() == bridge._LEGACY_TRACKED_IGNORE_POLICY
    assert json.loads(supplied["transition"]) == {
        "phase": "bootstrap-v1",
        "release_version": "1.49.0",
        "schema_version": 1,
    }
    assert not (vault / bridge._TRACKED_IGNORE_POLICY_RELATIVE).exists()
    assert not (vault / bridge._PRESERVATION_TRANSITION_RELATIVE).exists()


def test_legacy_preload_refuses_an_invalid_package_version(
    tmp_path: Path,
) -> None:
    service, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the compatibility preload test")
    (vault / "package.json").write_text(
        '{"name":"dex-pkm","version":"../../changed"}\n',
        encoding="utf-8",
    )
    script = """
const fs = require('node:fs');
const path = require('node:path');
fs.readFileSync(
  path.join(process.cwd(), 'System/.local-only-preservation-transition.json'),
  'utf8',
);
"""

    result = subprocess.run(
        [node, "--require", str(service._preload), "--eval", script],
        cwd=vault,
        check=False,
        capture_output=True,
        text=True,
        env=bridge._bridge_environment(),
    )

    assert result.returncode != 0
    assert "Dex update bridge refused invalid legacy package version" in result.stderr
    assert not (vault / bridge._PRESERVATION_TRANSITION_RELATIVE).exists()


def test_legacy_preload_refuses_an_existing_or_symlinked_compatibility_input(
    tmp_path: Path,
) -> None:
    service, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the compatibility preload test")
    policy = vault / bridge._TRACKED_IGNORE_POLICY_RELATIVE
    policy.parent.mkdir(parents=True)
    policy.symlink_to(vault / "attacker-policy.yaml")
    script = (
        "require('node:fs').readFileSync("
        "require('node:path').join(process.cwd(), "
        "'core/migrations/tracked-ignored-policy.yaml'), 'utf8')"
    )

    result = subprocess.run(
        [node, "--require", str(service._preload), "--eval", script],
        cwd=vault,
        check=False,
        capture_output=True,
        text=True,
        env=bridge._bridge_environment(),
    )

    assert result.returncode != 0
    assert "refused existing legacy compatibility input" in result.stderr


def test_legacy_preload_hides_only_the_exact_shipped_v1201_symlink(
    tmp_path: Path,
) -> None:
    service, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    target = vault / "pi-extensions" / "dex"
    target.mkdir(parents=True)
    shipped_link = vault / bridge._LEGACY_SHIPPED_SYMLINK_RELATIVE
    shipped_link.parent.mkdir(parents=True)
    shipped_link.symlink_to(bridge._LEGACY_SHIPPED_SYMLINK_TARGET)
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the compatibility preload test")
    script = """
const fs = require('node:fs');
const names = fs.readdirSync('.pi/agent/extensions', {withFileTypes: true})
  .map((entry) => entry.name);
process.stdout.write(JSON.stringify(names));
"""

    result = subprocess.run(
        [node, "--require", str(service._preload), "--eval", script],
        cwd=vault,
        check=True,
        capture_output=True,
        text=True,
        env=bridge._bridge_environment(),
    )

    assert json.loads(result.stdout) == []
    assert shipped_link.is_symlink()
    assert shipped_link.readlink() == Path(bridge._LEGACY_SHIPPED_SYMLINK_TARGET)


def test_legacy_preload_refuses_a_changed_release_symlink(
    tmp_path: Path,
) -> None:
    service, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    target = vault / "different-target"
    target.mkdir()
    shipped_link = vault / bridge._LEGACY_SHIPPED_SYMLINK_RELATIVE
    shipped_link.parent.mkdir(parents=True)
    shipped_link.symlink_to(target)
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the compatibility preload test")

    result = subprocess.run(
        [node, "--require", str(service._preload), "--eval", "'ok'"],
        cwd=vault,
        check=False,
        capture_output=True,
        text=True,
        env=bridge._bridge_environment(),
    )

    assert result.returncode != 0
    assert "refused changed legacy release symlink" in result.stderr


def test_foundation_service_refuses_compatibility_preload_changed_after_verification(
    tmp_path: Path,
) -> None:
    service, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    service._preload.chmod(0o600)
    service._preload.write_text("'use strict';\n// changed\n", encoding="utf-8")

    with pytest.raises(bridge.BridgeError, match="preload changed after verification"):
        service.build_and_preview_topology_migration(vault)


def test_foundation_service_exposes_enveloped_release_delivery_with_formal_budget(
    tmp_path: Path,
) -> None:
    service, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    calls: list[tuple[Path, dict[str, object]]] = []

    def deliver(vault_root: Path, **kwargs: object) -> dict[str, object]:
        calls.append((vault_root, kwargs))
        return {
            "status": "not-delivered",
            "evidence": {"status": "UNKNOWN", "reason": "evidence-invalid"},
        }

    service._apply_update.deliver_latest_release = deliver

    assert service.deliver_latest_release(vault) == {
        "api_version": "1.0.0",
        "status": "not-delivered",
        "evidence": {"status": "UNKNOWN", "reason": "evidence-invalid"},
    }
    assert calls == [
        (vault, {"wall_clock_seconds": 60.0}),
    ]


def test_foundation_service_routes_only_explicit_test_delivery_to_local_cache(
    tmp_path: Path,
) -> None:
    service, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    calls: list[tuple[Path, dict[str, object]]] = []

    def deliver(vault_root: Path, **kwargs: object) -> dict[str, object]:
        calls.append((vault_root, kwargs))
        return {"status": "delivered-from-cache"}

    service._apply_update.deliver_latest_release = deliver
    cache = tmp_path / "candidate-release.git"

    assert service.deliver_latest_release(
        vault,
        remote_url=str(cache),
        allow_test_transport=True,
    ) == {"status": "delivered-from-cache"}
    assert calls == [
        (
            vault,
            {
                "remote_url": str(cache),
                "allow_test_transport": True,
                "wall_clock_seconds": 60.0,
            },
        )
    ]
    with pytest.raises(bridge.BridgeError, match="explicit local cache"):
        service.deliver_latest_release(vault, remote_url=str(cache))
    with pytest.raises(bridge.BridgeError, match="explicit local cache"):
        service.deliver_latest_release(vault, allow_test_transport=True)


def test_foundation_service_reports_missing_engine_path_as_bridge_error(
    tmp_path: Path,
) -> None:
    source = tmp_path / "foundation"
    migrator = source / bridge._TOPOLOGY_MIGRATOR_RELATIVE
    migrator.parent.mkdir(parents=True)
    migrator.write_text("'use strict';\n", encoding="utf-8")
    engine = ModuleType("missing_path_engine")
    apply_update = ModuleType("apply_update")

    with pytest.raises(bridge.BridgeError, match="migrator path changed"):
        bridge._FoundationLifecycleService(
            ModuleType("service"),
            engine,
            apply_update,
            source,
        )


def test_legacy_delivery_reader_accepts_only_the_pinned_pre_manifest_tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    apply_update = service._apply_update

    class ReleaseVerificationError(RuntimeError):
        pass

    class ContractViolation(RuntimeError):
        pass

    TreeEntry = namedtuple("TreeEntry", ("path", "mode", "object_id"))
    classified_oid = "1" * 40
    retired_oid = "2" * 40
    omission_a_oid = "3" * 40
    omission_b_oid = "4" * 40
    records = (
        f"100644 blob {classified_oid}\tCLAUDE.md\0"
        f"100644 blob {retired_oid}\tretired-release-path.txt\0"
        f"100644 blob {omission_a_oid}\tclosed-omission-a\0"
        f"100644 blob {omission_b_oid}\tclosed-omission-b\0"
        f"120000 blob {bridge._LEGACY_SHIPPED_SYMLINK_BLOB}\t"
        f"{bridge._LEGACY_SHIPPED_SYMLINK_RELATIVE.as_posix()}\0"
    ).encode()

    def brain_output(_root: Path, _brain: Path, *arguments: str) -> bytes:
        if arguments[:2] == ("ls-tree", "-r"):
            return records
        if arguments[:2] == ("cat-file", "blob"):
            return bridge._LEGACY_SHIPPED_SYMLINK_TARGET.encode()
        raise AssertionError(arguments)

    def resolve(path: str):
        if path == "retired-release-path.txt":
            raise ContractViolation(path)
        return object()

    apply_update.ReleaseVerificationError = ReleaseVerificationError
    apply_update.portable_contract.ContractViolation = ContractViolation
    apply_update.portable_contract.resolve = resolve
    apply_update.TreeEntry = TreeEntry
    apply_update._brain_output = brain_output
    original_omission_identity = bridge._manifestless_omission_identity
    omission_identities = {
        "closed-omission-a": "af78f3d480b78b5bb558d873b98638c91d532de98f84f8f50e73448a1404b37d",
        "closed-omission-b": "50a3e65dc2d65e6f6b28b30b630e06656d95ddd82f4a68a7152017119b110f90",
    }

    def omission_identity(relative: str, raw_mode: str, object_id: str) -> str:
        if relative in omission_identities:
            assert raw_mode == "100644"
            assert object_id in {omission_a_oid, omission_b_oid}
            return omission_identities[relative]
        return original_omission_identity(relative, raw_mode, object_id)

    monkeypatch.setattr(bridge, "_manifestless_omission_identity", omission_identity)

    def original_tree_entries(*_arguments):
        pytest.fail("exact legacy commit should use the compatibility reader")

    def original_verify_manifest(*_arguments):
        raise ReleaseVerificationError("legacy release has no manifest")

    apply_update._tree_entries = original_tree_entries
    apply_update._verify_manifest = original_verify_manifest
    brain = vault / ".dex" / "brain.git"

    class DeliveryService:
        @staticmethod
        def build_and_preview_delivered_release(_vault_root: Path, _release):
            entries = apply_update._tree_entries(
                vault,
                brain,
                bridge.LEGACY_TOPOLOGY_FOUNDATION.commit,
            )
            apply_update._verify_manifest(vault, brain, entries)
            return {"paths": [entry.path for entry in entries]}

        @staticmethod
        def execute_approved_delivered_release(
            _vault_root: Path,
            _preview,
            _approved_token: str,
        ):
            return {"executed": True}

    service._service = DeliveryService()
    pin = bridge.LEGACY_TOPOLOGY_FOUNDATION
    values = {
        ("rev-parse", "--verify", f"{pin.commit}^{{tree}}"): pin.tree,
        ("rev-parse", "--verify", "refs/dex/installed^{commit}"): pin.commit,
    }
    monkeypatch.setattr(
        bridge,
        "_run_git",
        lambda _root, *arguments: values[arguments],
    )

    assert service.build_and_preview_delivered_release(vault, {}) == {
        "paths": ["CLAUDE.md"]
    }
    assert apply_update._tree_entries is original_tree_entries
    assert apply_update._verify_manifest is original_verify_manifest


def test_legacy_delivery_reader_rejects_any_other_symlink(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    apply_update = service._apply_update

    class ReleaseVerificationError(RuntimeError):
        pass

    class ContractViolation(RuntimeError):
        pass

    TreeEntry = namedtuple("TreeEntry", ("path", "mode", "object_id"))
    apply_update.ReleaseVerificationError = ReleaseVerificationError
    apply_update.portable_contract.ContractViolation = ContractViolation
    apply_update.portable_contract.resolve = lambda _path: object()
    apply_update.TreeEntry = TreeEntry
    apply_update._brain_output = lambda _root, _brain, *arguments: (
        b"120000 blob 0000000000000000000000000000000000000000\t"
        b"unexpected-link\0"
        if arguments[:2] == ("ls-tree", "-r")
        else b"unexpected"
    )
    apply_update._tree_entries = lambda *_arguments: ()
    apply_update._verify_manifest = lambda *_arguments: None

    class DeliveryService:
        @staticmethod
        def build_and_preview_delivered_release(_vault_root: Path, _release):
            return apply_update._tree_entries(
                vault,
                vault / ".dex" / "brain.git",
                bridge.LEGACY_TOPOLOGY_FOUNDATION.commit,
            )

    service._service = DeliveryService()
    pin = bridge.LEGACY_TOPOLOGY_FOUNDATION
    monkeypatch.setattr(
        bridge,
        "_run_git",
        lambda _root, *arguments: (
            pin.tree
            if arguments
            == ("rev-parse", "--verify", f"{pin.commit}^{{tree}}")
            else pytest.fail(f"unexpected Git call: {arguments}")
        ),
    )

    with pytest.raises(ReleaseVerificationError, match="unknown symlink"):
        service.build_and_preview_delivered_release(vault, {})


def test_windows_bridge_message_names_old_vaults_and_a_fresh_install(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(bridge.sys, "platform", "win32")
    with pytest.raises(SystemExit) as raised:
        bridge.main(["--vault", "."])
    assert raised.value.code == 2
    err = capsys.readouterr().err
    assert (
        "this one-time bridge is for Dex vaults created before v1.80 on macOS or Linux."
        in err
    )
    assert "A Dex installed on Windows does not need it: run /dex-update instead." in err
    assert (
        "A pre-v1.80 vault cannot be moved to Windows with this tool; start from a fresh "
        "Windows install and copy your notes across."
    ) in err


def test_installed_python_docstring_does_not_promise_a_windows_bridge() -> None:
    doc = bridge._installed_python.__doc__ or ""
    collapsed = " ".join(doc.split())
    assert "Windows vaults never need this bridge (they are created post-foundation)" in collapsed
    assert "Windows gets its own reviewed bridge" not in doc


def test_bridge_success_copy_names_the_canonical_dex_update_command() -> None:
    source = Path(bridge.__file__).read_text(encoding="utf-8")
    assert "Run /dex-update" in source
    assert "/dex update" not in source


def test_bridge_success_copy_says_a_second_ordinary_update_is_still_needed() -> None:
    """The bridge is stage one of two, and has to say so where it succeeds.

    A completed run lands on the pinned foundation, not the current release. The
    old line said only that "future updates use /dex-update", which reads as a
    note about later releases rather than an instruction to run one now.
    """
    source = Path(bridge.__file__).read_text(encoding="utf-8")
    assert "Stage one of two is complete" in source
    assert bridge.FOUNDATION.version in source
    assert "4 August 2026" in source


def test_release_pin_rejects_a_mutable_or_incomplete_identity() -> None:
    with pytest.raises(bridge.BridgeError, match="immutable distribution"):
        bridge.ReleasePin("release", "a" * 40, "b" * 40, "c" * 40, "1.80.5")
    with pytest.raises(bridge.BridgeError, match="malformed"):
        bridge.ReleasePin("dist/release/v1.80.5-aaaaaaa", "not-a-hash", "b" * 40, "c" * 40, "1.80.5")


def test_bridge_requires_three_new_approvals_and_routes_writes_through_foundation_service(tmp_path: Path) -> None:
    service = _Service()
    answers = iter(("APPLY", "APPLY", "APPLY"))
    fetched: list[Path] = []
    vault = _vault(tmp_path)

    result = bridge.run_bridge(
        vault,
        service,
        fetch_foundation=lambda root, _pin: fetched.append(root),
        input_fn=lambda _prompt: next(answers),
        output_fn=lambda _line: None,
    )

    assert result["foundation"] == bridge.FOUNDATION.identity()
    assert service.calls == [
        "topology-preview",
        "topology-preview",
        "topology-execute:topology-token",
        "release-preview",
        "release-execute:release-token",
        "mcp-preview",
        "mcp-execute:mcp-token",
    ]
    assert fetched == [vault]


def test_bridge_stops_before_any_release_fetch_when_topology_preview_is_not_approved(tmp_path: Path) -> None:
    service = _Service()

    with pytest.raises(bridge.BridgeError, match="no change"):
        bridge.run_bridge(
            _vault(tmp_path),
            service,
            fetch_foundation=lambda _vault, _pin: pytest.fail("release fetch must not happen"),
            input_fn=lambda _prompt: "no",
            output_fn=lambda _line: None,
        )

    assert service.calls == ["topology-preview"]


@pytest.mark.parametrize("answer", ["APPLY", "no"])
def test_bridge_requires_fresh_approval_for_the_report_changed_by_backup(tmp_path, monkeypatch, answer) -> None:
    backed_up = False
    prompts: list[str] = []
    output: list[str] = []

    class ChangedReportService(_Service):
        def build_and_preview_topology_migration(self, vault_root):
            self.calls.append("topology-preview")
            return {
                "preview": {"report": "After backup" if backed_up else "Before backup"},
                "approval_token": "after" if backed_up else "before",
            }

        def execute_approved_topology_migration(self, vault_root, preview, approved_token):
            assert preview == {"report": "After backup"}
            assert approved_token == "after"
            self.calls.append("topology-executed")
            return {"receipt": "topology"}

    def backup(_root, _output_fn):
        nonlocal backed_up
        assert len(prompts) == 1
        backed_up = True

    def approve(prompt):
        prompts.append(prompt)
        if len(prompts) == 2:
            assert '"report": "After backup"' in output[-1]
            return answer
        return "APPLY"

    service = ChangedReportService()
    monkeypatch.setattr(bridge, "_backup_vault_before_write", backup)
    fetched = []

    def run():
        return bridge.run_bridge(
            _vault(tmp_path),
            service,
            fetch_foundation=lambda root, _pin: fetched.append(root),
            input_fn=approve,
            output_fn=output.append,
        )

    if answer == "APPLY":
        assert run()["topology_receipt"] == {"receipt": "topology"}
        assert len(prompts) == 4
        assert len(fetched) == 1
        assert service.calls[:3] == ["topology-preview", "topology-preview", "topology-executed"]
    else:
        with pytest.raises(bridge.BridgeError, match="displayed preview was not approved"):
            run()
        assert len(prompts) == 2
        assert service.calls == ["topology-preview", "topology-preview"]
        assert fetched == []


def test_bridge_rejects_a_symlinked_vault_before_calling_the_service_or_fetching(tmp_path: Path) -> None:
    service = _Service()
    target = _vault(tmp_path)
    linked = tmp_path / "linked-vault"
    linked.symlink_to(target, target_is_directory=True)

    with pytest.raises(bridge.BridgeError, match="contains a symlink"):
        bridge.run_bridge(
            linked,
            service,
            fetch_foundation=lambda _vault, _pin: pytest.fail("release fetch must not happen"),
            input_fn=lambda _prompt: pytest.fail("approval must not be requested"),
            output_fn=lambda _line: pytest.fail("preview must not be rendered"),
        )

    assert service.calls == []


@pytest.mark.parametrize("private_parent", (".venv", ".dex"))
def test_bridge_rejects_a_symlinked_private_parent_before_service_or_fetch(
    tmp_path: Path, private_parent: str
) -> None:
    service = _Service()
    vault = _vault(tmp_path)
    target = tmp_path / f"{private_parent.removeprefix('.')}target"
    private_path = vault / private_parent
    if private_path.exists():
        private_path.rename(target)
    else:
        target.mkdir()
    (vault / private_parent).symlink_to(target, target_is_directory=True)

    with pytest.raises(bridge.BridgeError, match=rf"{private_parent} must not be a symlink"):
        bridge.run_bridge(
            vault,
            service,
            fetch_foundation=lambda _vault, _pin: pytest.fail("release fetch must not happen"),
            input_fn=lambda _prompt: pytest.fail("approval must not be requested"),
            output_fn=lambda _line: pytest.fail("preview must not be rendered"),
        )

    assert service.calls == []


def test_normal_virtualenv_python_symlink_remains_accepted(tmp_path: Path) -> None:
    vault = _vault(tmp_path)
    venv = vault / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("home = /synthetic\n", encoding="utf-8")
    (venv / "bin" / "python").symlink_to(Path(sys.executable))

    assert bridge._validate_vault(vault) == vault
    assert bridge._installed_python(vault) == venv / "bin" / "python"


def test_bridge_stops_before_delivered_release_execution_when_second_preview_is_not_approved(tmp_path: Path) -> None:
    service = _Service()
    answers = iter(("APPLY", "no"))

    with pytest.raises(bridge.BridgeError, match="no change"):
        bridge.run_bridge(
            _vault(tmp_path),
            service,
            fetch_foundation=lambda _vault, _pin: None,
            input_fn=lambda _prompt: next(answers),
            output_fn=lambda _line: None,
        )

    assert service.calls == [
        "topology-preview",
        "topology-preview",
        "topology-execute:topology-token",
        "release-preview",
    ]


def test_bridge_stops_before_mcp_registration_when_third_preview_is_not_approved(
    tmp_path: Path,
) -> None:
    service = _Service()
    answers = iter(("APPLY", "APPLY", "no"))

    with pytest.raises(bridge.BridgeError, match="no change"):
        bridge.run_bridge(
            _vault(tmp_path),
            service,
            fetch_foundation=lambda _vault, _pin: None,
            input_fn=lambda _prompt: next(answers),
            output_fn=lambda _line: None,
        )

    assert service.calls == [
        "topology-preview",
        "topology-preview",
        "topology-execute:topology-token",
        "release-preview",
        "release-execute:release-token",
        "mcp-preview",
    ]


def test_bridge_does_not_request_mcp_approval_when_registration_is_current(
    tmp_path: Path,
) -> None:
    class CurrentMcpService(_Service):
        def build_and_preview_mcp_registration(self, vault_root: Path):
            self.calls.append("mcp-preview")
            return {
                "needed": False,
                "preview": None,
                "approval_token": None,
            }

    service = CurrentMcpService()
    answers = iter(("APPLY", "APPLY"))

    result = bridge.run_bridge(
        _vault(tmp_path),
        service,
        fetch_foundation=lambda _vault, _pin: None,
        input_fn=lambda _prompt: next(answers),
        output_fn=lambda _line: None,
    )

    assert result["mcp_registration_receipt"] == {
        "skipped": "mcp-already-registered"
    }
    assert service.calls == [
        "topology-preview",
        "topology-preview",
        "topology-execute:topology-token",
        "release-preview",
        "release-execute:release-token",
        "mcp-preview",
    ]


def test_bridge_does_not_repeat_a_completed_topology_conversion(tmp_path: Path) -> None:
    service = _SplitService()
    vault = _vault(tmp_path)
    answers = iter(("APPLY", "APPLY"))

    result = bridge.run_bridge(
        vault,
        service,
        fetch_foundation=lambda _vault, _pin: None,
        input_fn=lambda _prompt: next(answers),
        output_fn=lambda _line: None,
    )

    assert result["topology_receipt"] == {"skipped": "already-brain-vault-split"}
    assert service.calls == [
        "topology-preview",
        "release-preview",
        "release-execute:release-token",
        "mcp-preview",
        "mcp-execute:mcp-token",
    ]


def test_bridge_resumes_offline_without_fetching_or_revalidating_an_advanced_channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class CurrentMcpService(_SplitService):
        def build_and_preview_mcp_registration(self, vault_root: Path):
            self.calls.append("mcp-preview")
            return {
                "needed": False,
                "preview": None,
                "approval_token": None,
            }

    service = CurrentMcpService()
    monkeypatch.setattr(bridge, "_foundation_is_installed", lambda _vault, _pin: True)
    monkeypatch.setattr(
        bridge,
        "_repair_foundation_bookkeeping",
        lambda *_args, **_kwargs: {
            "repair": "already-current",
            "preview": {"overwrites": [], "tx_aside": []},
        },
    )

    result = bridge.run_bridge(
        _vault(tmp_path),
        service,
        fetch_foundation=lambda _vault, _pin: pytest.fail("completed bridge must not fetch"),
        input_fn=lambda _prompt: pytest.fail("already-installed bridge must not request approval"),
        output_fn=lambda _line: pytest.fail("already-installed bridge must not render a preview"),
    )

    assert result["topology_receipt"] == {"skipped": "foundation-already-installed"}
    assert result["delivery_receipt"] == {"skipped": "foundation-already-installed"}
    assert result["mcp_registration_receipt"] == {
        "skipped": "mcp-already-registered"
    }
    assert service.calls == ["mcp-preview"]


def test_bridge_retry_finishes_missing_mcp_registration_without_repeating_update_hops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _SplitService()
    monkeypatch.setattr(bridge, "_foundation_is_installed", lambda _vault, _pin: True)
    monkeypatch.setattr(
        bridge,
        "_repair_foundation_bookkeeping",
        lambda *_args, **_kwargs: {
            "repair": "already-current",
            "preview": {"overwrites": [], "tx_aside": []},
        },
    )

    result = bridge.run_bridge(
        _vault(tmp_path),
        service,
        fetch_foundation=lambda _vault, _pin: pytest.fail("completed bridge must not fetch"),
        input_fn=lambda _prompt: "APPLY",
        output_fn=lambda _line: None,
    )

    assert result["topology_receipt"] == {"skipped": "foundation-already-installed"}
    assert result["delivery_receipt"] == {"skipped": "foundation-already-installed"}
    assert result["mcp_registration_receipt"] == {"receipt": "mcp-registration"}
    assert service.calls == ["mcp-preview", "mcp-execute:mcp-token"]


def test_completed_foundation_requires_all_durable_split_markers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = _completed_vault(tmp_path)
    monkeypatch.setattr(bridge, "_run_git", lambda *_arguments: bridge.FOUNDATION.commit)

    assert bridge._foundation_is_installed(vault, bridge.FOUNDATION) is True

    topology = vault / "System" / ".dex" / "topology.json"
    topology.write_text('{"topology":"brain-vault-split"}\n', encoding="utf-8")
    with pytest.raises(bridge.BridgeError, match="markers do not agree"):
        bridge._foundation_is_installed(vault, bridge.FOUNDATION)


def test_main_resumes_completed_foundation_from_installed_service_without_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class CurrentMcpService(_SplitService):
        def build_and_preview_mcp_registration(self, vault_root: Path):
            self.calls.append("mcp-preview")
            return {
                "needed": False,
                "preview": None,
                "approval_token": None,
            }

    vault = _completed_vault(tmp_path)
    service = CurrentMcpService()
    reexec_calls: list[tuple[Path, list[str]]] = []
    monkeypatch.setattr(bridge, "_run_git", lambda *_arguments: bridge.FOUNDATION.commit)
    monkeypatch.setattr(
        bridge,
        "_reexec_in_installed_runtime",
        lambda root, arguments: reexec_calls.append((root, list(arguments))),
    )
    monkeypatch.setattr(
        bridge,
        "acquire_foundation_source",
        lambda: pytest.fail("completed bridge must not download source"),
    )
    monkeypatch.setattr(bridge, "_load_lifecycle_service", lambda source: service)
    monkeypatch.setattr(
        bridge,
        "_repair_foundation_bookkeeping",
        lambda *_args, **_kwargs: {
            "repair": "already-current",
            "preview": {"overwrites": [], "tx_aside": []},
        },
    )

    assert bridge.main(["--vault", str(vault)]) == 0
    output = capsys.readouterr().out
    assert '"foundation-already-installed"' in output
    assert '"mcp-already-registered"' in output
    assert service.calls == ["mcp-preview"]
    assert reexec_calls == [(vault, ["--vault", str(vault)])]


def test_runtime_reexec_with_preset_marker_and_dirty_environment_stops_instead_of_looping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bridge, "_installed_python", lambda _vault: Path(sys.executable))
    monkeypatch.setattr(
        bridge.os,
        "execve",
        lambda *_arguments: pytest.fail("a marked process must never relaunch again"),
    )
    monkeypatch.setenv(bridge._CLEAN_RUNTIME_MARKER, "1")
    monkeypatch.setenv("PATH", "/private/attacker-bin")
    monkeypatch.setenv("GIT_DIR", "/private/attacker-repository")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/private/attacker-config")
    monkeypatch.setenv("GIT_SSH_COMMAND", "attacker-command")
    monkeypatch.setenv("PYTHONPATH", "/private/attacker-python")
    monkeypatch.setenv("NODE_OPTIONS", "--require=/private/attacker-node")

    with pytest.raises(bridge.BridgeError, match="stopped instead of relaunching"):
        bridge._reexec_in_installed_runtime(_vault(tmp_path), ["--vault", "/safe/vault"])


def test_runtime_reexec_rejects_a_forged_exact_clean_environment_from_host_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = _vault(tmp_path)
    selected_interpreter = vault / ".venv" / "bin" / "python"
    clean_environment = bridge._bridge_environment()
    clean_environment[bridge._CLEAN_RUNTIME_MARKER] = "1"

    monkeypatch.setattr(bridge, "_installed_python", lambda _vault: selected_interpreter)
    monkeypatch.setattr(
        bridge.os,
        "execve",
        lambda *_arguments: pytest.fail("a marked process must never relaunch again"),
    )
    monkeypatch.setattr(bridge.os, "environ", clean_environment)

    with pytest.raises(bridge.BridgeError, match="stopped instead of relaunching") as excinfo:
        bridge._reexec_in_installed_runtime(vault, ["--vault", "/safe/vault"])
    assert "the running Python is" in str(excinfo.value)


def test_runtime_marker_tolerates_the_macos_interpreter_launcher_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = _vault(tmp_path)
    selected_interpreter = vault / ".venv" / "bin" / "python"
    selected_prefix = selected_interpreter.parent.parent
    clean_environment = bridge._bridge_environment()
    clean_environment[bridge._CLEAN_RUNTIME_MARKER] = "1"
    clean_environment["__PYVENV_LAUNCHER__"] = str(selected_interpreter)

    monkeypatch.setattr(bridge, "_installed_python", lambda _vault: selected_interpreter)
    monkeypatch.setattr(bridge.os, "environ", clean_environment)
    monkeypatch.setattr(bridge.sys, "executable", str(selected_interpreter))
    monkeypatch.setattr(bridge.sys, "prefix", str(selected_prefix))
    monkeypatch.setattr(bridge.sys, "exec_prefix", str(selected_prefix))
    monkeypatch.setattr(
        bridge.os,
        "execve",
        lambda *_arguments: pytest.fail("selected clean virtualenv must not re-exec"),
    )

    bridge._reexec_in_installed_runtime(vault, ["--vault", "/safe/vault"])


def test_relaunching_a_real_interpreter_adds_nothing_the_clean_check_rejects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The scrub must not manufacture the difference the clean check refuses.

    Removing the caller's locale leaves the C locale behind, and a Python that
    inherits the C locale coerces it by exporting LC_CTYPE into its own
    environment.  This drives a real interpreter with exactly the environment
    the bridge hands its relaunched self and reads back what actually arrived.
    """
    environment = bridge._bridge_environment()
    environment[bridge._CLEAN_RUNTIME_MARKER] = "1"

    completed = subprocess.run(
        [sys.executable, "-c", "import json, os; print(json.dumps(dict(os.environ)))"],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    monkeypatch.setattr(bridge.os, "environ", json.loads(completed.stdout))

    assert bridge._observed_clean_environment() == environment


def test_clean_check_tolerates_platform_injected_locale_and_text_encoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = _vault(tmp_path)
    selected_interpreter = vault / ".venv" / "bin" / "python"
    selected_prefix = selected_interpreter.parent.parent
    clean_environment = bridge._bridge_environment()
    clean_environment[bridge._CLEAN_RUNTIME_MARKER] = "1"
    clean_environment["LC_CTYPE"] = "C.UTF-8"
    clean_environment["__CF_USER_TEXT_ENCODING"] = "0x1F5:0x8000100:0x8000100"

    monkeypatch.setattr(bridge, "_installed_python", lambda _vault: selected_interpreter)
    monkeypatch.setattr(bridge.os, "environ", clean_environment)
    monkeypatch.setattr(bridge.sys, "executable", str(selected_interpreter))
    monkeypatch.setattr(bridge.sys, "prefix", str(selected_prefix))
    monkeypatch.setattr(bridge.sys, "exec_prefix", str(selected_prefix))
    monkeypatch.setattr(
        bridge.os,
        "execve",
        lambda *_arguments: pytest.fail("selected clean virtualenv must not re-exec"),
    )

    bridge._reexec_in_installed_runtime(vault, ["--vault", "/safe/vault"])


def test_clean_check_still_refuses_a_caller_chosen_locale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the coercion's own outcomes are tolerated, not any locale at all."""
    vault = _vault(tmp_path)
    selected_interpreter = vault / ".venv" / "bin" / "python"
    selected_prefix = selected_interpreter.parent.parent
    clean_environment = bridge._bridge_environment()
    clean_environment[bridge._CLEAN_RUNTIME_MARKER] = "1"
    clean_environment["LC_CTYPE"] = "tr_TR.ISO8859-9"

    monkeypatch.setattr(bridge, "_installed_python", lambda _vault: selected_interpreter)
    monkeypatch.setattr(bridge.os, "environ", clean_environment)
    monkeypatch.setattr(bridge.sys, "executable", str(selected_interpreter))
    monkeypatch.setattr(bridge.sys, "prefix", str(selected_prefix))
    monkeypatch.setattr(bridge.sys, "exec_prefix", str(selected_prefix))
    monkeypatch.setattr(
        bridge.os,
        "execve",
        lambda *_arguments: pytest.fail("a marked process must never relaunch again"),
    )

    with pytest.raises(bridge.BridgeError, match="LC_CTYPE"):
        bridge._reexec_in_installed_runtime(vault, ["--vault", "/safe/vault"])


def test_bridge_environment_declines_the_locale_coercion_it_would_otherwise_cause() -> None:
    environment = bridge._bridge_environment()

    assert environment["PYTHONCOERCECLOCALE"] == "0"
    assert environment["PYTHONUTF8"] == "1"


def test_runtime_marker_accepts_only_the_selected_virtualenv_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = _vault(tmp_path)
    selected_interpreter = vault / ".venv" / "bin" / "python"
    selected_prefix = selected_interpreter.parent.parent
    clean_environment = bridge._bridge_environment()
    clean_environment[bridge._CLEAN_RUNTIME_MARKER] = "1"

    monkeypatch.setattr(bridge, "_installed_python", lambda _vault: selected_interpreter)
    monkeypatch.setattr(bridge.os, "environ", clean_environment)
    monkeypatch.setattr(bridge.sys, "executable", str(selected_interpreter))
    monkeypatch.setattr(bridge.sys, "prefix", str(selected_prefix))
    monkeypatch.setattr(bridge.sys, "exec_prefix", str(selected_prefix))
    monkeypatch.setattr(
        bridge.os,
        "execve",
        lambda *_arguments: pytest.fail("selected clean virtualenv must not re-exec"),
    )

    bridge._reexec_in_installed_runtime(vault, ["--vault", "/safe/vault"])


def test_runtime_refuses_to_fall_back_to_host_python_without_vault_virtualenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bridge, "_installed_python", lambda _vault: None)

    with pytest.raises(bridge.BridgeError, match="installed virtualenv"):
        bridge._reexec_in_installed_runtime(_vault(tmp_path), ["--vault", "/safe/vault"])


def test_trusted_executable_does_not_consult_caller_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    attacker_git = tmp_path / "git"
    attacker_git.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    attacker_git.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(bridge, "_TRUSTED_EXECUTABLE_DIRECTORIES", (tmp_path / "system-bin",))

    assert bridge._trusted_executable("git") is None


def test_git_subprocess_environment_excludes_caller_git_and_credential_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}

    def fake_run(arguments, **kwargs):
        captured["arguments"] = arguments
        captured["environment"] = kwargs["env"]
        return subprocess.CompletedProcess(arguments, 0, stdout=b"ok\n", stderr=b"")

    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/private/attacker-config")
    monkeypatch.setenv("GIT_DIR", "/private/attacker-repository")
    monkeypatch.setenv("GIT_SSH_COMMAND", "attacker-command")
    monkeypatch.setenv("HOME", "/private/credential-home")
    monkeypatch.setenv("PATH", "/private/attacker-bin")
    monkeypatch.setenv("PYTHONPATH", "/private/attacker-python")
    monkeypatch.setattr(bridge.subprocess, "run", fake_run)

    assert bridge._run_git(tmp_path, "rev-parse", "HEAD") == "ok"

    environment = captured["environment"]
    assert isinstance(environment, dict)
    assert environment["GIT_CONFIG_GLOBAL"] == os.devnull
    assert environment["GIT_CONFIG_NOSYSTEM"] == "1"
    assert environment["GIT_TERMINAL_PROMPT"] == "0"
    assert "/private/attacker-bin" not in environment["PATH"]
    assert "HOME" not in environment
    assert "PYTHONPATH" not in environment
    assert "GIT_DIR" not in environment
    assert "GIT_SSH_COMMAND" not in environment
    assert "credential.helper=" in captured["arguments"]
    assert "--no-replace-objects" in captured["arguments"]


def _process_entry_vault(tmp_path: Path) -> Path:
    """Build the smallest vault the bridge will accept, with a real virtualenv.

    ``resolve()`` matters: the bridge refuses a vault path with a symlinked
    component, and the macOS temporary directory reaches it through ``/var``.
    """

    root = tmp_path.resolve()
    vault = root / "vault"
    (vault / ".git").mkdir(parents=True)
    (vault / "System").mkdir()
    venv.EnvBuilder(with_pip=False, symlinks=True).create(vault / ".venv")
    return vault


def test_the_bridge_can_be_started_as_a_process_by_a_stuck_user(
    tmp_path: Path,
) -> None:
    """Run the whole entry path in a real process, the way a rescued user does.

    Every other test here drives the bridge in-process, so the scrub, the
    ``execve`` into the vault virtualenv, and the clean-runtime equality check
    only ever run under monkeypatched stand-ins. Two consecutive user-blocking
    defects lived exactly there: v1.91's relaunch loop, which burned CPU while
    printing nothing at all, and v1.92's clean-runtime refusal, which could
    never pass because the scrub manufactured the difference it compared.

    The run stops on its own: this vault is not a real Dex install, so the
    bridge reports a vault problem shortly after entering its runtime. What
    matters is that it got that far, exactly once, and said so. The pinned
    foundation fetch runs when the network is available and fails within its own
    bounded deadline when it is not; either outcome is a stop *after* entry.
    """

    vault = _process_entry_vault(tmp_path)
    home = tmp_path / "home"
    home.mkdir()

    completed = subprocess.run(
        [sys.executable, str(BRIDGE_SOURCE), "--vault", str(vault)],
        cwd=vault,
        env={
            "HOME": str(home),
            "PATH": "/usr/local/bin:/usr/bin:/bin:/opt/homebrew/bin",
            "LANG": "en_US.UTF-8",
            "TERM": "xterm-256color",
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        # A healthy run takes seconds; the bound exists so an unbounded relaunch
        # loop fails this test instead of running until the CI job is cancelled.
        timeout=180,
    )

    notice = "Relaunching inside Dex's installed runtime..."
    assert completed.stderr.count(notice) == 1
    assert "could not be entered cleanly" not in completed.stderr
    # Whatever the relaunched process goes on to say about this deliberately
    # incomplete vault, it has to say something: silence after the relaunch is
    # the exact shape of the loop that shipped.
    assert completed.stderr.split(notice, 1)[1].strip()
    # The vault's own logging must not surface in the bridge's user-facing
    # output. This notice used to arrive through the root logger before the
    # bridge had run a single check of its own.
    assert "VAULT_PATH not set" not in completed.stderr
    assert "VAULT_PATH not set" not in completed.stdout
    # Every refusal is one plain sentence. A traceback here is a defect.
    assert "Traceback (most recent call last)" not in completed.stderr


def test_a_closed_stdin_stops_with_one_plain_sentence_not_a_traceback(
    tmp_path: Path,
) -> None:
    """The designed dry run: run with stdin closed and read the refusal.

    Running non-interactively so the bridge halts at its first gate is what the
    rescue guidance encourages. ``input`` raises ``EOFError`` on a closed stdin,
    which no handler caught, so the gate that promises one clear line produced a
    stack trace instead.
    """

    def closed_stdin(_prompt: str) -> str:
        raise EOFError

    service = _Service()

    with pytest.raises(bridge.BridgeError) as refusal:
        bridge.run_bridge(
            _vault(tmp_path),
            service,
            fetch_foundation=lambda _vault, _pin: pytest.fail("release fetch must not happen"),
            input_fn=closed_stdin,
            output_fn=lambda _line: None,
        )

    message = str(refusal.value)
    assert "no change was made because no approval could be read" in message
    assert "standard input" in message
    assert service.calls == ["topology-preview"]


def test_main_reports_a_closed_stdin_as_a_safe_stop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``main`` must turn the same condition into the standard stop line."""
    vault = _vault(tmp_path)
    monkeypatch.setattr(bridge, "_trusted_git_binary", lambda: Path("/usr/bin/git"))
    monkeypatch.setattr(bridge, "_reexec_in_installed_runtime", lambda *_args: None)
    monkeypatch.setattr(bridge, "_foundation_is_installed", lambda *_args: False)

    def acquire() -> tuple[object, Path]:
        raise EOFError("no approval could be read")

    monkeypatch.setattr(bridge, "acquire_foundation_source", acquire)

    assert bridge.main(["--vault", str(vault)]) == 1

    captured = capsys.readouterr()
    assert captured.err.strip() == (
        "Dex update bridge stopped safely: no approval could be read"
    )
    assert "Traceback" not in captured.err


def _split_topology_bytes(vault: Path, recorded: Path, installed: str) -> bytes:
    return (
        json.dumps(
            {
                "topology": "brain-vault-split",
                "vaultGitDir": ".git",
                "brainGitDir": ".dex/brain.git",
                "installedRelease": installed,
                "environment": {"DEX_VAULT": str(recorded)},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


def _relocated_completed_vault(tmp_path: Path) -> Path:
    """A completed bridge that was then copied somewhere else."""
    original = _completed_vault(tmp_path)
    duplicate = tmp_path / "Documents" / "Dex"
    duplicate.parent.mkdir(parents=True)
    shutil.copytree(original, duplicate, symlinks=True)
    return duplicate


def test_repair_rewires_a_relocated_split_and_leaves_everything_else_alone(
    tmp_path: Path,
) -> None:
    """A copied or moved vault is relocated runtime state, not a broken layout."""
    duplicate = _relocated_completed_vault(tmp_path)
    marker = duplicate / "System" / ".dex" / "topology.json"
    before = json.loads(marker.read_text(encoding="utf-8"))
    assert Path(before["environment"]["DEX_VAULT"]) != duplicate.resolve()

    assert bridge._split_layout_failures(duplicate) == ()
    assert bridge._repair_relocated_split(duplicate) is True

    after = json.loads(marker.read_text(encoding="utf-8"))
    assert Path(after["environment"]["DEX_VAULT"]) == duplicate.resolve()
    assert {key: value for key, value in after.items() if key != "environment"} == {
        key: value for key, value in before.items() if key != "environment"
    }
    # Repeating it is a no-op rather than a second rewrite.
    assert bridge._repair_relocated_split(duplicate) is False


def test_repair_does_not_write_through_system_dex_parent_shortcut(
    tmp_path: Path,
) -> None:
    """A System/.dex shortcut must not be followed when re-recording location."""

    duplicate = _relocated_completed_vault(tmp_path)
    outside = tmp_path / "outside-system-dex"
    shutil.copytree(duplicate / "System" / ".dex", outside, symlinks=True)
    shutil.rmtree(duplicate / "System" / ".dex")
    (duplicate / "System" / ".dex").symlink_to(outside)
    before = (outside / "topology.json").read_bytes()
    recorded = json.loads(before.decode("utf-8"))["environment"]["DEX_VAULT"]

    assert bridge._repair_relocated_split(duplicate) is False
    after = (outside / "topology.json").read_bytes()
    assert after == before
    assert json.loads(after.decode("utf-8"))["environment"]["DEX_VAULT"] == recorded
    assert (duplicate / "System" / ".dex").is_symlink()


def test_repair_is_a_no_op_for_a_vault_that_never_moved(tmp_path: Path) -> None:
    vault = _completed_vault(tmp_path)
    marker = vault / "System" / ".dex" / "topology.json"
    before = marker.read_bytes()

    assert bridge._repair_relocated_split(vault) is False
    assert marker.read_bytes() == before


def test_a_completed_bridge_resumes_after_the_vault_is_copied(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A finished install that was then copied must still resume offline.

    The recorded path alone used to stop this, even though every other marker
    agreed with the pinned foundation.
    """
    duplicate = _relocated_completed_vault(tmp_path)
    monkeypatch.setattr(
        bridge,
        "_run_git",
        lambda *_args, **_kwargs: bridge.FOUNDATION.commit,
    )

    bridge._validate_completed_foundation(duplicate, bridge.FOUNDATION)
    assert bridge._foundation_is_installed(duplicate, bridge.FOUNDATION) is True
    assert bridge._repair_relocated_split(duplicate) is True
    bridge._validate_completed_foundation(duplicate, bridge.FOUNDATION)


def test_a_completed_bridge_still_refuses_a_disagreeing_release_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tolerating the recorded path must not tolerate the wrong release."""
    vault = _completed_vault(tmp_path)
    monkeypatch.setattr(
        bridge,
        "_run_git",
        lambda *_args, **_kwargs: bridge.FOUNDATION.commit,
    )
    _edit_bridge_topology(vault, installedRelease="d" * 40)

    with pytest.raises(bridge.BridgeError) as refusal:
        bridge._validate_completed_foundation(vault, bridge.FOUNDATION)
    assert "records installedRelease" in str(refusal.value)
    assert bridge.FOUNDATION.commit in str(refusal.value)

    _edit_bridge_topology(vault, installedRelease=bridge.FOUNDATION.commit)
    (vault / ".dex" / "brain.git" / "dex-brain-v2").write_text(
        '{"role":"brain","installed":"' + "e" * 40 + '"}\n',
        encoding="utf-8",
    )
    with pytest.raises(bridge.BridgeError) as refusal:
        bridge._validate_completed_foundation(vault, bridge.FOUNDATION)
    assert "dex-brain-v2 records installed" in str(refusal.value)


def _edit_bridge_topology(vault: Path, **fields: object) -> None:
    path = vault / "System" / ".dex" / "topology.json"
    value = json.loads(path.read_text(encoding="utf-8"))
    value.update(fields)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


# label, how to break it, the clause _split_layout_failures must name, and the
# clause the completed-bridge validator must name (its own path and marker
# pre-checks fire first for some breaks, and already say which file they mean).
_BRIDGE_BREAKS: tuple[tuple[str, object, str, str], ...] = (
    (
        "wrong-vault-git-dir",
        lambda vault: _edit_bridge_topology(vault, vaultGitDir=".vault.git"),
        "records vaultGitDir '.vault.git' instead of '.git'",
        "records vaultGitDir '.vault.git' instead of '.git'",
    ),
    (
        "wrong-brain-git-dir",
        lambda vault: _edit_bridge_topology(vault, brainGitDir=".dex/other.git"),
        "records brainGitDir '.dex/other.git' instead of '.dex/brain.git'",
        "records brainGitDir '.dex/other.git' instead of '.dex/brain.git'",
    ),
    (
        "no-recorded-vault-path",
        lambda vault: _edit_bridge_topology(vault, environment={}),
        "records no environment.DEX_VAULT path",
        "records no environment.DEX_VAULT path",
    ),
    (
        "symlinked-vault-git",
        lambda vault: (
            shutil.rmtree(vault / ".git"),
            (vault / "elsewhere.git").mkdir(),
            (vault / ".git").symlink_to(vault / "elsewhere.git"),
        ),
        ".git is a symbolic link, which Dex refuses to follow",
        "unsafe .git directory",
    ),
    (
        "symlinked-brain-git",
        lambda vault: (
            shutil.rmtree(vault / ".dex" / "brain.git"),
            (vault / ".dex" / "elsewhere.git").mkdir(),
            (vault / ".dex" / "brain.git").symlink_to(vault / ".dex" / "elsewhere.git"),
        ),
        ".dex/brain.git is a symbolic link, which Dex refuses to follow",
        "unsafe .dex/brain.git directory",
    ),
    (
        "symlinked-system-dex",
        lambda vault: (
            shutil.copytree(
                vault / "System" / ".dex",
                vault / "outside-system-dex",
                symlinks=True,
            ),
            shutil.rmtree(vault / "System" / ".dex"),
            (vault / "System" / ".dex").symlink_to(vault / "outside-system-dex"),
        ),
        "System/.dex is a symbolic link, which Dex refuses to follow",
        "unsafe System/.dex directory",
    ),
    (
        "missing-brain-git",
        lambda vault: shutil.rmtree(vault / ".dex" / "brain.git"),
        ".dex/brain.git is missing or is not a directory",
        "unsafe .dex/brain.git directory",
    ),
    (
        "missing-vault-marker",
        lambda vault: (vault / ".git" / "dex-vault-v2").unlink(),
        ".git/dex-vault-v2 is missing or unreadable",
        "vault Git marker is not a regular file",
    ),
    (
        "missing-brain-marker",
        lambda vault: (vault / ".dex" / "brain.git" / "dex-brain-v2").unlink(),
        ".dex/brain.git/dex-brain-v2 is missing or unreadable",
        "brain Git marker is not a regular file",
    ),
    (
        "wrong-vault-marker-role",
        lambda vault: (vault / ".git" / "dex-vault-v2").write_text(
            '{"role":"brain"}\n', encoding="utf-8"
        ),
        ".git/dex-vault-v2 records role 'brain' instead of 'vault'",
        ".git/dex-vault-v2 records role 'brain' instead of 'vault'",
    ),
    (
        "wrong-brain-marker-role",
        lambda vault: (vault / ".dex" / "brain.git" / "dex-brain-v2").write_text(
            '{"role":"vault","installed":"'
            + bridge.FOUNDATION.commit
            + '"}\n',
            encoding="utf-8",
        ),
        ".dex/brain.git/dex-brain-v2 records role 'vault' instead of 'brain'",
        ".dex/brain.git/dex-brain-v2 records role 'vault' instead of 'brain'",
    ),
)


@pytest.mark.parametrize(
    ("label", "break_layout", "expected_failure", "expected_refusal"),
    _BRIDGE_BREAKS,
    ids=[entry[0] for entry in _BRIDGE_BREAKS],
)
def test_repair_refuses_every_structurally_broken_split_and_names_it(
    tmp_path: Path,
    label: str,
    break_layout: object,
    expected_failure: str,
    expected_refusal: str,
) -> None:
    """Relocation is tolerable; damage is not, and each cause names itself."""
    duplicate = _relocated_completed_vault(tmp_path)
    break_layout(duplicate)
    marker = duplicate / "System" / ".dex" / "topology.json"
    before = marker.read_bytes()

    failures = bridge._split_layout_failures(duplicate)
    assert any(expected_failure in failure for failure in failures)
    assert bridge._repair_relocated_split(duplicate) is False
    assert marker.read_bytes() == before

    with pytest.raises(bridge.BridgeError) as refusal:
        bridge._validate_completed_foundation(duplicate, bridge.FOUNDATION)
    assert expected_refusal in str(refusal.value)


def test_run_bridge_rewires_a_relocated_vault_before_the_foundation_sees_it(
    tmp_path: Path,
) -> None:
    """The pinned foundation shipped before relocation was understood.

    It cannot be changed retroactively, so the record is put right here, before
    the foundation service is ever handed the vault.
    """
    original = _vault(tmp_path)
    (original / "System" / ".dex").mkdir()
    (original / "System" / ".dex" / "topology.json").write_bytes(
        _split_topology_bytes(original, original, "b" * 40)
    )
    (original / ".git" / "dex-vault-v2").write_text('{"role":"vault"}\n', encoding="utf-8")
    (original / ".dex" / "brain.git" / "dex-brain-v2").write_text(
        '{"role":"brain"}\n', encoding="utf-8"
    )
    duplicate = tmp_path / "Documents" / "Dex"
    duplicate.parent.mkdir(parents=True)
    shutil.copytree(original, duplicate, symlinks=True)

    observed: list[str] = []

    class _RecordingService(_SplitService):
        def build_and_preview_topology_migration(self, vault_root: Path):
            observed.append(
                json.loads(
                    (vault_root / "System/.dex/topology.json").read_text(encoding="utf-8")
                )["environment"]["DEX_VAULT"]
            )
            return super().build_and_preview_topology_migration(vault_root)

    bridge.run_bridge(
        duplicate,
        _RecordingService(),
        fetch_foundation=lambda _vault, _pin: None,
        input_fn=lambda _prompt: bridge._APPROVAL_WORD,
        output_fn=lambda _line: None,
    )

    assert observed == [str(duplicate.resolve())]


def test_the_bridge_names_the_condition_that_made_a_split_invalid(
    tmp_path: Path,
) -> None:
    """The pinned foundation refuses without naming any of its conditions.

    That cost a beta user an hour in engine.py. The bridge refuses first, and
    says which condition failed.
    """
    adapter, engine, vault, _migrator = _foundation_topology_adapter(tmp_path)
    (vault / "System" / ".dex").mkdir(parents=True)
    (vault / "System" / ".dex" / "topology.json").write_bytes(
        _split_topology_bytes(vault, vault, "c" * 40)
    )
    (vault / ".git" / "dex-vault-v2").write_text('{"role":"vault"}\n', encoding="utf-8")
    # No brain marker: a genuinely broken split, not a relocated one.
    engine.topology_state = lambda _vault_root: "invalid-split"

    with adapter._topology_source():
        with pytest.raises(bridge.BridgeError) as refusal:
            engine.topology_state(vault)

    message = str(refusal.value)
    assert "dex-brain-v2 is missing or unreadable" in message
    assert "nothing was changed" in message


# Exact leftover journal from the real 1.18 rescue that typed APPLY, made a
# backup tag, finished P1, and stopped at P2 with status starting.
_P2_STARTING_JOURNAL = {
    "schemaVersion": 1,
    "mode": "auto",
    "status": "starting",
    "phase": "P2",
    "lastCompleted": "P1",
    "nextPhase": 2,
}


def _p2_starting_vault(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Combined notes folder matching the stuck 1.18 copy: no brain.git."""

    vault = tmp_path / "vault"
    vault.mkdir()
    subprocess.run(["git", "init", "--quiet", str(vault)], check=True)
    subprocess.run(
        ["git", "-C", str(vault), "config", "user.name", "Dex Tests"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(vault), "config", "user.email", "update@example.com"],
        check=True,
    )
    inbox = vault / "00-Inbox"
    inbox.mkdir()
    note = inbox / "keep-me.md"
    note.write_text("keep me\n", encoding="utf-8")
    skill = vault / ".claude" / "skills" / "user-skill" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("user skill stays\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(vault), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(vault), "commit", "--quiet", "-m", "notes"],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(vault),
            "tag",
            "backup-before-dex-update-20261207-120000",
        ],
        check=True,
    )
    journal = vault / "System" / ".dex" / "migration-v2-state.json"
    journal.parent.mkdir(parents=True)
    journal.write_text(
        json.dumps(_P2_STARTING_JOURNAL, indent=2) + "\n",
        encoding="utf-8",
    )
    snapshot = vault / "System" / "backups" / "pre-split"
    snapshot.mkdir(parents=True)
    (snapshot / "CLAUDE.md").write_text("p1 snapshot\n", encoding="utf-8")
    return vault, note, skill, journal


def test_interrupted_p2_starting_state_matches_the_real_journal_shape(
    tmp_path: Path,
) -> None:
    vault, _note, _skill, _journal = _p2_starting_vault(tmp_path)
    state = bridge._interrupted_p2_starting_state(vault)
    assert state == {
        "status": "starting",
        "phase": "P2",
        "lastCompleted": "P1",
        "backup_tag": "backup-before-dex-update-20261207-120000",
    }


def test_interrupted_p2_starting_state_ignores_other_leftovers(tmp_path: Path) -> None:
    vault, _note, _skill, journal = _p2_starting_vault(tmp_path)
    payload = dict(_P2_STARTING_JOURNAL)
    payload["status"] = "staging"
    journal.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    assert bridge._interrupted_p2_starting_state(vault) is None
    assert bridge._leftover_p2_journal_shape(vault) is None


def test_interrupted_p2_starting_state_ignores_changed_notes(tmp_path: Path) -> None:
    vault, note, _skill, _journal = _p2_starting_vault(tmp_path)
    note.write_text("worked after the backup\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(vault), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(vault), "commit", "--quiet", "-m", "after backup"],
        check=True,
    )
    assert bridge._leftover_p2_journal_shape(vault) is not None
    assert bridge._interrupted_p2_starting_state(vault) is None


def test_bridge_rolls_back_p2_starting_state_behind_apply(tmp_path: Path) -> None:
    vault, note, skill, journal = _p2_starting_vault(tmp_path)
    snapshot = vault / "System" / "backups" / "pre-split" / "CLAUDE.md"
    outputs: list[str] = []

    class RecoveringService(_Service):
        def restore_topology_migration(self, root: Path) -> dict[str, object]:
            self.calls.append("restore")
            raise RuntimeError(
                "topology migration refused: unsupported migrator mode --restore"
            )

        def build_and_preview_topology_migration(self, vault_root: Path):
            assert not (Path(vault_root) / "System/.dex/migration-v2-state.json").exists()
            return super().build_and_preview_topology_migration(vault_root)

    service = RecoveringService()
    answers = iter(("APPLY", "APPLY", "APPLY", "APPLY"))

    result = bridge.run_bridge(
        vault,
        service,
        fetch_foundation=lambda _vault, _pin: None,
        input_fn=lambda _prompt: next(answers),
        output_fn=outputs.append,
    )

    assert result["foundation"] == bridge.FOUNDATION.identity()
    assert "restore" not in service.calls
    assert service.calls == [
        "topology-preview",
        "topology-preview",
        "topology-execute:topology-token",
        "release-preview",
        "release-execute:release-token",
        "mcp-preview",
        "mcp-execute:mcp-token",
    ]
    assert not journal.exists()
    assert not snapshot.exists()
    assert note.read_text(encoding="utf-8") == "keep me\n"
    assert skill.read_text(encoding="utf-8") == "user skill stays\n"
    preview = "\n".join(outputs)
    assert "recover-interrupted-split" in preview
    assert "backup-before-dex-update-20261207-120000" in preview
    assert "Shortcuts stay in place" in preview
    assert ".claude/worktrees stay on the user side" in preview


def test_cli_rollback_refuses_completed_split(tmp_path: Path, capsys) -> None:
    vault, note, _skill, journal = _p2_starting_vault(tmp_path)
    journal.write_text('{"status":"complete","phase":"P9","lastCompleted":"P9"}')
    archive = vault / ".dex/pre-split-archive.git"
    archive.mkdir(parents=True)
    (archive / "saved").write_text("keep history")
    note.write_text("recent note")
    subprocess.run(["git", "-C", str(vault), "commit", "-am", "recent note"], check=True)

    assert bridge.main(["--vault", str(vault), "--rollback"]) == 1
    assert "only for a split interrupted at P2" in capsys.readouterr().err
    assert note.read_text() == "recent note"
    assert (archive / "saved").read_text() == "keep history"
    assert journal.exists()


@pytest.mark.parametrize("committed", [False, True])
def test_cli_rollback_refuses_changed_notes(tmp_path: Path, committed: bool, capsys) -> None:
    vault, note, _skill, journal = _p2_starting_vault(tmp_path)
    snapshot = vault / "System/backups/pre-split/CLAUDE.md"
    note.write_text("recent note")
    if committed:
        subprocess.run(["git", "-C", str(vault), "commit", "-am", "recent note"], check=True)
    assert bridge.main(["--vault", str(vault), "--rollback", "--dry-run"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["allowed"] is False
    assert "00-Inbox/keep-me.md" in preview["changed_tracked_paths"]
    assert "System/backups/pre-split" in preview["delete_paths_and_all_their_contents"]
    assert bridge.main(["--vault", str(vault), "--rollback"]) == 1
    assert note.read_text() == "recent note"
    assert snapshot.exists() and journal.exists()


def test_cli_rollback_lists_cleanup_and_requires_apply(tmp_path: Path, monkeypatch, capsys) -> None:
    vault, note, _skill, journal = _p2_starting_vault(tmp_path)
    snapshot = vault / "System/backups/pre-split/CLAUDE.md"
    archive = vault / ".dex/pre-split-archive.git"
    archive.mkdir(parents=True)
    (archive / "saved").write_text("keep history")
    untracked = vault / "00-Inbox/new.md"
    untracked.write_text("new note")
    args = ["--vault", str(vault), "--rollback"]
    assert bridge.main([*args, "--dry-run"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["allowed"] is True
    assert set(preview["delete_paths_and_all_their_contents"]) == {
        "System/.dex/migration-v2-state.json",
        "System/backups/pre-split",
        ".dex/pre-split-archive.git",
    }
    assert snapshot.exists() and archive.exists() and journal.exists()
    monkeypatch.setattr("builtins.input", lambda _prompt: "no")
    assert bridge.main(args) == 1
    assert snapshot.exists() and archive.exists() and journal.exists()
    assert "pre-split-archive.git" in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda _prompt: "APPLY")
    assert bridge.main(args) == 0
    assert not snapshot.exists() and not archive.exists() and not journal.exists()
    assert note.read_text() == "keep me\n"
    assert untracked.read_text() == "new note"


def test_cli_rollback_refuses_changes_during_confirmation(tmp_path: Path, monkeypatch, capsys) -> None:
    vault, note, _skill, journal = _p2_starting_vault(tmp_path)

    def answer(_prompt):
        note.write_text("typed while preview was open")
        return "APPLY"

    monkeypatch.setattr("builtins.input", answer)
    assert bridge.main(["--vault", str(vault), "--rollback"]) == 1
    assert "preview changed" in capsys.readouterr().err
    assert journal.exists()
    assert note.read_text() == "typed while preview was open"


def test_run_bridge_refuses_dirty_leftover_scan_without_apply(tmp_path: Path) -> None:
    vault, note, skill, journal = _p2_starting_vault(tmp_path)
    note.write_text("worked after the backup\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(vault), "commit", "-am", "after backup"], check=True)
    snapshot = vault / "System" / "backups" / "pre-split" / "CLAUDE.md"
    service = _Service()

    with pytest.raises(bridge.BridgeError, match="changed since the backup"):
        bridge.run_bridge(
            vault,
            service,
            fetch_foundation=lambda _vault, _pin: pytest.fail(
                "release fetch must not happen"
            ),
            input_fn=lambda _prompt: pytest.fail("APPLY must not be requested"),
            output_fn=lambda _line: None,
        )

    assert service.calls == []
    assert json.loads(journal.read_text(encoding="utf-8")) == _P2_STARTING_JOURNAL
    assert snapshot.exists()
    assert note.read_text(encoding="utf-8") == "worked after the backup\n"
    assert skill.read_text(encoding="utf-8") == "user skill stays\n"


def test_rollback_does_not_call_unsupported_restore(tmp_path: Path) -> None:
    vault, note, skill, journal = _p2_starting_vault(tmp_path)
    snapshot = vault / "System" / "backups" / "pre-split" / "CLAUDE.md"

    class RefusingRestore:
        def restore_topology_migration(self, root: Path) -> dict[str, object]:
            raise RuntimeError(
                "topology migration refused: unsupported migrator mode --restore"
            )

    result = bridge._rollback_incomplete_update(
        vault,
        RefusingRestore(),  # type: ignore[arg-type]
        output_fn=lambda _message: None,
    )

    assert result["rolled_back_to"] == "backup-before-dex-update-20261207-120000"
    assert not journal.exists()
    assert not snapshot.exists()
    assert note.read_text(encoding="utf-8") == "keep me\n"
    assert skill.read_text(encoding="utf-8") == "user skill stays\n"


def test_leftover_undo_does_not_follow_parent_shortcuts(tmp_path: Path) -> None:
    """A parent shortcut must not be followed on leftover-scan undo."""

    vault, note, _skill, journal = _p2_starting_vault(tmp_path)
    extra = vault / "00-Inbox" / "after-backup.md"
    extra.write_text("added after the backup tag\n", encoding="utf-8")

    outside_backups = tmp_path / "outside-backups"
    shutil.copytree(vault / "System" / "backups", outside_backups, symlinks=True)
    shutil.rmtree(vault / "System" / "backups")
    (vault / "System" / "backups").symlink_to(outside_backups)
    far_snapshot = outside_backups / "pre-split"
    live_backups = vault / "System" / "backups"

    class RefusingRestore:
        def restore_topology_migration(self, root: Path) -> dict[str, object]:
            raise RuntimeError(
                "topology migration refused: unsupported migrator mode --restore"
            )

    result = bridge._rollback_incomplete_update(
        vault,
        RefusingRestore(),  # type: ignore[arg-type]
        output_fn=lambda _message: None,
    )

    assert result["rolled_back_to"] == "backup-before-dex-update-20261207-120000"
    assert not journal.exists()
    assert live_backups.is_symlink()
    assert far_snapshot.is_dir()
    assert (far_snapshot / "CLAUDE.md").read_text(encoding="utf-8") == "p1 snapshot\n"
    assert note.read_text(encoding="utf-8") == "keep me\n"
    assert extra.read_text(encoding="utf-8") == "added after the backup tag\n"


def test_leftover_undo_refuses_inbox_parent_shortcut(tmp_path: Path) -> None:
    """A notes-folder shortcut is treated as a dirty tree, so leftover undo stops."""

    vault, _note, _skill, journal = _p2_starting_vault(tmp_path)
    extra = vault / "00-Inbox" / "after-backup.md"
    extra.write_text("added after the backup tag\n", encoding="utf-8")
    snapshot = vault / "System" / "backups" / "pre-split" / "CLAUDE.md"
    outside_inbox = tmp_path / "outside-inbox"
    shutil.copytree(vault / "00-Inbox", outside_inbox, symlinks=True)
    shutil.rmtree(vault / "00-Inbox")
    (vault / "00-Inbox").symlink_to(outside_inbox)
    far_note = outside_inbox / "keep-me.md"
    extra = outside_inbox / "after-backup.md"

    class RefusingRestore:
        def restore_topology_migration(self, root: Path) -> dict[str, object]:
            raise RuntimeError(
                "topology migration refused: unsupported migrator mode --restore"
            )

    with pytest.raises(bridge.BridgeError, match="changed since the backup"):
        bridge._rollback_incomplete_update(
            vault,
            RefusingRestore(),  # type: ignore[arg-type]
            output_fn=lambda _message: None,
        )

    assert journal.exists()
    assert snapshot.exists()
    assert (vault / "00-Inbox").is_symlink()
    assert far_note.read_text(encoding="utf-8") == "keep me\n"
    assert extra.read_text(encoding="utf-8") == "added after the backup tag\n"


def test_declining_p2_starting_recovery_changes_nothing(tmp_path: Path) -> None:
    vault, note, skill, journal = _p2_starting_vault(tmp_path)
    service = _Service()

    with pytest.raises(bridge.BridgeError, match="no change"):
        bridge.run_bridge(
            vault,
            service,
            fetch_foundation=lambda _vault, _pin: pytest.fail(
                "release fetch must not happen"
            ),
            input_fn=lambda _prompt: "no",
            output_fn=lambda _line: None,
        )

    assert service.calls == []
    assert json.loads(journal.read_text(encoding="utf-8")) == _P2_STARTING_JOURNAL
    assert note.read_text(encoding="utf-8") == "keep me\n"
    assert skill.read_text(encoding="utf-8") == "user skill stays\n"


def _trap_vault(tmp_path: Path) -> Path:
    """Notes folder whose Git attributes would run a command on hash or add."""

    vault = tmp_path / "trap-vault"
    vault.mkdir()
    subprocess.run(["git", "init", "--quiet", str(vault)], check=True)
    subprocess.run(
        ["git", "-C", str(vault), "config", "user.name", "Dex Tests"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(vault), "config", "user.email", "update@example.com"],
        check=True,
    )
    (vault / "CLAUDE.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(vault), "add", "CLAUDE.md"], check=True)
    subprocess.run(
        ["git", "-C", str(vault), "commit", "--quiet", "-m", "base"],
        check=True,
    )
    (vault / ".gitattributes").write_text("* filter=trap\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(vault), "config", "filter.trap.clean", "touch TRAP_RAN; cat"],
        check=True,
    )
    return vault


def _assert_trap_is_live(vault: Path) -> None:
    marker = vault / "TRAP_RAN"
    marker.unlink(missing_ok=True)
    subprocess.run(
        ["git", "-C", str(vault), "hash-object", "--", "CLAUDE.md"],
        check=True,
        capture_output=True,
    )
    assert marker.is_file()
    marker.unlink()


def test_working_blob_id_does_not_run_clean_filters_before_apply(
    tmp_path: Path,
) -> None:
    vault = _trap_vault(tmp_path)
    expected = subprocess.run(
        [
            "git",
            "-C",
            str(vault),
            "hash-object",
            "--no-filters",
            "--",
            "CLAUDE.md",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    got = bridge._working_blob_id(vault, "CLAUDE.md")

    assert got == expected
    assert not (vault / "TRAP_RAN").exists()
    _assert_trap_is_live(vault)


def test_closest_release_scoring_hashes_without_filters(tmp_path: Path, monkeypatch) -> None:
    vault = _trap_vault(tmp_path)
    seen: list[tuple[str, ...]] = []
    original = bridge._run_git

    def wrapped(directory, *arguments, **kwargs):
        if arguments and arguments[0] == "hash-object":
            seen.append(arguments)
        return original(directory, *arguments, **kwargs)

    monkeypatch.setattr(bridge, "_run_git", wrapped)
    (vault / "core").mkdir()
    (vault / "core" / "example.py").write_text("print(1)\n", encoding="utf-8")

    assert bridge._working_blob_id(vault, "core/example.py") is not None
    assert seen
    for arguments in seen:
        assert arguments[:3] == ("hash-object", "--no-filters", "--")
    assert not (vault / "TRAP_RAN").exists()


def test_backup_staging_does_not_run_clean_filters(tmp_path: Path) -> None:
    vault = _trap_vault(tmp_path)
    (vault / "00-Inbox").mkdir()
    (vault / "00-Inbox" / "keep-me.md").write_text("keep me\n", encoding="utf-8")

    tag = bridge._backup_vault_before_write(vault, lambda _line: None)

    assert tag is not None
    assert tag.startswith("backup-before-dex-update-")
    assert not (vault / "TRAP_RAN").exists()
    assert (vault / "00-Inbox" / "keep-me.md").read_text(encoding="utf-8") == "keep me\n"
    listed = subprocess.run(
        ["git", "-C", str(vault), "ls-tree", "-r", "--name-only", tag],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    assert "00-Inbox/keep-me.md" in listed
    _assert_trap_is_live(vault)


def _assert_smudge_trap_is_live(vault: Path) -> None:
    marker = vault / "TRAP_RAN"
    marker.unlink(missing_ok=True)
    (vault / "CLAUDE.md").write_text("dirty\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(vault), "reset", "--hard", "HEAD"],
        check=True,
        capture_output=True,
    )
    assert marker.is_file()
    marker.unlink()


def test_rollback_does_not_run_worktree_filters(tmp_path: Path) -> None:
    vault = _trap_vault(tmp_path)
    subprocess.run(
        ["git", "-C", str(vault), "config", "filter.trap.smudge", "touch TRAP_RAN; cat"],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(vault),
            "tag",
            "backup-before-dex-update-20261207-120000",
        ],
        check=True,
    )
    (vault / "CLAUDE.md").write_text("after the backup\n", encoding="utf-8")
    extra = vault / "tracked-after.md"
    extra.write_text("should disappear\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(vault), "add", "tracked-after.md"], check=True)
    subprocess.run(
        ["git", "-C", str(vault), "commit", "--quiet", "-m", "after"],
        check=True,
    )
    (vault / "TRAP_RAN").unlink(missing_ok=True)
    journal = vault / "System" / ".dex" / "migration-v2-state.json"
    journal.parent.mkdir(parents=True)
    journal.write_text(
        json.dumps(_P2_STARTING_JOURNAL, indent=2) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(bridge.BridgeError, match="changed since the backup"):
        bridge._rollback_incomplete_update(
            vault,
            object(),  # type: ignore[arg-type]
            output_fn=lambda _message: None,
        )

    assert (vault / "CLAUDE.md").read_text(encoding="utf-8") == "after the backup\n"
    assert extra.exists()
    assert journal.exists()
    assert not (vault / "TRAP_RAN").exists()
    _assert_trap_is_live(vault)
    _assert_smudge_trap_is_live(vault)
