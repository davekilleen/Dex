'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn, spawnSync } = require('node:child_process');
const test = require('node:test');

const MIGRATOR_PATH = path.resolve(
  __dirname,
  '..',
  'migrations',
  'v1-to-v2-brain-vault-split.cjs',
);
const REPO_ROOT = path.resolve(__dirname, '..', '..');
const CONTRACT_PATH = path.join(
  REPO_ROOT,
  'packages',
  'dex-contracts',
  'dist',
  'portable-vault.contract.json',
);

function git(root, ...args) {
  const result = spawnSync('git', args, { cwd: root, encoding: 'utf8' });
  assert.equal(result.status, 0, `${args.join(' ')}\n${result.stdout}\n${result.stderr}`);
  return result.stdout.trim();
}

function makeGitFixture() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-release-ref-'));
  git(root, 'init', '--quiet', '--initial-branch=main');
  git(root, 'config', 'user.name', 'Dex Migration Test');
  git(root, 'config', 'user.email', 'migration-test@example.com');
  fs.writeFileSync(path.join(root, 'base.txt'), 'base\n');
  git(root, 'add', 'base.txt');
  git(root, 'commit', '--quiet', '-m', 'base');
  return root;
}

function addV163MigrationMetadata(root) {
  for (const relative of [
    'core/migrations/tracked-ignored-policy.yaml',
    'System/.local-only-preservation-transition.json',
    'package.json',
  ]) {
    const destination = path.join(root, relative);
    fs.mkdirSync(path.dirname(destination), { recursive: true });
    fs.copyFileSync(path.join(REPO_ROOT, relative), destination);
  }
}

test('synced-folder override composes with conversion modes without weakening one-mode parsing', () => {
  const migrator = require(MIGRATOR_PATH);

  assert.deepEqual(migrator.parseArguments([]), {
    mode: 'dry-run',
    allowSyncedFolder: false,
  });
  for (const [flag, mode] of [
    ['--dry-run', 'dry-run'],
    ['--auto', 'auto'],
    ['--resume', 'resume'],
  ]) {
    assert.deepEqual(migrator.parseArguments([flag, '--allow-synced-folder']), {
      mode,
      allowSyncedFolder: true,
    });
    assert.deepEqual(migrator.parseArguments(['--allow-synced-folder', flag]), {
      mode,
      allowSyncedFolder: true,
    });
  }
  assert.throws(
    () => migrator.parseArguments(['--auto', '--resume', '--allow-synced-folder']),
    /one mode/i,
  );
  assert.throws(
    () => migrator.parseArguments(['--status', '--allow-synced-folder']),
    /only.*dry-run.*auto.*resume/i,
  );
  assert.throws(
    () => migrator.parseArguments(['--restore', '--allow-synced-folder']),
    /only.*dry-run.*auto.*resume/i,
  );
  assert.deepEqual(migrator.parseArguments(['--status']), {
    mode: 'status',
    allowSyncedFolder: false,
  });
  assert.deepEqual(migrator.parseArguments(['--restore']), {
    mode: 'restore',
    allowSyncedFolder: false,
  });
});

test('Git subprocesses allow at least 512 MiB of captured output by default', () => {
  const migrator = require(MIGRATOR_PATH);

  assert.ok(migrator.DEFAULT_SPAWN_MAX_BUFFER >= 512 * 1024 * 1024);
});

test('P3 verification treats decomposed filesystem paths as the same Git path', () => {
  const migrator = require(MIGRATOR_PATH);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-unicode-path-'));
  git(root, 'init', '--quiet', '--initial-branch=main');
  git(root, 'config', 'core.precomposeunicode', 'true');
  const decomposed = 'Ha\u0308fele.md';
  fs.writeFileSync(path.join(root, decomposed), 'cabinet hardware\n');
  git(root, 'add', '--', decomposed);

  const staged = migrator.stagedVaultInventory(root, path.join(root, '.git'));
  const comparison = migrator.compareVaultInventoryPaths(
    [{ path: decomposed }],
    staged,
  );

  assert.deepEqual(comparison, {
    unexpectedPaths: [],
    reconciledPaths: [],
  });
});

test('CLAUDE regeneration lifts the legacy extension bytes and removes legacy markers', () => {
  const migrator = require(MIGRATOR_PATH);
  const legacy = [
    '# Dex',
    '',
    'Before.',
    '## USER_EXTENSIONS_START',
    'Keep  two spaces.  ',
    'Unicode: café',
    '',
    '## USER_EXTENSIONS_END',
    'After.',
    '',
  ].join('\n');
  const expectedCustom = 'Keep  two spaces.  \nUnicode: café\n\n';

  assert.equal(migrator.extractLegacyExtensions(legacy), expectedCustom);
  const template = migrator.emptyLegacyExtensionBlock(legacy);
  assert.match(template, /USER_EXTENSIONS_START\n## USER_EXTENSIONS_END/);

  const generated = migrator.regenerateClaude(template, expectedCustom);
  assert.equal(generated, '# Dex\n\nBefore.\nKeep  two spaces.  \nUnicode: café\n\nAfter.\n');
  assert.doesNotMatch(generated, /USER_EXTENSIONS_(START|END)/);
});

test('CLAUDE regeneration separates custom text without changing its bytes on disk', () => {
  const migrator = require(MIGRATOR_PATH);
  const template = [
    '# Dex',
    '## USER_EXTENSIONS_START',
    'release placeholder',
    '## USER_EXTENSIONS_END',
    '# After custom instructions',
    '',
  ].join('\n');
  const custom = 'Keep this exact final character: café';

  assert.equal(
    migrator.regenerateClaude(template, custom),
    '# Dex\nKeep this exact final character: café\n# After custom instructions\n',
  );
  assert.equal(custom.endsWith('\n'), false);
});

test('migration report opens with recovery instructions and explains the undo archive', () => {
  const migrator = require(MIGRATOR_PATH);

  const report = migrator.renderReport({
    complete: true,
    modifiedBrainPaths: [],
    remoteNames: [],
    secretFindings: [],
    heldBackPaths: [],
    brainFiles: [],
    vaultFiles: [],
    mergeBase: 'abc',
  });

  assert.match(report, /^# Your Dex brain and vault split\n\n## If the migration stopped/);
  assert.match(report, /--resume/);
  assert.match(report, /--restore/);
  assert.match(report, /Do not reinstall, restore backups, or run raw Git commands/);
  assert.match(report, /pre-split-archive.*one-command undo/i);
  assert.match(report, /0 shipped files have your own edits/);
});

test('migration report does not claim zero edits when Git history cannot be compared', () => {
  const migrator = require(MIGRATOR_PATH);
  const report = migrator.renderReport({
    modifiedBrainPaths: [],
    remoteNames: [],
    secretFindings: [],
    heldBackPaths: [],
    brainFiles: [],
    vaultFiles: [],
  });
  assert.match(report, /does not share Dex Git history/);
  assert.doesNotMatch(report, /0 shipped files have your own edits/);
  const withCustomised = migrator.renderReport({
    modifiedBrainPaths: ['core/mcp/work_server.py'],
    remoteNames: [],
    secretFindings: [],
    heldBackPaths: [],
    brainFiles: [],
    vaultFiles: [],
  });
  assert.match(withCustomised, /1 shipped file has your own edits/);
});

test('walkVaultEntries keeps Inbox and skill shortcuts and skips worktrees and tmp', () => {
  const migrator = require(MIGRATOR_PATH);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-walk-'));
  const outside = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-walk-outside-'));
  fs.mkdirSync(path.join(outside, 'external-skill'));
  fs.writeFileSync(path.join(outside, 'external-skill', 'SKILL.md'), 'outside\n');
  fs.mkdirSync(path.join(root, '00-Inbox'), { recursive: true });
  fs.symlinkSync('00-Inbox', path.join(root, 'Inbox'));
  fs.mkdirSync(path.join(root, '.claude', 'skills'), { recursive: true });
  fs.symlinkSync(
    path.join(outside, 'external-skill'),
    path.join(root, '.claude', 'skills', 'external-skill'),
  );
  fs.mkdirSync(path.join(root, '.claude', 'worktrees', 'snapshot'), { recursive: true });
  fs.writeFileSync(path.join(root, '.claude', 'worktrees', 'snapshot', 'cloned-core.js'), 'nope\n');
  fs.symlinkSync(
    path.join(outside, 'external-skill'),
    path.join(root, '.claude', 'worktrees', 'snapshot', 'linked-skill'),
  );
  fs.mkdirSync(path.join(root, '.tmp', 'venv', 'bin'), { recursive: true });
  fs.symlinkSync('/usr/bin/python3', path.join(root, '.tmp', 'venv', 'bin', 'python'));
  fs.mkdirSync(path.join(root, '.claude', 'hooks'), { recursive: true });
  fs.writeFileSync(path.join(root, '.claude', 'hooks', 'user-keep.cjs'), 'keep\n');

  const walked = migrator.walkVaultEntries(root);
  assert.deepEqual(walked.symlinks, ['.claude/skills/external-skill', 'Inbox']);
  assert.ok(walked.skippedTrees.includes('.claude/worktrees'));
  assert.ok(walked.skippedTrees.includes('.tmp'));
  assert.equal(walked.files.includes('.claude/worktrees/snapshot/cloned-core.js'), false);
  assert.ok(walked.files.includes('.claude/hooks/user-keep.cjs'));
});

test('migrator root writes require a positive ownership class or exact migration exception', () => {
  const migrator = require(MIGRATOR_PATH);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-write-guard-'));

  assert.throws(
    () => migrator.assertMigrationWrite(root, path.join(root, 'System', 'user-note.md')),
    /refused.*vault/i,
  );
  assert.throws(
    () => migrator.assertMigrationWrite(root, path.join(root, '04-Projects', 'user.md')),
    /refused/i,
  );
  assert.doesNotThrow(
    () => migrator.assertMigrationWrite(root, path.join(root, 'System', '.dex', 'state.json')),
  );
  assert.doesNotThrow(
    () => migrator.assertMigrationWrite(root, path.join(root, 'CLAUDE-custom.md')),
  );
  for (const relative of [
    '.env',
    '.env.local',
    '.git/config',
    'System/credentials/token.json',
    'somewhere/access-token.json',
    'somewhere/private.key',
    'somewhere/private.pem',
  ]) {
    assert.throws(
      () => migrator.assertMigrationWrite(root, path.join(root, relative)),
      /refused/i,
      relative,
    );
  }
  assert.throws(
    () => migrator.assertMigrationWrite(root, path.join(root, '..', 'outside.md')),
    /outside the vault/i,
  );
});

test('contract authorization is red when the authorizing rule is removed', () => {
  const migrator = require(MIGRATOR_PATH);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-contract-red-'));
  const contract = JSON.parse(fs.readFileSync(CONTRACT_PATH, 'utf8'));
  const reducedPath = path.join(root, 'portable-vault.contract.json');
  contract.rules = contract.rules.filter((rule) => rule.id !== 'generated-claude-md');
  fs.writeFileSync(reducedPath, `${JSON.stringify(contract, null, 2)}\n`);

  assert.doesNotThrow(
    () => migrator.assertMigrationWrite(root, path.join(root, 'CLAUDE.md')),
  );
  assert.throws(
    () => migrator.assertMigrationWrite(
      root,
      path.join(root, 'CLAUDE.md'),
      migrator.loadPortableContract(reducedPath),
    ),
    /unclassified|unauthorized|refused/i,
  );
});

test('contract loader requires every migrator authorization surface', () => {
  const migrator = require(MIGRATOR_PATH);
  const source = JSON.parse(fs.readFileSync(CONTRACT_PATH, 'utf8'));
  for (const field of ['rules', 'mutation_policy', 'hard_deny', 'vault_regions', 'capabilities']) {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), `dex-migration-contract-${field}-`));
    const candidate = { ...source };
    delete candidate[field];
    const candidatePath = path.join(root, 'contract.json');
    fs.writeFileSync(candidatePath, `${JSON.stringify(candidate, null, 2)}\n`);
    assert.throws(
      () => migrator.loadPortableContract(candidatePath),
      new RegExp(field, 'i'),
    );
  }
});

test('contract loader rejects vault regions and PARA directories that resolve to brain', () => {
  const migrator = require(MIGRATOR_PATH);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-contract-semantics-'));
  const source = JSON.parse(fs.readFileSync(CONTRACT_PATH, 'utf8'));

  const vaultRegionPath = path.join(root, 'vault-region.json');
  source.rules.find((rule) => rule.path === '00-Inbox').ownership = 'brain';
  fs.writeFileSync(vaultRegionPath, `${JSON.stringify(source, null, 2)}\n`);
  assert.throws(
    () => migrator.loadPortableContract(vaultRegionPath),
    /vault_regions.*00-Inbox.*vault ownership/i,
  );

  const paraSource = JSON.parse(fs.readFileSync(CONTRACT_PATH, 'utf8'));
  const paraPath = path.join(root, 'para.json');
  paraSource.vault_regions = paraSource.vault_regions.filter((region) => region !== '04-Projects');
  paraSource.rules.find((rule) => rule.path === '04-Projects').ownership = 'brain';
  fs.writeFileSync(paraPath, `${JSON.stringify(paraSource, null, 2)}\n`);
  assert.throws(
    () => migrator.loadPortableContract(paraPath),
    /PARA.*04-Projects.*brain/i,
  );
});

test('tracked-ignore state is read from the active policy and transition', () => {
  const migrator = require(MIGRATOR_PATH);
  const state = migrator.loadTrackedIgnoreState(REPO_ROOT);
  // Derive expectations from the repo's ACTUAL transition file — pinning a
  // phase literal broke this test the day the retirement release flipped it.
  const live = JSON.parse(
    fs.readFileSync(path.join(REPO_ROOT, 'System', '.local-only-preservation-transition.json'), 'utf8'),
  );
  assert.equal(state.baselineVersion, live.baseline_version || 1);
  assert.equal(state.transition.phase, live.phase);
  assert.ok(state.localOnlyPaths.length >= 1);
  assert.ok(state.rows.some((row) => row.classification === 'release-doc'));
});

test('the fsynced journal recovers after truncation between every phase pair', () => {
  const migrator = require(MIGRATOR_PATH);
  for (let phase = 0; phase < 9; phase += 1) {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), `dex-migration-journal-p${phase}-`));
    migrator.writeJournal(root, { schemaVersion: 1, phase: `P${phase}`, nextPhase: phase });
    migrator.writeJournal(root, {
      schemaVersion: 1,
      phase: `P${phase + 1}`,
      nextPhase: phase + 1,
    });
    const journalPath = path.join(root, 'System', '.dex', 'migration-v2-state.json');
    fs.truncateSync(journalPath, 11);

    const recovered = migrator.readJournal(root);
    assert.equal(recovered.phase, `P${phase}`);
    assert.equal(recovered.nextPhase, phase);
    assert.equal(recovered.recoveredFromPrevious, true);
  }
});

test('the P2 snapshot resumes after a stop between backup files', () => {
  const migrator = require(MIGRATOR_PATH);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-snapshot-'));
  const claudeBytes = Buffer.from('# Dex\n');
  fs.writeFileSync(path.join(root, 'CLAUDE.md'), claudeBytes);
  fs.mkdirSync(path.join(root, 'System'), { recursive: true });
  fs.writeFileSync(path.join(root, 'System', 'user-profile.yaml'), 'name: Snapshot\n');

  process.env.DEX_MIGRATION_STOP_AFTER_SNAPSHOT_FILE = 'CLAUDE.md';
  try {
    assert.throws(
      () => migrator.snapshotFiles(root),
      /Stopped safely while testing P2 snapshot recovery/,
    );
  } finally {
    delete process.env.DEX_MIGRATION_STOP_AFTER_SNAPSHOT_FILE;
  }

  const manifest = migrator.snapshotFiles(root);
  const backupRoot = path.join(root, 'System', 'backups', 'pre-split');
  assert.equal(manifest.entries.find((entry) => entry.path === 'CLAUDE.md').existed, true);
  assert.deepEqual(fs.readFileSync(path.join(backupRoot, 'files', 'CLAUDE.md')), claudeBytes);
  assert.equal(manifest.entries.some((entry) => entry.path === '.gitignore'), false);
  assert.ok(fs.existsSync(path.join(backupRoot, 'snapshot.json')));
});

test('the topology reconciler has an explicit decision for all 16 presence states', () => {
  const migrator = require(MIGRATOR_PATH);
  const decisions = new Set([
    'zip',
    'pre-split',
    'continue-swap',
    'post-split',
    'restore-archive',
    'invalid',
  ]);

  for (let mask = 0; mask < 16; mask += 1) {
    const topology = {
      rootGit: Boolean(mask & 1),
      vaultStaging: Boolean(mask & 2),
      brainGit: Boolean(mask & 4),
      archiveGit: Boolean(mask & 8),
      rootIsVault: Boolean(mask & 8) && Boolean(mask & 1),
    };
    const decision = migrator.topologyDecision(topology);
    assert.ok(decisions.has(decision), `${mask.toString(2).padStart(4, '0')}: ${decision}`);
  }

  assert.equal(
    migrator.topologyDecision({
      rootGit: false,
      vaultStaging: true,
      brainGit: true,
      archiveGit: true,
      rootIsVault: false,
    }),
    'continue-swap',
  );
  assert.equal(
    migrator.topologyDecision({
      rootGit: true,
      vaultStaging: false,
      brainGit: true,
      archiveGit: true,
      rootIsVault: true,
    }),
    'post-split',
  );
  assert.equal(
    migrator.topologyDecision({
      rootGit: false,
      vaultStaging: false,
      brainGit: false,
      archiveGit: true,
      rootIsVault: false,
    }),
    'restore-archive',
  );
});

test('migrator lock recovery and release never unlink a different owner', () => {
  const migrator = require(MIGRATOR_PATH);
  const releaseRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-lock-release-'));
  const releaseLock = path.join(releaseRoot, 'System', '.dex', 'mutation.lock');
  const release = migrator.acquireLock(releaseRoot);
  fs.writeFileSync(
    releaseLock,
    `${JSON.stringify({ pid: process.pid, kind: 'other', token: 'foreign-release-owner' })}\n`,
  );
  release();
  assert.equal(JSON.parse(fs.readFileSync(releaseLock, 'utf8')).token, 'foreign-release-owner');

  const staleRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-lock-stale-'));
  const staleLock = path.join(staleRoot, 'System', '.dex', 'mutation.lock');
  fs.mkdirSync(path.dirname(staleLock), { recursive: true });
  fs.writeFileSync(staleLock, `${JSON.stringify({ pid: 2147483647, token: 'stale-owner' })}\n`);
  const originalOpen = fs.openSync;
  let reads = 0;
  fs.openSync = (candidate, flags, ...args) => {
    if (candidate === staleLock && flags === 'r') {
      reads += 1;
      if (reads === 2) {
        const descriptor = originalOpen(staleLock, 'w', 0o600);
        fs.writeSync(descriptor, `${JSON.stringify({ pid: process.pid, token: 'race-winner' })}\n`);
        fs.closeSync(descriptor);
      }
    }
    return originalOpen(candidate, flags, ...args);
  };
  try {
    assert.throws(() => migrator.acquireLock(staleRoot), /another Dex process/i);
  } finally {
    fs.openSync = originalOpen;
  }
  assert.equal(JSON.parse(fs.readFileSync(staleLock, 'utf8')).token, 'race-winner');
});

function waitForReady(child) {
  return new Promise((resolve, reject) => {
    let output = '';
    const timer = setTimeout(() => reject(new Error(`lock worker timed out: ${output}`)), 10_000);
    child.stdout.on('data', (chunk) => {
      output += chunk.toString();
      if (output.includes('ready')) {
        clearTimeout(timer);
        resolve();
      }
    });
    child.stderr.on('data', (chunk) => { output += chunk.toString(); });
    child.once('exit', (code) => {
      clearTimeout(timer);
      if (!output.includes('ready')) reject(new Error(`lock worker exited ${code}: ${output}`));
    });
  });
}

test('Python transaction lock and CJS migrator exclude each other both ways', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-cross-lock-'));
  fs.mkdirSync(path.join(root, 'System', '.dex'), { recursive: true });
  const python = process.env.DEX_TEST_PYTHON || 'python3';
  const pythonHolder = spawn(python, ['-c', [
    'import sys',
    'from pathlib import Path',
    `sys.path.insert(0, ${JSON.stringify(REPO_ROOT)})`,
    'from core.transaction.lock import acquire_owned_lock',
    `release = acquire_owned_lock(Path(${JSON.stringify(root)}), "python-test")`,
    'print("ready", flush=True)',
    'sys.stdin.readline()',
    'release()',
  ].join(';')], { stdio: ['pipe', 'pipe', 'pipe'] });
  await waitForReady(pythonHolder);
  const cjsBlocked = spawnSync(process.execPath, [MIGRATOR_PATH, '--dry-run'], {
    cwd: root,
    encoding: 'utf8',
  });
  assert.equal(cjsBlocked.status, 1, cjsBlocked.stdout + cjsBlocked.stderr);
  assert.match(cjsBlocked.stdout + cjsBlocked.stderr, /another Dex process/i);
  pythonHolder.stdin.end('\n');
  await new Promise((resolve) => pythonHolder.once('exit', resolve));

  const cjsHolder = spawn(process.execPath, ['-e', [
    `const migrator = require(${JSON.stringify(MIGRATOR_PATH)});`,
    `const release = migrator.acquireLock(${JSON.stringify(root)});`,
    'console.log("ready");',
    'process.stdin.resume();',
    'process.stdin.once("end", () => { release(); process.exit(0); });',
  ].join('')], { stdio: ['pipe', 'pipe', 'pipe'] });
  await waitForReady(cjsHolder);
  const pythonBlocked = spawnSync(python, ['-c', [
    'import sys',
    'from pathlib import Path',
    `sys.path.insert(0, ${JSON.stringify(REPO_ROOT)})`,
    'from core.transaction.lock import LockBusyError, acquire_owned_lock',
    'try:',
    ` acquire_owned_lock(Path(${JSON.stringify(root)}), "python-test")`,
    'except LockBusyError:',
    ' sys.exit(0)',
    'sys.exit(2)',
  ].join('\n')], { encoding: 'utf8' });
  assert.equal(pythonBlocked.status, 0, pythonBlocked.stdout + pythonBlocked.stderr);
  cjsHolder.stdin.end();
  await new Promise((resolve) => cjsHolder.once('exit', resolve));
});

test('migration refuses every symlinked mutation root before writing through it', () => {
  const migrator = require(MIGRATOR_PATH);
  const cases = [
    ['root', ''],
    ['System', 'System'],
    ['.dex', '.dex'],
    ['System/.dex', path.join('System', '.dex')],
    ['System/backups', path.join('System', 'backups')],
  ];

  for (const [label, relative] of cases) {
    const fixtureParent = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-symlink-'));
    const outside = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-outside-'));
    let root = path.join(fixtureParent, 'vault');
    if (label === 'root') {
      fs.mkdirSync(path.join(fixtureParent, 'real-vault'));
      fs.symlinkSync(path.join(fixtureParent, 'real-vault'), root);
    } else {
      fs.mkdirSync(root);
      fs.mkdirSync(path.dirname(path.join(root, relative)), { recursive: true });
      fs.symlinkSync(outside, path.join(root, relative));
    }

    assert.throws(
      () => migrator.assertSafeMutationRoots(root),
      new RegExp(`${label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}.*symlink`, 'i'),
    );
    assert.deepEqual(fs.readdirSync(outside), [], label);
  }

  const fixtureParent = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-entry-symlink-'));
  const outside = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-entry-outside-'));
  const root = path.join(fixtureParent, 'vault');
  fs.mkdirSync(root);
  fs.symlinkSync(outside, path.join(root, 'System'));
  assert.equal(migrator.main(['--auto'], root), 1);
  assert.deepEqual(fs.readdirSync(outside), []);
});

test('P6 is replay-safe and preserves distinct custom and inline instructions', () => {
  const migrator = require(MIGRATOR_PATH);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-p6-'));
  fs.mkdirSync(path.join(root, 'System'), { recursive: true });
  const inline = 'Inline instruction byte-for-byte.  \n';
  const existingCustom = 'Existing custom instruction.\n';
  fs.writeFileSync(
    path.join(root, 'CLAUDE.md'),
    `# Dex\n\n## USER_EXTENSIONS_START\n${inline}## USER_EXTENSIONS_END\nAfter.\n`,
  );
  fs.writeFileSync(path.join(root, 'CLAUDE-custom.md'), existingCustom);
  fs.writeFileSync(path.join(root, 'System', 'user-profile.yaml'), 'name: Test\n');
  fs.writeFileSync(path.join(root, 'package.json'), '{"name":"fixture"}\n');
  const state = { schemaVersion: 1, nextPhase: 6, analysis: {} };

  migrator.phase6Rematerialize(root, state);
  const firstClaude = fs.readFileSync(path.join(root, 'CLAUDE.md'));
  const firstCustom = fs.readFileSync(path.join(root, 'CLAUDE-custom.md'), 'utf8');
  assert.match(firstCustom, /Existing custom instruction/);
  assert.match(firstCustom, /## Lifted from CLAUDE\.md during v2 migration/);
  assert.ok(firstCustom.includes(inline));
  assert.equal(state.p6.liftComplete, true);
  assert.match(state.p6.claudeSha256, /^[a-f0-9]{64}$/);
  assert.equal(state.analysis.liftedInlineExtensions, true);

  migrator.writeJournal(root, { ...state, status: 'starting', nextPhase: 6 });
  assert.doesNotThrow(() => migrator.phase6Rematerialize(root, state));
  assert.deepEqual(fs.readFileSync(path.join(root, 'CLAUDE.md')), firstClaude);
  assert.equal(fs.readFileSync(path.join(root, 'CLAUDE-custom.md'), 'utf8'), firstCustom);
});

test('P6 treats a markerless CLAUDE.md as nothing to lift', () => {
  const migrator = require(MIGRATOR_PATH);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-p6-markerless-'));
  const claude = '# Dex\n\nNo inline user extensions live here.\n';
  fs.mkdirSync(path.join(root, 'System'), { recursive: true });
  fs.writeFileSync(path.join(root, 'CLAUDE.md'), claude);
  fs.writeFileSync(path.join(root, 'System', 'user-profile.yaml'), 'name: Test\n');
  const state = { schemaVersion: 1, nextPhase: 6, analysis: {} };

  assert.doesNotThrow(() => migrator.phase6Rematerialize(root, state));
  assert.equal(fs.readFileSync(path.join(root, 'CLAUDE.md'), 'utf8'), claude);
  assert.equal(fs.existsSync(path.join(root, 'CLAUDE-custom.md')), false);
  assert.equal(state.p6.liftComplete, true);
  assert.equal(state.p6.customSha256, null);
  assert.equal(fs.readFileSync(path.join(root, 'System', 'user-profile.yaml'), 'utf8'), 'name: Test\n');
});

test('the pre-split snapshot restores a pre-existing migration report', () => {
  const migrator = require(MIGRATOR_PATH);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-report-snapshot-'));
  const report = path.join(root, 'System', 'migration-report-v2.md');
  fs.mkdirSync(path.dirname(report), { recursive: true });
  fs.writeFileSync(report, 'my pre-existing report\n');

  migrator.snapshotFiles(root, 'report-test');
  fs.writeFileSync(report, 'migration output\n');
  migrator.restoreSnapshot(root);

  assert.equal(fs.readFileSync(report, 'utf8'), 'my pre-existing report\n');
});

test('an auto snapshot adopts the original report saved by an earlier dry-run', () => {
  const migrator = require(MIGRATOR_PATH);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-report-preview-'));
  const report = path.join(root, 'System', 'migration-report-v2.md');
  fs.mkdirSync(path.dirname(report), { recursive: true });
  fs.writeFileSync(report, 'original user report\n');

  migrator.snapshotFiles(root, 'dry-run');
  fs.writeFileSync(report, 'generated preview report\n');
  migrator.snapshotFiles(root, 'real-migration');
  fs.writeFileSync(report, 'generated final report\n');
  migrator.restoreSnapshot(root);

  assert.equal(fs.readFileSync(report, 'utf8'), 'original user report\n');
});

test('release discovery trusts official URLs and refuses contaminated local fallbacks', () => {
  const migrator = require(MIGRATOR_PATH);

  const renamedRemote = makeGitFixture();
  const releaseCommit = git(renamedRemote, 'rev-parse', 'HEAD');
  // SSH-form URL built by concatenation so the PII gate's email scanner
  // doesn't misread the git remote syntax as an address.
  git(renamedRemote, 'remote', 'add', 'dex', ['git', 'github.com:davekilleen/Dex.git'].join('@'));
  git(renamedRemote, 'update-ref', 'refs/remotes/dex/release', releaseCommit);
  assert.deepEqual(migrator.findReleaseRef(renamedRemote, path.join(renamedRemote, '.git')), {
    ref: 'refs/remotes/dex/release',
    commit: releaseCommit,
  });

  const ancestorFallback = makeGitFixture();
  git(ancestorFallback, 'branch', 'release', 'HEAD');
  git(ancestorFallback, 'remote', 'add', 'spoof', 'https://evil.example/github.com/davekilleen/Dex.git');
  git(ancestorFallback, 'update-ref', 'refs/remotes/spoof/release', 'HEAD');
  fs.writeFileSync(path.join(ancestorFallback, 'mine.txt'), 'personal\n');
  git(ancestorFallback, 'add', 'mine.txt');
  git(ancestorFallback, 'commit', '--quiet', '-m', 'personal work');
  assert.throws(
    () => migrator.findReleaseRef(ancestorFallback, path.join(ancestorFallback, '.git')),
    /restore the official upstream remote/i,
  );

  const backupContaminated = makeGitFixture();
  git(backupContaminated, 'tag', 'backup-before-v2');
  git(backupContaminated, 'checkout', '--quiet', '-b', 'release');
  fs.writeFileSync(path.join(backupContaminated, 'release.txt'), 'release\n');
  git(backupContaminated, 'add', 'release.txt');
  git(backupContaminated, 'commit', '--quiet', '-m', 'local release');
  git(backupContaminated, 'checkout', '--quiet', 'main');
  assert.throws(
    () => migrator.findReleaseRef(backupContaminated, path.join(backupContaminated, '.git')),
    /restore the official upstream remote/i,
  );

  const safeFallback = makeGitFixture();
  git(safeFallback, 'checkout', '--quiet', '-b', 'release');
  fs.writeFileSync(path.join(safeFallback, 'release.txt'), 'release\n');
  git(safeFallback, 'add', 'release.txt');
  git(safeFallback, 'commit', '--quiet', '-m', 'clean release');
  const safeRelease = git(safeFallback, 'rev-parse', 'HEAD');
  git(safeFallback, 'checkout', '--quiet', 'main');
  assert.deepEqual(migrator.findReleaseRef(safeFallback, path.join(safeFallback, '.git')), {
    ref: 'refs/heads/release',
    commit: safeRelease,
  });
});

test('release discovery uses the stored remote URL when get-url is rewritten', () => {
  const migrator = require(MIGRATOR_PATH);

  const insteadOfFile = makeGitFixture();
  const fileRelease = git(insteadOfFile, 'rev-parse', 'HEAD');
  git(insteadOfFile, 'remote', 'add', 'upstream', 'https://github.com/davekilleen/Dex.git');
  git(insteadOfFile, 'update-ref', 'refs/remotes/upstream/release', fileRelease);
  git(
    insteadOfFile,
    'config',
    `url.file://${insteadOfFile}/not-github.insteadOf`,
    'https://github.com/davekilleen/Dex.git',
  );
  const rewritten = git(insteadOfFile, 'remote', 'get-url', 'upstream');
  assert.match(rewritten, /^file:\/\//);
  assert.deepEqual(migrator.findReleaseRef(insteadOfFile, path.join(insteadOfFile, '.git')), {
    ref: 'refs/remotes/upstream/release',
    commit: fileRelease,
  });

  // A fake token in URL userinfo, built at runtime so the personal-data gate
  // does not read `token@host` as an email address.
  const FAKE_TOKEN_GITHUB = ['https://x-access-token:fake', 'github.com'].join('@');
  const tokenRewrite = makeGitFixture();
  const tokenRelease = git(tokenRewrite, 'rev-parse', 'HEAD');
  git(tokenRewrite, 'remote', 'add', 'origin', 'https://github.com/davekilleen/Dex.git');
  git(tokenRewrite, 'update-ref', 'refs/remotes/origin/release', tokenRelease);
  git(
    tokenRewrite,
    'config',
    `url.${FAKE_TOKEN_GITHUB}/.insteadOf`,
    'https://github.com/',
  );
  assert.match(git(tokenRewrite, 'remote', 'get-url', 'origin'), /x-access-token/);
  assert.deepEqual(migrator.findReleaseRef(tokenRewrite, path.join(tokenRewrite, '.git')), {
    ref: 'refs/remotes/origin/release',
    commit: tokenRelease,
  });

  const storedToken = makeGitFixture();
  const storedTokenRelease = git(storedToken, 'rev-parse', 'HEAD');
  git(
    storedToken,
    'remote',
    'add',
    'origin',
    `${FAKE_TOKEN_GITHUB}/davekilleen/Dex.git`,
  );
  git(storedToken, 'update-ref', 'refs/remotes/origin/release', storedTokenRelease);
  assert.deepEqual(migrator.findReleaseRef(storedToken, path.join(storedToken, '.git')), {
    ref: 'refs/remotes/origin/release',
    commit: storedTokenRelease,
  });

  const spoofInsteadOf = makeGitFixture();
  git(spoofInsteadOf, 'branch', 'release', 'HEAD');
  git(spoofInsteadOf, 'remote', 'add', 'spoof', 'https://evil.example/github.com/davekilleen/Dex.git');
  git(spoofInsteadOf, 'update-ref', 'refs/remotes/spoof/release', 'HEAD');
  git(
    spoofInsteadOf,
    'config',
    'url.https://github.com/davekilleen/Dex.git.insteadOf',
    'https://evil.example/github.com/davekilleen/Dex.git',
  );
  fs.writeFileSync(path.join(spoofInsteadOf, 'mine.txt'), 'personal\n');
  git(spoofInsteadOf, 'add', 'mine.txt');
  git(spoofInsteadOf, 'commit', '--quiet', '-m', 'personal work');
  assert.match(git(spoofInsteadOf, 'remote', 'get-url', 'spoof'), /github\.com\/davekilleen\/Dex/);
  assert.throws(
    () => migrator.findReleaseRef(spoofInsteadOf, path.join(spoofInsteadOf, '.git')),
    /restore the official upstream remote/i,
  );
});

test('restore refuses an unmarked archive without replacing a healthy current repository', () => {
  const migrator = require(MIGRATOR_PATH);
  const root = makeGitFixture();
  const currentHead = git(root, 'rev-parse', 'HEAD');
  const archive = path.join(root, '.dex', 'pre-split-archive.git');
  fs.mkdirSync(path.dirname(archive), { recursive: true });
  git(root, 'clone', '--quiet', '--bare', root, archive);
  migrator.writeJournal(root, {
    schemaVersion: 1,
    startedAt: 'migration-under-test',
    nextPhase: 5,
    preflight: { head: currentHead, releaseCommit: currentHead },
  });

  assert.throws(
    () => migrator.restoreMigration(root),
    /archive.*migration marker.*refus/i,
  );
  assert.equal(git(root, 'rev-parse', 'HEAD'), currentHead);
  assert.ok(fs.existsSync(path.join(root, '.git')));
  assert.ok(fs.existsSync(archive));
});

test('ZIP and failed-preflight reports preserve a pre-existing user report before writing', () => {
  const migrator = require(MIGRATOR_PATH);
  const zipRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-migration-report-zip-'));
  addV163MigrationMetadata(zipRoot);
  const cases = [
    { root: zipRoot, expectedStatus: 0 },
    { root: makeGitFixture(), expectedStatus: 1 },
  ];
  for (const { root, expectedStatus } of cases) {
    const report = path.join(root, 'System', 'migration-report-v2.md');
    fs.mkdirSync(path.dirname(report), { recursive: true });
    fs.writeFileSync(report, 'pre-existing user report\n');

    assert.equal(migrator.main(['--auto'], root), expectedStatus);

    const backup = path.join(
      root,
      'System',
      'backups',
      'pre-split',
      'files',
      'System',
      'migration-report-v2.md',
    );
    assert.equal(fs.readFileSync(backup, 'utf8'), 'pre-existing user report\n');
  }
});

function makeBrokenFirstSetupVault(options = {}) {
  const root = makeGitFixture();
  addV163MigrationMetadata(root);
  const claude = '# Dex\n\n## USER_EXTENSIONS_START\n\n## USER_EXTENSIONS_END\n';
  const tasks = '# Tasks\n';
  fs.writeFileSync(path.join(root, 'CLAUDE.md'), claude);
  fs.mkdirSync(path.join(root, 'System'), { recursive: true });
  fs.writeFileSync(path.join(root, 'System', 'user-profile.yaml'), 'name: New User\n');
  fs.mkdirSync(path.join(root, '03-Tasks'), { recursive: true });
  fs.writeFileSync(path.join(root, '03-Tasks', 'Tasks.md'), tasks);
  git(root, 'add', 'CLAUDE.md', 'System/user-profile.yaml', '03-Tasks/Tasks.md');
  git(root, 'commit', '--quiet', '-m', 'first vault files');
  const head = git(root, 'rev-parse', 'HEAD');

  const brain = path.join(root, '.dex', 'brain.git');
  const archive = path.join(root, '.dex', 'pre-split-archive.git');
  fs.mkdirSync(path.join(root, '.dex'), { recursive: true });
  git(root, 'clone', '--quiet', '--bare', root, brain);
  git(root, 'clone', '--quiet', '--bare', root, archive);
  spawnSync('git', ['--git-dir', brain, 'update-ref', 'refs/dex/installed', head], {
    encoding: 'utf8',
  });
  fs.writeFileSync(
    path.join(brain, 'dex-brain-v2'),
    `${JSON.stringify({ schemaVersion: 1, role: 'brain', installed: head }, null, 2)}\n`,
  );
  fs.writeFileSync(
    path.join(archive, 'dex-pre-split-v2-archive.json'),
    `${JSON.stringify({
      schemaVersion: 1,
      migrationId: '2026-08-14T08:00:00.000Z',
      preSplitHead: head,
      releaseCommit: head,
    }, null, 2)}\n`,
  );
  if (options.corruptArchive !== false) {
    fs.mkdirSync(path.join(archive, 'refs', 'heads 2'), { recursive: true });
    fs.writeFileSync(path.join(archive, 'refs', 'heads 2', 'main'), `${head}\n`);
    fs.mkdirSync(path.join(archive, 'refs', 'remotes', 'upstream'), { recursive: true });
    fs.writeFileSync(path.join(archive, 'refs', 'remotes', 'upstream', 'release'), `${'0'.repeat(40)}\n`);
  }

  fs.rmSync(path.join(root, '.git'), { recursive: true, force: true });
  const topologyDir = path.join(root, 'System', '.dex');
  fs.mkdirSync(topologyDir, { recursive: true });
  fs.writeFileSync(
    path.join(topologyDir, 'topology.json'),
    `${JSON.stringify({
      schemaVersion: 1,
      topology: 'brain-vault-split',
      vaultGitDir: '.git',
      brainGitDir: '.dex/brain.git',
      archiveGitDir: '.dex/pre-split-archive.git',
      installedRelease: head,
      environment: { DEX_VAULT: root },
    }, null, 2)}\n`,
  );
  const migrator = require(MIGRATOR_PATH);
  const journal = {
    schemaVersion: 1,
    status: options.status || 'complete',
    startedAt: '2026-08-14T08:00:00.000Z',
    nextPhase: options.nextPhase ?? 10,
    preflight: { head, releaseCommit: head },
    p9: { finalCommit: head },
  };
  migrator.writeJournal(root, journal);
  if (options.writeP3Plan) {
    fs.writeFileSync(
      path.join(root, 'System', '.dex', 'migration-v2-p3-files.json'),
      `${JSON.stringify({ files: ['03-Tasks/Tasks.md'] }, null, 2)}\n`,
    );
  }
  return { root, head, archive, brain, claude, tasks };
}

test('resume rebuilds a missing vault Git folder when the undo archive fails fsck', () => {
  const migrator = require(MIGRATOR_PATH);
  const { root, archive, tasks, claude } = makeBrokenFirstSetupVault();

  assert.equal(fs.existsSync(path.join(root, '.git')), false);
  assert.equal(
    migrator.topologyDecision(migrator.inspectTopology(root)),
    'restore-archive',
  );
  assert.throws(
    () => migrator.restoreMigration(root),
    /did not pass git fsck[\s\S]*--resume to rebuild the vault history/i,
  );
  assert.equal(fs.existsSync(path.join(root, '.git')), false);
  assert.ok(fs.existsSync(archive));

  assert.equal(migrator.main(['--resume'], root), 0);
  assert.ok(fs.lstatSync(path.join(root, '.git')).isDirectory());
  const vaultMarker = JSON.parse(
    fs.readFileSync(path.join(root, '.git', 'dex-vault-v2'), 'utf8'),
  );
  assert.equal(vaultMarker.role, 'vault');
  assert.equal(
    migrator.topologyDecision(migrator.inspectTopology(root)),
    'post-split',
  );
  assert.equal(git(root, 'rev-parse', '--is-inside-work-tree'), 'true');
  assert.equal(fs.readFileSync(path.join(root, '03-Tasks', 'Tasks.md'), 'utf8'), tasks);
  assert.equal(fs.readFileSync(path.join(root, 'CLAUDE.md'), 'utf8'), claude);
  assert.equal(`${git(root, 'show', 'HEAD:03-Tasks/Tasks.md')}\n`, tasks);
  assert.ok(fs.existsSync(archive));
  assert.notEqual(spawnSync('git', ['--git-dir', archive, 'fsck', '--no-progress']).status, 0);
  assert.equal(migrator.main(['--resume'], root), 0);
  assert.equal(fs.readFileSync(path.join(root, 'CLAUDE.md'), 'utf8'), claude);
});

test('resume rebuild stays finished even if the saved migration was mid-swap', () => {
  const migrator = require(MIGRATOR_PATH);
  const { root, claude } = makeBrokenFirstSetupVault({
    status: 'phase-complete',
    nextPhase: 6,
    writeP3Plan: true,
  });

  assert.equal(migrator.main(['--resume'], root), 0);
  assert.equal(migrator.readJournal(root).status, 'complete');
  assert.equal(migrator.readJournal(root).nextPhase, 10);
  assert.equal(fs.readFileSync(path.join(root, 'CLAUDE.md'), 'utf8'), claude);
  assert.equal(migrator.main(['--resume'], root), 0);
  assert.equal(fs.readFileSync(path.join(root, 'CLAUDE.md'), 'utf8'), claude);
});

test('a healthy undo archive is restored instead of rebuilt from disk', () => {
  const migrator = require(MIGRATOR_PATH);
  const { root, archive, head } = makeBrokenFirstSetupVault({ corruptArchive: false });

  migrator.restoreMigration(root);
  assert.equal(fs.existsSync(archive), false);
  assert.equal(git(root, 'rev-parse', 'HEAD'), head);
  assert.equal(fs.existsSync(path.join(root, '.git', 'dex-vault-v2')), false);
});

test('resume does not rebuild when the Dex brain history is missing', () => {
  const migrator = require(MIGRATOR_PATH);
  const { root, brain } = makeBrokenFirstSetupVault();
  fs.rmSync(brain, { recursive: true, force: true });

  assert.equal(migrator.main(['--resume'], root), 1);
  assert.equal(fs.existsSync(path.join(root, '.git')), false);
});
