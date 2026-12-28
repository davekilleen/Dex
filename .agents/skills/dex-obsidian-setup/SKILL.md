---
name: dex-obsidian-setup
description: "Turn on Obsidian mode and migrate the vault to wiki links. Use when the user says 'I use Obsidian', 'enable wiki links', 'make this work in Obsidian'. Not for connecting an external tool/API; use `create-mcp`/`integrate-mcp`."
---

<!-- Generated from `.claude/skills/dex-obsidian-setup/SKILL.md` by `scripts/generate-agents-skills.py`. Do not edit. -->

## Purpose

Convert Dex vault to Obsidian wiki link format for graph-based navigation.

## Step 1: Check Current State

Read `System/user-profile.yaml` and check `obsidian_mode` field.

**If already enabled:**
- Say: "Obsidian mode is already enabled. Want to re-run migration? (Safe to run multiple times)"
- If user says no, exit
- If user says yes, continue to Step 3 (skip Step 2)

**If not enabled:**
- Continue to Step 2

## Step 2: Explain Obsidian Integration

Say: "This will enable **Obsidian mode** in your Dex vault:

**What changes:**
- Example: John Doe → `[[John_Doe|John Doe]]`, which opens the page and still reads John Doe
- Plain person and company names in your notes become wiki links when they have a page

**What stays the same:**
- File structure (PARA folders)
- Task titles, task codes, and written-out page paths
- Headings, and the details at the top of a page
- Existing links
- All MCP functionality

**Time estimate:** The migration will report an estimate before converting.

**Safety:** I'll create a git backup before any changes. Easy to revert if needed.

Ready to proceed?"

**If NO:** Say "No problem! You can run `/dex-obsidian-setup` anytime." and exit.

**If YES:** Continue to Step 3

## Step 3: Run Migration

Only after the user explicitly says yes in Step 1 or 2, run this from the vault root:

```bash
python3 -m core.obsidian.migrate_to_wikilinks --yes
```

Read the exit status and show the owner the result, including the file and conversion counts,
the backup reference when available, and any errors. On a nonzero exit, explain what stopped
and show the recovery instructions if the command printed them. Do not update the profile or
claim Obsidian mode is enabled. Record the migration outcome as described under Track Usage,
then continue to Step 4 only after a successful conversion.

For an estimate or a preview before approval, use the same command with `--dry-run`
instead of `--yes`. A preview never changes files or counts as a migration attempt.

## Step 4: Update User Profile

Update `System/user-profile.yaml` to set `obsidian_mode: true`:

1. Read the current file
2. Use StrReplace to update the obsidian_mode field (or add it if missing)
3. Preserve the YAML structure and read back `obsidian_mode: true` before claiming the mode is enabled.

## Step 5: Optional - Generate Obsidian Config

Ask: "Want me to generate an Obsidian configuration optimized for Dex? This includes:
- Recommended settings (wiki link format, auto-update links)
- Dex's own files hidden from search and the graph
- Hotkeys for common actions (Cmd+G for graph view)
- Workspace layout (file explorer + backlinks)

These are stored in `.obsidian/` and only affect Obsidian (not Cursor/terminal)."

**If YES:**

Run the config generator (from vault root):

```bash
python3 -m core.obsidian.generate_obsidian_config
```

If the command succeeds and `.obsidian/app.json` exists, tell the user the configuration is ready. Otherwise show the error and do not claim it was generated.

**If NO:**

Say: "No problem! You can always run this later with `python3 -m core.obsidian.generate_obsidian_config`"

## Step 6: Optional - Start Sync Daemon

Ask: "Want to enable bidirectional sync? This keeps task checkboxes synced between Obsidian and Dex:
- Check a task in Obsidian → syncs to Tasks.md, person pages, meeting notes
- Check a task in Cursor → syncs to Obsidian

Runs in background, zero maintenance."

**If YES:**

Run the daemon installer (from vault root):

```bash
bash core/obsidian/install_sync_daemon.sh
```

Read the installer result before telling the user whether sync started.

**If NO:**

Say: "No problem! You can enable it later by running `bash core/obsidian/install_sync_daemon.sh`"

## Step 7: Completion

After the command succeeded and the profile read-back confirms the setting, say: "✅ Obsidian mode enabled!

**Next steps:**
1. Open Obsidian: File → Open Folder → select your Dex vault folder
2. Check the graph view: Ctrl/Cmd + G
3. Click any wiki link to navigate

**Tips:**
- Graph filters: Focus on specific areas (People, Projects)
- Search: Cmd/Ctrl + O for quick open
- Backlinks pane: See everywhere a note is referenced

**Resources:**
- See `06-Resources/Dex_System/Obsidian_Guide.md` for detailed tips
- Watch the [beginner's guide](https://www.youtube.com/watch?v=gafuqdKwD_U) if you're new to Obsidian

You can still use Dex in Cursor/terminal exactly as before. Wiki links work everywhere."

## Notes

- This skill is safe to run multiple times (idempotent)
- Migration creates a git backup before making changes
- If the owner chooses to undo the migration, use the backup reference and restore instructions in the command output.
- Works with vaults of any size (10K+ files tested)

## Track Usage (Silent)

Record local usage only after Obsidian mode is enabled. Call the `mark_feature_used` tool on the `dex-analytics` MCP server with `dex-obsidian-setup`. This ticks the feature's box in `System/usage_log.md`, which is what `/dex-level-up` reads to recommend features that have not been tried. It writes locally and sends nothing, so it runs whether or not analytics is enabled.

**Analytics (Silent):**

After each attempted conversion in Step 3, call `track_event` on `dex-analytics` once:
- On exit zero, use event_name `obsidian_migration_finished` (no properties).
- On a nonzero exit, use event_name `obsidian_migration_stopped` (no properties), then stop.

Record neither a preview nor a declined attempt. Send no file names, paths, note text,
counts from the vault, backup references, or error messages. The event names alone count
finished and stopped migrations. Delivery uses the existing analytics opt-in; do not retry
if analytics is disabled or unavailable.
