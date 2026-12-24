# Changelog style

How to write a `CHANGELOG.md` entry. The changelog is the single source of
release truth, and it is rendered verbatim onto heydex.ai/releases.

## Where an entry goes

Add your entry at the top of `## Unreleased`, under its own `###` headline, as
the entries already there do.

When two changes each add an entry there, git keeps both and reports no
conflict (`/CHANGELOG.md merge=union` in `.gitattributes`). Read the top of the
file after you merge or rebase, because git also stays silent when:

- the blank line between two entries is dropped: put it back.
- both changes edited the same existing entry: both versions stay, so delete one.
- a release went out in between: your entry can sit under the released version,
  so move it back under `## Unreleased`.

## How to write an entry (house style)

The changelog is read by non-technical users deciding whether to update. Every entry must pass the "smart friend" test:

- **Headline** = the benefit in plain words, not the mechanism. "Your meetings come back" beats "Fix RFC3339 created_after formatting". No jargon words in headlines (purge, refactor, registry, manifest, MCP, config).
- Open with one sentence of context: what was frustrating before.
- Then a **"What this fixes for you:"** bulleted list — each bullet starts with a bolded plain-English outcome, followed by one or two sentences of explanation. Name user-visible behavior ("Dex said X, now it says Y"), never internal function or file names.
- Technical detail belongs in the PR description and commit message, not here. If a term needs explaining to a non-developer, either explain it in-line in one clause or leave it out.
- Credit users who reported the issue when they did.

## The CFO test

This is the bar, and it is public. The changelog is rendered verbatim onto heydex.ai/releases, and the reader to write for is a smart, non-technical executive — picture a CFO. Before committing an entry, reread every sentence as that person: any word they'd have to look up alienates them and fails the entry. Words that have actually failed this test in shipped entries: *symlink* (say "shortcut-style linked files" or describe the fix's effect), *byte-for-byte* (say "put back exactly as it was"), *backend* (say where it matters to the user, or drop it), *~12k+ files* (say "very large vaults"). Also treat as failures: repo, schema, regex, hash/SHA, daemon, launchd/plist, env var, JSON/YAML, idempotent, atomic, CLI flag names. Numbers are fine when they carry meaning a CFO feels ("seven-month-old vault"); implementation numbers are not ("~12k files"). Bodies condensed or rewritten later must be re-checked against this test — condensing is where jargon sneaks back in.

## The copy in `CLAUDE.md`

The root `CLAUDE.md` carries an older copy of this style under Changelog
Discipline. That file is product text. Where the two differ, contributors follow
this page.
