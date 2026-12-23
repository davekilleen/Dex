# Testing Governance

## Purpose
Dex uses repository-enforced quality gates so unsafe changes cannot merge.

## Current Rollout
- Active stack runbook: `docs/testing-hardening-merge-runbook.md`

## Repository Is Source Of Truth
- Decisions belong in `System/PRDs/` or `docs/`.
- Delivery work must link issue -> PR -> docs.
- If behavior changes, documentation must be updated or explicitly exempted.

## Required Merge Gates
- PR governance checklist complete.
- PII / personal-config gate passes over added pull-request lines.
- Plain-English PR report identifies touched product areas, connected user journeys, and applicable gates.
- The diff-aware test gate warns when a pull request changes source without changing
  tests. It counts `*.test.cjs` and `*.test.js` under `.claude/hooks/tests/` as tests,
  not hook code. The warning does not block a merge.
- Path-contract usage gate passes for changed files.
- The documentation drift gate warns when a pull request changes source without
  changing documentation. It reads which files are tests from the same pattern as the
  test gate, `scripts/diff-gate-test-pattern.sh`, so a change to tests alone raises no
  warning. The warning does not block a merge.
- Lint, test suites, and coverage thresholds pass.
- Hook harness tests pass.
- Security gate passes (secret leakage detection).
- Large-vault performance budget passes.
- The package version matches the newest changelog entry, so a green main build
  cannot silently skip the release its notes promise.

The PII gate is merge-base-aware and diff-scoped. Fake email addresses under
`core/tests/fixtures/**` are allowed, but tracked personal-config shapes remain blocked
there as they are everywhere else. Approved placeholders outside that directory must be
documented narrowly in `scripts/pii-allowlist.txt`.

The PR report runs only for `pull_request`, never `pull_request_target`. It requests
comment permission, upserts one marked comment when GitHub grants it, and always writes
the same report to the job summary so fork token restrictions cannot turn reporting into
a failed contribution.

Ordinary pull-request tests run with `-m "not fuzz"`. Fast property tests remain in that
suite; deliberately slow or large cases use `@pytest.mark.fuzz` and run in
`nightly-quality.yml`.

The nightly run also runs the ordinary suite twice on Linux through
`scripts/detect-flaky-tests.sh` and fails when any test fails or cannot be set
up. The step names the tests that failed in both passes, which are steady
failures, apart from those that failed in only one, which are flaky. Pull
request checks run this suite on macOS, so a steady failure here can be one that
only Linux shows. The full output of each pass is in the
`nightly-quality-artifacts` upload. The job checks out the full history and tags,
because the historic-release tests check out old releases by commit and tag.
A test that commits in a repository it creates sets that repository's author:
a Linux runner has no author for git to fall back on.

The fuzz tests, the 4,000-file benchmark and the security gate in the same job
run even when the hook tests or the flaky-test step fail. They are skipped only
when the job's setup fails or the run is cancelled. Any failed step still turns
the run red.

Python tests run against one disposable vault. `core/tests/session_vault.py` copies the
fixture vault into the system temp folder and points `VAULT_PATH` at the copy, and the
`conftest.py` of both `core/tests` and `core/mcp/tests` loads it. Either folder, or one
file from it, can therefore be run by itself without Dex falling back to the current
folder or to `~/Dex`. A new Python test folder that writes to a vault needs a
`conftest.py` that loads it too.

`npm run test:hooks` runs at most two test files at once. Many hooks start their own
processes, and running a file per available core on macOS can delay startup even when
Dex stops the analytics helper on time.

The first-run directive tests check that session start stops a stalled analytics helper
by the helper's own clock. The stand-in helper hangs for 3,750 ms and then leaves a
marker; the test fails if the helper is still running, or has left its marker, when the
hook run returns. The test does not time the whole hook: on a busy computer the rest of
the hook's work can outlast the 750 ms allowance with nothing stalled.

The first-run directive and session staleness tests run the real session hook, which can
leave work running after it exits, such as the search index refresh on computers that
have that tool. Each hook run in those tests returns only once that work has ended, so
a test never removes its temporary folder while something is still writing into it.

Release builds also run the shipped smoke runner against an isolated vault. Any
`BROKEN` journey blocks the release; `UNKNOWN` remains visible without being treated as
a pass.

Current coverage thresholds (ratchet baseline):
- Total coverage >= 15%
- Touched source files >= 10%

## Public Release Health Page

After the main-branch release build and release-branch push both succeed, CI publishes
`health.html` through the repository's GitHub Pages site. It is labelled **Last successful
release build** and follows these honesty rules:

- The page describes one exact package version, source commit, and generated release commit.
- Its gate matrix distinguishes `passed`, `skipped`, `not-applicable`, and `unknown` evidence.
- Gates that run only on pull requests are labelled `not run on release build (PR-only)`;
  they are never presented as passed by a main-push release.
- Missing JUnit, coverage, provenance, or changelog input stays `unknown` rather than becoming
  an inferred pass.
- Publication happens only after the release branch is built and pushed successfully. If a
  later build fails, the previous page remains available and still describes only its own
  last green release, not current `HEAD`.

Repository maintainers can enable publication once under **Settings → Pages → GitHub
Actions**. Until then, the health deployment steps skip cleanly after the release build.

## Golden User Journeys
These journeys are release-critical and cannot regress:
- onboarding -> profile/pillars creation
- task creation/update -> task index integrity
- meeting sync -> meeting notes/intel writeback
- daily plan generation -> task/goal references
- week review -> cross-file rollups without data loss

## Shipped Smoke Layer

`python core/utils/smoke.py --json` exercises the installed product in fresh subprocesses
with a temporary vault and home directory. Its release journeys are:

- `configs` -> parse and minimally validate profile, pillars, and integration YAML
- `task_lifecycle` -> create and update a task, preserving `03-Tasks/Tasks.md`
- `mcp_startup` -> handshake pristine Dex-owned local Python servers plus exact user-blessed
  custom local Python snapshots; validate all other entries structurally without executing
  them, and name each of those as `SKIPPED`
- `skills` -> validate shipped skill frontmatter, legacy `-custom` skills, and skills under `.claude/skills-custom/`
- `hooks` -> check presence, executable bits, and syntax without running hooks

The runner has a 60-second global budget, writes only to temporary copies, and executes no
user-supplied command unless the user explicitly records the exact custom local Python name,
vault-relative file, and SHA-256 in `System/trusted-mcps.yaml`. Python-level network access
is blocked; blessed/custom code you approve runs with your user permissions and could start
a subprocess that bypasses that Python monkeypatch. The runner redacts secret-like config
values before child journeys and ignores each trusted entry's configured `env`. Dex-owned
executable task and MCP code is loaded only from a read-only snapshot of the installed
release. A trusted user script is opened component-by-component without following links,
hashed and copied from each chunk in one pass, and only the private copy is executed. At
launch, that private file is opened without following links, re-hashed against its
content-addressed filename, and executed from the verified bytes. If any identity check or
release verification fails, the affected journey is `UNKNOWN` instead of falling back to
live code.

After the handshakes, `mcp_startup` asks whether the checked copy's Task Manager is running,
as session start and Doctor's `preflight.queue` do. It reports that the chat app never
started Task Manager only when a Python process is running one of that copy's own core
servers by its full path and no command line names that copy's `work_server.py`. A program
that only names a server file, such as an editor or a search, does not count, and neither
does another copy's server. The journey runs from its snapshot, so the preparation step
records where the checked copy lives and each verified server's configured path in the
journey's plan, matching processes started through a linked Dex folder as well as its
resolved path. On Windows Dex reads no list of running programs, so the question is not
asked there.

Where the runner finds the installed release depends on the copy. A copy the installer made
keeps Dex's releases in `.dex/brain.git`, and its own `.git` holds only the person's notes.
There the release is `refs/dex/installed`, trusted only when `System/.dex/topology.json` and
the `dex-brain-v2` marker name the same commit. A development checkout or older combined copy
uses the release branch in its own `.git`. Either way, Dex's code runs only when every file
matches that release. A link at or above the Dex folder itself (such as a home folder on
another drive) is accepted when `.mcp.json` names Dex's servers through it, provided every
folder and file inside the Dex folder is real and matches the recorded release. An installed
copy with a missing or linked file inside the Dex folder, or with files newer than its
recorded release, keeps its other journeys and reports the task and server journeys as
`UNKNOWN`.

The servers Dex owns are the files matching `core/mcp/*_server.py`, plus
`core/mcp/update_checker.py` and `core/integrations/pipedrive/pipedrive_server.py`. A server
shipped under any other name has to be added to `OWNED_SERVER_RELATIVES` in
`core/utils/smoke.py`, and a test holds every entry of `System/.mcp.json.example` to the set
the journey starts.

A `SKIPPED` entry is one the journey never starts by design: a remote server, another
program such as an `npx` tool or `qmd`, including one started through Dex's session wrapper,
or a `custom-*` server nobody has blessed. Its structure was checked, so it is named in the
journey's detail and left out of the journey's result. A healthy copy can therefore read
`OK` while it lists such tools. `UNKNOWN` is kept for an entry the journey should have been
able to judge and could not: one with structural errors, a blessed custom server that fails
its identity check, an entry naming one of Dex's server files that does not match the
release, which includes an entry left pointing at another or a moved Dex folder, or a server
the journey ran out of time to start or finish starting. Verified servers are started up to
three at a time, each with its own temporary vault and home folder, while keeping their
listed order in the report. The startup budget also holds back room inside the 60-second
global budget for the remaining journeys so a slow computer reports `UNKNOWN` instead of
failing the smoke runner.

Windows has no way to open a file without following links, so there the runner checks every
folder and file on the path for symlinks and junctions, then confirms the opened file is the
one it checked. Git and Git Bash come only from the install locations `core/utils/local_git.py`
trusts. Custom servers a person has blessed stay `UNKNOWN` on Windows. The Windows install
workflow runs `core/tests/test_smoke_journeys_on_windows.py`, which starts the runner through
Doctor on a real Windows machine.

### Release-channel trust foundation

`core/utils/release_channel.py` is the single source of truth for mapping the per-machine
`updates.channel` profile value to trusted release refs. A missing channel keeps the
existing stable behavior (`upstream/release`, then `origin/release`). Internally, beta maps
only to `upstream/release-beta` or `origin/release-beta`; invalid or unreadable channel
configuration maps to no ref at all. Doctor and smoke therefore report `UNKNOWN` and refuse
trusted execution when the selected channel cannot be verified, rather than comparing or
materializing code from another channel.

The refs apply to copies whose own `.git` holds Dex's releases. An installed copy needs a
readable channel too, but smoke then uses the release the updater recorded in
`.dex/brain.git`, because a fresh install fetches no remote release branch.

This is foundation-only. Beta is not user-selectable yet, no beta release branch is
published, and update, rollback, and channel-switching workflows remain unchanged.

The one-off token prevents the automatic/recurring health checks from ever launching a
one-off custom server and makes each explicit approval single-use. It is not protection
against another program running as you, which could run your code directly regardless.

### Nightly smoke ledger and attribution

The macOS Launch Agent installed by `.scripts/install-smoke-automation.sh` runs the five
smoke journeys every night at 03:15. Successful worker completion updates the heartbeat
at `.scripts/logs/smoke-nightly.log`; `/dex-doctor` treats a heartbeat older than 26 hours
as stale.

Passing `--ledger` leaves the complete latest report at
`System/.smoke-last-run.json` and appends a versioned entry to
`System/.dex/smoke-history.jsonl`. History is capped at 120 runs and both files are
replaced atomically, so readers never observe partial JSON. Plain `--json` runs remain
read-only.

After the ledger is written, the nightly worker records one health-telemetry attempt locally. A network POST
is permitted only by the separate exact `**Health telemetry:** opted-in` decision; analytics consent has no
effect. Privacy tests assert that pending, missing, opted-out, duplicated, unreadable, and malformed decisions
never reach the POST seam; that the opted-in wire dictionary has only the documented counts-only fields; that
its install UUID is stable and distinct from analytics identity; and that the dedicated sender never references
the enriching analytics event helper. Transport gets one synchronous attempt with a short timeout and has no
retry queue. See `docs/health-telemetry.md` for the complete contract.

The quick doctor's `smoke.history` check compares the last passing entry with the first
broken entry after it. Attribution reports only facts inside that window: modification
times for profile, pillar, integration, MCP, and custom-skill files, plus a Dex version
change. When no listed fact changed, the doctor says so and points to the deep check; it
does not guess at a cause.

## Testing Doctor Inventory

The quick doctor adds three always-visible checks:

- `customizations.skills` validates every skill and identifies user-owned failures
  (legacy `-custom` folders and anything under `.claude/skills-custom/`) separately
  from shipped failures.
- `customizations.mcp` validates MCP structure, unresolved placeholders, custom Python
  syntax, and the same registry name/path/hash state without launching custom commands.
- `core.drift` compares shipped files with the installed release while excluding
  sanctioned customization surfaces. Drift is `UNKNOWN`, never automatically broken.

The deep doctor adds `smoke.journeys`, which runs the shipped smoke layer and preserves
each journey's `OK`, `OFF`, `BROKEN`, or `UNKNOWN` result in the report.

## Exception Labels
- `test-exception-approved`: records reviewer approval for a source-only PR without
  test changes. It does not suppress the advisory warning.
- `docs-exception-approved`: records reviewer approval for a source-only PR without
  docs updates. It does not suppress the advisory warning.

Every exception must include rationale in PR body and reviewer approval.

## Known Gaps Between This Document And CI

Some statements above are stronger than what CI enforces today — including the
exception labels immediately above, which no workflow reads. Every known
discrepancy is listed, with file and line, in
[docs/gate-omission-audit-2026-08-11.md](gate-omission-audit-2026-08-11.md).
Read that before relying on any gate named here.

**Configuration that has never been executed against the live system is not a
control — it just reads like one in review.** That audit's sharpest finding was
`scripts/configure-branch-protection.sh`, which required a status name nothing
reports. It would have blocked every merge on the first run, and it passed
review repeatedly because reviewing a script only checks its logic, never its
contact with reality. Two rules follow, and they apply to any file that
configures a gate rather than being one:

- Before trusting a name, check it against what the system actually emits —
  e.g. `gh api repos/<owner>/<repo>/commits/main/check-runs --jq '.check_runs[].name'`
  for a required status context.
- Prefer configuration that can only widen. A script that reads live state and
  submits the union of it with its own floor cannot silently remove a control,
  however stale its floor becomes.

## Regression Rule
- Bug-fix PRs must include a regression test or explicit reviewer-approved exception.

## Migration Safety
- Breaking-change migrations must support dry-run + apply + rollback.
- Migration tests must cover successful apply and rollback restoration.
