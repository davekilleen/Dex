# Working on dex-core (agent instructions)

Instructions for AI agents (and humans) **developing this repository**. Not the
product persona — the root `CLAUDE.md` is seed prose shipped into user vaults
("You are Dex…"); it is a product surface, not contributor guidance. Edit it like
UI copy, not like docs.

## Communicating with the founder

The founder is non-technical. Lead with the outcome and explain what is
happening in plain language; briefly explain an unavoidable technical term the
first time it appears. This is for what you write to the founder: write docs,
changelog entries and product copy for their own readers.

- Use an ADHD-friendly structure: keep steps short and numbered, make the one
  required action unmistakable, and prefer copy-paste prompts or commands.
- When the founder must act, begin with a **What I need from you** block stating
  the exact action, where to do it, why the founder is needed, and what will
  happen next.
- When blocked, state the exact blocker, what is and is not affected, the
  lowest-lift recovery action, and how to prevent the issue recurring.
- Never ask the founder to diagnose Git, mounts, permissions, credentials, or
  similar mechanics, and never ask for secrets to be pasted into chat.
- Never claim something is fixed, committed, pushed, merged, published, or live
  without verifying the result the user will actually experience.

## Orient before you touch anything

1. Run `/dex-orient` (or `python3 scripts/dex_state.py --digest`) — released
   version, merged-but-unreleased work, where the maps live.
2. `docs/architecture/DEX-CORE-MAP.md` — the narrative "how it hangs together"
   map, with SHIPPED / LOCAL / PROTOTYPE / PLANNED status per subsystem.
3. `docs/architecture/INVENTORY.md` — **generated, CI-drift-gated**: exact MCP
   servers/tools, skill catalog + trigger analysis, ownership-class path tables.
   Never hand-edit it; regenerate with `python3 scripts/generate-architecture-inventory.py`.
4. `CHANGELOG.md` — the single source of release truth. Before you add or edit
   an entry, read `docs/changelog-style.md`: where the entry goes and how to
   write it for a non-technical reader.

## Merged is not shipped, and shipped is not always live

- Release truth is the version tag + CHANGELOG entry, not `main`.
- Some merged work is deliberately **HELD** or **PARKED**; the map gives each
  subsystem's status. The `/connect` doorway is held: its engine ships, its
  skill is not in the tree, and the security no-go is not lifted.
  `core/ritual_intelligence/` is parked except its transcript folder import,
  which onboarding runs and Doctor reads. Never describe held/parked work as
  available, in code comments, docs, or user-facing copy.

## Hard rules

- **One safe door.** Every vault mutation goes through
  `core/lifecycle/service.py` → transaction core → portable ownership contract.
  Never add a code path that writes vault files directly.
- **Generated files are never hand-edited**: `docs/architecture/INVENTORY.md`,
  `core/paths.json`, `packages/dex-contracts/dist/*`, `System/.release-catalog.json`.
  Change the source, re-run the generator (`scripts/generate-*.{py,mjs}`).
- **New top-level paths must be classified** in `core/portable_contract.py`
  (brain/seed/generated/vault/runtime) or CI fails — this is deliberate.
- **No PII, no founder-machine content** — CI gates (`scripts/check-pii.sh`,
  `scripts/check-founder-content.sh`) block it; don't allowlist around them casually.
- **Worktree isolation** — never write in a checkout another session is using;
  work on a branch in its own worktree.
- GitHub Actions are **pinned to commit SHAs**; keep new workflow edits pinned.
- **This repo's issue tracker is public and user-facing only** — bug reports and
  feature requests from real users, nothing else. Internal roadmap planning,
  epics, and architecture-exploration tickets (the "Wayfinder: ..." pattern and
  its sub-issues) go in the private `dex-cards` repo instead. Never open that
  class of issue here, even in draft form — 26 such issues were found publicly
  exposed and moved to `dex-cards` on 2026-08-10 after the founder caught it.

## Tests

- Python: `pytest core/tests/ core/mcp/tests/ core/migrations/tests/ -m "not fuzz"`
  (flat naming convention: `test_<subsystem>_<behavior>.py`).
- Node: `npm run test:hooks`, `npm run test:scripts`, `npm run test:integrations`.
- Contracts: `npm run check:connections-contract`.
- CI runs the full gate list in `.github/workflows/ci.yml` (macOS, Linux and
  Windows runners); nightly quality + fuzz + perf budgets in
  `.github/workflows/nightly-quality.yml`. Governance: `docs/testing-governance.md`.
- Run the tests for what you changed, once. CI is the full run, so don't repeat
  it locally.

## Deeper reading (on demand)

- Update/transaction design: `docs/transaction-core-design.md`,
  `docs/portable-vault-contract-design.md`
- Customization migration: `docs/customization-migration-threat-model.md`,
  `docs/plans/2026-07-24-customization-migration-mcp.md`
- Doctor: `docs/dex-doctor-spec.md` · Merge gates: `docs/merge-gates.md`
- Distribution: `DISTRIBUTION_READY.md`, `docs/Dex_System/Distribution_Checklist.md`
- Past root causes and runbooks: `docs/solutions/`
- System docs canon: `docs/Dex_System/` is canonical; the copies under
  `06-Resources/Dex_System/` are compatibility bridge files — keep them
  byte-identical until the physical move lands (see `docs/Dex_System/README.md`).
- A GitHub fetch or push fails from a managed runner:
  `docs/solutions/managed-runner-github-access.md`. Name the failing layer (DNS,
  credentials or SSH) before you report it, and do not ask the founder to
  re-authenticate when his own terminal already reaches GitHub.

## Maintaining this file

Every agent session reads this page first, so each line costs every task. A rule
earns a line here when it has no exception for any task. A status belongs in the
map and a procedure in its own page under `docs/`, with one pointer here.
Rewrite or prune an entry instead of appending one.
