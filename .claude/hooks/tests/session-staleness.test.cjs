const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const crypto = require('node:crypto');
const os = require('node:os');
const path = require('node:path');

const HOOK_PATH = path.resolve(__dirname, '..', 'session-start.sh');
const MEETING_INTEL_PLIST = 'com.dex.meeting-intel.plist';
const MEETING_INTEL_STATE = 'System/.dex/processed-meetings.json';
const LEGACY_MEETING_INTEL_STATE = '.scripts/meeting-intel/processed-meetings.json';
const VAULT_BACKUP_PLIST = 'com.dex.vault-backup.plist';
const VAULT_BACKUP_STAMP = 'System/.dex/backup-last-run.json';
const HOOK_AND_BACKGROUND_TIMEOUT_MS = 10_000;

function createSandbox(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-session-staleness-'));
  const vault = path.join(root, 'vault');
  const home = path.join(root, 'home');
  const launchAgents = path.join(root, 'LaunchAgents');
  const dedupFile = path.join(root, 'session-context-dedup');
  fs.mkdirSync(vault, { recursive: true });
  fs.mkdirSync(home, { recursive: true });
  fs.mkdirSync(launchAgents, { recursive: true });
  t.after(() => {
    fs.rmSync(root, { recursive: true, force: true });
  });
  return { vault, home, launchAgents, dedupFile };
}

function installMeetingIntel(sandbox) {
  fs.writeFileSync(path.join(sandbox.launchAgents, MEETING_INTEL_PLIST), '<plist/>\n');
}

function installVaultBackup(sandbox) {
  fs.writeFileSync(path.join(sandbox.launchAgents, VAULT_BACKUP_PLIST), '<plist/>\n');
}

function writeBackupStamp(sandbox, { lastSuccess, ok = true, timestamp } = {}) {
  const stampPath = path.join(sandbox.vault, VAULT_BACKUP_STAMP);
  fs.mkdirSync(path.dirname(stampPath), { recursive: true });
  const payload = {
    ok,
    timestamp: (timestamp || lastSuccess || new Date()).toISOString(),
  };
  if (lastSuccess) {
    payload.last_success = lastSuccess.toISOString();
  }
  fs.writeFileSync(stampPath, `${JSON.stringify(payload)}\n`);
  return stampPath;
}

function writeMeetingIntelState(sandbox, lastSync) {
  const statePath = path.join(sandbox.vault, MEETING_INTEL_STATE);
  fs.mkdirSync(path.dirname(statePath), { recursive: true });
  const state = lastSync === undefined
    ? { processedIds: [] }
    : { processedIds: [], lastSync: lastSync.toISOString() };
  fs.writeFileSync(statePath, `${JSON.stringify(state)}\n`);
  return statePath;
}

function completeOnboarding(sandbox) {
  const marker = path.join(sandbox.vault, 'System', '.onboarding-complete');
  fs.mkdirSync(path.dirname(marker), { recursive: true });
  fs.writeFileSync(marker, '{}\n');
}

function installSessionHealthStub(sandbox, exitStatus = 0) {
  const script = path.join(sandbox.vault, 'core', 'utils', 'session_health.py');
  fs.mkdirSync(path.dirname(script), { recursive: true });
  fs.writeFileSync(
    script,
    [
      'import os',
      'from pathlib import Path',
      'Path(os.environ["DEX_SESSION_HEALTH_CALLS"]).write_text("called\\n", encoding="utf-8")',
      `raise SystemExit(${exitStatus})`,
      '',
    ].join('\n'),
  );
  return path.join(path.dirname(sandbox.vault), 'session-health-calls');
}

function installSlowSearchIndexTool(sandbox) {
  // Stands in for the search index tool the hook finds on some computers. Like
  // the real one it is started in the background, outlasts the rest of the
  // hook, and writes under HOME as its last step.
  const tool = path.join(path.dirname(sandbox.vault), 'search-index-tool');
  fs.writeFileSync(
    tool,
    ['#!/bin/bash', 'sleep 1', 'echo finished > "$HOME/search-index-refresh"', ''].join('\n'),
    { mode: 0o755 },
  );
  sandbox.searchIndexTool = tool;
  return path.join(sandbox.home, 'search-index-refresh');
}

function installStaleJobHelper(sandbox) {
  // The hook delegates stale-job detection to the real shared module so the
  // hook and Doctor cannot diverge; install it into the sandbox vault the
  // same way a real install ships it.
  const repoRoot = path.resolve(__dirname, '..', '..', '..');
  for (const relative of [
    path.join('core', '__init__.py'),
    path.join('core', 'utils', '__init__.py'),
    path.join('core', 'utils', 'launch_agents.py'),
    path.join('core', 'utils', 'automation_ownership.py'),
    path.join('core', 'portable_contract.py'),
    path.join('core', 'path_safety.py'),
  ]) {
    const target = path.join(sandbox.vault, relative);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.copyFileSync(path.join(repoRoot, relative), target);
  }
}

function installSoloClaim(sandbox, label, plistContent) {
  installStaleJobHelper(sandbox);
  sandbox.launchAgents = path.join(sandbox.home, 'Library', 'LaunchAgents');
  fs.mkdirSync(sandbox.launchAgents, { recursive: true });
  const plistName = `${label}.plist`;
  const plist = path.join(sandbox.launchAgents, plistName);
  fs.writeFileSync(plist, plistContent);
  const digest = crypto.createHash('sha256').update(fs.readFileSync(plist)).digest('hex');
  const sidecar = path.join(sandbox.vault, 'System', '.dex', 'automation-ownership.json');
  fs.mkdirSync(path.dirname(sidecar), { recursive: true });
  fs.writeFileSync(
    sidecar,
    `{"claims":[{"automation_id":"${label}","owner_id":"dex-solo","plist_relative_path":"Library/LaunchAgents/${plistName}","plist_sha256":"${digest}"}],"schema_version":1}\n`,
  );
  return plist;
}

function installMovedVaultConflict(sandbox, plistName, oldVaultName = 'old-vault') {
  installStaleJobHelper(sandbox);
  const oldVault = path.join(path.dirname(sandbox.vault), oldVaultName);
  const breadcrumb = path.join(sandbox.home, '.config', 'dex', 'vault-path');
  const launchAgents = path.join(sandbox.home, 'Library', 'LaunchAgents');
  const plist = path.join(launchAgents, plistName);
  fs.mkdirSync(path.dirname(breadcrumb), { recursive: true });
  fs.mkdirSync(launchAgents, { recursive: true });
  fs.writeFileSync(breadcrumb, `${oldVault}\n`);
  fs.writeFileSync(
    plist,
    `<plist><string>${oldVault}/.scripts/dex-launcher.sh</string></plist>\n`,
  );
  return { oldVault, breadcrumb, plist, plistBytes: fs.readFileSync(plist) };
}

function writeSmokeResult(sandbox, broken) {
  const resultPath = path.join(sandbox.vault, 'System', '.smoke-last-run.json');
  fs.mkdirSync(path.dirname(resultPath), { recursive: true });
  fs.writeFileSync(
    resultPath,
    JSON.stringify({
      schema_version: 1,
      generated_at: '2026-07-12T03:15:00+00:00',
      journeys: [
        {
          id: 'task_lifecycle',
          verdict: broken ? 'BROKEN' : 'OK',
          detail: broken ? 'task creation failed after the config changed' : 'task lifecycle passed',
          duration_ms: 10,
        },
      ],
      summary: { ok: broken ? 0 : 1, off: 0, broken: broken ? 1 : 0, unknown: 0 },
    }),
  );
}

function runSessionStart(sandbox) {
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
      DEX_SESSION_HEALTH_CALLS: sandbox.sessionHealthCalls
        || path.join(path.dirname(sandbox.vault), 'unused-session-health-calls'),
      ...(sandbox.searchIndexTool ? { QMD_BIN: sandbox.searchIndexTool } : {}),
    },
    // The hook leaves work running after it exits, such as the search index
    // refresh, which keeps writing under HOME. Everything the hook starts
    // inherits the fourth descriptor, and spawnSync returns only once every
    // holder has closed it, so the sandbox is never removed under a writer.
    stdio: ['pipe', 'pipe', 'pipe', 'pipe'],
    timeout: HOOK_AND_BACKGROUND_TIMEOUT_MS,
  });

  assert.equal(
    result.error,
    undefined,
    `session-start.sh and the work it left running did not end cleanly (time limit ${HOOK_AND_BACKGROUND_TIMEOUT_MS} ms): ${result.error}`,
  );
  assert.equal(
    result.status,
    0,
    `session-start.sh exited ${result.status}\nstdout:\n${result.stdout}\nstderr:\n${result.stderr}`,
  );
  assert.equal(result.stderr, '', `session-start.sh wrote to stderr:\n${result.stderr}`);
  assert.ok(fs.existsSync(sandbox.dedupFile), 'session-start.sh must use the sandbox dedup file');
  return result.stdout;
}

test('session start still sees a stale receipt left on the old shipped path', (t) => {
  const sandbox = createSandbox(t);
  installMeetingIntel(sandbox);
  const legacyPath = path.join(sandbox.vault, LEGACY_MEETING_INTEL_STATE);
  fs.mkdirSync(path.dirname(legacyPath), { recursive: true });
  fs.writeFileSync(
    legacyPath,
    `${JSON.stringify({
      processedIds: [],
      lastSync: new Date(Date.now() - 3 * 24 * 60 * 60 * 1000).toISOString(),
    })}\n`,
  );

  const stdout = runSessionStart(sandbox);
  const runtimePath = path.join(sandbox.vault, MEETING_INTEL_STATE);

  assert.match(
    stdout,
    /⏰ Meeting sync last completed successfully 3 days ago \(expected every 2 days\) — run \/dex-doctor to investigate\./,
  );
  assert.equal(fs.existsSync(runtimePath), true);
});

test('session start warns when an installed meeting sync last succeeded 3 days ago', (t) => {
  const sandbox = createSandbox(t);
  installMeetingIntel(sandbox);
  writeMeetingIntelState(sandbox, new Date(Date.now() - 3 * 24 * 60 * 60 * 1000));

  const stdout = runSessionStart(sandbox);

  assert.match(
    stdout,
    /⏰ Meeting sync last completed successfully 3 days ago \(expected every 2 days\) — run \/dex-doctor to investigate\./,
  );
});

test('session start stays silent for a recently succeeded meeting sync', (t) => {
  const sandbox = createSandbox(t);
  installMeetingIntel(sandbox);
  writeMeetingIntelState(sandbox, new Date());

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /⏰ Meeting sync/);
});

test('session start ignores stale sync state for launch agents that are not installed', (t) => {
  const sandbox = createSandbox(t);
  writeMeetingIntelState(sandbox, new Date(Date.now() - 3 * 24 * 60 * 60 * 1000));

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /⏰ Meeting sync/);
});

test('session start warns when an installed meeting sync has never run', (t) => {
  const sandbox = createSandbox(t);
  installMeetingIntel(sandbox);

  const stdout = runSessionStart(sandbox);

  assert.match(
    stdout,
    /⏰ Meeting sync is installed but has never run — run \/dex-doctor to investigate\./,
  );
});

test('session start suppresses Core freshness warnings for a valid Dex Solo claim', (t) => {
  const sandbox = createSandbox(t);
  installSoloClaim(
    sandbox,
    'com.dex.meeting-intel',
    `<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict><key>Label</key><string>com.dex.meeting-intel</string></dict></plist>\n`,
  );

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /⏰ Meeting sync/);
});

test('session start warns when an installed vault backup last succeeded 3 days ago', (t) => {
  const sandbox = createSandbox(t);
  installVaultBackup(sandbox);
  writeBackupStamp(sandbox, {
    ok: false,
    timestamp: new Date(),
    lastSuccess: new Date(Date.now() - 3 * 24 * 60 * 60 * 1000),
  });

  const stdout = runSessionStart(sandbox);

  assert.match(
    stdout,
    /⏰ Vault backup last completed successfully 3 days ago \(expected every 2 days\) — run \/dex-doctor to investigate\./,
  );
});

test('session start stays silent for a recently succeeded vault backup', (t) => {
  const sandbox = createSandbox(t);
  installVaultBackup(sandbox);
  writeBackupStamp(sandbox, { lastSuccess: new Date() });

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /⏰ Vault backup/);
});

test('session start stays silent for a legacy successful backup stamp without last_success', (t) => {
  const sandbox = createSandbox(t);
  installVaultBackup(sandbox);
  writeBackupStamp(sandbox, { ok: true, timestamp: new Date() });

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /⏰ Vault backup/);
});

test('session start reads a spaced legacy ok:true backup stamp the way macOS writes JSON', (t) => {
  const sandbox = createSandbox(t);
  installVaultBackup(sandbox);
  const stampPath = path.join(sandbox.vault, VAULT_BACKUP_STAMP);
  fs.mkdirSync(path.dirname(stampPath), { recursive: true });
  fs.writeFileSync(
    stampPath,
    `{\n  "ok": true,\n  "timestamp": "${new Date().toISOString()}"\n}\n`,
  );

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /⏰ Vault backup/);
});

test('session start warns when a legacy backup stamp recorded a failed run and no success', (t) => {
  const sandbox = createSandbox(t);
  installVaultBackup(sandbox);
  writeBackupStamp(sandbox, { ok: false, timestamp: new Date() });

  const stdout = runSessionStart(sandbox);

  assert.match(
    stdout,
    /⏰ Vault backup is installed but has never completed a successful run — run \/dex-doctor to investigate\./,
  );
});

test('session start ignores a stale vault backup stamp when the job is not installed', (t) => {
  const sandbox = createSandbox(t);
  writeBackupStamp(sandbox, {
    lastSuccess: new Date(Date.now() - 3 * 24 * 60 * 60 * 1000),
  });

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /⏰ Vault backup/);
});

test('session start warns when meeting sync keeps running but has never succeeded', (t) => {
  const sandbox = createSandbox(t);
  installMeetingIntel(sandbox);
  writeMeetingIntelState(sandbox, undefined);

  const stdout = runSessionStart(sandbox);

  assert.match(
    stdout,
    /⏰ Meeting sync is installed but has never completed a successful run — run \/dex-doctor to investigate\./,
  );
});

test('overnight smoke block is silent when the result file is missing', (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /Overnight check found a problem/);
});

test('overnight smoke block is silent for a healthy result', (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  writeSmokeResult(sandbox, false);

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /Overnight check found a problem/);
});

test('overnight smoke block emits broken journey details', (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  writeSmokeResult(sandbox, true);

  const stdout = runSessionStart(sandbox);

  assert.match(stdout, /--- 🚨 Overnight check found a problem ---/);
  assert.match(stdout, /task_lifecycle — task creation failed after the config changed/);
  assert.match(stdout, /Run \/dex-doctor for diagnosis and the fix\./);
});

test('session start runs the daily self-check fallback after onboarding', (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  sandbox.sessionHealthCalls = installSessionHealthStub(sandbox);

  const stdout = runSessionStart(sandbox);

  assert.ok(fs.existsSync(sandbox.sessionHealthCalls));
  assert.doesNotMatch(stdout, /daily self-check could not finish/);
});

test('session start says an unfinished daily self-check will retry', (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  sandbox.sessionHealthCalls = installSessionHealthStub(sandbox, 2);

  const stdout = runSessionStart(sandbox);

  assert.ok(fs.existsSync(sandbox.sessionHealthCalls));
  assert.match(
    stdout,
    /Dex's daily self-check could not finish — it will try again next session\./,
  );
});

for (const plistName of [
  'com.dex.meeting-intel.plist',
  'com.claudesidian.learning.plist',
  // User-installed jobs under any label are this vault's too — the doctor
  // claims them by stored-path evidence, so the hook must warn about them.
  'com.alice.dex.context-sync.plist',
  'com.mycompany.sync.plist',
]) {
  test(`session start reports but never changes moved-vault conflict in ${plistName}`, (t) => {
    const sandbox = createSandbox(t);
    completeOnboarding(sandbox);
    const conflict = installMovedVaultConflict(sandbox, plistName);

    const stdout = runSessionStart(sandbox);

    assert.match(
      stdout,
      /Dex found a background job that still points to this vault's old location — run \/dex-doctor to fix this safely\./,
    );
    assert.deepEqual(fs.readFileSync(conflict.plist), conflict.plistBytes);
    assert.equal(fs.readFileSync(conflict.breadcrumb, 'utf8'), `${conflict.oldVault}\n`);
  });
}

test('session start stays silent when no plist points to the stored former vault', (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  const conflict = installMovedVaultConflict(sandbox, 'com.dex.meeting-intel.plist');
  fs.writeFileSync(conflict.plist, '<plist><string>/another/vault</string></plist>\n');

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /still points to this vault's old location/);
  assert.equal(fs.readFileSync(conflict.breadcrumb, 'utf8'), `${conflict.oldVault}\n`);
});

test('session start suppresses moved-vault warnings for a valid Dex Solo claim', (t) => {
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  const oldVault = path.join(path.dirname(sandbox.vault), 'old-vault');
  const breadcrumb = path.join(sandbox.home, '.config', 'dex', 'vault-path');
  fs.mkdirSync(path.dirname(breadcrumb), { recursive: true });
  fs.writeFileSync(breadcrumb, `${oldVault}\n`);
  installSoloClaim(
    sandbox,
    'com.dex.meeting-intel',
    `<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>Label</key><string>com.dex.meeting-intel</string>
<key>ProgramArguments</key><array><string>/bin/bash</string><string>${oldVault}/run.sh</string></array>
</dict></plist>\n`,
  );

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /still points to this vault's old location/);
});

test('session start stays silent when a plist references a sibling of the former vault', (t) => {
  // A former root of /x/old-vault must not match /x/old-vault-other: the
  // doctor's stored-path ownership rule requires a path boundary, and the
  // hook must never warn about something the doctor will not act on.
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  const conflict = installMovedVaultConflict(sandbox, 'com.dex.meeting-intel.plist');
  fs.writeFileSync(
    conflict.plist,
    `<plist><string>${conflict.oldVault}-other/.scripts/run.sh</string></plist>\n`,
  );

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /still points to this vault's old location/);
});

test('session start ignores a degenerate breadcrumb root that Doctor also rejects', (t) => {
  // A corrupted breadcrumb of "/tmp" would substring-match countless
  // third-party plists. Doctor rejects such roots; the hook must too, or it
  // warns every session about something Doctor reports as healthy.
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  const conflict = installMovedVaultConflict(sandbox, 'com.dex.meeting-intel.plist');
  fs.writeFileSync(conflict.breadcrumb, '/tmp\n');
  fs.writeFileSync(
    conflict.plist,
    '<plist><string>/tmp/some-other-tool.log</string></plist>\n',
  );

  const stdout = runSessionStart(sandbox);

  assert.doesNotMatch(stdout, /still points to this vault's old location/);
});

test('session start warns for a former vault path containing spaces', (t) => {
  // The old bash implementation mangled interior spaces out of the
  // breadcrumb before grepping; the shared helper must not.
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  const conflict = installMovedVaultConflict(
    sandbox,
    'com.dex.meeting-intel.plist',
    'My Old Vault',
  );

  const stdout = runSessionStart(sandbox);

  assert.match(
    stdout,
    /Dex found a background job that still points to this vault's old location — run \/dex-doctor to fix this safely\./,
  );
});

test('session start warns when the old path hides inside a shell command string', (t) => {
  // /bin/bash -c "cd <old>; exec ..." is how real jobs embed the vault path;
  // ";" must count as a path boundary.
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  const conflict = installMovedVaultConflict(sandbox, 'com.alice.dex.context-sync.plist');
  fs.writeFileSync(
    conflict.plist,
    `<plist><string>cd ${conflict.oldVault}; exec ./run-sync.sh</string></plist>\n`,
  );

  const stdout = runSessionStart(sandbox);

  assert.match(stdout, /still points to this vault's old location/);
});

test('running the hook returns only after work it left in the background has ended', (t) => {
  // Bug this guards: these tests failed at random with ENOTEMPTY on computers
  // that have the search index tool installed, because the hook's background
  // refresh was still writing under HOME while the sandbox was being removed.
  const sandbox = createSandbox(t);
  completeOnboarding(sandbox);
  const refreshFinished = installSlowSearchIndexTool(sandbox);

  runSessionStart(sandbox);

  assert.equal(
    fs.existsSync(refreshFinished),
    true,
    'the background search index refresh was still running when the hook run returned',
  );
});
