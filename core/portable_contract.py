"""The portable-vault ownership contract: who owns every path in a Dex install.

This module is the SOURCE OF TRUTH for the ownership contract ratified in
Vault_Contract v1 (2026-06-18) — the shared spine consumed by the Brain/Vault
split (migrator), the upgrade engine (snapshot/apply/verify/rollback), and the
capability rooms. The committed JSON view in
``packages/dex-contracts/dist/portable-vault.contract.json`` is generated from
here by ``scripts/generate-portable-contract.py`` and must never be hand-edited.

Five ownership classes:

- ``brain``      release-owned; an update replaces it wholesale.
- ``vault``      the user's content; an update NEVER writes it.
- ``seed``       shipped once, then user-owned; written only if absent.
- ``generated``  machine-derived; regenerated, neither user- nor release-precious.
- ``runtime``    local machine state; never shipped, never updated.

Resolution semantics (``resolve``): the hard-deny patterns are checked first
and veto everything; then the most specific rule wins (exact file match beats
directory prefix; longer prefix beats shorter). Every tracked repo path MUST
resolve — ``scripts/check-portable-contract.sh`` fails CI otherwise — so adding
a new top-level path to the repo requires a deliberate classification here.

LIMITATION — folder remapping (Vault_Contract §2a): classification assumes the
DEFAULT PARA layout. A user may remap folders via ``System/folder-paths.yaml``;
consumers scanning a real installed vault MUST canonicalize remapped paths back
to their semantic defaults before resolving, or treat them as unclassified.
The fail-safe is :func:`update_write_verdict`: an unclassified path is NEVER
written. Native ``folder_map`` support lands with the first consumer (PR-1).

Design notes live in ``docs/portable-vault-contract-design.md``.
"""

from __future__ import annotations

import fnmatch
import posixpath
from dataclasses import dataclass
from typing import Iterable

CONTRACT_VERSION = 2
SUPPORTED_CONTRACT_VERSIONS = (1, CONTRACT_VERSION)
VAULT_SCHEMA_SUPPORTED = ">=1 <2"
ANALYTICS_ATTEMPT_RECEIPT_RELATIVE = "System/.dex/analytics-attempts.jsonl"
AUTOMATION_OWNERSHIP_RELATIVE = "System/.dex/automation-ownership.json"
# The adoption log is a runtime file that two callers mutate: feature ticks and
# consent decisions. Both go through one service operation so a concurrent pair
# cannot lose a whole-file change. The cap is generous against a shipped starter
# of a few kilobytes and still bounds the transaction read.
USAGE_LOG_RELATIVE = "System/usage_log.md"
USAGE_LOG_TRANSACTION_MAX_BYTES = 256 * 1024
AUTOMATION_OWNERSHIP_TRANSACTION_MAX_BYTES = 64 * 1024
# A receipt retains a bounded rolling history. A prior release could write one
# safe record beyond the retained cap, so the transaction has exactly that
# extra recovery room to validate the full existing file before it keeps whole
# newest records under the retained cap.
ANALYTICS_ATTEMPT_RECEIPT_MAX_EXISTING_BYTES = 256 * 1024
ANALYTICS_ATTEMPT_RECEIPT_MAX_RECORD_BYTES = 256
ANALYTICS_ATTEMPT_RECEIPT_TRANSACTION_MAX_BYTES = (
    ANALYTICS_ATTEMPT_RECEIPT_MAX_EXISTING_BYTES
    + ANALYTICS_ATTEMPT_RECEIPT_MAX_RECORD_BYTES
)

OWNERSHIP_CLASSES = ("brain", "vault", "seed", "generated", "runtime")

# ---------------------------------------------------------------------------
# Hard-deny: no engine write-plan may EVER target these, regardless of class.
# From Vault_Contract §3 (secrets row) + the v1-to-v2 migrator's deny set.
# Patterns are fnmatch-style, matched against the full vault-relative path and
# against every basename segment (so "*.pem" denies a .pem anywhere).
# ---------------------------------------------------------------------------
HARD_DENY_PATTERNS = (
    ".env",
    ".env.*",
    ".git",
    ".git/*",
    "System/credentials",
    "System/credentials/*",
    "*token.json",
    "*.key",
    "*.pem",
)

# ---------------------------------------------------------------------------
# Vault regions: directories that belong to the USER in an installed vault.
# An update engine must never write inside them except to place the explicit
# `seed` files below (and only when absent). Tracked repo files under these
# regions are shipped starters, classified individually.
# ---------------------------------------------------------------------------
VAULT_REGIONS = (
    "00-Inbox",
    "01-Quarter_Goals",
    "02-Week_Priorities",
    "03-Tasks",
    "04-Projects",
    "05-Areas",
    "06-Resources",
    "07-Archives",
)


@dataclass(frozen=True)
class Rule:
    """One ownership rule. ``path`` is vault-relative, POSIX separators.

    ``kind`` is ``"file"`` (exact match) or ``"dir"`` (the path itself and
    everything under it). Directory paths may contain shell-style wildcards;
    matching is segment-aware so a ``*-custom`` namespace cannot consume a
    slash and accidentally classify a sibling subtree. ``note`` documents WHY,
    for humans and reviews.
    """

    rule_id: str
    path: str
    kind: str  # "file" | "dir"
    ownership: str
    note: str = ""


def _r(rule_id: str, path: str, kind: str, ownership: str, note: str = "") -> Rule:
    if ownership not in OWNERSHIP_CLASSES:
        raise ValueError(f"unknown ownership class: {ownership}")
    if kind not in ("file", "dir"):
        raise ValueError(f"unknown rule kind: {kind}")
    return Rule(rule_id, path.rstrip("/"), kind, ownership, note)


# ---------------------------------------------------------------------------
# The ruleset. Order does not matter for resolution (specificity wins), but
# keep it grouped and readable: brain, seed, generated, runtime, vault.
# ---------------------------------------------------------------------------
RULES: tuple[Rule, ...] = (
    # --- brain: engine + shipped surface, replaced wholesale on update -----
    _r(
        "brain-sync-folder-markers",
        "core/data/sync-folder-markers.json",
        "file",
        "brain",
        "shared release-owned sync-provider table consumed by Python and CommonJS",
    ),
    _r("brain-core", "core", "dir", "brain"),
    _r("brain-scripts", "scripts", "dir", "brain"),
    _r("brain-dot-scripts", ".scripts", "dir", "brain"),
    _r("brain-packages", "packages", "dir", "brain",
       "package sources are brain; the committed dist/ views are generated (below)"),
    _r(
        "brain-product-agents-template",
        "core/harnesses/templates/product-AGENTS.md",
        "file",
        "brain",
        "versionless root bootstrap copied into every release and vault bundle",
    ),
    _r("brain-claude", ".claude", "dir", "brain",
       "shipped skills/hooks/flows; user skills belong in .claude/skills-custom/ (vault)"),
    _r("runtime-claude-worktrees", ".claude/worktrees", "dir", "runtime",
       "harness worktree snapshots; never scanned, replaced, or deleted by an update"),
    _r("runtime-tmp", ".tmp", "dir", "runtime",
       "local scratch and virtualenv trees; never scanned, replaced, or deleted by an update"),
    _r("brain-agents", ".agents", "dir", "brain"),
    _r("brain-cursor", ".cursor", "dir", "brain"),
    _r("brain-obsidian", ".obsidian", "dir", "brain",
       "Obsidian's own settings; no release ships any, so updates leave a user's alone"),
    _r("brain-github", ".github", "dir", "brain"),
    _r("brain-ci", ".ci", "dir", "brain",
       "CI shard-balance data; dev-only, stripped from releases via .distignore"),
    _r("brain-docs", "docs", "dir", "brain"),
    # System docs shipped inside the user's Resources region: enumerated file by
    # file (mirroring the PARA seed pattern) so a USER note or edit added under
    # 06-Resources/Dex_System/ falls through to the vault region rule and can
    # never be clobbered by an update. Relocate to docs/ per Vault_Contract
    # §10.1; until then updates may replace exactly these shipped files.
    _r("brain-doc-background-processing",
       "06-Resources/Dex_System/Background_Processing_Guide.md", "file", "brain"),
    _r("brain-doc-calendar-setup", "06-Resources/Dex_System/Calendar_Setup.md",
       "file", "brain"),
    _r("brain-doc-jobs-to-be-done", "06-Resources/Dex_System/Dex_Jobs_to_Be_Done.md",
       "file", "brain"),
    _r("brain-doc-system-guide", "06-Resources/Dex_System/Dex_System_Guide.md",
       "file", "brain"),
    _r("brain-doc-technical-guide", "06-Resources/Dex_System/Dex_Technical_Guide.md",
       "file", "brain"),
    _r("brain-doc-distribution-checklist",
       "06-Resources/Dex_System/Distribution_Checklist.md", "file", "brain"),
    _r("brain-doc-distribution-strategy",
       "06-Resources/Dex_System/Distribution_Strategy.md", "file", "brain"),
    _r("brain-doc-folder-structure", "06-Resources/Dex_System/Folder_Structure.md",
       "file", "brain"),
    _r("brain-doc-memory-ownership", "06-Resources/Dex_System/Memory_Ownership.md",
       "file", "brain"),
    _r("brain-doc-named-sessions", "06-Resources/Dex_System/Named_Sessions_Guide.md",
       "file", "brain"),
    _r("brain-doc-obsidian-guide", "06-Resources/Dex_System/Obsidian_Guide.md",
       "file", "brain"),
    _r("brain-doc-dex-system-readme", "06-Resources/Dex_System/README.md",
       "file", "brain"),
    _r("brain-doc-updating-dex", "06-Resources/Dex_System/Updating_Dex.md",
       "file", "brain"),
    _r("brain-staging", "staging", "dir", "brain",
       "dev-only staging scaffolding; excluded from releases"),
    _r(
        "brain-agents-md",
        "AGENTS.md",
        "file",
        "brain",
        "source checkout contains contributor guidance; distribution builders substitute the product bootstrap",
    ),
    _r("brain-readme", "README.md", "file", "brain"),
    _r("brain-changelog", "CHANGELOG.md", "file", "brain"),
    _r("brain-contributing", "CONTRIBUTING.md", "file", "brain"),
    _r("brain-license", "LICENSE", "file", "brain"),
    _r(
        "brain-commercial-license",
        "COMMERCIAL_LICENSE.md",
        "file",
        "brain",
        "retired: historic releases shipped this PolyForm commercial-licence file; "
        "current MIT tree no longer includes it, but updates must still classify "
        "and prune the path",
    ),
    _r("brain-distribution-ready", "DISTRIBUTION_READY.md", "file", "brain"),
    _r("brain-install", "install.sh", "file", "brain"),
    _r("brain-install-ps1", "install.ps1", "file", "brain",
       "Windows PowerShell twin of install.sh"),
    _r("brain-package-json", "package.json", "file", "brain"),
    _r("brain-package-lock", "package-lock.json", "file", "brain"),
    _r("brain-pyproject", "pyproject.toml", "file", "brain"),
    _r("brain-requirements", "requirements.txt", "file", "brain"),
    _r("brain-requirements-dev", "requirements-dev.txt", "file", "brain"),
    _r("brain-uv-lock", "uv.lock", "file", "brain"),
    _r("brain-gitignore", ".gitignore", "file", "brain"),
    _r("brain-gitattributes", ".gitattributes", "file", "brain"),
    _r("brain-distignore", ".distignore", "file", "brain"),
    _r("brain-beta-communications", "System/Beta_Communications", "dir", "brain",
       "release-doc retained until the schema-2 baseline-reduction follow-up"),
    _r("brain-system-readme", "System/README.md", "file", "brain"),
    # --- seed: shipped once, then the user's; update writes only if absent -
    _r("seed-templates", "System/Templates", "dir", "seed"),
    _r("seed-user-profile-live", "System/user-profile.yaml", "file", "seed",
       "created from the tracked template at install; user VALUES live here and are never released or overwritten"),
    _r("seed-user-profile-template", "System/user-profile-template.yaml", "file", "seed",
       "canonical shipped template (the ratified doc names user-profile.example.yaml; "
       "the repo consolidated on -template — deliberate deviation)"),
    _r("seed-user-profile-example", "System/user-profile.example.yaml", "file", "seed",
       "legacy duplicate template; removal in flight (portability hygiene PR)"),
    _r("seed-pillars-live", "System/pillars.yaml", "file", "seed",
       "shipped empty; user pillar registry — never overwritten"),
    _r("seed-pillars-example", "System/pillars.example.yaml", "file", "seed"),
    _r("seed-half-life-live", "System/knowledge-half-life.yaml", "file", "seed",
       "per-vault decay assumptions; user tuning is never overwritten"),
    _r("seed-half-life-example", "System/knowledge-half-life.example.yaml", "file", "seed"),
    _r("seed-trusted-mcps-example", "System/trusted-mcps.example.yaml", "file", "seed"),
    _r("seed-mcp-example", "System/.mcp.json.example", "file", "seed"),
    _r("seed-env-example", "env.example", "file", "seed"),
    _r("seed-integrations", "System/integrations", "dir", "seed",
       "SR1 #150: tracked reference-schema templates carrying env-var references; "
       "installed if absent, never overwritten once user-owned"),
    _r("seed-dex-backlog", "System/Dex_Backlog.md", "file", "seed"),
    _r("seed-session-learnings-readme", "System/Session_Learnings/README.md", "file", "seed"),
    _r("seed-dex-ideas", "System/Dex_Ideas.md", "file", "seed",
       "legacy duplicate of Dex_Backlog.md; removal in flight (portability hygiene PR)"),
    # PARA starters: the EXACT shipped scaffolding files, enumerated one by one.
    # The regions themselves are vault (below); an update may seed precisely
    # these paths when absent and nothing else. Adding a tracked file under a
    # vault region without listing it here turns the CI gate red on purpose.
    _r("seed-inbox-readme", "00-Inbox/README.md", "file", "seed"),
    _r("seed-inbox-daily-plans-readme", "00-Inbox/Daily_Plans/README.md", "file", "seed"),
    _r("seed-inbox-ideas-readme", "00-Inbox/Ideas/README.md", "file", "seed"),
    _r("seed-inbox-meetings-readme", "00-Inbox/Meetings/README.md", "file", "seed"),
    _r("seed-quarter-goals-file", "01-Quarter_Goals/Quarter_Goals.md", "file", "seed",
       "capability-gated room (quarter_goals)"),
    _r("seed-week-priorities-file", "02-Week_Priorities/Week_Priorities.md", "file",
       "seed"),
    _r("seed-tasks-file", "03-Tasks/Tasks.md", "file", "seed"),
    _r("seed-projects-readme", "04-Projects/README.md", "file", "seed"),
    _r("seed-areas-readme", "05-Areas/README.md", "file", "seed"),
    _r("seed-career-evidence-readme", "05-Areas/Career/Evidence/README.md", "file",
       "seed", "capability-gated room (career)"),
    _r("seed-companies-readme", "05-Areas/Companies/README.md", "file", "seed",
       "capability-gated room (companies)"),
    _r("seed-people-readme", "05-Areas/People/README.md", "file", "seed"),
    _r("seed-people-internal-readme", "05-Areas/People/Internal/README.md", "file",
       "seed"),
    _r("seed-people-external-readme", "05-Areas/People/External/README.md", "file",
       "seed"),
    _r("seed-resources-readme", "06-Resources/README.md", "file", "seed"),
    _r("seed-intel-gitkeep", "06-Resources/Intel/.gitkeep", "file", "seed"),
    _r("seed-meeting-intel-gitkeep", "06-Resources/Intel/Meeting_Intel/.gitkeep",
       "file", "seed"),
    _r("seed-learnings-readme", "06-Resources/Learnings/README.md", "file", "seed"),
    _r("seed-mistake-patterns", "06-Resources/Learnings/Mistake_Patterns.md", "file",
       "seed"),
    _r("seed-working-preferences", "06-Resources/Learnings/Working_Preferences.md",
       "file", "seed"),
    _r("seed-quarterly-reviews-readme", "06-Resources/Quarterly_Reviews/README.md",
       "file", "seed"),
    _r("seed-archives-readme", "07-Archives/README.md", "file", "seed"),
    _r("seed-archives-plans-readme", "07-Archives/Plans/README.md", "file", "seed"),
    _r("seed-archives-daily-plans-readme", "07-Archives/Plans/Daily/README.md",
       "file", "seed"),
    _r("seed-archives-meetings-readme", "07-Archives/Meetings/README.md", "file",
       "seed"),
    _r("seed-archives-projects-readme", "07-Archives/Projects/README.md", "file",
       "seed"),
    _r("seed-archives-reviews-readme", "07-Archives/Reviews/README.md", "file", "seed"),

    # --- generated: machine-derived, regenerated ---------------------------
    _r("generated-core-paths", "core/paths.json", "file", "generated",
       "per-vault path constants rewritten from core/paths.py; gitignored "
       "and never shipped in the release tree"),
    _r("generated-claude-md", "CLAUDE.md", "file", "generated",
       "composed from the shipped template plus vault-owned CLAUDE-custom.md "
       "and System/user-profile.yaml"),
    _r("generated-contracts-dist", "packages/dex-contracts/dist", "dir", "generated",
       "committed for cross-repo consumption; regenerated by scripts/generate-*.py; "
       "drift is CI-gated"),
    _r("generated-architecture-inventory", "docs/architecture/INVENTORY.md", "file",
       "generated", "code-derived grounding document; drift is CI-gated"),
    _r("generated-manifest", "System/.installed-files.manifest", "file", "generated"),
    _r("generated-release-catalog", "System/.release-catalog.json", "file", "generated"),
    _r("generated-evidence-profile", "System/.release-evidence-profile.json", "file",
       "generated"),
    _r("generated-health-state", "System/.dex/health", "dir", "generated",
       "vault-local proactive-health snapshots and refresh outcomes; regenerated "
       "by the health lifecycle and never shipped"),
    _r("generated-doctor-last-run", "System/.doctor-last-run.json", "file", "generated",
       "Doctor's rendered cache; every refresh is transaction-owned"),
    _r("generated-local-only-transition", "System/.local-only-preservation-transition.json",
       "file", "generated",
       "SR1 #148 phase marker; owned by the local-only preservation machinery"),

    # --- runtime: local machine state ---------------------------------------
    _r("runtime-session-learnings", "System/Session_Learnings", "dir", "runtime",
       "user-machine session state; historical learning files become local-only in "
       "the untrack-v1 transition, while the shipped README remains a seed"),
    _r("runtime-session-memory", "System/Session_Memory", "dir", "runtime"),
    _r("runtime-usage-log", "System/usage_log.md", "file", "runtime",
       "shipped blank starter, then per-machine usage state; legacy-tracked"),
    _r("runtime-claude-state", "System/claude-code-state.json", "file", "runtime",
       "legacy-tracked runtime state"),
    _r("runtime-last-learning-check", "System/.last-learning-check", "file", "runtime",
       "legacy-tracked runtime marker"),
    _r("runtime-adoption-receipts", "System/.dex/adoptions", "dir", "runtime",
       "post-commit lifecycle receipts; local runtime evidence, never shipped"),
    _r("runtime-lifecycle-ledger", "System/.dex/ledger", "dir", "runtime",
       "immutable local lifecycle events and rebuildable state; never shipped or updated"),
    _r("runtime-lifecycle-activation", "System/.dex/lifecycle/activation.json", "file", "runtime",
       "old-engine bridge baseline marker; created locally on first lifecycle-engine run, never shipped"),
    _r("runtime-automation-ownership", "System/.dex/automation-ownership.json", "file", "runtime",
       "closed Dex Solo scheduler handoff state; transaction-owned and never shipped"),
    _r("runtime-onboarding-session", "System/.onboarding-session.json", "file", "runtime",
       "pre-engine onboarding scratch; deleted by receipt-declared finalization"),
    _r("runtime-dex-dir", "System/.dex", "dir", "runtime"),
    _r("runtime-backup-logs", "System/backup", "dir", "runtime",
       "the backup engine's own logs, plus the restore runbook that a restored "
       "archive unpacks here; nothing under this path is shipped by a release, "
       "because no released contract before v1.95 can classify it"),
    _r("runtime-onboarding", "System/.onboarding", "dir", "runtime"),
    _r("runtime-onboarding-marker", "System/.onboarding-complete", "file", "runtime"),
    _r("runtime-logs", ".logs", "dir", "runtime"),

    # --- vault: the user's content and values (mostly untracked in-repo) ----
    # The PARA regions: user-owned. Updates never write inside them except to
    # place the exact seed files enumerated above, and only when absent.
    _r("vault-inbox", "00-Inbox", "dir", "vault"),
    _r("vault-quarter-goals", "01-Quarter_Goals", "dir", "vault",
       "capability-gated room (quarter_goals); absence is a valid state"),
    _r("vault-week-priorities", "02-Week_Priorities", "dir", "vault"),
    _r("vault-tasks", "03-Tasks", "dir", "vault"),
    _r("vault-projects", "04-Projects", "dir", "vault"),
    _r("vault-areas", "05-Areas", "dir", "vault",
       "Career and Companies subtrees are capability-gated rooms; absence is a "
       "valid state"),
    _r("vault-resources", "06-Resources", "dir", "vault",
       "fully user-owned per Vault_Contract §10.1; the brain docs still shipped "
       "under 06-Resources/Dex_System carry their own brain rule until they "
       "relocate to docs/"),
    _r("vault-archives", "07-Archives", "dir", "vault"),
    # Secrets: hard-denied for writes AND vault-owned (deny is orthogonal to
    # ownership — these rules give denied paths their owner).
    _r("vault-env", ".env", "file", "vault", "raw secret authority (SR1 #150 model)"),
    _r("vault-credentials", "System/credentials", "dir", "vault", "secrets; hard-denied"),
    _r("vault-mcp-json", ".mcp.json", "file", "vault",
       "REPORT-ONLY except the explicitly previewed, user-approved, add-only "
       "mcp-registration lifecycle transaction and the sole bridge-only "
       "legacy-qmd-reconciliation exception for an exact v1.20-compatible "
       "install, exact dormant qmd entry, absent qmd executable, and explicit "
       "removal approval"),
    _r("vault-claude-custom", "CLAUDE-custom.md", "file", "vault",
       "the one canonical home for user instructions (Vault_Contract §5)"),
    _r("vault-claude-skills-custom", ".claude/skills/*-custom", "dir", "vault",
       "user-authored skill convention; never replace a generated or shipped skill"),
    _r("vault-agents-skills-custom", ".agents/skills/*-custom", "dir", "vault",
       "user-authored portable skill convention; never replace a generated skill"),
    _r("vault-skills-custom", ".claude/skills-custom", "dir", "vault"),
    _r("vault-mcp-custom", "core/mcp-custom", "dir", "vault"),
    _r("vault-mcp-premium", "core/mcp-premium", "dir", "vault"),
    _r("vault-folder-paths", "System/folder-paths.yaml", "file", "vault",
       "the user's folder remapping (Vault_Contract §2a); vault-owned, travels "
       "with content"),
    _r("vault-trusted-mcps", "System/trusted-mcps.yaml", "file", "vault"),
)


def brain_paths_inside_vault_regions() -> tuple[str, ...]:
    """Release-owned paths nested inside otherwise user-owned vault regions."""
    region_prefixes = tuple(f"{region}/" for region in VAULT_REGIONS)
    return tuple(
        sorted(
            rule.path
            for rule in RULES
            if rule.ownership == "brain" and rule.path.startswith(region_prefixes)
        )
    )


# ---------------------------------------------------------------------------
# Capability rooms (Decision C, Option 2). The meetings/people/tasks spine is
# NOT a capability — it is always on and has no registry entry by design.
# State lives in System/user-profile.yaml -> capabilities.<id>.enabled
# (vault-owned values). An ABSENT room is a VALID vault state: convergence and
# repair must never recreate a room the user did not select.
# ---------------------------------------------------------------------------


def _room_skill_source(
    room: str,
    skill: str,
    sha256: str,
    byte_size: int,
    *,
    previous_payloads: tuple[tuple[str, str, int], ...] = (),
) -> dict[str, object]:
    """Declare current and safely replaceable prior release-owned payloads."""
    return {
        "room": room,
        "skill": skill,
        "source_path": (
            f".claude/skills/_available/capabilities/{room}/skills/{skill}/SKILL.md"
        ),
        "target_path": f".claude/skills/{skill}/SKILL.md",
        "sha256": sha256,
        "byte_size": byte_size,
        "previous_payloads": [
            {
                "release": release,
                "sha256": previous_sha256,
                "byte_size": previous_byte_size,
            }
            for release, previous_sha256, previous_byte_size in previous_payloads
        ],
    }


CAPABILITIES: dict[str, dict[str, object]] = {
    "career": {
        "folders": ("05-Areas/Career",),
        "skills": ("career-setup", "career-coach", "resume-builder"),
        "skill_sources": (
            _room_skill_source(
                "career",
                "career-setup",
                "155890770de4640fade1501881a8963c05751aaf3cdbfb2e9399009ff2bd726f",
                20422,
                previous_payloads=(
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
                ),
            ),
            _room_skill_source(
                "career",
                "career-coach",
                "ff1997a5eb4092b0993425d57b048d0c8dcf16c1d37d62b2df443eaa6f836a6c",
                36036,
                previous_payloads=(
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
                ),
            ),
            _room_skill_source(
                "career",
                "resume-builder",
                "383ad20bca80a5594d09b36f5ea0cfaf84d03de3d9da51b78f569b8d56fb8444",
                34352,
                previous_payloads=((
                    "v1.95.2",
                    "f759f12154a6b928ad4e16bf2bf82c363d6e9baf9cd9ddfedd639b60fc51d5de",
                    29649,
                ),),
            ),
        ),
        "mcp": ("career_server", "resume_server"),
        "default_enabled": True,
    },
    "companies": {
        "folders": ("05-Areas/Companies",),
        "skills": (),
        "skill_sources": (),
        "features": ("entity-engine.company-pages",),
        "default_enabled": True,
    },
    "quarter_goals": {
        "folders": ("01-Quarter_Goals",),
        "skills": ("quarter-plan", "quarter-review"),
        "skill_sources": (
            _room_skill_source(
                "quarter_goals",
                "quarter-plan",
                "a37ad1c07568d13d1defddff273d1efb89689993881e718fbd1ce6d062529ff6",
                14163,
                previous_payloads=(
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
                ),
            ),
            _room_skill_source(
                "quarter_goals",
                "quarter-review",
                "43e9f9d9809c6d74cdc13cf95da386c520762f6567b5ffa2679380ca679325c9",
                19316,
                previous_payloads=(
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
                ),
            ),
        ),
        "config": "quarterly_planning",
        "default_enabled": True,
    },
}


# ---------------------------------------------------------------------------
# Mutation policy: what an UPDATE ENGINE may do to a path of each class. This
# is the single class→verb mapping every consumer (migrator, updater, repair)
# must use instead of re-deriving it from prose. It travels in the frozen JSON.
# ---------------------------------------------------------------------------
MUTATION_POLICY: dict[str, str] = {
    "brain": "replace",           # replaced wholesale from the release
    "seed": "write-if-absent",    # seeded once; an existing user file always wins
    "generated": "regenerate",    # machine-derived; safe to rewrite
    "vault": "never",             # the user's; updates never write
    "runtime": "never",           # local machine state; updates never write
}

# First-run setup is a narrower authority than an update.  These are the only
# file paths the provision planner may place in its crash-safe transaction.
# Parent directories are created and recovered only as part of those file writes;
# the provisioner never opens a separate empty-directory mutation path.
ONBOARDING_PROVISION_PATHS = frozenset(
    {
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
        "01-Quarter_Goals/Quarter_Goals.md",
        "05-Areas/Career/Evidence/README.md",
        "05-Areas/Companies/README.md",
    }
    | {
        str(source["target_path"])
        for room in CAPABILITIES.values()
        for source in room.get("skill_sources", ())
    }
)

CUSTOMIZATION_MIGRATION_SEAMS_VERSION = 0
CUSTOMIZATION_MIGRATION_SEAM_PREFIXES = ("System/.dex/customization-migrations/",)
CUSTOMIZATION_MIGRATION_SEAM_PATHS = ("CLAUDE-custom.md",)

# Release-anchor seam (A2 addition, adversarial review 2026-09-05 conditions
# C1-C3). The re-anchor flow writes exactly one evidence artifact plus its
# audit receipt, both in one transaction. EXACT FILE PATHS ONLY — no
# directory grant, no prefix: granting "System/.dex/" (or any slashless
# prefix) would quietly authorize the ledger, adoption receipts, health
# state, and the topology marker (review §2.11). The anchor deliberately
# does NOT join the customization-migration seam list, so a migration-
# consented transaction can never write or overwrite the anchor under a
# consent the user gave for something else.
RELEASE_ANCHOR_SEAMS_VERSION = 0
RELEASE_ANCHOR_RELATIVE = "System/.dex/release-anchor.json"
RELEASE_ANCHOR_RECEIPT_RELATIVE = "System/.dex/release-anchor.receipt.json"
RELEASE_ANCHOR_SEAM_PATHS = (
    RELEASE_ANCHOR_RELATIVE,
    RELEASE_ANCHOR_RECEIPT_RELATIVE,
)

# DEX-135: UNKNOWN-identity baseline establishment writes only these
# generated identity records plus an audit receipt. Exact paths only —
# never a directory or prefix grant.
ESTABLISH_BASELINE_SEAMS_VERSION = 0
ESTABLISH_BASELINE_RECEIPT_RELATIVE = "System/.dex/established-baseline.receipt.json"
ESTABLISH_BASELINE_SEAM_PATHS = (
    "System/.installed-files.manifest",
    "System/.release-catalog.json",
    "core/lifecycle/catalog/release-hashes.json",
    ESTABLISH_BASELINE_RECEIPT_RELATIVE,
)

# Transition capsules snapshot the two reset-owned config files before a
# re-onboarding mutates them. They live outside the update lane's capsule root
# because its status projection treats every entry there as an update capsule.
TRANSITION_CAPSULE_PREFIX = "System/.dex/transition-capsules/"
TRANSITION_RESTORE_PATHS = frozenset(
    {
        "System/user-profile.yaml",
        "System/pillars.yaml",
    }
)
CONFLICT_RESOLUTION_CUSTOM_NAMESPACE_RULE_IDS = frozenset(
    {
        "vault-claude-skills-custom",
        "vault-agents-skills-custom",
    }
)


@dataclass(frozen=True)
class Resolution:
    """The contract's answer for one path."""

    path: str
    ownership: str
    rule_id: str
    denied: bool


@dataclass(frozen=True)
class WriteVerdict:
    """The consumer-facing answer to "may an update write this path?".

    ``allowed`` is the final word. ``action`` explains it: one of
    ``replace`` / ``write-if-absent`` / ``regenerate`` (allowed, modulo
    ``exists`` for seeds), ``never`` (owner forbids), ``deny`` (hard-deny
    list), or ``unclassified-never-write`` (the fail-safe: a path the contract
    cannot classify must never be written — surface it for review instead).
    """

    path: str
    allowed: bool
    action: str
    ownership: str | None
    rule_id: str | None


def update_write_verdict(
    path: str,
    *,
    exists: bool,
    operation: str = "update",
) -> WriteVerdict:
    """May an update engine write ``path``? The ONLY sanctioned write check.

    NOTE (folder remapping): classification assumes the DEFAULT PARA layout.
    Vault_Contract §2a lets users remap folders via ``System/folder-paths.yaml``
    — consumers running against a real installed vault MUST canonicalize
    remapped paths back to their semantic defaults before calling, or treat
    them as unclassified. Unclassified paths fail safe: never written.
    """
    if operation not in (
        "update",
        "customization-migration",
        "capability-state",
        "mcp-registration",
        "legacy-qmd-reconciliation",
        "onboarding-context",
        "onboarding-provision",
        "transition-capsule",
        "transition-restore",
        "analytics-receipt",
        "automation-ownership",
        "conflict-resolution",
        "adoption-rewind",
        "release-anchor",
        "establish-baseline",
        "usage-log",
        "dev-leftover-tidy",
    ):
        raise ValueError(f"unknown write operation: {operation}")

    if operation == "onboarding-provision":
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                "outside-onboarding-provision",
                None,
                None,
            )
        try:
            resolution = resolve(candidate)
        except ContractViolation:
            resolution = None
        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        if candidate in ONBOARDING_PROVISION_PATHS:
            return WriteVerdict(
                candidate,
                True,
                "write-onboarding-provision",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        return WriteVerdict(
            candidate,
            False,
            "outside-onboarding-provision",
            resolution.ownership if resolution is not None else None,
            resolution.rule_id if resolution is not None else None,
        )

    if operation in ("transition-capsule", "transition-restore"):
        outside_reason = f"outside-{operation}"
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                outside_reason,
                None,
                None,
            )
        try:
            resolution = resolve(candidate)
        except ContractViolation:
            resolution = None
        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        allowed = (
            candidate.startswith(TRANSITION_CAPSULE_PREFIX)
            if operation == "transition-capsule"
            else candidate in TRANSITION_RESTORE_PATHS
        )
        if allowed:
            return WriteVerdict(
                candidate,
                True,
                f"write-{operation}",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        return WriteVerdict(
            candidate,
            False,
            outside_reason,
            resolution.ownership if resolution is not None else None,
            resolution.rule_id if resolution is not None else None,
        )

    if operation == "capability-state":
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                "outside-capability-state",
                None,
                None,
            )
        try:
            resolution = resolve(candidate)
        except ContractViolation:
            resolution = None
        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        if candidate == "System/user-profile.yaml":
            return WriteVerdict(
                candidate,
                True,
                "write-capability-state",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        return WriteVerdict(
            candidate,
            False,
            "outside-capability-state",
            resolution.ownership if resolution is not None else None,
            resolution.rule_id if resolution is not None else None,
        )

    if operation == "onboarding-context":
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                "outside-onboarding-context",
                None,
                None,
            )
        try:
            resolution = resolve(candidate)
        except ContractViolation:
            resolution = None
        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        if candidate == "System/user-profile.yaml":
            return WriteVerdict(
                candidate,
                True,
                "write-onboarding-context",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        return WriteVerdict(
            candidate,
            False,
            "outside-onboarding-context",
            resolution.ownership if resolution is not None else None,
            resolution.rule_id if resolution is not None else None,
        )

    if operation == "automation-ownership":
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                "outside-automation-ownership",
                None,
                None,
            )
        try:
            resolution = resolve(candidate)
        except ContractViolation:
            resolution = None
        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        if candidate == AUTOMATION_OWNERSHIP_RELATIVE:
            return WriteVerdict(
                candidate,
                True,
                "write-automation-ownership",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        return WriteVerdict(
            candidate,
            False,
            "outside-automation-ownership",
            resolution.ownership if resolution is not None else None,
            resolution.rule_id if resolution is not None else None,
        )

    if operation == "usage-log":
        # Deliberately as narrow as the receipt rule: this operation exists so
        # feature ticks and consent decisions share one guarded writer, and it
        # may touch exactly one path.
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
        except ContractViolation:
            return WriteVerdict(str(path), False, "outside-usage-log", None, None)
        try:
            resolution = resolve(candidate)
        except ContractViolation:
            resolution = None
        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        if candidate == USAGE_LOG_RELATIVE:
            return WriteVerdict(
                candidate,
                True,
                "write-usage-log",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        return WriteVerdict(
            candidate,
            False,
            "outside-usage-log",
            resolution.ownership if resolution is not None else None,
            resolution.rule_id if resolution is not None else None,
        )

    if operation == "analytics-receipt":
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                "outside-analytics-receipt",
                None,
                None,
            )
        try:
            resolution = resolve(candidate)
        except ContractViolation:
            resolution = None
        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        if candidate == ANALYTICS_ATTEMPT_RECEIPT_RELATIVE:
            return WriteVerdict(
                candidate,
                True,
                "write-analytics-receipt",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        return WriteVerdict(
            candidate,
            False,
            "outside-analytics-receipt",
            resolution.ownership if resolution is not None else None,
            resolution.rule_id if resolution is not None else None,
        )

    if operation in ("mcp-registration", "legacy-qmd-reconciliation"):
        outside_reason = (
            "outside-legacy-qmd-reconciliation"
            if operation == "legacy-qmd-reconciliation"
            else "outside-mcp-registration"
        )
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
            resolution = resolve(candidate)
        except ContractViolation:
            return WriteVerdict(str(path), False, outside_reason, None, None)
        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership,
                resolution.rule_id,
            )
        if candidate == ".mcp.json":
            return WriteVerdict(
                candidate,
                True,
                (
                    "write-explicitly-approved-legacy-qmd-reconciliation"
                    if operation == "legacy-qmd-reconciliation"
                    else "write-explicitly-approved-registration"
                ),
                resolution.ownership,
                resolution.rule_id,
            )
        return WriteVerdict(
            candidate,
            False,
            outside_reason,
            resolution.ownership,
            resolution.rule_id,
        )

    if operation == "dev-leftover-tidy":
        from core.dev_only import (
            is_dev_leftover_archive_path,
            is_tidable_leftover_source,
        )

        try:
            denied = is_denied(path)
            candidate = _normalize(path)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                "unclassified-never-write",
                None,
                None,
            )
        try:
            resolution = resolve(candidate)
        except ContractViolation:
            resolution = None
        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        if is_dev_leftover_archive_path(candidate) or is_tidable_leftover_source(
            candidate
        ):
            return WriteVerdict(
                candidate,
                True,
                "write-dev-leftover-tidy",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )
        return WriteVerdict(
            candidate,
            False,
            "outside-dev-leftover-tidy",
            resolution.ownership if resolution is not None else None,
            resolution.rule_id if resolution is not None else None,
        )

    if operation == "customization-migration":
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                "unclassified-never-write",
                None,
                None,
            )

        try:
            resolution = resolve(candidate)
        except ContractViolation:
            resolution = None

        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )

        if candidate in CUSTOMIZATION_MIGRATION_SEAM_PATHS or any(
            candidate.startswith(prefix)
            for prefix in CUSTOMIZATION_MIGRATION_SEAM_PREFIXES
        ):
            return WriteVerdict(
                candidate,
                True,
                "write-with-user-approval",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )

        return WriteVerdict(
            candidate,
            False,
            "outside-migration-seams",
            resolution.ownership if resolution is not None else None,
            resolution.rule_id if resolution is not None else None,
        )

    if operation == "release-anchor":
        # C2: this branch TERMINATES. It must never fall through to the
        # generic mutation policy (the conflict-resolution/adoption-rewind
        # idiom) — falling through would let the anchor operation write
        # brain and generated paths wholesale (review §2.11 hazard 2).
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                "unclassified-never-write",
                None,
                None,
            )

        try:
            resolution = resolve(candidate)
        except ContractViolation:
            resolution = None

        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )

        if candidate in RELEASE_ANCHOR_SEAM_PATHS:
            return WriteVerdict(
                candidate,
                True,
                "write-release-anchor",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )

        return WriteVerdict(
            candidate,
            False,
            "outside-release-anchor",
            resolution.ownership if resolution is not None else None,
            resolution.rule_id if resolution is not None else None,
        )

    if operation == "establish-baseline":
        # Same terminating shape as release-anchor: exact identity-record
        # paths only. Falling through would let this repair write brain
        # files wholesale.
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                "unclassified-never-write",
                None,
                None,
            )

        try:
            resolution = resolve(candidate)
        except ContractViolation:
            resolution = None

        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )

        if candidate in ESTABLISH_BASELINE_SEAM_PATHS:
            return WriteVerdict(
                candidate,
                True,
                "write-establish-baseline",
                resolution.ownership if resolution is not None else None,
                resolution.rule_id if resolution is not None else None,
            )

        return WriteVerdict(
            candidate,
            False,
            "outside-establish-baseline",
            resolution.ownership if resolution is not None else None,
            resolution.rule_id if resolution is not None else None,
        )

    if operation == "conflict-resolution":
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
            resolution = resolve(candidate)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                "unclassified-never-write",
                None,
                None,
            )
        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership,
                resolution.rule_id,
            )
        if resolution.rule_id in CONFLICT_RESOLUTION_CUSTOM_NAMESPACE_RULE_IDS:
            return WriteVerdict(
                resolution.path,
                not exists,
                "write-if-absent",
                resolution.ownership,
                resolution.rule_id,
            )

    if operation == "adoption-rewind":
        try:
            denied = is_denied(path)
            candidate = _normalize(path)
            resolution = resolve(candidate)
        except ContractViolation:
            return WriteVerdict(
                str(path),
                False,
                "unclassified-never-write",
                None,
                None,
            )
        if denied:
            return WriteVerdict(
                candidate,
                False,
                "deny",
                resolution.ownership,
                resolution.rule_id,
            )
        if resolution.rule_id in CONFLICT_RESOLUTION_CUSTOM_NAMESPACE_RULE_IDS:
            return WriteVerdict(
                resolution.path,
                True,
                "restore-custom-sidecar",
                resolution.ownership,
                resolution.rule_id,
            )

    try:
        resolution = resolve(path)
    except ContractViolation:
        return WriteVerdict(str(path), False, "unclassified-never-write", None, None)
    if resolution.denied:
        return WriteVerdict(
            resolution.path, False, "deny", resolution.ownership, resolution.rule_id
        )
    action = MUTATION_POLICY[resolution.ownership]
    if action == "never":
        return WriteVerdict(
            resolution.path, False, "never", resolution.ownership, resolution.rule_id
        )
    if action == "write-if-absent" and exists:
        return WriteVerdict(
            resolution.path, False, action, resolution.ownership, resolution.rule_id
        )
    return WriteVerdict(
        resolution.path, True, action, resolution.ownership, resolution.rule_id
    )


class ContractViolation(ValueError):
    """Raised when a path cannot be resolved by the contract."""


def _normalize(path: str) -> str:
    candidate = posixpath.normpath(str(path).strip().replace("\\", "/")).lstrip("/")
    if candidate in ("", "."):
        raise ContractViolation("empty path cannot be classified")
    if candidate.startswith(".."):
        raise ContractViolation(f"path escapes the vault root: {path}")
    return candidate


def is_denied(path: str) -> bool:
    """True when the hard-deny list vetoes any write to ``path``.

    Matching is case-folded: the primary install target (macOS/APFS) is
    case-insensitive, so ``MyKey.PEM`` is physically the same secret class as
    ``*.pem`` and must not slip through on spelling.
    """
    candidate = _normalize(path).lower()
    segments = candidate.split("/")
    for raw_pattern in HARD_DENY_PATTERNS:
        pattern = raw_pattern.lower()
        if fnmatch.fnmatch(candidate, pattern):
            return True
        if "/" not in pattern and any(
            fnmatch.fnmatch(segment, pattern) for segment in segments
        ):
            return True
    return False


def _matches_dir_rule(candidate: str, rule_path: str) -> bool:
    """Return whether ``candidate`` is a directory rule's path or descendant.

    Most rules are literal prefixes. A small number intentionally use a
    segment wildcard (currently ``*-custom``) to describe user namespaces;
    matching each segment independently keeps ``*`` from crossing a slash.

    A literal rule takes the plain prefix test, which gives the same answer as
    matching its segments one by one. Inventory resolves every file in a vault
    against every rule, and segment matching for all of them made a 100,000-file
    inventory take about 1.8 times as long.
    """
    if "*" not in rule_path and "?" not in rule_path and "[" not in rule_path:
        return candidate == rule_path or candidate.startswith(rule_path + "/")
    rule_segments = rule_path.split("/")
    candidate_segments = candidate.split("/")
    if len(candidate_segments) < len(rule_segments):
        return False
    matched_segments = candidate_segments[: len(rule_segments)]
    return all(
        fnmatch.fnmatchcase(candidate_segment, rule_segment)
        for candidate_segment, rule_segment in zip(matched_segments, rule_segments)
    )


def resolve(path: str) -> Resolution:
    """Resolve ``path`` to its ownership class.

    Hard-denied paths still resolve to a class (deny is orthogonal — a denied
    path also has an owner), with ``denied=True``. Unclassifiable paths raise
    :class:`ContractViolation` — the completeness gate depends on that.
    """
    candidate = _normalize(path)
    denied = is_denied(candidate)

    best: Rule | None = None
    best_specificity = -1
    for rule in RULES:
        if rule.kind == "file":
            if candidate == rule.path:
                # Exact file match always wins outright.
                return Resolution(candidate, rule.ownership, rule.rule_id, denied)
        else:
            if _matches_dir_rule(candidate, rule.path):
                specificity = rule.path.count("/") + 1
                if specificity > best_specificity:
                    best = rule
                    best_specificity = specificity
    if best is None:
        if denied:
            # Hard-denied paths without a dedicated rule (e.g. .env.local,
            # *.pem anywhere) are definitionally the user's secrets.
            return Resolution(candidate, "vault", "hard-deny-default", True)
        raise ContractViolation(f"no ownership rule classifies: {candidate}")
    return Resolution(candidate, best.ownership, best.rule_id, denied)


def unclassified(paths: Iterable[str]) -> list[str]:
    """Return the subset of ``paths`` the contract cannot classify."""
    missing: list[str] = []
    for path in paths:
        try:
            resolve(path)
        except ContractViolation:
            missing.append(str(path))
    return missing


def release_forbidden(paths: Iterable[str]) -> list[str]:
    """Paths that must never appear in a release: ``vault`` content and
    anything hard-denied.

    Legacy-tracked ``runtime`` files are deliberately NOT failed here: a small
    set still ships during the v1 transition, and turning the gate red on known,
    journalled debt would block every build. They are surfaced explicitly by
    :func:`legacy_shipped_runtime` instead, so the remaining runtime debt stays
    visible and testable rather than silently blessed.
    """
    forbidden: list[str] = []
    for path in paths:
        resolution = resolve(path)
        if resolution.denied or resolution.ownership == "vault":
            forbidden.append(resolution.path)
    return forbidden


def legacy_shipped_runtime(paths: Iterable[str]) -> list[str]:
    """Tracked ``runtime``-class paths — remaining baseline debt.

    ``runtime`` means "never shipped", so anything this returns for the repo
    tree is a standing contradiction the transition baseline currently
    grandfathers (usage log and legacy state markers).
    """
    return [
        resolution.path
        for resolution in (resolve(path) for path in paths)
        if resolution.ownership == "runtime"
    ]


def build_contract_schema(
    *,
    contract_version: int = CONTRACT_VERSION,
) -> dict[str, object]:
    """JSON Schema for one supported portable-contract wire version."""
    if contract_version not in SUPPORTED_CONTRACT_VERSIONS:
        raise ValueError(f"unsupported portable contract version: {contract_version}")
    capability_properties: dict[str, object] = {
        "default_enabled": {"type": "boolean"},
        "folders": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "minItems": 1,
        },
        "skills": {"type": "array", "items": {"type": "string"}},
        "mcp": {"type": "array", "items": {"type": "string"}},
        "features": {"type": "array", "items": {"type": "string"}},
        "config": {"type": "string", "minLength": 1},
    }
    capability_required = ["default_enabled", "folders"]
    if contract_version >= 2:
        capability_required.extend(("skills", "skill_sources"))
        capability_properties["skill_sources"] = {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "room",
                    "skill",
                    "source_path",
                    "target_path",
                    "sha256",
                    "byte_size",
                    "previous_payloads",
                ],
                "properties": {
                    "room": {"type": "string", "minLength": 1},
                    "skill": {"type": "string", "minLength": 1},
                    "source_path": {"type": "string", "minLength": 1},
                    "target_path": {"type": "string", "minLength": 1},
                    "sha256": {
                        "type": "string",
                        "pattern": "^[0-9a-f]{64}$",
                    },
                    "byte_size": {"type": "integer", "minimum": 0},
                    "previous_payloads": {
                        "type": "array",
                        "uniqueItems": True,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["release", "sha256", "byte_size"],
                            "properties": {
                                "release": {
                                    "type": "string",
                                    "pattern": "^v[0-9]+\\.[0-9]+\\.[0-9]+$",
                                },
                                "sha256": {
                                    "type": "string",
                                    "pattern": "^[0-9a-f]{64}$",
                                },
                                "byte_size": {"type": "integer", "minimum": 0},
                            },
                        },
                    },
                },
            },
        }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://dex/contracts/portable-vault.v{contract_version}.schema.json",
        "title": "Dex Portable Vault Ownership Contract",
        "type": "object",
        "additionalProperties": False,
        "required": [
            "contract_version",
            "source",
            "vault_schema_supported",
            "ownership_classes",
            "mutation_policy",
            "customization_migration",
            "release_anchor",
            "establish_baseline",
            "hard_deny",
            "vault_regions",
            "rules",
            "capabilities",
        ],
        "properties": {
            "contract_version": {"const": contract_version},
            "source": {"const": "core/portable_contract.py"},
            "vault_schema_supported": {"type": "string", "minLength": 1},
            "mutation_policy": {
                "type": "object",
                "additionalProperties": False,
                "required": list(OWNERSHIP_CLASSES),
                "properties": {
                    ownership: {
                        "enum": [
                            "replace",
                            "write-if-absent",
                            "regenerate",
                            "never",
                        ]
                    }
                    for ownership in OWNERSHIP_CLASSES
                },
            },
            "customization_migration": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "version",
                    "action",
                    "seam_prefixes",
                    "seam_paths",
                ],
                "properties": {
                    "version": {"const": CUSTOMIZATION_MIGRATION_SEAMS_VERSION},
                    "action": {"const": "write-with-user-approval"},
                    "seam_prefixes": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                        "uniqueItems": True,
                    },
                    "seam_paths": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                        "uniqueItems": True,
                    },
                },
            },
            "release_anchor": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "version",
                    "action",
                    "seam_paths",
                ],
                "properties": {
                    "version": {"const": RELEASE_ANCHOR_SEAMS_VERSION},
                    "action": {"const": "write-release-anchor"},
                    # Deliberately no seam_prefixes: the anchor seam grants
                    # exact file paths only (review §2.11).
                    "seam_paths": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                        "minItems": 1,
                        "uniqueItems": True,
                    },
                },
            },
            "establish_baseline": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "version",
                    "action",
                    "seam_paths",
                ],
                "properties": {
                    "version": {"const": ESTABLISH_BASELINE_SEAMS_VERSION},
                    "action": {"const": "write-establish-baseline"},
                    "seam_paths": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                        "minItems": 1,
                        "uniqueItems": True,
                    },
                },
            },
            "ownership_classes": {
                "type": "array",
                "items": {"enum": list(OWNERSHIP_CLASSES)},
                "minItems": 5,
                "maxItems": 5,
                "uniqueItems": True,
            },
            "hard_deny": {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
                "minItems": 1,
                "uniqueItems": True,
            },
            "vault_regions": {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
                "minItems": 1,
                "uniqueItems": True,
            },
            "rules": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "path", "kind", "ownership"],
                    "properties": {
                        "id": {"type": "string", "pattern": "^[a-z0-9-]+$"},
                        "path": {"type": "string", "minLength": 1},
                        "kind": {"enum": ["file", "dir"]},
                        "ownership": {"enum": list(OWNERSHIP_CLASSES)},
                        "note": {"type": "string", "minLength": 1},
                    },
                },
            },
            "capabilities": {
                "type": "object",
                "additionalProperties": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": capability_required,
                    "properties": capability_properties,
                },
            },
        },
    }


def write_contract_package(dist_dir) -> dict[str, object]:
    """Write the generated contract + schema into ``dist_dir`` (committed)."""
    import json
    from pathlib import Path

    dist = Path(dist_dir)
    dist.mkdir(parents=True, exist_ok=True)
    document = build_contract_document()
    (dist / "portable-vault.contract.json").write_text(
        json.dumps(document, indent=2, sort_keys=False) + "\n", encoding="utf-8"
    )
    (dist / "portable-vault.schema.json").write_text(
        json.dumps(build_contract_schema(), indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    return document


def build_contract_document(
    *,
    contract_version: int = CONTRACT_VERSION,
) -> dict[str, object]:
    """The deterministic JSON view for one supported wire version."""
    if contract_version not in SUPPORTED_CONTRACT_VERSIONS:
        raise ValueError(f"unsupported portable contract version: {contract_version}")
    return {
        "contract_version": contract_version,
        "source": "core/portable_contract.py",
        "vault_schema_supported": VAULT_SCHEMA_SUPPORTED,
        "ownership_classes": list(OWNERSHIP_CLASSES),
        "mutation_policy": dict(sorted(MUTATION_POLICY.items())),
        "customization_migration": {
            "version": CUSTOMIZATION_MIGRATION_SEAMS_VERSION,
            "action": "write-with-user-approval",
            "seam_prefixes": list(CUSTOMIZATION_MIGRATION_SEAM_PREFIXES),
            "seam_paths": list(CUSTOMIZATION_MIGRATION_SEAM_PATHS),
        },
        "release_anchor": {
            "version": RELEASE_ANCHOR_SEAMS_VERSION,
            "action": "write-release-anchor",
            "seam_paths": list(RELEASE_ANCHOR_SEAM_PATHS),
        },
        "establish_baseline": {
            "version": ESTABLISH_BASELINE_SEAMS_VERSION,
            "action": "write-establish-baseline",
            "seam_paths": list(ESTABLISH_BASELINE_SEAM_PATHS),
        },
        "hard_deny": list(HARD_DENY_PATTERNS),
        "vault_regions": list(VAULT_REGIONS),
        "rules": [
            {
                "id": rule.rule_id,
                "path": rule.path,
                "kind": rule.kind,
                "ownership": rule.ownership,
                **({"note": rule.note} if rule.note else {}),
            }
            for rule in sorted(RULES, key=lambda rule: (rule.path, rule.rule_id))
        ],
        "capabilities": {
            name: {
                key: (list(value) if isinstance(value, tuple) else value)
                for key, value in sorted(spec.items())
                if contract_version >= 2 or key != "skill_sources"
            }
            for name, spec in sorted(CAPABILITIES.items())
        },
    }
