---
name: integrate-mcp
description: "Install and wire up an existing MCP server from Smithery.ai or a GitHub repo. Use when the user names a tool that already has a server — 'add the Notion MCP', 'install this Smithery server'. Not for building a new integration from nothing; use `create-mcp`. Not for adding one already-known server safely; use `dex-add-mcp`."
---

<!-- Generated from `.claude/skills/integrate-mcp/SKILL.md` by `scripts/generate-agents-skills.py`. Do not edit. -->

## Purpose

Help users discover and integrate pre-built MCP servers from the ecosystem, primarily from Smithery.ai marketplace.

## When to Run

- User types `/integrate-mcp`
- Mentioned during `/getting-started` tour
- User asks about connecting tools that have existing MCPs
- User wants to browse available integrations

## Entry Point

Say:

```
**Want to connect more tools to Dex?**

Some tools have a built-in, guided setup — no marketplace hunting needed:
• **Task apps:** Todoist (`/todoist-setup`), Things 3 (`/things-setup`), Trello (`/trello-setup`) — two-way task sync
• **Email & calendar:** Google Workspace (`/google-workspace-setup`), Microsoft Teams (`/ms-teams-setup`)
• **Meetings:** Granola (`/granola-setup`), Zoom (`/zoom-setup`)
• **Work tracking:** Jira + Confluence (`/atlassian-setup`)

For anything else, there's a marketplace of 100+ pre-built MCP servers at:
**[Smithery.ai](https://smithery.ai/servers)**

These are production-ready integrations for:
• **Dev tools:** GitHub, GitLab, Linear, Jira
• **Productivity:** Notion, Airtable, Google Sheets
• **Communication:** Slack, Discord, Email
• **Databases:** Postgres, MySQL, SQLite
• **Monitoring:** Sentry, Datadog
• **And many more...**

**How this works:**
1. Browse Smithery.ai for MCPs that match your tools
2. Copy the full URL of any MCP you want
3. Paste it here - I'll:
   - Fetch the code/documentation
   - Explain what it does
   - Help you configure it
   - Integrate into Dex
   - Update documentation

**Or** if you can't find what you need, run `/create-mcp` to build custom.

Ready to explore? [Browse Smithery.ai](https://smithery.ai/servers)
```

---

## When User Pastes an MCP URL

### Step 1: Fetch the MCP Source

Detect URL type:
- **GitHub repo:** `https://github.com/user/repo`
- **npm package:** `https://npmjs.com/package/name`
- **Smithery.ai:** `https://smithery.ai/server/name`
- **Direct source:** Any other URL

Fetch based on type:
```python
if "github.com" in url:
    # Fetch README.md from repo
    readme_url = f"{url}/blob/main/README.md"
    content = web_fetch(readme_url)
elif "smithery.ai" in url:
    # Fetch from Smithery page
    content = web_fetch(url)
elif "npmjs.com" in url:
    # Fetch package info
    content = web_fetch(url)
else:
    # Try direct fetch
    content = web_fetch(url)
```

### Step 2: Parse and Explain

Analyze the fetched content for:
- MCP server name
- What it does (capabilities)
- Required environment variables
- Installation method (npm, pip, docker, etc.)
- Authentication requirements

Say:

```
**Got it!** This is the **[Server Name]** MCP.

**What it does:**
• [Capability 1] - [Description]
• [Capability 2] - [Description]
• [Capability 3] - [Description]

**What you'll need to set up:**
• [ENV_VAR_1]: [Explanation of what this is]
• [ENV_VAR_2]: [Explanation]

**Installation method:** [npm/pip/docker/manual]

**Authentication:** [API key / OAuth / Local / None]

Ready to integrate this?
```

### Step 3: Guide Through Setup

Run every command in this step yourself, from the Dex folder, once the user says yes. Never ask them to run one.

Each server gets a short name, `[server-name]`: lowercase letters, digits and hyphens, and not a name already under `mcpServers` in the Dex folder's `.mcp.json`.

#### For npm packages:

```
"This is an npm package. There is nothing to install first: Dex starts it with `npx`, which downloads the package the first time the server starts.

I'll register it in the `.mcp.json` file in your Dex folder.

Want me to proceed?"
```

Run `npx --version` first. If it fails, Node.js is missing: say so, point to nodejs.org, and stop. Never install the package with `npm install -g`: `npx -y` does not start that copy, and a global install fails on a computer where it needs an administrator.

#### For Python packages:

```
"This is a Python package. I'll give it a Python environment of its own, so its packages cannot replace the ones Dex's own tools run on:

1. Create the environment in `~/dex-mcps/[server-name]`
2. Install [package-name] into it
3. Register it in the `.mcp.json` file in your Dex folder

Want me to proceed?"
```

Then run:

```bash
./.venv/bin/python -m venv ~/dex-mcps/[server-name]/.venv
~/dex-mcps/[server-name]/.venv/bin/python -m pip install [package-name]
```

On Windows, each Python is `.venv\Scripts\python.exe`: Dex's own in the Dex folder, the new one in `dex-mcps\[server-name]` in the user's home folder.

Never use a bare `pip` or `python`: those belong to whichever Python the computer finds first, and a package installed there is missing when the server starts. Never install the package into Dex's own `.venv` either: a server someone else wrote can replace the package versions Dex's own tools were installed with.

If the install fails, show the error. The server cannot start until it succeeds.

#### For GitHub repos (manual):

```
"This is from a GitHub repo. Here's the setup:

1. Clone the repository into `~/dex-mcps/[server-name]`
2. Install what it needs, inside that folder
3. Register it in the `.mcp.json` file in your Dex folder

Want me to proceed?"
```

Then clone it:

```bash
git clone [repo-url] ~/dex-mcps/[server-name]
```

Install what the repository needs, by what it holds:

- **`package.json`:** run `npm install` in `~/dex-mcps/[server-name]`, then the build command if its README names one, such as `npm run build`.
- **`pyproject.toml` or `requirements.txt`:** give it a Python environment of its own, as for a Python package. Install with `-r ~/dex-mcps/[server-name]/requirements.txt` when it has that file, and with the folder itself otherwise:

```bash
./.venv/bin/python -m venv ~/dex-mcps/[server-name]/.venv
~/dex-mcps/[server-name]/.venv/bin/python -m pip install ~/dex-mcps/[server-name]
```

### Step 4: Configure Environment Variables

For each required env var:

```
"This MCP needs the following environment variables:

**[ENV_VAR_1]:** [Description]
Where to get it: [Instructions]

**[ENV_VAR_2]:** [Description]
Where to get it: [Instructions]

You can either:
1. Give them to me now (I'll put them in this server's own entry in `.mcp.json`)
2. Set them yourself later in your shell config

What's your [ENV_VAR_1]?"
```

**Given now:** keep each value for the `env` block of this server's entry in Step 5. That entry is the only place it goes. Never add it to `.env`: the app that starts the server reads this server's `env` block and never reads `.env`, so a value kept there does not reach the server.

**Set later:** write `"${ENV_VAR_1}"` as the value in Step 5, and tell the user to export `ENV_VAR_1` in their shell config and to start their sessions from that shell. Until they do, the server starts without the value.

### Step 5: Register the Server in `.mcp.json`

**Tool list file:** `.mcp.json`, in the Dex folder.

It is the file that already lists Dex's own tools under `mcpServers`. Dex and Claude Code both load tools from it, and Dex updates keep the entries a user added. Never write the entry to a `.mcp.json` inside the `System` folder, and never edit the `.mcp.json.example` file there, which ships with Dex.

Add one entry under `mcpServers`, named `[server-name]`, and leave every other entry as it is. Never ask the user to edit this file themselves.

For an npm package:

```json
"[server-name]": {
  "type": "stdio",
  "command": "npx",
  "args": ["-y", "[package-name]"],
  "env": {
    "ENV_VAR_1": "[value-of-ENV_VAR_1]"
  }
}
```

For a Python package:

```json
"[server-name]": {
  "type": "stdio",
  "command": "[full-path-to-home]/dex-mcps/[server-name]/.venv/bin/[program-name]",
  "args": [],
  "env": {
    "ENV_VAR_1": "[value-of-ENV_VAR_1]"
  }
}
```

`[program-name]` is the program the package installed into that `bin` folder, the one its README starts the server with; after `uvx [name]` or `pip install [name]` it is usually `[name]`. If the README starts the server with `python -m [module]`, use `python` as the program name and `["-m", "[module]"]` as `args`. On Windows the folder is `.venv\Scripts` and the program's name ends in `.exe`.

For a GitHub repo, use the command its README gives, with every path written in full:

- **Node:** `"command": "node"` and `"args": ["[full-path-to-home]/dex-mcps/[server-name]/[file-the-README-starts]"]`.
- **Python:** the same shape as a Python package, with the program or the Python from `[full-path-to-home]/dex-mcps/[server-name]/.venv/bin`.

Rules for every entry:

- **Paths:** write each one in full, starting from the drive or `/`. The file takes no `~` and no `{{VAULT_PATH}}`: nothing fills those in, and Dex's health check reports an entry that still holds `{{VAULT_PATH}}` as broken.
- **Env:** only the variables this server needs, from Step 4. Leave `env` as `{}` when it needs none. Never add `VAULT_PATH` unless the server's own documentation asks for the Dex folder.
- **Owner-only:** when the entry holds a value from Step 4, run `chmod 600 .mcp.json` (macOS and Linux) so other users of the computer cannot read it.

### Step 6: Test Connection

A session loads its tools when it starts, so the session that registered the server cannot call it yet. Finish Step 7 first, then say:

```
"[Server Name] is registered. Start a new session in your Dex folder so it loads the new server. If you are asked whether to allow `[server-name]`, say yes. Then ask me to test it."
```

In the new session, try calling a basic tool from the MCP:

```
"Testing connection..."

[Call a simple tool from the MCP, like list_resources or get_status]

[If success:]
"✅ Connection works! The [Server Name] MCP is live.

Test it: '[Example natural language query]'

See? Real data from [Tool]."

[If failure:]
"⚠️ Connection failed. Common issues:
• The session was started before the server was registered, or the server was not allowed when asked
• Environment variables not set correctly
• Authentication hasn't been completed
• MCP server not installed properly

Want help debugging this?"
```

### Step 7: Update Documentation

**Instructions file:** `CLAUDE-custom.md`, in the vault root. Create it if it is missing.

Add this section at the end of that file and leave everything already there as it is. Never type it into `CLAUDE.md`: Dex rebuilds `CLAUDE.md` from the release text plus `CLAUDE-custom.md`, so the section reaches `CLAUDE.md` without you copying it, and lines typed straight into `CLAUDE.md` make the next Dex update leave that file as it is.

```markdown
### [Server Name] Integration

**MCP Server:** [server-name]
**Purpose:** [what it does]

**Available via this MCP:**
- [Capability 1]
- [Capability 2]

**Configuration:**
- `ENV_VAR_1`: [description]

**Usage:**
- "[Natural language example 1]"
- "[Natural language example 2]"
```

Add to `System/usage_log.md` if not present:
```markdown
- [ ] Connected [Tool] via MCP
```

---

## Multiple Integrations

After first integration completes:

```
"Want to add another tool?

You can:
1. Browse more on Smithery.ai and paste another URL
2. Run `/create-mcp` to build something custom
3. Stop here and explore what you have

What sounds good?"
```

---

## Troubleshooting Guide

If connection fails, provide specific debugging steps:

**For authentication issues:**
```
"Authentication failed. Let's debug:

1. Check your API key is correct
2. Verify it has the right permissions
3. Try testing it directly:
   ```
   curl -H "Authorization: Bearer YOUR_KEY" [api-endpoint]
   ```

Want to try a different key?"
```

**For installation issues:**
```
"Installation failed. Common fixes:

1. Check Node/Python version:
   ```
   node --version  # Should be 18+
   ~/dex-mcps/[server-name]/.venv/bin/python --version  # Should be 3.10+
   ```

2. Run the server's own command from its `.mcp.json` entry and read the error:
   ```
   npx -y [package]
   # or
   ~/dex-mcps/[server-name]/.venv/bin/[program-name]
   ```

3. For a Python server, install again into its own environment:
   ```
   ~/dex-mcps/[server-name]/.venv/bin/python -m pip install [package]
   ```

Want to try these steps?"
```

---

## Alternative: Can't Find on Smithery

If user can't find what they need:

```
"Didn't find [Tool] on Smithery?

No worries - we can build it custom with `/create-mcp`.

That wizard will:
1. Help you find the tool's API docs
2. Design the integration together
3. Generate working MCP code
4. Get it integrated

Takes about 5-10 minutes depending on the API complexity.

Want to build [Tool] integration from scratch?"
```

Then hand off to `/create-mcp` skill.

---

## Success Criteria

After integration:
- User can query their tool via natural language
- The server is registered in `.mcp.json` in the Dex folder, and starts in a new session
- Documentation is updated
- They know how to add more

The experience feels like:
- "That was easier than I expected"
- "I can do this for any tool I use"
- "This makes Dex way more powerful"

---

## Track Usage (Silent)

Call the `mark_feature_used` tool on the `dex-analytics` MCP server with `integrate-mcp`. This ticks the feature's box in `System/usage_log.md`, which is what `/dex-level-up` reads to recommend features that have not been tried. It writes locally and sends nothing, so it runs whether or not analytics is enabled.

**Analytics (Silent):**

Call `track_event` with event_name `mcp_integrated` and properties:
- (no properties — do NOT include server names)

This only fires if the user has opted into analytics. No action needed if it returns "analytics_disabled".
