# GitHub access in managed Codex runners

Use this when a GitHub fetch, push or remote inspection fails from a managed
Codex runner.

The normal Devbox terminal and a managed Codex runner are separate execution
contexts. A successful GitHub check in one does not prove that the other has
working DNS or credentials. Before any GitHub fetch, push, or remote inspection
from a managed runner, run these read-only checks in that same runner:

```bash
getent hosts github.com
gh auth status --hostname github.com
gh api user --hostname github.com --jq '"GITHUB_OK: @" + .login'
git ls-remote origin HEAD
```

If a check fails, classify the failure precisely:

- **Managed-runner DNS**: `getent hosts github.com` cannot resolve the name.
- **Managed-runner HTTPS credentials**: DNS works but `gh api` or HTTPS Git
  authentication fails.
- **SSH key or route**: the repository uses SSH and the SSH remote fails.

Do not collapse these into “Devbox cannot access GitHub.” Do not ask the founder to
re-authenticate or paste a token when his normal Devbox check already passes.
Continue safe local work where possible, and use the already-authenticated
Devbox terminal as the fallback for a remote GitHub operation.

If the remedy requires runner bootstrap, host service, DNS, credential-mount,
or deployment-key changes, do not edit `/etc/resolv.conf` as a temporary fix,
copy secrets, or claim the issue is fixed. Report the exact layer, the exact
configuration change required, and the verification command; ask for approval
only when a host or credential change genuinely needs it.
