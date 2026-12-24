---
name: pipedrive-setup
description: "Connect Pipedrive CRM for a live pipeline view and confirm-gated deal updates. Use when the user says 'connect Pipedrive', 'link my CRM', 'sync my pipeline with Pipedrive'. Not for pipeline analysis without a CRM; use `pipeline-health`. Not for reconciling an already-connected CRM; use `pipeline-sync`."
integration:
  id: pipedrive
  name: Pipedrive
  mcp_server: pipedrive-mcp
  auth: api_key
  enhances:
    - skill: pipeline-sync
      capability: "Live pipeline view + drift reconciliation against your local pipeline tracker"
    - skill: week-review
      capability: "Reconciles deal numbers (stage/value/probability) against the CRM"
    - skill: meeting-prep
      capability: "Pulls live deal context (stage, value, last activity) for the company"
    - skill: process-meetings
      capability: "Offers to push meeting outcomes as deal notes/activities after you confirm"
    - skill: daily-plan
      capability: "Surfaces focus deals with stale activity or overdue next actions"
  new_capabilities:
    - name: Confirm-gated CRM writes
      trigger: "Dex drafts a note/activity/field change, shows the payload, writes only on your OK"
  sync:
    direction: bidirectional
    entities: deals, notes, activities
---

<!-- Generated from `.claude/skills/pipedrive-setup/SKILL.md` by `scripts/generate-agents-skills.py`. Do not edit. -->

# Pipedrive Setup

Connect your Pipedrive CRM to Dex. This gives Dex a **live view of your pipeline** and the ability to **push notes, activities and field updates into the deals you're working on**, always after showing you exactly what it will send.

## Design (read this: it shapes the setup)

- **Hybrid source of truth.** Pipedrive owns the canonical *numbers* (stage, value, probability, close date, owner, activities). Your local pipeline tracker note (default `04-Projects/Pipeline_Tracker.md`, configurable via `tracker_path` in `System/integrations/pipedrive.yaml`) keeps the *strategy* (per-deal narrative, coverage, positioning) and **defines the focus list**: the deals you're actively working drive which Pipedrive deals Dex syncs.
- **Confirm every write.** Nothing is written to the CRM without Dex showing you the exact payload first (the write tools support `dry_run` previews).
- **Creation is opt-in.** By default Dex can only annotate and update deals that already exist. If you want Dex to be able to *create* deals or organisations, that is a separate, deliberate switch (`writes.allow_create`), because many CRMs are shared with colleagues.
- **Scope = your focus list**, mapped deal-by-deal in `/pipeline-sync`. There is no blanket auto-sync of the whole organisation.

## What This Enables

- **`/pipeline-sync`**: "show me my pipeline", reconcile live CRM numbers against your tracker, flag drift, push confirmed updates.
- **`/week-review`**: reconcile sub-step surfaces deal-number drift.
- **`/meeting-prep`**: live deal context for a deal-linked company.
- **`/process-meetings`**: offers to push meeting outcomes to the deal (confirmed).
- **`/daily-plan`**: read-only nudge on stale/overdue focus deals.

## Privacy & Security

- Your access token is stored in the gitignored vault-root `.env` file (`PIPEDRIVE_API_TOKEN=...`), which only you can read. It is **never committed**.
- You put the token in that file yourself, so it is never typed into the conversation and never sent to the AI provider.
- A token that an earlier setup stored in the **macOS Keychain** (service `dex-pipedrive`) keeps working, and Dex reads it first.
- Non-secret settings (your Pipedrive domain, stage/owner mappings) live in `System/integrations/pipedrive.yaml`.
- The token is **never** placed in `.mcp.json` or `config.yaml` (both are committed to git).
- Every write is confirm-gated. Dex uses `dry_run` previews so you always see the payload before it sends.

## When to Run

- User types `/pipedrive-setup`
- User asks to connect Pipedrive / their CRM
- User wants a live pipeline view in Dex
- During `/integrate-mcp` if Pipedrive is mentioned

---

## Setup Flow

> **The token never goes in this conversation.** What is typed here is sent to the AI provider and kept in the session's history. Never ask for the token, never accept one, and never put one in a command. Dex adds a line for the token to `.env` and opens that file in the user's text editor; the user pastes the token there. Dex does every other file action.
>
> **Never open, read or print `.env`**, not with a file tool, `cat`, `grep` or an edit. It holds the user's keys, and anything you read becomes part of this conversation. Once you have opened a file, a later change to it can be shown to you too. Use only the commands in Step 4, which print no values.

### Step 1: Check if Already Connected

1. Read `System/integrations/config.yaml` -> `pipedrive.enabled`.
2. If `true`, run `pipedrive_status()`. If it returns `connected: true`, jump to **Reconfiguration**.
3. If it fails for a reason other than the token, such as the network, the token may be fine: say what happened and offer to try again. Do not replace the token.
4. Otherwise continue to Step 2.

### Step 2: Explain What We're Setting Up

Say:

```
**Let's connect Pipedrive to Dex.**

You'll get a live view of your pipeline, and Dex can push notes / activities /
field updates into your deals, always showing you exactly what it'll send first.

Your local pipeline tracker stays the home of your strategy and focus list.
Pipedrive becomes the source of truth for the deal *numbers*.

**What you'll need:**
- Your Pipedrive personal API token (I'll show you where)
- About 3 minutes

**Ready?**
```

Wait for confirmation.

### Step 3: Get the API Token + Domain

Guide the user:

```
To get your Pipedrive API token:

1. In Pipedrive, click your profile (top right) -> **Personal preferences**
2. Open the **API** tab
3. Copy **Your personal API token**

Please don't paste it here. Next I'll open a file on your computer for you to
paste it into. I won't see it.

Do tell me your Pipedrive web address, the bit before .pipedrive.com
(e.g. if you log in at https://yourcompany.pipedrive.com, the domain is "yourcompany").
```

Save the web address, which is not secret, before Step 6 tests the connection: set `company_domain` in `System/integrations/pipedrive.yaml` to the subdomain only. If that file is missing, create it from the commented template at `System/integrations/pipedrive.yaml.example`. Leave its other settings as they are.

### Step 4: The User Puts the Token in `.env`

1. Run this yourself, from the Dex folder. It leaves an empty line for the token in the vault-root `.env` file, creating the file if it is missing. It keeps every other line as it is and prints no values. The first command makes an older file readable only by its owner:

   ```bash
   [ ! -e .env ] || chmod 600 .env
   ./.venv/bin/python -m core.utils.credential_workflow key-blank PIPEDRIVE_API_TOKEN
   ```

   It empties the line if a token is already there, so run it only when Step 1 found no working connection or the user asked to change the token.

2. Open the file in the user's text editor yourself: `open -t .env` on macOS, `xdg-open .env` on Linux. Then say:

   ```
   Your Dex keys file is open in a text editor. Find this line and paste your
   Pipedrive token straight after the = sign:

   PIPEDRIVE_API_TOKEN=

   Save the file, then tell me "saved". Don't paste the token here.
   ```

3. When they say it is saved, run this check. It says only whether the line is filled in:

   ```bash
   chmod 600 .env
   ./.venv/bin/python -m core.utils.credential_workflow key-check PIPEDRIVE_API_TOKEN
   ```

   - **`"filled_in": true`:** continue.
   - **`"filled_in": false`:** the file was not saved, or nothing follows the `=`. Ask them to paste the token there and save again.

4. **On a Mac only**, take out a token that an earlier setup left in the Keychain. Dex reads the Keychain first, so an old token there would be used instead of the new one. This prints nothing and does nothing when there is none:

   ```bash
   security delete-generic-password -s dex-pipedrive -a api >/dev/null 2>&1 || true
   ```

**On Windows, or if a command answers `"status": "refused"`:** the user adds the line themselves. On Windows, skip both commands: Dex never changes this file there. Open the file with `notepad .env &`, and tell them to say yes if Notepad offers to create it. Elsewhere, open it as above; if `reason` names a line number, ask them to put that line right first. Ask them to add `PIPEDRIVE_API_TOKEN=` on a line of its own, with the token straight after the `=`, and to take out any older line that starts the same way. Then continue; Step 6 finds out whether the token works.

**If the user pastes a token into the conversation anyway:** do not use it, repeat it or write it anywhere. Tell them it is now in this conversation's history, and ask them to make a new token in Pipedrive (Personal preferences -> API), which cancels the old one, and put the new one in the file.

**If the user stops here:** nothing needs undoing. An empty line counts as not connected.

### Step 5: Register the MCP Server (idempotent)

Check `.mcp.json` for a `pipedrive-mcp` entry under `mcpServers`. If missing, add (note: **VAULT_PATH only, no token**), substituting the real vault path:

```json
"pipedrive-mcp": {
  "type": "stdio",
  "command": "<vault path>/.venv/bin/python",
  "args": ["<vault path>/core/integrations/pipedrive/pipedrive_server.py"],
  "env": { "VAULT_PATH": "<vault path>" }
}
```

If already present, leave it. Tell the user the MCP server picks up the token on the next session restart.

This step is how an existing install gets Pipedrive: an update never adds a server to a
vault's `.mcp.json`, so the entry above is added here, when the user chooses to connect.

### Step 6: Enable + Test

1. Set `pipedrive.enabled: true` in `System/integrations/config.yaml` (add the `pipedrive:` section if it is missing).
2. Run `pipedrive_status()`.
   - **Success** (`connected: true`): show the authenticated user's name. Continue.
   - **Failure**: surface the error message. Common fixes: full token copied, no trailing spaces, correct domain. To try another token, repeat Step 4; never ask for it here. Retry up to twice, then offer to come back later (leave `enabled: false`).

### Step 7: Build Stage + Owner Mappings

These let Dex translate your tracker's language to Pipedrive ids and back.

1. Run `pipedrive_list_stages()` and `pipedrive_list_users()`.
2. Propose a `stage_mapping` from the stage phrases used in the user's tracker to Pipedrive stage ids, and an `owner_mapping` from the owner names in the tracker to Pipedrive user ids. Show the proposal and let the user correct it.
3. Optionally capture per-stage default probabilities into `stages:` (the API does not return them, so ask the user to read them from Pipedrive's pipeline settings if they want stage-inherited probabilities).
4. Write the mappings into `System/integrations/pipedrive.yaml`, following the commented template at `System/integrations/pipedrive.yaml.example`. Keep the `company_domain` saved in Step 3.

Leave any mapping the user is unsure about empty; reconciliation degrades gracefully without a complete map.

### Step 8: Creation Permission (deliberate choice)

Ask:

```
One more choice: do you want Dex to be able to CREATE deals and organisations
in Pipedrive, or only update existing ones?

Default is update-only. If your Pipedrive is shared with colleagues, an
AI-created deal can be a governance problem, so most people leave this off.
Either way, every single write is previewed and only sent on your explicit yes.
```

- **Update-only (default):** leave `writes.allow_create: false` in `pipedrive.yaml`.
- **Allow creation:** set `writes.allow_create: true` and note it can be switched off again at any time.

### Step 9: Capability Cascade

Tell the user what just lit up:

```
Pipedrive connected.

Now available:
- /pipeline-sync: live pipeline + reconcile drift vs your tracker (run this next to map your focus deals)
- /week-review now reconciles deal numbers against the CRM
- /meeting-prep pulls live deal context for deal-linked companies
- /process-meetings offers to push meeting outcomes to deals (you confirm)
- /daily-plan flags focus deals going stale

Next step: run /pipeline-sync to match your focus deals to their
Pipedrive records so the two stay in sync from here on.
```

---

## Reconfiguration

If already connected and the user runs this again, offer:
1. **Test**: run `pipedrive_status()`.
2. **Change token**: repeat Steps 3 and 4, then test.
3. **Rebuild mappings**: re-run Step 7.
4. **Change creation permission**: re-run Step 8.
5. **Disconnect**: set `pipedrive.enabled: false`. If they want the token gone too, run the first command block in Step 4, which empties the `.env` line, and on a Mac the Keychain command there. Leave the MCP entry and `pipedrive.yaml` in place (harmless; tools degrade gracefully).

## Troubleshooting

- **`feature_status: off`** -> token missing or `pipedrive.enabled` not true. Re-run Steps 4-6.
- **401** -> token invalid/expired. Regenerate in Pipedrive -> Personal preferences -> API.
- **403** -> token lacks permission for that action (e.g. editing a deal owned by a colleague). Surface honestly; don't retry blindly.
- **"Deal creation is disabled"** -> `writes.allow_create` is false. That is the safe default; only flip it if the user genuinely wants Dex creating CRM records (Step 8).
- **Wrong numbers** -> check `company_domain`/`base_url` point at the right Pipedrive account.
