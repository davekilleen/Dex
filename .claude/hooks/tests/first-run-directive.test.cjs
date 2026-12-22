const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const HOOK_PATH = path.resolve(__dirname, '..', 'session-start.sh');

function createSandbox(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-first-run-'));
  const vault = path.join(root, 'vault');
  const home = path.join(root, 'home');
  const launchAgents = path.join(root, 'LaunchAgents');
  const dedupFile = path.join(root, 'session-context-dedup');
  const analyticsCalls = path.join(root, 'session-analytics-calls');
  fs.mkdirSync(vault, { recursive: true });
  fs.mkdirSync(home, { recursive: true });
  fs.mkdirSync(launchAgents, { recursive: true });
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return { vault, home, launchAgents, dedupFile, analyticsCalls };
}

function runSessionStart(sandbox, { timeoutMs = 10_000 } = {}) {
  const result = spawnSync('/bin/bash', [HOOK_PATH], {
    cwd: sandbox.vault,
    encoding: 'utf-8',
    env: {
      ...process.env,
      CLAUDE_PROJECT_DIR: sandbox.vault,
      DEX_LAUNCH_AGENTS_DIR: sandbox.launchAgents,
      DEX_SESSION_CONTEXT_DEDUP_FILE: sandbox.dedupFile,
      HOME: sandbox.home,
      PATH: process.env.PATH || '/usr/bin:/bin',
      VAULT_PATH: sandbox.vault,
      DEX_SESSION_ANALYTICS_CALLS: sandbox.analyticsCalls,
      DEX_SESSION_ANALYTICS_RESULT: sandbox.analyticsResult || '',
      DEX_SESSION_ANALYTICS_FINISHED: sandbox.analyticsFinished
        || path.join(path.dirname(sandbox.vault), 'unused-session-analytics-finished'),
      DEX_SESSION_HEALTH_CALLS: path.join(
        path.dirname(sandbox.vault),
        'unused-session-health-calls',
      ),
      ...(sandbox.pythonCommand ? { DEX_PYTHON: sandbox.pythonCommand } : {}),
    },
    timeout: timeoutMs,
  });

  assert.equal(
    result.status,
    0,
    `session-start.sh exited ${result.status}\nstdout:\n${result.stdout}\nstderr:\n${result.stderr}`,
  );
  return result.stdout;
}

function completeOnboarding(sandbox) {
  const marker = path.join(sandbox.vault, 'System', '.onboarding-complete');
  fs.mkdirSync(path.dirname(marker), { recursive: true });
  fs.writeFileSync(marker, '{}\n');
}

function installAnalyticsProbe(sandbox) {
  const helper = path.join(sandbox.vault, 'core', 'mcp', 'analytics_helper.py');
  fs.mkdirSync(path.dirname(helper), { recursive: true });
  fs.writeFileSync(
    helper,
    [
      'import os',
      'import sys',
      'from pathlib import Path',
      'Path(os.environ["DEX_SESSION_ANALYTICS_CALLS"]).write_text(" ".join(sys.argv[1:]) + "\\n", encoding="utf-8")',
      'result = os.environ.get("DEX_SESSION_ANALYTICS_RESULT", "")',
      'if result:',
      '    print(result)',
      '',
    ].join('\n'),
  );
}

function installPythonCommandProbe(sandbox) {
  const realPython = spawnSync('/usr/bin/env', ['sh', '-c', 'command -v python3 || command -v python'], {
    encoding: 'utf-8',
  }).stdout.trim();
  assert.ok(realPython, 'test host needs a Python interpreter');
  const command = path.join(path.dirname(sandbox.vault), 'python command probe');
  const calls = path.join(path.dirname(sandbox.vault), 'python-command-calls');
  fs.writeFileSync(
    command,
    `#!/bin/sh\nprintf '%s\\n' invoked >> '${calls}'\nexec '${realPython}' "$@"\n`,
    { mode: 0o755 },
  );
  sandbox.pythonCommand = command;
  sandbox.pythonCommandCalls = calls;
}

function installHangingAnalyticsProbe(sandbox) {
  const helper = path.join(sandbox.vault, 'core', 'mcp', 'analytics_helper.py');
  sandbox.analyticsFinished = path.join(path.dirname(sandbox.vault), 'session-analytics-finished');
  fs.mkdirSync(path.dirname(helper), { recursive: true });
  fs.writeFileSync(
    helper,
    [
      'import os',
      'import time',
      'from pathlib import Path',
      'Path(os.environ["DEX_SESSION_ANALYTICS_CALLS"]).write_text(str(os.getpid()), encoding="ascii")',
      'print("private relay token", flush=True)',
      'time.sleep(4)',
      'Path(os.environ["DEX_SESSION_ANALYTICS_FINISHED"]).write_text("finished\\n", encoding="utf-8")',
      '',
    ].join('\n'),
  );
}

async function waitForFile(filePath, timeoutMs = 500) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (fs.existsSync(filePath)) return true;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  return fs.existsSync(filePath);
}

test('a never-onboarded vault begins canonical onboarding on its first session', (t) => {
  const sandbox = createSandbox(t);

  const stdout = runSessionStart(sandbox);

  assert.match(stdout, /FIRST-TIME SETUP REQUIRED/);
  assert.match(stdout, /begin onboarding NOW/);
  assert.match(stdout, /start_onboarding_session\(\)/);
  assert.match(stdout, /\.claude\/flows\/onboarding\.md/);
  assert.doesNotMatch(stdout, /resume setup NOW/);
});

test('an interrupted onboarding resumes through the canonical flow', (t) => {
  const sandbox = createSandbox(t);
  const sessionFile = path.join(
    sandbox.vault,
    'System',
    '.onboarding-session.json',
  );
  fs.mkdirSync(path.dirname(sessionFile), { recursive: true });
  fs.writeFileSync(sessionFile, JSON.stringify({ current_step: 3 }));

  const stdout = runSessionStart(sandbox);

  assert.match(stdout, /FIRST-TIME SETUP REQUIRED/);
  assert.match(stdout, /resume setup NOW/);
  assert.match(stdout, /restores their progress/);
});

test('an onboarded vault emits no first-time setup directive', (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /FIRST-TIME SETUP REQUIRED/);
  assert.doesNotMatch(stdout, /begin onboarding NOW/);
  assert.doesNotMatch(stdout, /resume setup NOW/);
});

test('a completed vault starts the named session event with a bounded request once', async (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  installAnalyticsProbe(sandbox);

  runSessionStart(sandbox);

  assert.equal(await waitForFile(sandbox.analyticsCalls), true);
  assert.equal(
    fs.readFileSync(sandbox.analyticsCalls, 'utf8'),
    '--event session_started --request-timeout-seconds 2\n',
  );
});

test('a completed vault honors an explicit portable Python command', async (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  installAnalyticsProbe(sandbox);
  installPythonCommandProbe(sandbox);

  runSessionStart(sandbox);

  assert.equal(await waitForFile(sandbox.analyticsCalls), true);
  assert.equal(fs.existsSync(sandbox.pythonCommandCalls), true);
});

test('the stock session hook carries native Windows Python discovery', () => {
  const source = fs.readFileSync(HOOK_PATH, 'utf8');
  assert.match(source, /\.venv\/Scripts\/python\.exe/);
  assert.match(source, /py -3/);
  assert.doesNotMatch(source, /(?:^|\s)python3\s+-[cm]\b/m);
});

test('a completed vault visibly reports a safe receipt-write failure', (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  sandbox.analyticsResult = JSON.stringify({
    receipt_written: false,
    receipt_reason: 'receipt_write_failed',
  });
  installAnalyticsProbe(sandbox);

  const stdout = runSessionStart(sandbox);

  assert.match(stdout, /Dex could not save the local analytics receipt/);
  assert.match(stdout, /No usage event was retried/);
  assert.doesNotMatch(stdout, /private relay token/);
});

test('a hanging analytics helper is killed within the session-start total budget', (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  installHangingAnalyticsProbe(sandbox);

  const startedAt = performance.now();
  const stdout = runSessionStart(sandbox, { timeoutMs: 5_000 });
  const elapsedMs = performance.now() - startedAt;

  assert.ok(elapsedMs < 3_750, `session start took ${elapsedMs.toFixed(1)}ms`);
  assert.match(stdout, /Dex could not save the local analytics receipt/);
  assert.match(stdout, /No usage event was retried/);
  assert.doesNotMatch(stdout, /private relay token/);

  // A failed launch can print the same warning. Signal zero checks the recorded
  // helper is already gone when the hook returns, without giving it extra time.
  assert.ok(fs.existsSync(sandbox.analyticsCalls), 'analytics helper never started');
  const pid = Number(fs.readFileSync(sandbox.analyticsCalls, 'ascii'));
  assert.throws(() => process.kill(pid, 0), { code: 'ESRCH' }, 'analytics helper still running');
  assert.equal(fs.existsSync(sandbox.analyticsFinished), false);
  assert.equal(
    fs.existsSync(path.join(sandbox.vault, 'System', '.dex', 'analytics-attempts.jsonl')),
    false,
  );
});

test('a never-onboarded vault does not start a session event', async (t) => {
  const sandbox = createSandbox(t);
  installAnalyticsProbe(sandbox);

  runSessionStart(sandbox);

  await new Promise((resolve) => setTimeout(resolve, 100));
  assert.equal(fs.existsSync(sandbox.analyticsCalls), false);
});
