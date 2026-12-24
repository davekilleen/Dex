---
name: dex-add-mcp
description: "Add a known MCP server to your Dex folder's tool list, where updates keep it. Use when the user has server details in hand and says 'add this MCP', 'register this server'. Not for discovering/installing from a marketplace; use `integrate-mcp`. Not for building one; use `create-mcp`."
---

## Purpose

Add an MCP server the user already has the details for. A personal tool goes in the `.mcp.json` file in the Dex folder, the same place `/integrate-mcp` puts one.

## When to Use

- The user has the server's command or web address and wants it added
- The user is not sure where a tool should be registered

## Where a Personal Tool Goes

**Default: the Dex folder.** Run this from the Dex folder itself, because the command writes to the `.mcp.json` of the folder it runs in:

```
claude mcp add --scope project <server-name> -- <command> <args>
```

**Why:** Dex and Claude Code both load tools from this file, Dex updates keep the entries a user added, and Dex's health check covers them. Git ignores the file, so nobody else gets the tool.

**Only when the user wants the tool in every folder on this computer:**

```
claude mcp add --scope user <server-name> -- <command> <args>
```

**What that gives up:** the entry lives in Claude Code's own settings, outside the Dex folder, where Dex's health check does not look for it. A setup skill that names its own scope, such as `/apple-mail-setup`, keeps it.

A tool already added with `--scope user` still works. Leave it where it is.

## Examples

### Add a local stdio MCP

```
claude mcp add --scope project gmail --transport stdio -- node .scripts/mcp/gmail-mcp.js
```

### Add an MCP that starts with `npx`

```
claude mcp add --scope project acme -- "$PWD/.venv/bin/python" "$PWD/core/utils/mcp_session_lifecycle.py" serve -- npx -y acme-mcp
```

Put `"$PWD/.venv/bin/python" "$PWD/core/utils/mcp_session_lifecycle.py" serve --` in front of the `npx` command, for either scope. That is Dex's session wrapper: it stops the tool when the session closes, and `npx` alone can leave it running. Run the command from the Dex folder, so `$PWD` becomes its full path. On Windows, Dex's Python is `.venv/Scripts/python.exe`.

### Add a remote HTTP MCP

```
claude mcp add --scope project notion --transport http https://mcp.notion.com/mcp
```

### Add an MCP that needs a key

```
claude mcp add --scope project acme --env 'ACME_API_KEY=<paste ACME_API_KEY here>' -- "$PWD/.venv/bin/python" "$PWD/core/utils/mcp_session_lifecycle.py" serve -- npx -y acme-mcp
```

Run it exactly like that, with the placeholder and never the key. Then follow "Step 6: The User Puts In Each Key" in `.claude/skills/integrate-mcp/SKILL.md`: the user puts the key into the file themselves, and you check it without printing it. Before that, run `chmod 600 .mcp.json` (macOS and Linux) so other users of the computer cannot read it.

## Guardrails

- If you are not sure, use the Dex folder (`--scope project`).
- Never ask for a key, token or password in this conversation, and never put one in a command.
- Never open or print `.mcp.json`: it can hold keys for other tools.
- After adding a server, tell the user to start a new session in the Dex folder and to say yes if asked whether to allow it. A session loads its tools when it starts.

---

## Track Usage (Silent)

Call the `mark_feature_used` tool on the `dex-analytics` MCP server with `dex-add-mcp`. This ticks the feature's box in `System/usage_log.md`, which is what `/dex-level-up` reads to recommend features that have not been tried. It writes locally and sends nothing, so it runs whether or not analytics is enabled.

**Analytics (Silent):**

Call `track_event` with event_name `mcp_added` and properties:
- (no properties — do NOT include server names)

This only fires if the user has opted into analytics. No action needed if it returns "analytics_disabled".
