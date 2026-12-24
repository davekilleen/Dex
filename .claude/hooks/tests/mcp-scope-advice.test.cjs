const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const path = require('node:path');

const HOOK = path.resolve(__dirname, '../ensure-mcp-user-scope.cjs');

function run(command) {
  const result = spawnSync(process.execPath, [HOOK], {
    encoding: 'utf8',
    timeout: 5000,
    input: JSON.stringify({ tool_name: 'Bash', tool_input: { command } }),
  });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout ? JSON.parse(result.stdout).hookSpecificOutput : null;
}

// Intent: the ask that Dex give one answer on where a personal tool is
// registered. /integrate-mcp registers it in the Dex folder's .mcp.json, which
// is Claude Code's project scope.
test('an addition without a scope is sent to the Dex folder first, by a command the hook lets through', () => {
  const stopped = run('claude mcp add notion -- npx -y notion-mcp');
  assert.equal(stopped.permissionDecision, 'ask');

  const advised = stopped.permissionDecisionReason.match(/claude mcp add .*/g);
  assert.match(advised[0], /--scope project /);
  assert.equal(run(advised[0]), null);
});
