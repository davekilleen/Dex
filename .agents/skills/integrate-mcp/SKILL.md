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

**Where it goes:** a personal tool is registered in the `.mcp.json` file in the Dex folder. `/dex-add-mcp` uses the same file. Dex updates keep it there, Dex's health check covers it, and Git ignores the file. If the user wants the tool in every folder on this computer, not only in Dex, use `/dex-add-mcp`, which covers that case.

Each server gets a short name, `[server-name]`: lowercase letters, digits and hyphens, and not a name already in use. The command in Step 5 refuses a name that is taken.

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

### Step 4: Agree How Each Key Gets In

**Never ask for a key, token or password in this conversation, and never accept one.** What is typed here is sent to the AI provider and kept in the session's history. The user puts each key straight into the file the tool reads it from, in Step 6.

For each required env var, say:

```
"This tool needs:

**[ENV_VAR_1]:** [Description]
Where to get it: [Instructions]

Please don't paste it here. I'll add the tool first, then open its settings file so you can put the key there yourself. I won't see it."
```

**If the user pastes a key anyway:** do not use it, repeat it or write it anywhere. Tell them it is now in this conversation's history, and ask them to cancel it at [Tool] and make a new one for Step 6.

**If the user keeps keys in their shell config:** write `"${ENV_VAR_1}"` as the value in Step 5 and skip Step 6. They export `ENV_VAR_1` there and start their sessions from that shell. Until they do, the server starts without the value.

A setting that is not secret, such as a site address, can be given here and written into the entry in Step 5.

### Step 5: Register the Server in `.mcp.json`

`.mcp.json`, in the Dex folder, is the file that already lists Dex's own tools under `mcpServers`. Dex and Claude Code both load tools from it. Never write the entry to a `.mcp.json` inside the `System` folder, and never edit the `.mcp.json.example` file there, which ships with Dex.

**Never open or print `.mcp.json`:** it can hold keys the user added for other tools, and anything you read becomes part of this conversation. Once you have opened a file, a later change to it can be shown to you too, which would show you the key from Step 6. Add the entry with this command, which prints no values, leaves every other entry as it is and makes the file readable only by its owner:

```bash
./.venv/bin/python -c '
import json, os, sys
name, path = sys.argv[1], os.path.realpath(".mcp.json")
with open(path, encoding="utf-8") as current:
    config = json.load(current)
servers = config.setdefault("mcpServers", {})
if name in servers:
    sys.exit(name + " is already registered. Choose another name.")
servers[name] = json.load(sys.stdin)
draft = path + ".new"
with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as new:
    new.write(json.dumps(config, indent=2, ensure_ascii=False) + "\n")
os.replace(draft, path)
print("Registered " + name)
' [server-name] <<'ENTRY'
[entry]
ENTRY
```

On Windows, Dex's Python is `.venv/Scripts/python.exe`.

`[entry]` is one of these.

For an npm package:

```json
{
  "type": "stdio",
  "command": "[full-path-to-dex]/.venv/bin/python",
  "args": [
    "[full-path-to-dex]/core/utils/mcp_session_lifecycle.py",
    "serve",
    "--",
    "npx",
    "-y",
    "[package-name]"
  ],
  "env": {
    "ENV_VAR_1": "<paste ENV_VAR_1 here>"
  }
}
```

`[full-path-to-dex]` is the Dex folder's full path. The command is Dex's own Python, which starts the package through a session wrapper: the wrapper stops the tool when the session closes, and `npx` alone can leave it running. On Windows the command is `[full-path-to-dex]/.venv/Scripts/python.exe`. When the README gives its own `npx` command, put that whole command after `"--"`, one word per entry.

For a Python package:

```json
{
  "type": "stdio",
  "command": "[full-path-to-home]/dex-mcps/[server-name]/.venv/bin/[program-name]",
  "args": [],
  "env": {
    "ENV_VAR_1": "<paste ENV_VAR_1 here>"
  }
}
```

`[program-name]` is the program the package installed into that `bin` folder, the one its README starts the server with; after `uvx [name]` or `pip install [name]` it is usually `[name]`. If the README starts the server with `python -m [module]`, use `python` as the program name and `["-m", "[module]"]` as `args`. On Windows the folder is `.venv\Scripts` and the program's name ends in `.exe`.

For a GitHub repo, use the command its README gives, with every path written in full:

- **Node:** `"command": "node"` and `"args": ["[full-path-to-home]/dex-mcps/[server-name]/[file-the-README-starts]"]`.
- **Python:** the same shape as a Python package, with the program or the Python from `[full-path-to-home]/dex-mcps/[server-name]/.venv/bin`.

Rules for every entry:

- **Paths:** write each one in full, starting from the drive or `/`. The file takes no `~` and no `{{VAULT_PATH}}`: nothing fills those in, and Dex's health check reports an entry that still holds `{{VAULT_PATH}}` as broken.
- **Env:** only the variables this server needs, from Step 4. A key's value is always the placeholder `<paste ENV_VAR_1 here>`, with the variable's own name, and never the key. Leave `env` as `{}` when it needs none. Never add `VAULT_PATH` unless the server's own documentation asks for the Dex folder.

### Step 6: The User Puts In Each Key

Skip this step when the entry has no `<paste ... here>` placeholder.

Open the file in the user's text editor yourself: `open -t .mcp.json` on macOS, `xdg-open .mcp.json` on Linux, `notepad .mcp.json &` on Windows. Then say:

```
"Your tool settings are open in a text editor. Find this text and replace it with your key, keeping the quotation marks around it:

<paste ENV_VAR_1 here>

Save the file, then tell me 'saved'. Don't paste the key here."
```

When they say it is saved, run this check. It names what is still missing and never prints a value:

```bash
./.venv/bin/python -c '
import json, sys
try:
    with open(".mcp.json", encoding="utf-8") as current:
        env = json.load(current)["mcpServers"][sys.argv[1]].get("env", {})
except json.JSONDecodeError as problem:
    sys.exit(f"The file is not valid JSON near line {problem.lineno}")
waiting = [key for key, value in env.items() if not value.strip() or value.startswith("<paste ")]
print("Still to fill in: " + ", ".join(waiting) if waiting else "Every value is filled in")
' [server-name]
```

- **Still to fill in:** ask them to replace that placeholder and save again.
- **Not valid JSON:** a quotation mark or comma went missing. Tell them the line and ask them to undo the change and paste only between the quotation marks. Dex's own tools cannot load until this is fixed.

### Step 7: Test Connection

A session loads its tools when it starts, so the session that registered the server cannot call it yet. Finish Step 8 first, then say:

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
• A key is missing or was cut short when it was pasted into the file
• Authentication hasn't been completed
• MCP server not installed properly

Want help debugging this?"
```

### Step 8: Update Documentation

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

1. Check at [Tool] that the key is still active and has the right permissions
2. If you want to try another key, I'll open the settings file again so you can put it in. Please don't paste it here.
3. Start a new session, so the tool picks up the new key

Want me to open the file?"
```

Open the file as in Step 6, ask them to replace the old key, and run Step 6's check once they have saved.

**For installation issues:**
```
"Installation failed. Common fixes:

1. Check Node/Python version:
   ```
   node --version  # Should be 18+
   ~/dex-mcps/[server-name]/.venv/bin/python --version  # Should be 3.10+
   ```

2. Start the server's own command and read the error:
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
