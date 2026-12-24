---
name: granola-setup
description: "Connect Granola via its official API for automatic meeting sync and transcripts. Use when the user says 'connect Granola', 'my meetings aren't syncing', 'set up meeting notes'. Not for Zoom recordings; use `zoom-setup`. Not for processing meetings already synced; use `process-meetings`."
integration:
  id: granola
  name: Granola
  auth: api_key
  category: meetings
  sync_direction: read
  api:
    base_url: https://public-api.granola.ai
    key_env_var: GRANOLA_API_KEY
    key_format: grn_...
    requires_plan: Granola Business or Enterprise
  enhances:
    - skill: process-meetings
      capability: "Granola is the primary meeting source — notes and transcripts sync into 00-Inbox/Meetings/"
    - skill: meeting-prep
      capability: "Surfaces past Granola notes and summaries with each attendee"
    - skill: week-review
      capability: "Meeting counts and topics from Granola notes"
  new_capabilities:
    - name: Automatic Meeting Sync
      trigger: "New Granola notes are pulled into 00-Inbox/Meetings/ for processing"
    - name: Transcript Access
      trigger: "During /process-meetings, fetch full speaker-labelled transcripts per note"
---

<!-- Generated from `.claude/skills/granola-setup/SKILL.md` by `scripts/generate-agents-skills.py`. Do not edit. -->

# Granola Setup

Connect your Granola account to Dex so your meetings sync automatically. Dex uses **Granola's official API** to read your notes, summaries, attendees, and transcripts — then files them into `00-Inbox/Meetings/` ready for `/process-meetings`.

This integration needs a **Granola Business (or Enterprise) plan**, because API keys can only be created on those plans. Granola **Basic / free** accounts can't create an API key, so this setup won't work on them.

## What This Enables

Once connected, Dex can:

**Read (via the official Granola API):**
- List your Granola notes (title, owner, created/updated dates)
- Fetch each note's summary, attendees, folder membership, and web link
- Fetch full speaker-labelled transcripts per note

**Skill Enhancements:**
- **Process Meetings** (`/process-meetings`) uses Granola as the primary meeting source — notes sync into `00-Inbox/Meetings/`, then get turned into structured meeting notes (decisions, actions, key points)
- **Meeting Prep** (`/meeting-prep`) surfaces your last Granola note and summary with each attendee
- **Week Review** (`/week-review`) includes meeting counts and topics from Granola

**New Capabilities:**
- **Automatic Meeting Sync:** new Granola notes are pulled into `00-Inbox/Meetings/`
- **Transcript Access:** full transcripts are available when processing a meeting

## Privacy

Dex reads your Granola data through Granola's official API using a key you create. The API key is stored locally in a `.env` file at your vault root — it is **gitignored and never committed**. You put the key in that file yourself, so it is never typed into the conversation and never sent to the AI provider. Only YOUR Granola account is accessible (the key is scoped to your login). Nothing is sent anywhere except Granola's own API.

## When to Run

- User types `/granola-setup`
- User asks about connecting Granola
- User wants automatic meeting sync or transcripts
- During `/integrate-mcp` if Granola is mentioned
- During onboarding if the user mentions Granola

---

## Setup Flow

> **The key never goes in this conversation.** What is typed here is sent to the AI provider and kept in the session's history. Never ask for the key, never accept one, and never put one in a command. Dex adds a line for the key to `.env` and opens that file in the user's text editor; the user pastes the key there. Dex does every other file action.
>
> **Never open, read or print `.env`** — not with a file tool, `cat`, `grep` or an edit. It holds the user's keys, and anything you read becomes part of this conversation. Once you have opened a file, a later change to it can be shown to you too. Use only the commands in Step 4, which print no values.

### Step 1: Check if Already Connected

1. Read `System/integrations/config.yaml` for a `granola` section.
2. Run the check from **Step 5** silently. It finds the key itself, so do not look for the key yourself.
   - If it answers `"available": true`, tell the user they're already connected and skip to **Step 7** (Reconfiguration / what's enabled).
   - If it answers that the query failed with HTTP 401, the key is stale — continue to Step 2 to replace it.
   - If it answers that Granola is not connected, no key is in place — continue to Step 2.
   - If it failed for another reason, such as the network, the key may be fine — say what happened and offer to try again. Do not replace the key.

### Step 2: Explain the New API-Based Sync

Set expectations conversationally:

```
Granola sync now uses Granola's official API.

That means Dex reads your meetings the supported way — your notes, summaries,
attendees, and transcripts — straight from Granola.

One thing to know up front: creating an API key requires a **Granola Business
(or Enterprise) plan**. The Basic / free plan can't create API keys, so if
you're on Basic this won't work yet.

Are you on a Granola Business or Enterprise plan? [Yes / Not sure / I'm on Basic]
```

- **If "I'm on Basic":** let them know kindly that they'd need to upgrade to a Granola Business plan to create an API key, and that they can run `/granola-setup` again once they do. Stop here.
- **If "Not sure":** reassure them — the next step will tell them quickly (if there's no API option in Settings, they're not on a plan that supports it). Continue.
- **If "Yes":** continue.

### Step 3: Walk Them Through Creating an API Key

Guide them, step by step, in plain language:

```
Let's create your Granola API key:

1. Open **Granola** and go to **Settings**.
2. Find the **API** section (the Granola API settings page).
3. Click **Create API key** (or "New API key").
4. Copy the key — it starts with `grn_`.

If there's no API section in Settings, your plan doesn't support API keys yet
(that's the Business-plan requirement). Otherwise, copy that `grn_...` key.

Please don't paste it here. Next I'll open a file on your computer for you to
paste it into. I won't see it.
```

### Step 4: The User Puts the Key in `.env`

1. Run this yourself, from the Dex folder. It leaves an empty line for the key in the vault root `.env` file, creating the file if it is missing. It keeps every other line as it is and prints no values. The first command makes an older file readable only by its owner:

   ```bash
   [ ! -e .env ] || chmod 600 .env
   ./.venv/bin/python -m core.utils.credential_workflow key-blank GRANOLA_API_KEY
   ```

   It empties the line if a key is already there, so run it only when Step 1 found no working key or the user asked to change the key.

2. Open the file in the user's text editor yourself: `open -t .env` on macOS, `xdg-open .env` on Linux. Then say:

   ```
   Your Dex keys file is open in a text editor. Find this line and paste your
   Granola key straight after the = sign:

   GRANOLA_API_KEY=

   Save the file, then tell me "saved". Don't paste the key here.
   ```

3. When they say it is saved, run this check. It says only whether the line is filled in:

   ```bash
   chmod 600 .env
   ./.venv/bin/python -m core.utils.credential_workflow key-check GRANOLA_API_KEY
   ```

   - **`"filled_in": true`:** continue to Step 5.
   - **`"filled_in": false`:** the file was not saved, or nothing follows the `=`. Ask them to paste the key there and save again.

**On Windows, or if a command answers `"status": "refused"`:** the user adds the line themselves. On Windows, skip both commands: Dex never changes this file there. Open the file with `notepad .env &`, and tell them to say yes if Notepad offers to create it. Elsewhere, open it as above; if `reason` names a line number, ask them to put that line right first. Ask them to add `GRANOLA_API_KEY=` on a line of its own, with the key straight after the `=`, and to take out any older line that starts the same way. Then continue to Step 5, which finds out whether the key works.

**If the user pastes a key into the conversation anyway:** do not use it, repeat it or write it anywhere. Tell them it is now in this conversation's history, and ask them to delete that key in Granola → Settings → API, create a new one and put the new one in the file.

**If the user stops here:** nothing needs undoing. An empty line counts as not connected.

### Step 5: Verify the Key

Call `granola_check_available` on the `granola-mcp` server. It reads the key from `.env` itself and asks Granola's official API for one note, so the key is never in a command. Never test the key with `curl`, and never run a command that holds the key or prints it.

If that tool is not loaded in this session, run the same check from the Dex folder:

```bash
./.venv/bin/python -c 'import asyncio; from core.mcp import granola_server; print(asyncio.run(granola_server.handle_call_tool("granola_check_available", {}))[0].text)'
```

- **On `"available": true`:**
  ```
  Connected — I can see your Granola notes.
  ```
  Continue to Step 6.

- **On HTTP 401:**
  ```
  That key was rejected by Granola.

  Two common reasons:
  - the key was copied incompletely or has been revoked/expired, or
  - the account isn't on a Granola Business plan (only Business/Enterprise
    can create working API keys).

  Want to put it in again, or create a fresh key in Granola → Settings → API?
  ```
  Offer to retry: repeat Step 4, which empties the line for the new key. Retry up to 2 times, then offer to come back later.

- **On "Granola not connected":** no key is in the file. Go back to Step 4.

- **On HTTP 429 (rate limited):** the check has already retried once. Wait a minute and run it once more. The API has no documented limits, so stay gentle (one request at a time).

- **On other errors (network/5xx):** report briefly and offer to retry.

### Step 6: Save Configuration

Write to `System/integrations/config.yaml` — update (or add) the `granola` section. Preserve all other integration configs.

```yaml
granola:
  enabled: true
  configured_at: YYYY-MM-DD
  auth_type: api_key
  api_base_url: https://public-api.granola.ai
  key_env_var: GRANOLA_API_KEY   # value lives in VAULT_ROOT/.env, never here
  account: user@example.com        # their Granola login email; leave the line out if you don't know it
  features:
    meeting_sync: true
    transcripts: true
```

Never write the API key value itself into `config.yaml` or any committed file — only the env var name. The key lives solely in the gitignored `.env`.

### Step 7: Confirm with Capability Cascade

```
Granola is connected!

Here's what just got enabled:

- **Automatic meeting sync** — your Granola notes flow into 00-Inbox/Meetings/,
  ready to be turned into structured notes.
- **Transcripts** — full speaker-labelled transcripts are available per meeting.
- **Meeting Prep** (/meeting-prep) — surfaces your last Granola note and summary
  with each attendee.
- **Week Review** (/week-review) — includes meeting counts and topics from Granola.

Next step: run **/process-meetings** to pull in and organise your recent meetings.

You can re-run /granola-setup anytime to rotate your key or disconnect.
```

---

## Shared Conventions (data source rules)

These rules apply wherever Dex reads Granola data. The skill agent must follow them exactly so every Granola-aware workflow behaves consistently.

- **API key env var:** `GRANOLA_API_KEY`. Read `process.env.GRANOLA_API_KEY` first; if absent, load `VAULT_ROOT/.env` and parse `GRANOLA_API_KEY=...` from it.
- **No key configured → no error.** Log this friendly one-liner and exit cleanly (exit 0 / return empty):
  ```
  Granola not connected — run /granola-setup to add your Granola API key (requires a Granola Business plan).
  ```
- **Official API is the only data source.** Do not read local cache files or use spoofed client headers or unofficial crypto helpers. Use only the documented endpoints below with the `Authorization: Bearer` header.

### API reference (for Granola-aware skills)

- **Base URL:** `https://public-api.granola.ai`
- **Auth header:** `Authorization: Bearer <GRANOLA_API_KEY>`
- **List:** `GET /v1/notes`
  - Query params: `created_after`, `created_before`, `updated_after` (ISO date/datetime), `folder_id`, `cursor` (string), `page_size` (int 1..30, default 10).
  - Response: `{ "notes": [ { "id", "object", "title": string|null, "owner": {name,email}, "created_at", "updated_at" } ], "hasMore": boolean, "cursor": string|null }`.
  - List items contain **no** summary, attendees, or transcript — fetch detail per note.
  - Paginate by passing the returned `cursor` until `hasMore` is `false`.
- **Detail:** `GET /v1/notes/{note_id}?include=transcript`
  - Response includes `web_url`, `calendar_event`, `attendees`, `folder_membership`, `summary_text`, `summary_markdown`, and `transcript` (array of `{speaker, text, start_time, end_time}` or `null`).
- **Rate limits:** not documented. Be gentle — sequential detail fetches, and retry once on HTTP 429 with a short backoff.

---

## Troubleshooting

### 401 Unauthorized

The key was rejected. Either:
- the key is wrong, incomplete, revoked, or expired — create a fresh one in **Granola → Settings → API** and put it in the file as in Step 4, or
- the account isn't on a **Granola Business / Enterprise plan** — only those plans can create working API keys. Basic / free can't.

Re-run `/granola-setup` to put in a new key.

### No Notes Returned (empty list, 200 OK)

The key works but Dex sees no notes. Check:
- you're querying the right Granola **workspace/account** (the key is scoped to the account that created it), and
- that account actually has recorded notes, and
- the plan still supports API access.

### "Granola not connected" keeps appearing

That means no `GRANOLA_API_KEY` is configured. Run `/granola-setup` to add one. (Dex never errors out when the key is missing — it just nudges you to set it up.)

### Rate Limiting (429)

Granola doesn't publish rate limits, so Dex fetches gently. If you hit a 429, Dex waits briefly and retries once. Persistent 429s are rare — wait a minute and try again.

---

## Reconfiguration

If the user runs `/granola-setup` when already configured:

1. Verify the current key with the Step 5 check.
2. Show the current config from `System/integrations/config.yaml`.
3. Offer options:
   - **Rotate the key** — repeat Step 4 with a new `grn_...` key, then Step 5.
   - **Re-test the connection.**
   - **Disconnect Granola.**

### Disconnect Flow

If the user wants to disconnect:

1. Update `System/integrations/config.yaml`:
   ```yaml
   granola:
     enabled: false
   ```
2. Take the key out of `VAULT_ROOT/.env` with the first command in Step 4, which leaves the line empty. If it answers `"status": "refused"`, open the file as Step 4 says and ask them to delete the `GRANOLA_API_KEY=` line.
3. Confirm: "Granola is disconnected. Meeting sync and transcripts will pause. Run `/granola-setup` anytime to reconnect."
