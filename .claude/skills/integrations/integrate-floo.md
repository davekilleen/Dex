# Floo Integration Setup Guide

Start this setup through `/integrate-mcp`.

## Purpose
Guide users through setting up Floo integration with Dex using Floo's remote MCP server.

Floo - build and run production web apps with your agent: hosting, Postgres, auth, scheduled jobs and storage, managed through MCP.

## When to Use
- User says "connect floo", "set up floo", "integrate floo"
- During onboarding when user indicates they build or deploy web apps with their agent
- When user asks to create, deploy, or manage a production web app

## Prerequisites
- Floo account
- A Floo API key, sent as the `FLOO_KEY` environment variable

## Flow

### Step 1: Check Existing Setup
Look in the user's MCP client config (for Claude Desktop:
`~/Library/Application Support/Claude/claude_desktop_config.json`) for an
`mcpServers` entry named `floo`.

If one is already present:
- If its `url` is `https://api.getfloo.com/mcp`, Floo is already set up with the recommended remote server. Offer to test or reconfigure.
- Otherwise, show the existing entry and recommend switching to the remote server below.

### Step 2: Show Instructions (if needed)
Display the instructions and wait for user to:
1. Get a Floo API key from their Floo account
2. Set it in their environment as `FLOO_KEY` (do not paste the key into chat)

### Step 3: Collect Confirmation
Ask the user to confirm `FLOO_KEY` is set in their environment.
- Do not ask them to paste the key itself
- The config below references the variable, it never contains the key

### Step 4: Install
Add the Floo remote MCP server to the user's MCP client config:

```json
{
  "mcpServers": {
    "floo": {
      "url": "https://api.getfloo.com/mcp",
      "headers": {
        "Authorization": "Bearer ${FLOO_KEY}"
      }
    }
  }
}
```

Floo's MCP server is remote (Streamable HTTP transport at
`https://api.getfloo.com/mcp`) and also supports OAuth, so no local package
needs to be installed. Then set `floo: true` under `enabled:` in
`System/integrations/config.yaml`.

### Step 5: Confirm and Explain Next Steps
- Remind user to restart their MCP client
- Explain what they can now do
- Offer to test the connection, for example by listing their Floo orgs or apps

## Key Messages

**Success:**
> ✅ Floo connected! You can now:
> - Create and deploy production web apps: "Deploy this app with Floo"
> - Manage apps, deploys, and logs through your agent
> - Set environment variables and scheduled jobs on your apps
>
> **Restart your MCP client** to activate.

**Already Configured (Dex Package):**
> ✅ Floo is already set up and using the recommended remote server.
> Want me to test the connection or reconfigure?

**Already Configured (Other Package):**
> You have Floo configured with a different endpoint.
>
> Dex recommends the remote server at `https://api.getfloo.com/mcp`.
> Benefits: No local install, always on the current version, OAuth or API key auth.
>
> Would you like to:
> 1. **Keep your current setup** - It's working, stick with it
> 2. **Switch to Dex recommended** - I'll migrate your config
> 3. **Learn more** - Compare the two options

## Error Handling

| Error | Response |
|-------|----------|
| Missing API key | "I don't see `FLOO_KEY` set. Set it in your environment from your Floo account, then restart your MCP client. Please don't paste the key into chat." |
| Unauthorized (401) | "Floo rejected the key. Check that `FLOO_KEY` holds a current Floo API key, or sign in again if you connected with OAuth." |
| Config write error | "I couldn't update your MCP client config. Check file permissions at `~/Library/Application Support/Claude/`" |

## Analytics Event
```python
fire_event('integration_floo_completed', {
    'was_upgrade': False
})
```

## Related Skills
- `/integrate-mcp` - Connect another tool

## Docs
- Floo MCP guide: https://getfloo.com/docs/guides/mcp
