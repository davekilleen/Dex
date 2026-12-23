"""Tests for the portable-vault ownership contract and its CI gate.

The gate invariants each carry a red-when-removed style proof: we show the
gate FAILS when the invariant it protects is violated, not just that it
passes on the healthy tree.
"""

from __future__ import annotations

import inspect
import json
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from core import portable_contract

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_portable_contract_v2_versions_the_new_room_pin_wire_shape() -> None:
    v1_document = portable_contract.build_contract_document(contract_version=1)
    v1_schema = portable_contract.build_contract_schema(contract_version=1)
    v2_document = portable_contract.build_contract_document(contract_version=2)
    v2_schema = portable_contract.build_contract_schema(contract_version=2)

    assert portable_contract.CONTRACT_VERSION == 2
    assert v1_schema["$id"] != v2_schema["$id"]
    Draft202012Validator.check_schema(v1_schema)
    Draft202012Validator.check_schema(v2_schema)
    assert list(Draft202012Validator(v1_schema).iter_errors(v1_document)) == []
    assert list(Draft202012Validator(v2_schema).iter_errors(v2_document)) == []

    # A consumer can distinguish the historical v1 room shape from v2's
    # release-authoritative skill pins. Neither wire shape masquerades as the
    # other version.
    assert list(Draft202012Validator(v2_schema).iter_errors(v1_document))
    assert list(Draft202012Validator(v1_schema).iter_errors(v2_document))
    assert all("skill_sources" not in room for room in v1_document["capabilities"].values())
    assert all("skill_sources" in room for room in v2_document["capabilities"].values())


def test_room_upgrade_ledger_preserves_all_published_payload_identities() -> None:
    expected = {
        "career-setup": {
            (
                "v1.95.2",
                "12784bb4a2c5bb1edc786226b2e4108a34db85583c9d59ea80b1a941fb6b474c",
                14824,
            ),
            (
                "v1.70.0",
                "06bfbd6de60a204449eb793508201431587d7c0b34b57d4b5c4a4421847e1f59",
                14812,
            ),
        },
        "career-coach": {
            (
                "v1.95.2",
                "356de976657e23a399c19bd09f580e429cc0c3fc7da4a79095345b6ce8c8d352",
                29547,
            ),
            (
                "v1.83.0",
                "ae9b0e67688e45a8e24233c28781a18a8b527eee0ab49e3999c8a4d5bc1fd26a",
                29185,
            ),
            (
                "v1.70.0",
                "0bda287205a5f1674dcaada2f596e61505d63443518cab5dd350b0ec1b2885dd",
                29179,
            ),
        },
        "resume-builder": {
            (
                "v1.95.2",
                "f759f12154a6b928ad4e16bf2bf82c363d6e9baf9cd9ddfedd639b60fc51d5de",
                29649,
            ),
        },
        "quarter-plan": {
            (
                "v1.95.2",
                "08679c722b1555563e125a7bbc67ef1ccf1dfa367f522a5eb8565cea77fd937f",
                9406,
            ),
            (
                "v1.97.37",
                "330b61f5e0d7c5a1eecbb3453b102fcdc795e7eaf13adf8a361a93bd0a06dc94",
                14097,
            ),
        },
        "quarter-review": {
            (
                "v1.95.2",
                "069b339f63aa436b8ae01b16d97756b14f003f9069eb10c11827ed9abf5df794",
                12851,
            ),
            (
                "v1.97.37",
                "a55db8afede1a60e7de564610a6110fc418a53a434e5ece59a3fab1074bd4fb1",
                19152,
            ),
        },
    }
    document = portable_contract.build_contract_document(contract_version=2)
    observed = {
        pin["skill"]: {
            (previous["release"], previous["sha256"], previous["byte_size"]) for previous in pin["previous_payloads"]
        }
        for room in document["capabilities"].values()
        for pin in room["skill_sources"]
        if pin["previous_payloads"]
    }

    assert observed == expected


def _tracked_paths() -> list[str]:
    output = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line for line in output.splitlines() if line]


# ---------------------------------------------------------------------------
# Resolution semantics
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "ownership", "denied"),
    [
        # brain
        ("core/utils/doctor.py", "brain", False),
        (".claude/skills/daily-plan/SKILL.md", "brain", False),
        ("CLAUDE.md", "generated", False),
        ("06-Resources/Dex_System/Dex_System_Guide.md", "brain", False),
        # seed: exact starters only
        ("03-Tasks/Tasks.md", "seed", False),
        ("04-Projects/README.md", "seed", False),
        ("System/Templates/Person_Page.md", "seed", False),
        ("System/integrations/config.yaml", "seed", False),
        ("System/user-profile.yaml", "seed", False),
        # vault: user content, regions, values, extensions
        ("04-Projects/My_Project/notes.md", "vault", False),
        ("01-Quarter_Goals/my-goals-2027.md", "vault", False),
        ("06-Resources/my-research/notes.md", "vault", False),
        (".claude/skills-custom/mine/SKILL.md", "vault", False),
        (".claude/skills/daily-plan-custom/SKILL.md", "vault", False),
        (".agents/skills/weekly-reflection-custom/SKILL.md", "vault", False),
        ("CLAUDE-custom.md", "vault", False),
        (".mcp.json", "vault", False),
        ("System/folder-paths.yaml", "vault", False),
        # secrets: vault AND hard-denied
        (".env", "vault", True),
        (".env.local", "vault", True),
        ("System/credentials/token.json", "vault", True),
        ("some/dir/private.pem", "vault", True),
        ("integrations/service-token.json", "vault", True),
        # generated / runtime
        # Retired from the current tree (MIT has no separate commercial file)
        # but historic releases shipped it; updates must still classify it.
        ("COMMERCIAL_LICENSE.md", "brain", False),
        ("System/.installed-files.manifest", "generated", False),
        ("packages/dex-contracts/dist/paths.contract.json", "generated", False),
        ("System/.dex/gardener.json", "runtime", False),
        (portable_contract.AUTOMATION_OWNERSHIP_RELATIVE, "runtime", False),
        ("System/.onboarding-session.json", "runtime", False),
        ("System/Session_Learnings/2026-05-01.md", "runtime", False),
    ],
)
def test_resolution_semantics(path: str, ownership: str, denied: bool) -> None:
    resolution = portable_contract.resolve(path)
    assert resolution.ownership == ownership
    assert resolution.denied is denied


def test_exact_seed_beats_region_and_specificity_orders_directories() -> None:
    # Exact starter file wins over its vault region.
    assert portable_contract.resolve("03-Tasks/Tasks.md").rule_id == "seed-tasks-file"
    # Shipped system docs are enumerated file-by-file as brain…
    assert portable_contract.resolve("06-Resources/Dex_System/README.md").rule_id == "brain-doc-dex-system-readme"


def test_user_file_next_to_shipped_docs_is_vault_not_brain() -> None:
    """Review finding #1: a user's own note under 06-Resources/Dex_System/
    must fall through to the vault region — an update may never clobber it."""
    resolution = portable_contract.resolve("06-Resources/Dex_System/my-notes.md")
    assert resolution.ownership == "vault"
    assert resolution.rule_id == "vault-resources"
    verdict = portable_contract.update_write_verdict("06-Resources/Dex_System/my-notes.md", exists=True)
    assert verdict.allowed is False


def test_custom_agent_skill_namespace_is_vault_owned_without_widening_brain_rule() -> None:
    """Generated ``.agents`` skills preserve user ``-custom`` directories."""
    custom = portable_contract.resolve(".agents/skills/my-skill-custom/SKILL.md")
    shipped = portable_contract.resolve(".agents/skills/my-skill/SKILL.md")

    assert custom.ownership == "vault"
    assert custom.rule_id == "vault-agents-skills-custom"
    assert shipped.ownership == "brain"
    assert shipped.rule_id == "brain-agents"


def test_deny_check_is_case_folded_for_macos() -> None:
    """Review finding #4: APFS is case-insensitive; odd-case secrets must deny."""
    for path in ("secret.PEM", ".ENV", "System/Credentials/x.json", "a/B.KEY"):
        assert portable_contract.is_denied(path), path
        assert portable_contract.resolve(path).denied is True, path


def test_mutation_policy_travels_in_the_document() -> None:
    document = portable_contract.build_contract_document()
    assert document["mutation_policy"] == {
        "brain": "replace",
        "generated": "regenerate",
        "runtime": "never",
        "seed": "write-if-absent",
        "vault": "never",
    }


@pytest.mark.parametrize(
    ("path", "exists", "allowed", "action"),
    [
        ("core/utils/doctor.py", True, True, "replace"),
        ("COMMERCIAL_LICENSE.md", True, True, "replace"),
        ("03-Tasks/Tasks.md", False, True, "write-if-absent"),
        ("03-Tasks/Tasks.md", True, False, "write-if-absent"),  # user file wins
        ("System/.installed-files.manifest", True, True, "regenerate"),
        ("04-Projects/My_Project/notes.md", True, False, "never"),
        ("System/Session_Learnings/2026-05-01.md", False, False, "never"),
        ("System/.onboarding-session.json", False, False, "never"),
        (".env", False, False, "deny"),
        ("totally/unknown/path.xyz", False, False, "unclassified-never-write"),
    ],
)
def test_update_write_verdict(path: str, exists: bool, allowed: bool, action: str) -> None:
    verdict = portable_contract.update_write_verdict(path, exists=exists)
    assert verdict.allowed is allowed
    assert verdict.action == action


@pytest.mark.parametrize(
    "relative_path",
    [
        "01-Quarter_Goals/Quarter_Goals.md",
        "05-Areas/Career/Evidence/README.md",
    ],
)
def test_protected_capability_seeds_ship_with_write_if_absent_policy(
    relative_path: str,
) -> None:
    seed = REPO_ROOT / relative_path
    assert seed.is_file(), (
        f"{relative_path} is a protected shipped seed. If retirement is deliberate, "
        "declare it explicitly and update this regression with the migration proof."
    )

    absent = portable_contract.update_write_verdict(relative_path, exists=False)
    existing = portable_contract.update_write_verdict(relative_path, exists=True)
    assert absent.allowed is True
    assert absent.action == "write-if-absent"
    assert existing.allowed is False
    assert existing.action == "write-if-absent"


@pytest.mark.parametrize(
    ("path", "exists"),
    [
        ("04-Projects/My_Project/notes.md", True),
        ("core/utils/doctor.py", True),
        ("03-Tasks/Tasks.md", False),
        (".env", False),
        ("totally/unknown/path.xyz", False),
    ],
)
def test_explicit_default_operation_matches_omitted_operation(
    path: str,
    exists: bool,
) -> None:
    assert portable_contract.update_write_verdict(
        path,
        exists=exists,
        operation="update",
    ) == portable_contract.update_write_verdict(path, exists=exists)


@pytest.mark.parametrize(
    "path",
    [
        "CLAUDE-custom.md",
        "System/.dex/customization-migrations/abc123/manifest.json",
    ],
)
def test_customization_migration_operation_allows_only_seams(path: str) -> None:
    verdict = portable_contract.update_write_verdict(
        path,
        exists=True,
        operation="customization-migration",
    )

    assert verdict.allowed is True
    assert verdict.action == "write-with-user-approval"


def test_customization_migration_operation_refuses_outside_seams() -> None:
    verdict = portable_contract.update_write_verdict(
        "05-Areas/People/Jane_Doe.md",
        exists=True,
        operation="customization-migration",
    )

    assert verdict.allowed is False
    assert verdict.action == "outside-migration-seams"


def test_customization_migration_seam_prefix_requires_trailing_slash() -> None:
    # This pins the trailing-slash prefix semantics against matcher refactors.
    verdict = portable_contract.update_write_verdict(
        "System/.dex/customization-migrations-evil/secret.md",
        exists=True,
        operation="customization-migration",
    )

    assert verdict.allowed is False
    assert verdict.action == "outside-migration-seams"


@pytest.mark.parametrize(
    "path",
    [
        "System/.dex/customization-migrations/abc123/token.json",
        "System/.dex/customization-migrations/abc123/private.key",
    ],
)
def test_customization_migration_denies_additional_seam_secret_types(path: str) -> None:
    verdict = portable_contract.update_write_verdict(
        path,
        exists=False,
        operation="customization-migration",
    )

    assert verdict.allowed is False
    assert verdict.action == "deny"


def test_default_update_denies_customization_migration_seam() -> None:
    verdict = portable_contract.update_write_verdict(
        "System/.dex/customization-migrations/abc123/manifest.json",
        exists=True,
    )

    assert verdict.allowed is False
    assert verdict.action == "never"


@pytest.mark.parametrize(
    "path",
    [
        ".claude/skills/alpha-custom/SKILL.md",
        ".agents/skills/alpha-custom/SKILL.md",
    ],
)
def test_conflict_resolution_may_create_absent_custom_skill_sidecar(path: str) -> None:
    update = portable_contract.update_write_verdict(path, exists=False)
    created = portable_contract.update_write_verdict(
        path,
        exists=False,
        operation="conflict-resolution",
    )
    existing = portable_contract.update_write_verdict(
        path,
        exists=True,
        operation="conflict-resolution",
    )

    assert update.allowed is False
    assert update.action == "never"
    assert created.allowed is True
    assert created.action == "write-if-absent"
    assert existing.allowed is False
    assert existing.action == "write-if-absent"


def test_custom_skill_wildcard_matches_one_segment_only() -> None:
    assert portable_contract._matches_dir_rule(
        ".claude/skills/alpha-custom/SKILL.md",
        ".claude/skills/*-custom",
    )
    assert not portable_contract._matches_dir_rule(
        ".claude/skills/nested/alpha-custom/SKILL.md",
        ".claude/skills/*-custom",
    )


@pytest.mark.parametrize("path", ["core-backup/utils/doctor.py", "04-Projects-old/plan.md"])
def test_directory_rule_does_not_claim_a_folder_that_only_starts_with_its_name(path: str) -> None:
    """Intent: a literal rule's plain prefix test keeps the folder boundary.

    A user's ``core-backup`` read as Dex's ``core`` would be brain, which an
    update may replace.
    """
    with pytest.raises(portable_contract.ContractViolation):
        portable_contract.resolve(path)


@pytest.mark.parametrize(
    ("path", "rule_id"),
    [("04-Projects", "vault-projects"), ("System/.dex", "runtime-dex-dir")],
)
def test_directory_rule_claims_the_folder_itself(path: str, rule_id: str) -> None:
    """Intent: a literal rule's plain prefix test still covers the folder, not only its contents."""
    assert portable_contract.resolve(path).rule_id == rule_id


def test_dir_rule_matcher_stays_runnable_on_macos_system_python() -> None:
    """The quality job runs this module with /usr/bin/python3 on macOS (3.9)."""
    source = inspect.getsource(portable_contract._matches_dir_rule)
    assert "zip(" in source
    assert "strict=" not in source


def test_conflict_resolution_still_replaces_the_canonical_skill() -> None:
    verdict = portable_contract.update_write_verdict(
        ".claude/skills/alpha/SKILL.md",
        exists=True,
        operation="conflict-resolution",
    )

    assert verdict.allowed is True
    assert verdict.action == "replace"


def test_conflict_resolution_does_not_open_unrelated_vault_paths() -> None:
    verdict = portable_contract.update_write_verdict(
        "04-Projects/My_Project/notes.md",
        exists=False,
        operation="conflict-resolution",
    )

    assert verdict.allowed is False
    assert verdict.action == "never"


@pytest.mark.parametrize(
    "path",
    [
        ".claude/skills/alpha-custom/SKILL.md",
        ".agents/skills/alpha-custom/SKILL.md",
    ],
)
def test_adoption_rewind_may_restore_or_delete_custom_skill_sidecar(path: str) -> None:
    existing = portable_contract.update_write_verdict(
        path,
        exists=True,
        operation="adoption-rewind",
    )
    absent = portable_contract.update_write_verdict(
        path,
        exists=False,
        operation="adoption-rewind",
    )
    update = portable_contract.update_write_verdict(path, exists=True)

    assert existing.allowed is True
    assert existing.action == "restore-custom-sidecar"
    assert absent.allowed is True
    assert absent.action == "restore-custom-sidecar"
    assert update.allowed is False
    assert update.action == "never"


def test_adoption_rewind_does_not_open_unrelated_vault_paths() -> None:
    verdict = portable_contract.update_write_verdict(
        "04-Projects/My_Project/notes.md",
        exists=True,
        operation="adoption-rewind",
    )

    assert verdict.allowed is False
    assert verdict.action == "never"


def test_update_write_verdict_operation_is_keyword_only_with_update_default() -> None:
    # Existing mutation-test monkeypatches use lambda path, *, exists — any future
    # caller passing operation= must update them.
    parameters = inspect.signature(portable_contract.update_write_verdict).parameters

    assert "operation" in parameters
    assert parameters["operation"].default == "update"
    assert parameters["operation"].kind is inspect.Parameter.KEYWORD_ONLY


def test_capability_state_operation_only_authorizes_the_live_profile() -> None:
    allowed = portable_contract.update_write_verdict(
        "System/user-profile.yaml",
        exists=True,
        operation="capability-state",
    )
    refused = portable_contract.update_write_verdict(
        "System/user-profile-template.yaml",
        exists=True,
        operation="capability-state",
    )

    assert allowed.allowed is True
    assert allowed.action == "write-capability-state"
    assert refused.allowed is False
    assert refused.action == "outside-capability-state"


def test_onboarding_context_operation_only_authorizes_the_live_profile() -> None:
    allowed = portable_contract.update_write_verdict(
        "System/user-profile.yaml",
        exists=True,
        operation="onboarding-context",
    )
    refused = portable_contract.update_write_verdict(
        "System/.onboarding-session.json",
        exists=True,
        operation="onboarding-context",
    )

    assert allowed.allowed is True
    assert allowed.action == "write-onboarding-context"
    assert refused.allowed is False
    assert refused.action == "outside-onboarding-context"


def test_automation_ownership_operation_only_authorizes_its_sidecar() -> None:
    allowed = portable_contract.update_write_verdict(
        portable_contract.AUTOMATION_OWNERSHIP_RELATIVE,
        exists=True,
        operation="automation-ownership",
    )
    refused = portable_contract.update_write_verdict(
        "System/.dex/ledger/automation.jsonl",
        exists=False,
        operation="automation-ownership",
    )

    assert allowed.allowed is True
    assert allowed.action == "write-automation-ownership"
    assert allowed.rule_id == "runtime-automation-ownership"
    assert refused.allowed is False
    assert refused.action == "outside-automation-ownership"


@pytest.mark.parametrize(
    "path",
    [
        "System/user-profile.yaml",
        "System/pillars.yaml",
        "System/.onboarding-complete",
        "System/.onboarding-session.json",
        "System/.dex/harness-profile.json",
        "CLAUDE.md",
        ".mcp.json",
        "core/paths.json",
        "03-Tasks/Tasks.md",
        "02-Week_Priorities/Week_Priorities.md",
        ".claude/skills/career-setup/SKILL.md",
        "05-Areas/Career/Evidence/README.md",
    ],
)
def test_onboarding_provision_operation_authorizes_only_declared_outputs(path: str) -> None:
    verdict = portable_contract.update_write_verdict(
        path,
        exists=True,
        operation="onboarding-provision",
    )

    assert verdict.allowed is True
    assert verdict.action == "write-onboarding-provision"


@pytest.mark.parametrize(
    "path",
    [
        "System/.onboarding/other.json",
        "System/credentials/token.json",
        ".claude/skills/not-a-room-skill/SKILL.md",
        "05-Areas/Career/private.md",
        "README.md",
    ],
)
def test_onboarding_provision_operation_refuses_adjacent_and_denied_paths(path: str) -> None:
    verdict = portable_contract.update_write_verdict(
        path,
        exists=False,
        operation="onboarding-provision",
    )

    assert verdict.allowed is False
    assert verdict.action in {"deny", "outside-onboarding-provision"}


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        "System/.dex/customization-migrations/abc123/.env",
        "System/.dex/customization-migrations/abc123/private.pem",
    ],
)
def test_customization_migration_hard_deny_wins_inside_or_outside_seams(
    path: str,
) -> None:
    verdict = portable_contract.update_write_verdict(
        path,
        exists=False,
        operation="customization-migration",
    )

    assert verdict.allowed is False
    assert verdict.action == "deny"


def test_customization_migration_hard_deny_survives_unclassified_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = "uncovered/private.pem"
    assert portable_contract.is_denied(path) is True

    def unclassified(candidate: str) -> portable_contract.Resolution:
        raise portable_contract.ContractViolation(f"no ownership rule classifies: {candidate}")

    monkeypatch.setattr(portable_contract, "resolve", unclassified)
    with pytest.raises(portable_contract.ContractViolation):
        portable_contract.resolve(path)

    verdict = portable_contract.update_write_verdict(
        path,
        exists=False,
        operation="customization-migration",
    )

    assert verdict.allowed is False
    assert verdict.action == "deny"
    assert verdict.ownership is None
    assert verdict.rule_id is None


def test_customization_migration_root_escape_is_unclassified() -> None:
    verdict = portable_contract.update_write_verdict(
        "../x",
        exists=False,
        operation="customization-migration",
    )

    assert verdict.allowed is False
    assert verdict.action == "unclassified-never-write"


def test_unknown_write_operation_raises_value_error() -> None:
    with pytest.raises(ValueError, match="unknown write operation"):
        portable_contract.update_write_verdict(
            "README.md",
            exists=True,
            operation="surprise",
        )


def test_customization_migration_contract_view_is_frozen() -> None:
    assert portable_contract.build_contract_document()["customization_migration"] == {
        "version": 0,
        "action": "write-with-user-approval",
        "seam_prefixes": ["System/.dex/customization-migrations/"],
        "seam_paths": ["CLAUDE-custom.md"],
    }


def test_ordinary_transaction_still_cannot_write_customization_seam(
    tmp_path: Path,
) -> None:
    from core.transaction.engine import PlanEntry, PlanRejected, Transaction

    vault = tmp_path / "vault"
    (vault / "System/.dex").mkdir(parents=True)

    with pytest.raises(PlanRejected, match="the ownership contract forbids writing"):
        Transaction.begin(vault, [PlanEntry("CLAUDE-custom.md", b"migration bytes\n")])

    assert not (vault / "CLAUDE-custom.md").exists()


# ---------------------------------------------------------------------------
# The release-anchor seam (A2 addition, adversarial review conditions C1-C3).
# This suite mirrors the customization-migration seam suite above: every test
# is red-when-removed against the named check in the release-anchor branch.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "System/.dex/release-anchor.json",
        "System/.dex/release-anchor.receipt.json",
    ],
)
@pytest.mark.parametrize("exists", [False, True])
def test_release_anchor_operation_allows_only_exact_seam_files(
    path: str, exists: bool
) -> None:
    verdict = portable_contract.update_write_verdict(
        path,
        exists=exists,
        operation="release-anchor",
    )

    assert verdict.allowed is True
    assert verdict.action == "write-release-anchor"


@pytest.mark.parametrize(
    "path",
    [
        # C2: the branch must TERMINATE with its own refusal — reintroducing
        # the conflict-resolution fall-through idiom would return the generic
        # policy's "replace" for this brain path and turn this test red.
        "core/x.py",
        "05-Areas/People/Jane_Doe.md",
        "System/.dex/ledger/000001.json",
        "System/.dex/adoptions/receipt.json",
        "System/.dex/topology.json",
        "CLAUDE-custom.md",
        "System/.dex/customization-migrations/abc123/manifest.json",
    ],
)
def test_release_anchor_operation_refuses_everything_outside_the_seam(
    path: str,
) -> None:
    verdict = portable_contract.update_write_verdict(
        path,
        exists=False,
        operation="release-anchor",
    )

    assert verdict.allowed is False
    assert verdict.action == "outside-release-anchor"


@pytest.mark.parametrize(
    "path",
    [
        # C1: exact files only — a sibling name, a nested path, and a name
        # that merely starts with the anchor path must all refuse. A
        # directory or slashless-prefix grant would allow these.
        "System/.dex/release-anchor-evil.json",
        "System/.dex/release-anchor.json.bak",
        "System/.dex/release-anchor/rows.json",
        "System/.dex/release-anchors.json",
    ],
)
def test_release_anchor_seam_grants_no_directory_or_prefix(path: str) -> None:
    verdict = portable_contract.update_write_verdict(
        path,
        exists=False,
        operation="release-anchor",
    )

    assert verdict.allowed is False
    assert verdict.action == "outside-release-anchor"


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        "System/.dex/release-anchor.key",
        "System/.dex/release-anchor-token.json",
    ],
)
def test_release_anchor_hard_deny_wins_before_the_seam_check(path: str) -> None:
    verdict = portable_contract.update_write_verdict(
        path,
        exists=False,
        operation="release-anchor",
    )

    assert verdict.allowed is False
    assert verdict.action == "deny"


@pytest.mark.parametrize(
    "path",
    [
        "System/.dex/release-anchor.json",
        "System/.dex/release-anchor.receipt.json",
    ],
)
def test_default_update_still_refuses_release_anchor_paths(path: str) -> None:
    verdict = portable_contract.update_write_verdict(path, exists=True)

    assert verdict.allowed is False
    assert verdict.action == "never"


@pytest.mark.parametrize(
    "path",
    [
        "System/.dex/release-anchor.json",
        "System/.dex/release-anchor.receipt.json",
    ],
)
def test_customization_migration_still_refuses_release_anchor_paths(
    path: str,
) -> None:
    # Review §2.11 hazard 3: the anchor never joins the migration seam list,
    # so a migration-consented transaction cannot touch it.
    verdict = portable_contract.update_write_verdict(
        path,
        exists=True,
        operation="customization-migration",
    )

    assert verdict.allowed is False
    assert verdict.action == "outside-migration-seams"


def test_release_anchor_traversal_forms_normalize_before_matching() -> None:
    # §2.6 both directions: a traversal INTO the anchor via the migration
    # seam refuses under the migration operation; a traversal OUT of the
    # anchor into the migration root refuses under the anchor operation.
    into_anchor = portable_contract.update_write_verdict(
        "System/.dex/customization-migrations/../release-anchor.json",
        exists=False,
        operation="customization-migration",
    )
    out_of_anchor = portable_contract.update_write_verdict(
        "System/.dex/release-anchor.json/../customization-migrations/x.json",
        exists=False,
        operation="release-anchor",
    )

    assert into_anchor.allowed is False
    assert into_anchor.action == "outside-migration-seams"
    assert out_of_anchor.allowed is False
    assert out_of_anchor.action == "outside-release-anchor"


def test_release_anchor_root_escape_is_unclassified() -> None:
    verdict = portable_contract.update_write_verdict(
        "../release-anchor.json",
        exists=False,
        operation="release-anchor",
    )

    assert verdict.allowed is False
    assert verdict.action == "unclassified-never-write"


@pytest.mark.parametrize(
    "path",
    [
        "SYSTEM/.dex/release-anchor.json",
        "System/.DEX/Release-Anchor.json",
    ],
)
def test_release_anchor_case_variant_fails_closed(path: str) -> None:
    # §2.8: seam matching stays case-sensitive; a case-folding "fix" must
    # fail this test loudly rather than silently widening the seam on
    # case-sensitive filesystems.
    verdict = portable_contract.update_write_verdict(
        path,
        exists=False,
        operation="release-anchor",
    )

    assert verdict.allowed is False
    assert verdict.action == "outside-release-anchor"


def test_release_anchor_contract_view_is_frozen() -> None:
    # C3: the seam travels in the frozen JSON view. Changing it is a
    # deliberate contract change — this failing IS the tripwire working.
    assert portable_contract.build_contract_document()["release_anchor"] == {
        "version": 0,
        "action": "write-release-anchor",
        "seam_paths": [
            "System/.dex/release-anchor.json",
            "System/.dex/release-anchor.receipt.json",
        ],
    }


@pytest.mark.parametrize(
    "path",
    [
        "System/.dex/release-anchor.json",
        "System/.dex/release-anchor.receipt.json",
    ],
)
def test_ordinary_transaction_still_cannot_write_release_anchor(
    tmp_path: Path, path: str
) -> None:
    from core.transaction.engine import PlanEntry, PlanRejected, Transaction

    vault = tmp_path / "vault"
    (vault / "System/.dex").mkdir(parents=True)

    with pytest.raises(PlanRejected, match="the ownership contract forbids writing"):
        Transaction.begin(vault, [PlanEntry(path, b"{}\n")])

    assert not (vault / path).exists()


@pytest.mark.parametrize(
    "path",
    [
        "System/.installed-files.manifest",
        "System/.release-catalog.json",
        "core/lifecycle/catalog/release-hashes.json",
        "System/.dex/established-baseline.receipt.json",
    ],
)
@pytest.mark.parametrize("exists", [False, True])
def test_establish_baseline_operation_allows_only_exact_seam_files(
    path: str, exists: bool
) -> None:
    verdict = portable_contract.update_write_verdict(
        path,
        exists=exists,
        operation="establish-baseline",
    )

    assert verdict.allowed is True
    assert verdict.action == "write-establish-baseline"


@pytest.mark.parametrize(
    "path",
    [
        "core/x.py",
        "05-Areas/People/Jane_Doe.md",
        "System/.dex/release-anchor.json",
        "CLAUDE-custom.md",
        "core/lifecycle/catalog/release-hashes.json.bak",
        "System/.dex/established-baseline.receipt.json.bak",
    ],
)
def test_establish_baseline_operation_refuses_everything_outside_the_seam(
    path: str,
) -> None:
    verdict = portable_contract.update_write_verdict(
        path,
        exists=False,
        operation="establish-baseline",
    )

    assert verdict.allowed is False
    assert verdict.action == "outside-establish-baseline"


def test_establish_baseline_contract_view_is_frozen() -> None:
    assert portable_contract.build_contract_document()["establish_baseline"] == {
        "version": 0,
        "action": "write-establish-baseline",
        "seam_paths": [
            "System/.installed-files.manifest",
            "System/.release-catalog.json",
            "core/lifecycle/catalog/release-hashes.json",
            "System/.dex/established-baseline.receipt.json",
        ],
    }


def test_ordinary_transaction_still_cannot_write_establish_baseline_receipt(
    tmp_path: Path,
) -> None:
    from core.transaction.engine import PlanEntry, PlanRejected, Transaction

    vault = tmp_path / "vault"
    (vault / "System/.dex").mkdir(parents=True)
    path = "System/.dex/established-baseline.receipt.json"

    with pytest.raises(PlanRejected, match="the ownership contract forbids writing"):
        Transaction.begin(vault, [PlanEntry(path, b"{}\n")])

    assert not (vault / path).exists()


def test_legacy_shipped_runtime_surfaces_the_baseline_debt() -> None:
    debt = portable_contract.legacy_shipped_runtime(_tracked_paths())
    # Runtime debt still exists, but untrack-v1 no longer ships personal
    # Session_Learnings entries.
    assert "System/usage_log.md" in debt
    assert not any(path.startswith("System/Session_Learnings/") for path in debt)


def test_traversal_and_empty_paths_are_rejected() -> None:
    with pytest.raises(portable_contract.ContractViolation):
        portable_contract.resolve("../outside")
    with pytest.raises(portable_contract.ContractViolation):
        portable_contract.resolve("")


def test_unknown_path_raises_and_unclassified_reports_it() -> None:
    with pytest.raises(portable_contract.ContractViolation):
        portable_contract.resolve("totally/unknown/path.xyz")
    assert portable_contract.unclassified(["totally/unknown/path.xyz"]) == ["totally/unknown/path.xyz"]


# ---------------------------------------------------------------------------
# Whole-tree invariants (the gate's substance, asserted directly)
# ---------------------------------------------------------------------------


def test_every_tracked_path_classifies() -> None:
    missing = portable_contract.unclassified(_tracked_paths())
    assert missing == []


def test_no_tracked_path_is_release_forbidden() -> None:
    assert portable_contract.release_forbidden(_tracked_paths()) == []


def test_release_forbidden_flags_vault_and_denied_content() -> None:
    forbidden = portable_contract.release_forbidden(["04-Projects/private-notes.md", ".env", "core/utils/doctor.py"])
    assert "04-Projects/private-notes.md" in forbidden
    assert ".env" in forbidden
    assert "core/utils/doctor.py" not in forbidden


def test_capability_rooms_cover_gated_regions() -> None:
    capabilities = portable_contract.CAPABILITIES
    assert set(capabilities) == {"career", "companies", "quarter_goals"}
    gated_folders = {folder for spec in capabilities.values() for folder in spec["folders"]}
    assert gated_folders == {
        "05-Areas/Career",
        "05-Areas/Companies",
        "01-Quarter_Goals",
    }
    # The spine is not a capability by design.
    assert "meetings" not in capabilities
    assert "people" not in capabilities
    assert "tasks" not in capabilities
    assert capabilities["career"]["default_enabled"] is True
    assert capabilities["companies"]["default_enabled"] is True
    assert capabilities["quarter_goals"]["default_enabled"] is True


def test_committed_dist_matches_source_of_truth() -> None:
    committed = json.loads(
        (REPO_ROOT / "packages/dex-contracts/dist/portable-vault.contract.json").read_text(encoding="utf-8")
    )
    assert committed == portable_contract.build_contract_document()
    committed_schema = json.loads(
        (REPO_ROOT / "packages/dex-contracts/dist/portable-vault.schema.json").read_text(encoding="utf-8")
    )
    assert committed_schema == portable_contract.build_contract_schema()


def test_rule_ids_are_unique_and_document_is_deterministic() -> None:
    ids = [rule.rule_id for rule in portable_contract.RULES]
    assert len(ids) == len(set(ids))
    assert portable_contract.build_contract_document() == (portable_contract.build_contract_document())


def test_sync_folder_marker_data_is_explicitly_release_owned() -> None:
    resolution = portable_contract.resolve("core/data/sync-folder-markers.json")

    assert resolution is not None
    assert resolution.rule_id == "brain-sync-folder-markers"
    assert resolution.ownership == "brain"


def test_generated_core_paths_wins_over_the_brain_core_directory() -> None:
    resolution = portable_contract.resolve("core/paths.json")

    assert resolution.rule_id == "generated-core-paths"
    assert resolution.ownership == "generated"


# ---------------------------------------------------------------------------
# The gate script: red-when-removed proofs in an isolated fixture repo
# ---------------------------------------------------------------------------


def _gate_fixture(tmp_path: Path) -> Path:
    """A minimal repo the real gate script runs against."""
    root = tmp_path / "repository"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    # Git on a Linux runner cannot guess an author from the host name, so the
    # commit below needs an identity of its own.
    subprocess.run(["git", "config", "user.name", "Dex Tests"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "tests@example.com"], cwd=root, check=True)
    for relative in (
        "scripts/check-portable-contract.py",
        "scripts/check-portable-contract.sh",
        "scripts/generate-portable-contract.py",
        "core/portable_contract.py",
        "core/utils/local_git.py",
        "core/__init__.py",
        "core/utils/__init__.py",
    ):
        source = REPO_ROOT / relative
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
    dist = root / "packages/dex-contracts/dist"
    dist.mkdir(parents=True)
    for name in ("portable-vault.contract.json", "portable-vault.schema.json"):
        (dist / name).write_bytes((REPO_ROOT / "packages/dex-contracts/dist" / name).read_bytes())
    subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "fixture"], cwd=root, check=True, capture_output=True)
    return root


def _run_gate(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "scripts/check-portable-contract.py"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def test_gate_passes_on_healthy_fixture(tmp_path: Path) -> None:
    root = _gate_fixture(tmp_path)
    result = _run_gate(root)
    assert result.returncode == 0, result.stdout + result.stderr


def test_gate_red_on_unclassified_path(tmp_path: Path) -> None:
    root = _gate_fixture(tmp_path)
    stray = root / "totally-new-toplevel" / "thing.txt"
    stray.parent.mkdir()
    stray.write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)

    result = _run_gate(root)

    assert result.returncode == 1
    assert "UNCLASSIFIED" in result.stdout


def test_gate_red_on_vault_content_in_tree(tmp_path: Path) -> None:
    root = _gate_fixture(tmp_path)
    leaked = root / "04-Projects" / "Private_Client" / "notes.md"
    leaked.parent.mkdir(parents=True)
    leaked.write_text("user content that must never ship\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)

    result = _run_gate(root)

    assert result.returncode == 1
    assert "RELEASE-FORBIDDEN" in result.stdout


def test_gate_red_on_dist_drift(tmp_path: Path) -> None:
    root = _gate_fixture(tmp_path)
    contract_path = root / "packages/dex-contracts/dist/portable-vault.contract.json"
    document = json.loads(contract_path.read_text(encoding="utf-8"))
    document["rules"] = document["rules"][:-1]  # drop one rule -> drift
    contract_path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

    result = _run_gate(root)

    assert result.returncode == 1
    assert "DRIFT" in result.stdout
