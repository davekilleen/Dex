# Harness capability contract

**Release evidence:** v1.97.13 distributes the package, but complete new-host support remains unverified. Registry modes describe implementation intent; profile selection records configuration history. Neither proves the active host, loaded version, tool availability or successful journey. See [per-surface modes and limits](../HARNESS-PORTABILITY.md#capability-truth).

The portable read-only bridge bundles only four tools. Registering or copying a skill does not provide Work MCP, lifecycle mutation operations, Doctor, feedback, update services or OS schedules. Each declared automatic mode needs a real trusted event in the named app and surface.

Dex is a vault plus a set of tools. The assistant that sits in front of it
(Claude Code, Cursor, Codex, Gemini CLI, or something else) is a **harness**.
Which language model that harness uses is a separate question. This document
is the contract for the first axis. It is not a multi-model router, and it
does not revive `/ai-setup`.

| Axis | What it is | Cost |
| --- | --- | --- |
| **Harness agnosticism** | Shared services plus app-specific skills, events, permissions and tool registration | Requires complete dependencies and native workflow evidence |
| **Model agnosticism** | Which LLM does the reasoning | Quality / instruction adherence. Not solved by a config flag. |

Claude Code remains the **Tier 3 reference implementation** for Dex's complete,
mature hook / injector / self-learning surface. The portable plugin now gives
other hook-capable hosts candidate adapters using the same source modules.
Package/conformance tests do not prove automatic behavior in an installed host. That is not a promise that every host has every Claude hook.

## Capability tiers

| Tier | Name | What it is | Who can run it |
| --- | --- | --- | --- |
| **Tier 0 Vault** | Markdown + PARA | Notes, people, projects, tasks as files. No agent required. | Any editor |
| **Tier 1 Core** | MCP + scheduled jobs | Tasks, people index, meeting sync, search. Background jobs already run on a schedule. | An app with the relevant Core services installed and registered |
| **Tier 2 Skills** | Agent Skills + journeys | Named `/commands` generated into `.agents/skills/` from canonical `.claude/skills/`. | An app that reads the skill and supplies its execution dependencies |
| **Tier 3 Full** | Hooks, injectors, self-learning | Session context, inject-on-read, pre-tool-use gates, mid-session health, session-end snapshot. | Claude Code is the complete reference; other native adapters expose named subsets only |

Layers 1–2 of the repo (`core/`, MCP servers, `.scripts/`, including
`.scripts/lib/llm-client.cjs`) already qualify as Tier 1. Do not rewrite them
to “become” harness-neutral; they already are.

Registry and package conformance tests live in `core/tests/test_harness_registry.py`
and `core/tests/test_harness_portability.py`.
They fail CI when:

- the registry loses a supported harness, exposes an invalid delivery mode, or
  lacks a reviewable adapter descriptor
- generated `.agents/` adapters or portable package metadata drift from their
  canonical sources
- a portable skill loses required resources, rewrites a user-owned custom skill,
  or keeps a Claude-only reference

The executable source of truth is `core/harnesses/registry.json`. Every capability
has an explicit delivery mode: `automatic`, `on_demand`, `guided`, or `unavailable`.
Onboarding records the selected profiles in `System/.dex/harness-profile.json`, and
Doctor reports that receipt without upgrading a guided fallback into an automatic claim.

## Skill adapters (Tier 2)

Canonical skills live under `.claude/skills/`. `.agents/skills/` is generated
by `scripts/generate-agents-skills.py`. It strips `hooks:`, `context:`, and
`model_routing:` frontmatter. User-authored `*-custom/` directories are never
touched.

This is generation, not a hand-maintained mirror. Run the generator after
adding or editing a canonical skill; CI’s `--check` mode refuses drift.

## Hooks split: in-turn vs scheduled

Hooks remain the reason full Tier 3 is host-specific. Codex, Claude plugins,
Copilot CLI, and Pi expose different lifecycle contracts; none of them should
be treated as if they ran `.claude/settings.json`. The portable package maps
only the shared SessionStart and destructive-action gate onto compatible host
events. The rest stays where its real host contract lives.

### Already OS-scheduled (Tier 1 — harness-neutral today)

These run on launchd (macOS) from `.scripts/`, not from a chat event. They
are the existence proof that “hook-shaped” work can live outside Claude.
Meeting sync lives in `.scripts/meeting-intel/` and is installed by
`.scripts/meeting-intel/install-automation.sh`.

| Job | Cadence | What it does |
| --- | --- | --- |
| `com.dex.meeting-intel` | every 30 minutes (freshness promise 48h) | Sync meetings into the vault |
| `com.dex.smoke-nightly` | nightly | Local health smoke |
| `com.dex.changelog-checker` | every 6 hours (freshness promise 7d) | Watch Anthropic’s changelog |
| `com.dex.learning-review` | weekly | Prompt review of pending learnings |
| `com.dex.obsidian-sync` | daemon | Optional Obsidian live sync |

None of these need a harness hook. They already do not have one.

### Synchronous in-turn (mature Claude remainder)

These must run **during a turn**, on a specific tool call or prompt. An
OS timer cannot substitute without changing the product.

| Hook | Event | Why it is in-turn |
| --- | --- | --- |
| `person-context-injector.cjs` | `PreToolUse` / Read | Injects the matching person page **before that file is read** |
| `company-context-injector.cjs` | `PreToolUse` / Read | Same for company pages |
| `dex-safety-guard.sh` | `PreToolUse` / Bash and MCP | Blocks unsafe shell / MCP **before the call runs**. Outside the vault, shell `mkdir` in an ordinary folder is allowed; system and private folders stay blocked. Shell `cp`/`mv`/`curl`/`tee` and redirect writes into those folders are refused too, as are write commands Dex can't fully read. File tools stay vault-confined. |
| `ensure-mcp-user-scope.cjs` | `PreToolUse` / Bash | Requires an explicit scope for `claude mcp add` |
| `soft-promise-detector.py` | `UserPromptSubmit` | Offers to capture a commitment **in the message just sent** |
| `health-pulse.sh` | `UserPromptSubmit` | Mid-session stale-health nudge; must interrupt *this* conversation |
| `post-meeting-person-update.cjs` | skill-scoped `PostToolUse` | Updates person pages after a meeting note write |
| `career-evidence-capture.cjs` | skill-scoped `PostToolUse` | Surfaces a sourced evidence candidate after a write |
| `daily-plan-quick-ref.cjs` | skill-scoped `Stop` | Writes the daily quickref when `/daily-plan` finishes |

This is the genuinely host-specific remainder. Reimplementing an item on
another harness requires a real equivalent lifecycle event and a conformance
test, not a renamed cron job or an optimistic registry row.

### Session-bound (tied to chat lifecycle, not a clock)

These run at session start or end. They are **not** a substitute for a
calendar schedule: the user sees them when they sit down, and several of
them inject into the current conversation. They could be *triggered* by a
timer, but the notice still has to land in a turn.

| Hook | Event | Notes |
| --- | --- | --- |
| `session-start.sh` | `SessionStart` | Injects goals, priorities, tasks, meeting-queue notice |
| `update_verifier.py --session-start` | `SessionStart` | Bounded daily release-evidence check |
| `dex-core-orientation.sh` | `SessionStart` | Contributor orientation (this repo) |
| `connection-health-checker.cjs` | `SessionStart` | Integration health glance |
| `feedback_sweep.py` | `SessionStart` | Once-daily feedback inbox |
| `release_notes_sweep.py` | `SessionStart` | Once-daily what’s-new notice |
| `session-end.sh` | `SessionEnd` | Session marker, transcript reference, and candidate lesson extract |
| `mcp_session_lifecycle.py` | `SessionEnd` / `SessionStart` | Stop the tools its wrapper started for this session; sweep orphaned `npx` tools |
| `vault-autocommit.cjs` | `SessionEnd` | Optional local Git checkpoint of vault edits |

`feedback_sweep`, `release_notes_sweep`, and `update_verifier` are already
**once per local day**. A launchd job could write the same receipts. It
could not show the three-line notice in the conversation that just opened.
Moving them off SessionStart without an in-turn injector would hide the
result from the user. That is not an obvious safe move.

The three-bucket inventory (scheduled / in-turn inject / gates), including
session-end writers left out of those buckets, is in
[`HOOK-INVENTORY.md`](./HOOK-INVENTORY.md).

### Portable native slice: shared payloads, tools, and candidate hooks

Two in-turn context payloads now live in `core/context/`, and the destructive
command/path decision lives in `core/gates/`. They are exposed as Work MCP
tools (**Tier 1 Core**). Claude Code hooks are thin wrappers over the same
functions — no behaviour fork.

| Guarantee | Shared module | MCP tool | Claude Code hook |
| --- | --- | --- | --- |
| Session boot (pillars, quarter goals, week priorities, urgent tasks) | `core/context/session_boot.py` | `boot_today` | `session-start.sh` |
| Person inject-on-read | `core/context/person_context.py` | `get_person_context` | `person-context-injector.cjs` |
| Destructive command / unsafe path decision | `core/gates/safety.py` | `check_safety_gate` | `dex-safety-guard.sh` (enforcing wrapper). Shell `mkdir` outside the vault is allowed in ordinary folders and blocked only for system/home-root locations; a new top-level folder inside the vault is still refused. Shell `cp`/`mv`/`curl`/`tee` and redirect writes get the same protected-folder check, and write commands the strict grammar can't read are refused (`unchecked_shell_write`). |
| Archives and Resources folder location | `core/vault_folders.py` | `locate_vault_folders` | Same safety gate refuses a new top-level folder |

The generated `packages/dex-agent-plugin/` package vendors those exact source
modules and exposes them through a dependency-free, read-only MCP server. It
contains native manifests for Codex and Claude, the Agent Plugins v1 root
contract used by Copilot CLI and compatible clients, and shared SessionStart /
PreToolUse hook wiring. Codex and Claude hooks require user trust before they
run. An MCP result alone is still not an interceptor: a host must verify that
it invokes the check before the action and honours `refused=true`.

The package declares Codex CLI/desktop and candidate local ChatGPT surfaces;
complete native journeys are unverified. The Codex IDE extension is not a claimed route. ChatGPT web and Cowork external connectors cannot
reach this local stdio server without a separately secured public endpoint.
Pi uses its native Dex extension rather than pretending to be an MCP client.
BB has a separate read-only candidate package; its work is paused and no install is recommended.

### What this change does not do

Not migrated: no hook is moved to launchd, and the remaining 40+ hook files
stay on their proven host paths. **Do not mass-migrate hooks.** Session sweeps,
company context, learning capture, and skill-scoped post/stop behavior are not
part of the portable package merely because two lifecycle events now map.

## Non-goals (do not revive)

- Multi-model routing, per-task model selection, or a “bring your own model”
  config surface. That was `/ai-setup`, deleted in #115 because it reported
  success on a harness that could not deliver.
- Claiming any harness is “the same Dex” without reading its registry rows.
  Codex now has selected native hooks, while Claude Code still owns the full
  mature Tier 3 surface.
- Hand-maintaining a 3-skill `.agents/` mirror. Generation is the contract.

## Related

- User-facing tier table: `README.md`
- Adapter generation: `scripts/generate-agents-skills.py`
- Hook wiring: `.claude/hooks/README.md`, `.claude/settings.json`
- Hook inventory (scheduled / inject / gates): `docs/architecture/HOOK-INVENTORY.md`
- Scheduled job promises: `docs/architecture/HEALTH-PROMISES.md`
- Issue: https://github.com/davekilleen/Dex/issues/506
