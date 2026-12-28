#!/usr/bin/env node
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const childProcess = require('node:child_process');
const crypto = require('node:crypto');
const contract = require('./provision-contract.json');
const portableContract = require('../packages/dex-contracts/dist/portable-vault.contract.json');

const PROFILE_KEYS = new Set([
  'name', 'role', 'role_group', 'company', 'company_size', 'email_domain', 'work_email',
  'obsidian_mode', 'pillars', 'working_week', 'communication', 'capabilities',
  'harnesses', 'harness_detected', 'harness_source',
]);

const CAPABILITY_CATALOG = path.join(
  __dirname, '..', '.claude', 'skills', '_available', 'capabilities',
);

function yamlLib() {
  // Lifecycle-only callers (routeAdoptionThroughLifecycleService) never read
  // YAML. Load js-yaml on first use so those paths work before npm ci.
  return require('js-yaml');
}

function parseArgs(argv) {
  const options = { adopt: false, dryRun: false, json: false };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--path' || arg === '--profile' || arg === '--session-file') {
      if (!argv[index + 1]) throw new Error(`${arg} requires a value`);
      if (arg === '--session-file') options.sessionFile = argv[index + 1];
      else options[arg.slice(2)] = argv[index + 1];
      index += 1;
    } else if (arg === '--adopt') options.adopt = true;
    else if (arg === '--onboard') options.onboard = true;
    else if (arg === '--harness-only') options.harnessOnly = true;
    else if (arg === '--install-config-only') options.installConfigOnly = true;
    else if (arg === '--lifecycle-only') options.lifecycleOnly = true;
    else if (arg === '--enable-qmd') options.enableQmd = true;
    else if (arg === '--dry-run') options.dryRun = true;
    else if (arg === '--json') options.json = true;
    else if (arg === '--help' || arg === '-h') options.help = true;
    else throw new Error(`Unknown argument: ${arg}`);
  }
  if (!options.help && !options.path) throw new Error('--path is required');
  return options;
}

function contentBytes(content) {
  return Buffer.isBuffer(content) ? Buffer.from(content) : Buffer.from(content, 'utf8');
}

function jsonEscapeVaultPath(vaultRoot) {
  // JSON.stringify wraps the string in quotes; drop them so the result
  // can be spliced into an existing JSON string value. This turns
  // Windows backslashes and quotes into legal JSON escapes — a raw
  // replace of C:\Users\Joe\Dex "Vault" would produce invalid JSON.
  return JSON.stringify(String(vaultRoot)).slice(1, -1);
}

function debugCause(context, error) {
  const detail = error instanceof Error
    ? (error.stack || error.message)
    : String(error);
  process.stderr.write(`provision debug: ${context}: ${detail}\n`);
}

function reportPath(vaultRoot, filePath) {
  return path.relative(vaultRoot, filePath).split(path.sep).join('/') || '.';
}

function treePaths(vaultRoot, relativeRoot) {
  const absoluteRoot = path.join(vaultRoot, ...relativeRoot.split('/'));
  const paths = new Set();
  function walk(candidate) {
    const metadata = fs.lstatSync(candidate);
    paths.add(reportPath(vaultRoot, candidate));
    if (!metadata.isDirectory() || metadata.isSymbolicLink()) return;
    for (const entry of fs.readdirSync(candidate)) walk(path.join(candidate, entry));
  }
  if (fs.existsSync(absoluteRoot)) walk(absoluteRoot);
  return paths;
}

function createReporter(vaultRoot, dryRun) {
  const summary = {
    ok: true,
    path: vaultRoot,
    dry_run: dryRun,
    created: [],
    removed: [],
    'skipped-existing': [],
    errors: [],
  };
  return {
    summary,
    created(filePath) {
      const relative = reportPath(vaultRoot, filePath);
      if (!summary.created.includes(relative)) summary.created.push(relative);
    },
    removed(filePath) {
      const relative = reportPath(vaultRoot, filePath);
      if (!summary.removed.includes(relative)) summary.removed.push(relative);
    },
    skipped(filePath) {
      const relative = reportPath(vaultRoot, filePath);
      if (!summary['skipped-existing'].includes(relative)) {
        summary['skipped-existing'].push(relative);
      }
    },
    error(message) { summary.ok = false; summary.errors.push(message); },
  };
}

class ProvisionTransaction {
  constructor(vaultRoot) {
    this.vaultRoot = path.resolve(vaultRoot);
    this.actions = [];
    this.plannedKinds = new Map();
    this.transactionPathsBefore = treePaths(this.vaultRoot, 'System/.dex');
  }

  relative(target) {
    const absolute = path.resolve(target);
    const relative = path.relative(this.vaultRoot, absolute);
    if (
      relative === ''
      || relative === '..'
      || relative.startsWith(`..${path.sep}`)
      || path.isAbsolute(relative)
    ) {
      if (relative === '') return null;
      throw new Error(`Provision transaction target escapes the vault: ${target}`);
    }
    return relative.split(path.sep).join('/');
  }

  lstat(target) {
    try {
      return fs.lstatSync(target);
    } catch (error) {
      if (error.code === 'ENOENT') return null;
      throw error;
    }
  }

  registerKind(target, kind) {
    const absolute = path.resolve(target);
    const previous = this.plannedKinds.get(absolute);
    if (previous && previous !== kind) {
      throw new Error(`Provision transaction has conflicting plans for ${this.relative(target)}`);
    }
    this.plannedKinds.set(absolute, kind);
    return previous === kind;
  }

  stageDirectory(directory) {
    const relative = this.relative(directory);
    if (relative === null) return;
    let cursor = path.resolve(directory);
    while (cursor !== this.vaultRoot) {
      const metadata = this.lstat(cursor);
      if (metadata && (metadata.isSymbolicLink() || !metadata.isDirectory())) {
        throw new Error(`Provision transaction directory is unsafe: ${relative}`);
      }
      cursor = path.dirname(cursor);
    }
  }

  stageWrite(filePath, content) {
    const expected = contentBytes(content);
    this.stageDirectory(path.dirname(filePath));
    const repeated = this.registerKind(filePath, 'write-file');
    if (repeated) {
      const previous = this.actions.find(action => (
        action.kind === 'write-file' && action.path === path.resolve(filePath)
      ));
      if (!previous || !previous.expected.equals(expected)) {
        throw new Error(`Provision transaction has conflicting writes for ${this.relative(filePath)}`);
      }
      return;
    }
    const metadata = this.lstat(filePath);
    if (metadata && (metadata.isSymbolicLink() || !metadata.isFile())) {
      throw new Error(`Provision transaction file is unsafe: ${this.relative(filePath)}`);
    }
    this.actions.push({
      kind: 'write-file',
      path: path.resolve(filePath),
      expected,
      mode: metadata ? metadata.mode & 0o777 : 0o644,
      expectedCurrentSha256: metadata
        ? crypto.createHash('sha256').update(fs.readFileSync(filePath)).digest('hex')
        : null,
      expectedAbsent: metadata === null,
    });
  }

  stageDeleteFile(filePath) {
    const metadata = this.lstat(filePath);
    if (!metadata) return;
    if (metadata.isSymbolicLink() || !metadata.isFile()) {
      throw new Error(`Provision transaction deletion target is unsafe: ${this.relative(filePath)}`);
    }
    if (this.registerKind(filePath, 'delete-file')) return;
    this.actions.push({
      kind: 'delete-file',
      path: path.resolve(filePath),
      mode: metadata.mode & 0o777,
      expectedCurrentSha256: crypto
        .createHash('sha256')
        .update(fs.readFileSync(filePath))
        .digest('hex'),
    });
  }

  stageRemoveDirectory(directory) {
    const metadata = this.lstat(directory);
    if (!metadata) return;
    if (metadata.isSymbolicLink() || !metadata.isDirectory()) {
      throw new Error(`Provision transaction removal target is unsafe: ${this.relative(directory)}`);
    }
    // The file deletion is transaction-owned. Leaving its now-empty parent is
    // safer than introducing an unjournalled directory mutation.
  }

  rollback() {
    // Planning is read-only, and the lifecycle engine rolls back any failed
    // commit from its durable snapshot. This method keeps the existing caller
    // contract for reporting a completed rollback.
  }

  document() {
    return {
      schema_version: 1,
      entries: this.actions.map(action => ({
        path: this.relative(action.path),
        action: action.kind === 'delete-file' ? 'delete' : 'write',
        content_base64: action.kind === 'write-file'
          ? action.expected.toString('base64')
          : null,
        mode: action.mode,
        expected_current_sha256: action.expectedCurrentSha256,
        expected_absent: action.kind === 'write-file' && action.expectedAbsent,
      })),
    };
  }

  commit() {
    return routeProvisionTransaction(this.vaultRoot, { document: this.document() });
  }

  failureReceipt() {
    const after = treePaths(this.vaultRoot, 'System/.dex');
    const declaredPaths = [...after]
      .filter(relative => !this.transactionPathsBefore.has(relative))
      .sort();
    const transactionIds = [...new Set(declaredPaths.map(relative => {
      const match = /^System\/\.dex\/tx\/([^/]+)/.exec(relative);
      return match?.[1] || null;
    }).filter(Boolean))];
    const terminal = transactionIds.every(transactionId => {
      const journal = path.join(
        this.vaultRoot,
        'System',
        '.dex',
        'tx',
        transactionId,
        'journal.jsonl',
      );
      if (!fs.existsSync(journal)) return false;
      const events = fs.readFileSync(journal, 'utf8');
      return /"event":"(?:COMMITTED|ROLLED-BACK)"/.test(events);
    });
    return {
      declared_paths: declaredPaths,
      transaction_ids: transactionIds,
      terminal,
    };
  }

}

function rollbackProvision(transaction, reporter, cause) {
  debugCause('provision transaction failed', cause);
  reporter.error(cause.message);
  try {
    transaction.rollback();
    reporter.summary.provision_transaction_failure = transaction.failureReceipt();
    reporter.summary.rolled_back = reporter.summary.provision_transaction_failure.terminal;
    reporter.summary.created = [];
    reporter.summary.removed = [];
  } catch (rollbackError) {
    reporter.summary.rolled_back = false;
    reporter.error(rollbackError.message);
  }
}

function ensureDirectory(directory, reporter, dryRun, transaction = null) {
  if (fs.existsSync(directory)) {
    if (!fs.statSync(directory).isDirectory()) throw new Error(`${directory} exists but is not a directory`);
    reporter.skipped(directory);
    return;
  }
  const missing = [];
  let candidate = directory;
  while (!fs.existsSync(candidate)) {
    missing.push(candidate);
    const parent = path.dirname(candidate);
    if (parent === candidate) break;
    candidate = parent;
  }
  if (!dryRun && !transaction) {
    throw new Error('Directory planning requires the provision transaction service');
  }
  if (!dryRun) transaction.stageDirectory(directory);
  for (const created of missing.reverse()) reporter.created(created);
}

function reportMissingAncestors(filePath, reporter) {
  const missing = [];
  let candidate = path.dirname(filePath);
  while (!fs.existsSync(candidate)) {
    missing.push(candidate);
    const parent = path.dirname(candidate);
    if (parent === candidate) break;
    candidate = parent;
  }
  for (const created of missing.reverse()) reporter.created(created);
}

function writeIfMissing(filePath, content, reporter, dryRun, transaction = null) {
  if (fs.existsSync(filePath)) {
    reporter.skipped(filePath);
    return false;
  }
  reportMissingAncestors(filePath, reporter);
  if (!dryRun) {
    if (!transaction) {
      throw new Error('Provision writes require the provision transaction service');
    }
    transaction.stageWrite(filePath, content);
  }
  reporter.created(filePath);
  return true;
}

function writeIfChanged(filePath, content, reporter, dryRun, transaction = null) {
  if (fs.existsSync(filePath) && fs.readFileSync(filePath, 'utf8') === content) {
    reporter.skipped(filePath);
    return false;
  }
  if (!fs.existsSync(filePath)) reportMissingAncestors(filePath, reporter);
  if (!dryRun) {
    if (!transaction) {
      throw new Error('Provision writes require the provision transaction service');
    }
    transaction.stageWrite(filePath, content);
  }
  reporter.created(filePath);
  return true;
}

function deepFillMissing(existing, defaults) {
  if (!existing || typeof existing !== 'object' || Array.isArray(existing)) return existing;
  let changed = false;
  for (const [key, value] of Object.entries(defaults || {})) {
    if (!Object.prototype.hasOwnProperty.call(existing, key) || existing[key] === undefined) {
      existing[key] = value;
      changed = true;
    } else if (
      existing[key] && value
      && typeof existing[key] === 'object' && typeof value === 'object'
      && !Array.isArray(existing[key]) && !Array.isArray(value)
    ) {
      changed = deepFillMissing(existing[key], value) || changed;
    }
  }
  return changed;
}

function loadProfileOverlay(profilePath) {
  if (!profilePath) return {};
  const parsed = JSON.parse(fs.readFileSync(path.resolve(profilePath), 'utf8'));
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('Profile JSON must contain an object');
  }
  const overlay = {};
  for (const [key, value] of Object.entries(parsed)) {
    if (PROFILE_KEYS.has(key)) overlay[key] = value;
  }
  if (overlay.pillars !== undefined && !Array.isArray(overlay.pillars)) {
    throw new Error('Profile JSON pillars must be an array');
  }
  if (overlay.working_week !== undefined && (
    !overlay.working_week
    || typeof overlay.working_week !== 'object'
    || Array.isArray(overlay.working_week)
    || !Array.isArray(overlay.working_week.days)
    || overlay.working_week.days.length === 0
  )) throw new Error('Profile JSON working_week must be an object with days as a non-empty array');
  if (overlay.communication !== undefined && (
    !overlay.communication || typeof overlay.communication !== 'object' || Array.isArray(overlay.communication)
  )) throw new Error('Profile JSON communication must be an object');
  if (overlay.capabilities !== undefined) {
    if (!overlay.capabilities || typeof overlay.capabilities !== 'object' || Array.isArray(overlay.capabilities)) {
      throw new Error('Profile JSON capabilities must be an object');
    }
    for (const [room, state] of Object.entries(overlay.capabilities)) {
      if (!Object.prototype.hasOwnProperty.call(portableContract.capabilities || {}, room)) {
        throw new Error(`Unknown capability room: ${room}`);
      }
      if (!state || typeof state !== 'object' || Array.isArray(state) || typeof state.enabled !== 'boolean') {
        throw new Error(`Profile JSON capabilities.${room}.enabled must be true or false`);
      }
    }
  }
  for (const key of ['harnesses', 'harness_detected']) {
    if (overlay[key] !== undefined && (
      !Array.isArray(overlay[key])
      || overlay[key].length === 0 && key === 'harnesses'
      || overlay[key].some(value => typeof value !== 'string' || !value)
      || new Set(overlay[key]).size !== overlay[key].length
    )) throw new Error(`Profile JSON ${key} must be a unique array of harness ids`);
  }
  if (
    overlay.harness_source !== undefined
    && !['user-confirmed', 'detected', 'migrated'].includes(overlay.harness_source)
  ) throw new Error('Profile JSON harness_source is invalid');
  return overlay;
}

function loadHarnessReceiptOverlay(profilePath) {
  if (!profilePath) throw new Error('--harness-only requires --profile');
  const raw = JSON.parse(fs.readFileSync(path.resolve(profilePath), 'utf8'));
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new Error('Harness profile JSON must contain an object');
  }
  const allowed = new Set(['harnesses', 'harness_detected', 'harness_source']);
  const unknown = Object.keys(raw).filter(key => !allowed.has(key));
  if (unknown.length > 0) {
    throw new Error(`Harness-only profile has unknown fields: ${unknown.join(', ')}`);
  }
  const overlay = loadProfileOverlay(profilePath);
  if (!Array.isArray(overlay.harnesses) || overlay.harnesses.length === 0) {
    throw new Error('Harness-only profile requires at least one confirmed harness');
  }
  if (!['user-confirmed', 'migrated'].includes(overlay.harness_source)) {
    throw new Error('Harness-only profile source must be user-confirmed or migrated');
  }
  return overlay;
}

function applyProfileOverlay(profile, overlay) {
  for (const [key, value] of Object.entries(overlay)) {
    if (['harnesses', 'harness_detected', 'harness_source'].includes(key)) continue;
    if (key === 'communication') {
      profile.communication = { ...(profile.communication || {}), ...value };
    } else if (key === 'capabilities') {
      profile.capabilities = { ...(profile.capabilities || {}) };
      for (const [room, state] of Object.entries(value)) {
        profile.capabilities[room] = {
          ...(profile.capabilities[room] || {}),
          ...state,
        };
      }
    } else profile[key] = value;
  }
  for (const [room, definition] of Object.entries(portableContract.capabilities || {})) {
    const explicit = overlay.capabilities?.[room]?.enabled;
    if (typeof explicit === 'boolean' && typeof definition.config === 'string') {
      profile[definition.config] = { ...(profile[definition.config] || {}), enabled: explicit };
    }
  }
  return profile;
}

function buildFreshProfile(template, overlay) {
  const profile = applyProfileOverlay(structuredClone(template || {}), overlay);
  // Setup offers concrete, qualified pages before asking whether future
  // creation should be automatic. Until that explicit answer, suggest is the
  // safe fresh-vault default.
  profile.entity_creation = { mode: 'suggest' };
  return profile;
}

function carryForwardProfile(existing, template, overlay) {
  // Re-answered keys win, every other key carries forward from the existing
  // profile (including keys the template never mentions, like calendar and
  // working_context), and the template fills only what neither has.
  const profile = applyProfileOverlay(structuredClone(existing || {}), overlay);
  const gapDefaults = structuredClone(template || {});
  // A completed vault that never chose an entity_creation mode keeps the
  // engine's suggest default rather than gaining the key, and its working
  // week is never overwritten from the template (mirrors the adopt path).
  delete gapDefaults.entity_creation;
  delete gapDefaults.working_week;
  // The template ships analytics switched on. Filling it here would turn it on
  // for someone who was only redoing their setup.
  delete gapDefaults.analytics;
  deepFillMissing(profile, gapDefaults);
  return profile;
}

function capabilityEnabled(profile, room, definition) {
  const explicit = profile?.capabilities?.[room]?.enabled;
  if (typeof explicit === 'boolean') return explicit;
  if (typeof definition.config === 'string') {
    const legacy = profile?.[definition.config]?.enabled;
    if (typeof legacy === 'boolean') return legacy;
  }
  return definition.default_enabled === true;
}

function copyMissing(source, target, reporter, dryRun, transaction = null) {
  if (!fs.existsSync(source)) return;
  const stat = fs.statSync(source);
  if (stat.isDirectory()) {
    for (const entry of fs.readdirSync(source)) {
      copyMissing(path.join(source, entry), path.join(target, entry), reporter, dryRun, transaction);
    }
  } else writeIfMissing(target, fs.readFileSync(source), reporter, dryRun, transaction);
}

function stageCopyMissing(source, target, transaction) {
  const sourceMetadata = fs.lstatSync(source);
  if (sourceMetadata.isSymbolicLink()) {
    throw new Error(`Capability seed source is a symlink: ${source}`);
  }
  if (sourceMetadata.isDirectory()) {
    const targetMetadata = transaction.lstat(target);
    if (!targetMetadata) transaction.stageDirectory(target);
    else if (targetMetadata.isSymbolicLink() || !targetMetadata.isDirectory()) {
      throw new Error(`Capability seed target is unsafe: ${transaction.relative(target)}`);
    }
    for (const entry of fs.readdirSync(source)) {
      stageCopyMissing(path.join(source, entry), path.join(target, entry), transaction);
    }
    return;
  }
  if (!sourceMetadata.isFile()) {
    throw new Error(`Capability seed source is not a regular file: ${source}`);
  }
  if (!transaction.lstat(target)) transaction.stageWrite(target, fs.readFileSync(source));
}

function stageCapabilityReconciliation(vaultRoot, profile, authority, transaction) {
  for (const [room, definition] of Object.entries(portableContract.capabilities || {})) {
    const roomEnabled = capabilityEnabled(profile, room, definition);
    if (roomEnabled) {
      const roomSource = path.join(CAPABILITY_CATALOG, room);
      for (const relativeFolder of definition.folders || []) {
        stageCopyMissing(
          path.join(roomSource, 'folders', ...relativeFolder.split('/')),
          path.join(vaultRoot, ...relativeFolder.split('/')),
          transaction,
        );
      }
    }

    for (const skill of definition.skills || []) {
      const state = authority?.skill_targets?.[room]
        ?.find(item => item.skill === skill)?.state;
      if (typeof state !== 'string') {
        throw new Error(`Capability authority omitted transaction state for ${room}/${skill}`);
      }
      const pin = (definition.skill_sources || []).find(item => item.skill === skill);
      if (!pin || typeof pin.source_path !== 'string' || typeof pin.target_path !== 'string') {
        throw new Error(`Portable contract omitted the source authority for ${room}/${skill}`);
      }
      const source = path.resolve(__dirname, '..', ...pin.source_path.split('/'));
      const targetFile = path.join(vaultRoot, ...pin.target_path.split('/'));
      const targetDirectory = path.dirname(targetFile);
      if (roomEnabled) {
        if (state !== 'current') {
          transaction.stageDirectory(targetDirectory);
          transaction.stageWrite(targetFile, fs.readFileSync(source));
        }
      } else if (state !== 'missing') {
        transaction.stageDeleteFile(targetFile);
        transaction.stageRemoveDirectory(targetDirectory);
      }
    }
  }
}

function reconcileCapabilities(
  vaultRoot,
  profile,
  reporter,
  dryRun,
  authority = null,
  transaction = null,
) {
  if (!dryRun) {
    if (!transaction) throw new Error('Capability reconciliation requires a provision transaction');
    const start = transaction.actions.length;
    stageCapabilityReconciliation(vaultRoot, profile, authority, transaction);
    for (const action of transaction.actions.slice(start)) {
      if (action.kind === 'delete-file') {
        reporter.removed(action.path);
        continue;
      }
      if (action.expectedAbsent) reportMissingAncestors(action.path, reporter);
      reporter.created(action.path);
    }
    return { preflight: 'passed', planned: transaction.actions.length - start };
  }

  // A dry run reports the intended surfaces after the shared Python authority
  // has validated all pins and targets. It never copies or removes a skill.
  for (const [room, definition] of Object.entries(portableContract.capabilities || {})) {
    const roomEnabled = capabilityEnabled(profile, room, definition);
    const roomSource = path.join(CAPABILITY_CATALOG, room);
    if (roomEnabled) {
      for (const relativeFolder of definition.folders || []) {
        const target = path.join(vaultRoot, ...relativeFolder.split('/'));
        ensureDirectory(target, reporter, dryRun, transaction);
        copyMissing(
          path.join(roomSource, 'folders', ...relativeFolder.split('/')),
          target,
          reporter,
          dryRun,
          transaction,
        );
      }
      for (const skill of definition.skills || []) {
        const target = path.join(vaultRoot, '.claude', 'skills', skill);
        const skillFile = path.join(target, 'SKILL.md');
        const state = authority?.skill_targets?.[room]
          ?.find(item => item.skill === skill)?.state;
        if (typeof state !== 'string') {
          throw new Error(`Capability authority omitted dry-run state for ${room}/${skill}`);
        }
        if (state === 'missing') {
          ensureDirectory(target, reporter, true);
          reporter.created(skillFile);
        } else if (state === 'current') {
          reporter.skipped(target);
          reporter.skipped(skillFile);
        } else {
          reporter.created(skillFile);
        }
      }
    } else {
      // Room folders contain user content and are never deleted. Only release-owned
      // active skill copies are hidden when a room is switched off.
      for (const skill of definition.skills || []) {
        const target = path.join(vaultRoot, '.claude', 'skills', skill);
        const skillFile = path.join(target, 'SKILL.md');
        const state = authority?.skill_targets?.[room]
          ?.find(item => item.skill === skill)?.state;
        if (typeof state !== 'string') {
          throw new Error(`Capability authority omitted dry-run state for ${room}/${skill}`);
        }
        if (state !== 'missing') {
          reporter.removed(skillFile);
          reporter.removed(target);
        }
      }
    }
  }
}

function addCapabilityFolderTargets(source, targetRelative, add) {
  const metadata = fs.lstatSync(source);
  if (metadata.isSymbolicLink()) {
    throw new Error(`Capability seed source is a symlink: ${source}`);
  }
  if (metadata.isDirectory()) {
    for (const entry of fs.readdirSync(source)) {
      addCapabilityFolderTargets(
        path.join(source, entry),
        path.posix.join(targetRelative, entry),
        add,
      );
    }
    return;
  }
  if (!metadata.isFile()) {
    throw new Error(`Capability seed source is not a regular file: ${source}`);
  }
  add(targetRelative, 'file');
}

function provisionMutationTargets(vaultRoot, options) {
  const targets = [];
  const add = (relativePath, kind) => targets.push({ path: relativePath, kind });

  if (options.harnessOnly) {
    add('System/.dex/harness-profile.json', 'file');
  } else if (options.installConfigOnly) {
    add('.mcp.json', 'file');
    add('core/paths.json', 'file');
  } else if (options.lifecycleOnly) {
    add('System/user-profile.yaml', 'file');
    add('System/.dex', 'directory');
  } else {
    for (const relativePath of Object.values(contract.seed_files || {})) add(relativePath, 'file');
    for (const [room, definition] of Object.entries(portableContract.capabilities || {})) {
      for (const relativePath of definition.folders || []) {
        addCapabilityFolderTargets(
          path.join(CAPABILITY_CATALOG, room, 'folders', ...relativePath.split('/')),
          relativePath,
          add,
        );
      }
      for (const source of definition.skill_sources || []) add(source.target_path, 'file');
    }
    for (const [relativePath, kind] of [
      ['System/user-profile.yaml', 'file'],
      ['System/pillars.yaml', 'file'],
      ['System/.onboarding-complete', 'file'],
      ['System/.dex', 'directory'],
      ...(options.onboard ? [['System/.dex/harness-profile.json', 'file']] : []),
      ['CLAUDE.md', 'file'],
      ['.mcp.json', 'file'],
      ['core/paths.json', 'file'],
    ]) add(relativePath, kind);
  }

  if (options.sessionFile) {
    const sessionPath = path.resolve(options.sessionFile);
    const canonicalSession = path.join(vaultRoot, 'System', '.onboarding-session.json');
    if (sessionPath !== canonicalSession) {
      throw new Error('--session-file must be System/.onboarding-session.json inside the vault');
    }
    add('System/.onboarding-session.json', 'file');
  }

  return targets.filter((target, index, all) => all.findIndex(
    candidate => candidate.path === target.path && candidate.kind === target.kind,
  ) === index);
}

const SYSTEM_PYTHON_FALLBACK = process.platform === 'win32' ? 'python' : 'python3';
const PYTHON_MIN_VERSION_PROBE = 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 2)';

function isExecutablePython(candidate) {
  if (!candidate || !path.isAbsolute(candidate)) return false;
  try {
    fs.accessSync(candidate, fs.constants.X_OK);
    return fs.statSync(candidate).isFile();
  } catch (_) {
    return false;
  }
}

function vaultPython(vaultRoot) {
  const relative = process.platform === 'win32'
    ? path.join('.venv', 'Scripts', 'python.exe')
    : path.join('.venv', 'bin', 'python');
  const candidate = path.join(path.resolve(vaultRoot), relative);
  return isExecutablePython(candidate) ? candidate : null;
}

function systemPythonTooOld(python) {
  const probe = childProcess.spawnSync(
    python,
    ['-c', PYTHON_MIN_VERSION_PROBE],
    { encoding: 'utf8', timeout: 5000 },
  );
  return !probe.error && probe.status === 2;
}

function refuseSystemPython(python) {
  throw new Error(
    `Dex setup needs Python 3.11 or newer. ${python} is too old `
    + '(macOS still ships 3.9). Use the Python Dex already created in this vault, '
    + 'or install Python 3.11+ and run setup again.',
  );
}

function resolveStagePython(vaultRoot, envName) {
  const configured = String(process.env[envName] || process.env.DEX_PYTHON || '').trim();
  if (configured) return configured;
  const venv = vaultPython(vaultRoot);
  if (venv) return venv;
  const fallback = SYSTEM_PYTHON_FALLBACK;
  if (systemPythonTooOld(fallback)) refuseSystemPython(fallback);
  return fallback;
}

function routeCapabilityAuthority(
  vaultRoot,
  {
    preflightOnly = true,
    mutationTargets = [],
    targetsOnly = false,
    reportProfileAnswers = false,
  } = {},
) {
  const python = resolveStagePython(vaultRoot, 'DEX_CAPABILITY_PYTHON');
  const repoRoot = path.resolve(__dirname, '..');
  const separator = process.platform === 'win32' ? ';' : ':';
  const contractPath = process.env.DEX_CAPABILITY_CONTRACT_PATH
    || path.join(repoRoot, 'packages', 'dex-contracts', 'dist', 'portable-vault.contract.json');
  const result = childProcess.spawnSync(
    python,
    [
      path.join(repoRoot, 'core', 'capabilities.py'),
      targetsOnly ? '--preflight-mutation-targets' : (preflightOnly ? '--preflight' : '--reconcile'),
      '--vault',
      vaultRoot,
      '--contract',
      contractPath,
      '--mutation-targets-json',
      JSON.stringify(mutationTargets),
      ...(reportProfileAnswers ? ['--report-profile-answers'] : []),
    ],
    {
      cwd: repoRoot,
      encoding: 'utf8',
      env: {
        ...process.env,
        PYTHONPATH: process.env.PYTHONPATH
          ? `${repoRoot}${separator}${process.env.PYTHONPATH}`
          : repoRoot,
      },
    },
  );
  if (result.error) {
    throw new Error(`Capability source authority could not start: ${result.error.message}`);
  }
  if (result.status !== 0) {
    throw new Error(`Capability source authority refused provisioning: ${(result.stderr || result.stdout).trim()}`);
  }
  try {
    return JSON.parse(result.stdout);
  } catch (error) {
    debugCause('capability source authority returned non-JSON stdout', error);
    throw new Error('Capability source authority returned an invalid response');
  }
}

function routeProvisionTransaction(
  vaultRoot,
  { document = null, recoverOnly = false } = {},
) {
  if (recoverOnly === (document !== null)) {
    throw new Error('Provision transaction route requires exactly one mode');
  }
  const python = resolveStagePython(vaultRoot, 'DEX_PROVISION_PYTHON');
  const repoRoot = path.resolve(__dirname, '..');
  const separator = process.platform === 'win32' ? ';' : ':';
  const args = [
    path.join(repoRoot, 'core', 'provision_transaction.py'),
    '--vault',
    vaultRoot,
  ];
  if (recoverOnly) args.push('--recover');
  const result = childProcess.spawnSync(
    python,
    args,
    {
      cwd: repoRoot,
      encoding: 'utf8',
      input: recoverOnly ? '' : JSON.stringify(document),
      env: {
        ...process.env,
        PYTHONPATH: process.env.PYTHONPATH
          ? `${repoRoot}${separator}${process.env.PYTHONPATH}`
          : repoRoot,
      },
    },
  );
  if (result.error) {
    throw new Error(`Provision transaction service could not start: ${result.error.message}`);
  }
  if (result.status !== 0) {
    const detail = (result.stderr || result.stdout || result.signal || 'unknown failure').trim();
    throw new Error(`Provision transaction service refused provisioning: ${detail}`);
  }
  let parsed;
  try {
    parsed = JSON.parse(result.stdout);
  } catch (error) {
    debugCause('provision transaction service returned non-JSON stdout', error);
    throw new Error('Provision transaction service returned an invalid response');
  }
  if (!parsed || parsed.ok !== true) {
    throw new Error('Provision transaction service returned a non-success receipt');
  }
  return parsed;
}

function buildHarnessReceipt(vaultRoot, overlay) {
  if (!Array.isArray(overlay.harnesses) || overlay.harnesses.length === 0) return null;
  const python = resolveStagePython(vaultRoot, 'DEX_HARNESS_PYTHON');
  const repoRoot = path.resolve(__dirname, '..');
  const separator = process.platform === 'win32' ? ';' : ':';
  const result = childProcess.spawnSync(
    python,
    [
      '-m',
      'core.onboarding.harness_receipt',
      '--selected-json',
      JSON.stringify(overlay.harnesses),
      '--detected-json',
      JSON.stringify(overlay.harness_detected || []),
      '--source',
      overlay.harness_source || 'detected',
    ],
    {
      cwd: repoRoot,
      encoding: 'utf8',
      env: {
        ...process.env,
        PYTHONPATH: process.env.PYTHONPATH
          ? `${repoRoot}${separator}${process.env.PYTHONPATH}`
          : repoRoot,
      },
    },
  );
  if (result.error) {
    throw new Error(`Harness receipt authority could not start: ${result.error.message}`);
  }
  if (result.status !== 0) {
    throw new Error(`Harness receipt authority refused provisioning: ${(result.stderr || result.stdout).trim()}`);
  }
  let parsed;
  try {
    parsed = JSON.parse(result.stdout);
  } catch (error) {
    debugCause('harness receipt authority returned non-JSON stdout', error);
    throw new Error('Harness receipt authority returned an invalid response');
  }
  if (!parsed || parsed.schema_version !== 1) {
    throw new Error('Harness receipt authority returned an invalid response');
  }
  return `${JSON.stringify(parsed, null, 2)}\n`;
}

function pillarName(pillar) {
  return typeof pillar === 'string' ? pillar : String(pillar?.name || '');
}

function pillarDescription(pillar) {
  return typeof pillar === 'object' && pillar ? String(pillar.description || '') : '';
}

function pillarId(name) {
  return name.toLowerCase().replace(/ /g, '-').replace(/_/g, '-');
}

function canonicalPillar(pillar) {
  const name = pillarName(pillar).trim();
  if (!name) return null;
  const fromObject = pillar && typeof pillar === 'object' ? pillar : {};
  const existingId = typeof fromObject.id === 'string' ? fromObject.id.trim() : '';
  const result = {
    id: existingId || pillarId(name),
    name,
    description: pillarDescription(pillar),
  };
  if (fromObject.keywords !== undefined) {
    result.keywords = structuredClone(fromObject.keywords);
  }
  return result;
}

function canonicalPillars(list) {
  return (list || []).map(canonicalPillar).filter(Boolean);
}

function canonicalizeProfilePillars(profile) {
  if (profile && Array.isArray(profile.pillars)) {
    profile.pillars = canonicalPillars(profile.pillars);
  }
  return profile;
}

function tasksContent(pillars) {
  // Mirrors the shipped seed 03-Tasks/Tasks.md: priority-sectioned so the
  // Work MCP can derive priority from headings and file tasks by priority.
  let content = '# Tasks\n\nYour task backlog organized by priority.\n\n'
    + '## This Week\n\n<!-- Tasks promoted to this week\'s focus -->\n\n'
    + '## P0 - Urgent (max 3)\n\n<!-- Critical items that must be done today/tomorrow -->\n\n'
    + '## P1 - Important (max 5)\n\n<!-- Important items for this week -->\n\n'
    + '## P2 - Normal (max 10)\n\n<!-- Standard priority items -->\n\n'
    + '## P3 - Backlog\n\n<!-- Lower priority items, someday/maybe -->\n\n'
    + '---\n\n## Task Format\n\n```\n'
    + '- [ ] **Task title** ^task-YYYYMMDD-XXX\n'
    + '\t- Context or notes\n'
    + '\t- Pillar: Pillar Name | Priority: P2 | Due: 2026-01-31\n'
    + '- [/] Started task\n'
    + '- [b] Blocked task (note blocker)\n'
    + '- [x] Completed task\n'
    + '```\n\n## Pillars\n\n';
  const names = (pillars || []).map(pillarName).filter(Boolean);
  if (names.length) {
    content += 'Tasks should align to your strategic pillars:\n\n';
    for (const name of names) content += `- ${name}\n`;
  } else {
    content += 'Tasks should align to your strategic pillars (configured during `/setup`).\n';
  }
  return content;
}

function weekPrioritiesContent() {
  return '# Week Priorities\n\n*Updated: Week of [date]*\n\n## This Week\'s Focus\n\n'
    + '### Top 3 Priorities\n\n1. \n2. \n3. \n\n---\n\n';
}

function updateClaudeContent(content, profile) {
  if (!content.includes('## User Profile')) return content;
  const names = (profile.pillars || []).map(pillarName).filter(Boolean);
  let section = '## User Profile\n\n<!-- Updated during onboarding -->\n'
    + `**Name:** ${profile.name || 'Not configured'}\n`
    + `**Role:** ${profile.role || 'Not configured'}\n`
    + `**Company Size:** ${profile.company_size || 'Not configured'}\n`
    + `**Working Style:** ${profile.communication?.formality || 'Not configured'}\n`
    + '**Pillars:**\n';
  for (const name of names) section += `- ${name}\n`;
  return content.replace(/## User Profile.*?---/s, `${section}\n---`);
}

function configuredMcp(vaultRoot) {
  const examplePath = path.join(vaultRoot, 'System', '.mcp.json.example');
  let source = fs.readFileSync(examplePath, 'utf8').replaceAll(
    '{{VAULT_PATH}}',
    jsonEscapeVaultPath(vaultRoot),
  );
  if (process.platform === 'win32') {
    source = source.replaceAll('.venv/bin/python', '.venv/Scripts/python.exe');
  }
  const config = JSON.parse(source);
  if (config.mcpServers && typeof config.mcpServers === 'object') {
    for (const [name, server] of Object.entries(config.mcpServers)) {
      const unresolved = Object.values(server?.env || {}).some(value => String(value).includes('{{'));
      if (name.startsWith('_') || unresolved) delete config.mcpServers[name];
    }
  }
  return config;
}

const LIFECYCLE_ADOPTION = String.raw`
import json
import sys
from pathlib import Path

from core.lifecycle import service
from core.lifecycle.catalog import load_catalog_payload_sources

vault = Path(sys.argv[1])
preview_only = sys.argv[3] == "preview-only"
compatibility = (
    (
        service._preview_missing_companies_default(vault)
        if preview_only
        else service._pin_missing_companies_default(vault)
    )
    if sys.argv[2] == "pin-companies"
    else {"pinned": False, "receipt": None, "preview": None, "states": {}}
)
if preview_only:
    print(json.dumps({
        "ok": True,
        "api_version": service.api_version,
        "previewed": [],
        "receipt": None,
        "compatibility_pinned": compatibility["pinned"],
        "compatibility_receipt": None,
        "compatibility_preview": compatibility.get("preview"),
        "compatibility_states": compatibility["states"],
        "skipped": "dry-run",
    }))
    raise SystemExit(0)
catalog = vault / "System/.release-catalog.json"
if not catalog.is_file():
    print(json.dumps({
        "ok": True,
        "api_version": service.api_version,
        "previewed": [],
        "receipt": None,
        "compatibility_pinned": compatibility["pinned"],
        "compatibility_receipt": compatibility["receipt"],
        "compatibility_preview": None,
        "compatibility_states": compatibility["states"],
        "skipped": "no-release-catalog",
    }))
    raise SystemExit(0)

inventory = service.build_inventory_and_plan(vault)
payload_sources = load_catalog_payload_sources(vault)
optional_targets = {
    target
    for target, mapping in payload_sources.items()
    if mapping.source_path != target
}
requested = sorted(
    item["item_id"]
    for item in inventory["plan"]["items"]
    if item["action"] == "adopt"
    and not any(
        path in optional_targets
        for reason in item["reasons"]
        for path in reason["paths"]
    )
)
receipt = None
if requested:
    preview = service.build_and_preview_adoption(vault, vault, requested)
    receipt = service.execute_approved_adoption(
        vault,
        vault,
        preview["preview"],
        preview["approval_token"],
    )["receipt"]
print(json.dumps({
    "ok": True,
    "api_version": service.api_version,
    "previewed": requested,
    "receipt": receipt,
    "compatibility_pinned": compatibility["pinned"],
    "compatibility_receipt": compatibility["receipt"],
    "compatibility_preview": None,
    "compatibility_states": compatibility["states"],
}))
`;

function routeAdoptionThroughLifecycleService(
  vaultRoot,
  { pinCompanies = true, previewOnly = false } = {},
) {
  const python = resolveStagePython(vaultRoot, 'DEX_LIFECYCLE_PYTHON');
  const repoRoot = path.resolve(__dirname, '..');
  const separator = process.platform === 'win32' ? ';' : ':';
  const result = childProcess.spawnSync(
    python,
    [
      '-c',
      LIFECYCLE_ADOPTION,
      vaultRoot,
      pinCompanies ? 'pin-companies' : 'skip-companies',
      previewOnly ? 'preview-only' : 'execute',
    ],
    {
      cwd: repoRoot,
      encoding: 'utf8',
      env: {
        ...process.env,
        PYTHONPATH: process.env.PYTHONPATH
          ? `${repoRoot}${separator}${process.env.PYTHONPATH}`
          : repoRoot,
      },
    },
  );
  if (result.error) throw new Error(`Lifecycle service could not start: ${result.error.message}`);
  if (result.status !== 0) {
    throw new Error(`Lifecycle service refused adoption: ${(result.stderr || result.stdout).trim()}`);
  }
  let parsed;
  try {
    parsed = JSON.parse(result.stdout);
  } catch (error) {
    debugCause('lifecycle service returned non-JSON stdout', error);
    throw new Error('Lifecycle service returned an invalid adoption receipt');
  }
  if (!parsed || parsed.ok !== true) {
    throw new Error('Lifecycle service returned a non-success receipt');
  }
  return parsed;
}

function mergeMcp(existing, generated) {
  if (!existing || typeof existing !== 'object' || Array.isArray(existing)) {
    throw new Error('Existing .mcp.json must contain a JSON object');
  }
  if (existing.mcpServers === undefined) existing.mcpServers = {};
  if (!existing.mcpServers || typeof existing.mcpServers !== 'object' || Array.isArray(existing.mcpServers)) {
    throw new Error('Existing .mcp.json mcpServers must contain a JSON object');
  }
  for (const [name, server] of Object.entries(generated.mcpServers || {})) {
    if (!Object.prototype.hasOwnProperty.call(existing.mcpServers, name)) existing.mcpServers[name] = server;
  }
  return existing;
}

function pathExports(vaultRoot) {
  const result = {
    _comment: 'Generated by core/provision.cjs; python3 core/paths.py regenerates this file authoritatively.',
  };
  for (const [name, relativePath] of Object.entries(contract.path_exports)) {
    result[name] = relativePath ? path.join(vaultRoot, ...relativePath.split('/')) : vaultRoot;
  }
  return result;
}

function verifyShipped(vaultRoot) {
  return contract.minimal_shipped.filter(relativePath => {
    const clean = relativePath.endsWith('/') ? relativePath.slice(0, -1) : relativePath;
    const target = path.join(vaultRoot, ...clean.split('/'));
    if (!fs.existsSync(target)) return true;
    return relativePath.endsWith('/') && !fs.statSync(target).isDirectory();
  });
}

function provisionInstallerConfig(options, vaultRoot, reporter, transaction = null) {
  const mcpPath = path.join(vaultRoot, '.mcp.json');
  if (fs.existsSync(mcpPath)) {
    reporter.skipped(mcpPath);
  } else {
    const mcp = configuredMcp(vaultRoot);
    if (options.enableQmd === true) {
      mcp.mcpServers ||= {};
      // Nothing answers there, so qmd's query tool cannot start a model download unasked.
      const nowhere = 'http://127.0.0.1:9/';
      mcp.mcpServers.qmd = {
        command: 'qmd',
        args: ['mcp'],
        env: { HF_ENDPOINT: nowhere, MODEL_ENDPOINT: nowhere },
      };
    }
    writeIfMissing(
      mcpPath,
      `${JSON.stringify(mcp, null, 2)}\n`,
      reporter,
      options.dryRun,
      transaction,
    );
  }
  writeIfChanged(
    path.join(vaultRoot, 'core', 'paths.json'),
    `${JSON.stringify(pathExports(vaultRoot), null, 2)}\n`,
    reporter,
    options.dryRun,
    transaction,
  );
  reporter.summary.bootstrap_executor = 'provision-contract';
  return reporter.summary;
}

function buildMutationReceipt(reporter, options) {
  const lifecycleReceipts = [
    reporter.summary.lifecycle_executor?.compatibility_receipt,
    reporter.summary.lifecycle_executor?.receipt,
  ].filter(Boolean);
  const lifecycleTransactionIds = lifecycleReceipts
    .map(receipt => receipt.transaction_id)
    .filter(Boolean);
  const lifecycleDeclaredPaths = lifecycleReceipts.flatMap(
    receipt => receipt.declared_paths
      || (receipt.files_written || []).map(file => file.path),
  );
  const provisionReceipt = reporter.summary.provision_transaction?.receipt || null;
  const provisionDeclaredPaths = reporter.summary.provision_transaction?.declared_paths
    || provisionReceipt?.declared_paths
    || [];
  const failedProvisionDeclaredPaths = (
    reporter.summary.provision_transaction_failure?.declared_paths || []
  );
  const observedCommittedTransactionIds = (
    reporter.summary.provision_recovery?.committed_transaction_ids || []
  );
  const recoveredProvisionTransactionIds = (
    reporter.summary.provision_recovery?.committed_transactions || []
  )
    .filter(transaction => transaction.operation === 'onboarding-provision')
    .map(transaction => transaction.transaction_id);
  const provisionTransactionIds = [...new Set([
    ...recoveredProvisionTransactionIds,
    ...(provisionReceipt?.transaction_id ? [provisionReceipt.transaction_id] : []),
  ])];
  return {
    executor: options.harnessOnly
      ? 'harness-receipt-provision-contract'
      : (options.adopt || options.onboard
        ? 'lifecycle-service+provision-contract'
        : 'provision-contract-bootstrap'),
    declared_paths: [...new Set([
      ...reporter.summary.created,
      ...reporter.summary.removed,
      ...lifecycleDeclaredPaths,
      ...provisionDeclaredPaths,
      ...failedProvisionDeclaredPaths,
    ])].sort(),
    lifecycle_transaction_id: lifecycleTransactionIds[0] || null,
    lifecycle_transaction_ids: lifecycleTransactionIds,
    provision_transaction_id: provisionReceipt?.transaction_id
      || recoveredProvisionTransactionIds.at(-1)
      || null,
    provision_transaction_ids: provisionTransactionIds,
    observed_committed_transaction_ids: observedCommittedTransactionIds,
    transaction_ids: [...new Set([
      ...observedCommittedTransactionIds,
      ...lifecycleTransactionIds,
      ...(provisionReceipt?.transaction_id ? [provisionReceipt.transaction_id] : []),
    ])],
  };
}

function provision(options) {
  const vaultRoot = path.resolve(options.path);
  const reporter = createReporter(vaultRoot, options.dryRun === true);
  const missing = verifyShipped(vaultRoot);
  if (missing.length) {
    reporter.error(`Missing required shipped paths: ${missing.join(', ')}`);
    return reporter.summary;
  }

  let mutationTargets;
  try {
    mutationTargets = provisionMutationTargets(vaultRoot, options);
  } catch (error) {
    reporter.error(error.message);
    return reporter.summary;
  }

  if (options.harnessOnly) {
    const incompatible = [
      options.adopt && '--adopt',
      options.onboard && '--onboard',
      options.installConfigOnly && '--install-config-only',
      options.lifecycleOnly && '--lifecycle-only',
      options.sessionFile && '--session-file',
    ].filter(Boolean);
    if (incompatible.length > 0) {
      reporter.error(`--harness-only cannot be combined with ${incompatible.join(', ')}`);
      reporter.summary.mutation_receipt = buildMutationReceipt(reporter, options);
      return reporter.summary;
    }
    try {
      const marker = fs.lstatSync(path.join(vaultRoot, 'System', '.onboarding-complete'));
      if (marker.isSymbolicLink() || !marker.isFile()) throw new Error('unsafe marker');
    } catch (_) {
      reporter.error('--harness-only requires a completed onboarding vault');
      reporter.summary.mutation_receipt = buildMutationReceipt(reporter, options);
      return reporter.summary;
    }
  }

  if (!options.dryRun) {
    try {
      reporter.summary.provision_recovery = routeProvisionTransaction(
        vaultRoot,
        { recoverOnly: true },
      );
    } catch (error) {
      reporter.error(error.message);
      reporter.summary.mutation_receipt = buildMutationReceipt(reporter, options);
      return reporter.summary;
    }
  }

  if (options.harnessOnly) {
    let transaction = null;
    try {
      const overlay = loadHarnessReceiptOverlay(options.profile);
      const content = buildHarnessReceipt(vaultRoot, overlay);
      if (content === null) throw new Error('Harness receipt authority returned no receipt');
      transaction = options.dryRun ? null : new ProvisionTransaction(vaultRoot);
      writeIfChanged(
        path.join(vaultRoot, 'System', '.dex', 'harness-profile.json'),
        content,
        reporter,
        options.dryRun,
        transaction,
      );
      if (transaction) reporter.summary.provision_transaction = transaction.commit();
    } catch (error) {
      if (transaction) rollbackProvision(transaction, reporter, error);
      else reporter.error(error.message);
    }
    reporter.summary.mutation_receipt = buildMutationReceipt(reporter, options);
    return reporter.summary;
  }

  if (options.installConfigOnly) {
    const transaction = options.dryRun ? null : new ProvisionTransaction(vaultRoot);
    try {
      reporter.summary.capability_authority = routeCapabilityAuthority(
        vaultRoot,
        { mutationTargets, targetsOnly: true },
      );
      const summary = provisionInstallerConfig(options, vaultRoot, reporter, transaction);
      if (transaction) summary.provision_transaction = transaction.commit();
      summary.mutation_receipt = buildMutationReceipt(reporter, options);
      return summary;
    } catch (error) {
      if (transaction) rollbackProvision(transaction, reporter, error);
      else reporter.error(error.message);
      reporter.summary.mutation_receipt = buildMutationReceipt(reporter, options);
      return reporter.summary;
    }
  }

  if (options.lifecycleOnly) {
    if (!options.adopt) {
      reporter.error('--lifecycle-only requires --adopt');
      return reporter.summary;
    }
    try {
      reporter.summary.capability_authority = routeCapabilityAuthority(
        vaultRoot,
        { preflightOnly: true, mutationTargets },
      );
      reporter.summary.lifecycle_executor = routeAdoptionThroughLifecycleService(
        vaultRoot,
        { previewOnly: options.dryRun },
      );
      const lifecycleReceipts = [
        reporter.summary.lifecycle_executor.compatibility_receipt,
        reporter.summary.lifecycle_executor.receipt,
      ].filter(Boolean);
      const lifecycleDeclaredPaths = lifecycleReceipts.flatMap(
        receipt => receipt.declared_paths
          || (receipt.files_written || []).map(file => file.path),
      );
      const compatibilityPreviewPaths = (
        reporter.summary.lifecycle_executor.compatibility_preview?.writes || []
      ).map(write => write.path);
      const lifecycleTransactionIds = lifecycleReceipts
        .map(receipt => receipt.transaction_id)
        .filter(Boolean);
      reporter.summary.mutation_receipt = {
        executor: 'lifecycle-service',
        declared_paths: [...lifecycleDeclaredPaths, ...compatibilityPreviewPaths]
          .filter((file, index, files) => files.indexOf(file) === index)
          .sort(),
        lifecycle_transaction_id: lifecycleTransactionIds[0] || null,
        lifecycle_transaction_ids: lifecycleTransactionIds,
      };
      reporter.summary.compatibility_pins = reporter.summary.lifecycle_executor.compatibility_pinned
        ? ['companies']
        : [];
    } catch (error) {
      reporter.error(error.message);
    }
    return reporter.summary;
  }

  let provisionTransaction = null;
  try {
    const capabilityAuthority = routeCapabilityAuthority(
      vaultRoot,
      {
        preflightOnly: true,
        mutationTargets,
        reportProfileAnswers: options.onboard === true,
      },
    );
    reporter.summary.capability_authority = capabilityAuthority;
    if (options.adopt || options.onboard) {
      if (options.sessionFile) {
        const sessionPath = path.resolve(options.sessionFile);
        const markerPath = path.join(vaultRoot, 'System', '.onboarding-complete');
        if (!fs.existsSync(markerPath) && !fs.existsSync(sessionPath)) {
          throw new Error(
            'Onboarding finalization requires its session until the completion marker exists',
          );
        }
      }
      reporter.summary.lifecycle_executor = routeAdoptionThroughLifecycleService(
        vaultRoot,
        {
          pinCompanies: options.adopt === true,
          previewOnly: options.dryRun === true,
        },
      );
    }
    const overlay = loadProfileOverlay(options.profile);
    const templatePath = path.join(vaultRoot, 'System', 'user-profile-template.yaml');
    const template = yamlLib().load(fs.readFileSync(templatePath, 'utf8')) || {};
    const freshProfile = buildFreshProfile(template, overlay);
    const profilePath = path.join(vaultRoot, 'System', 'user-profile.yaml');
    const markerPath = path.join(vaultRoot, 'System', '.onboarding-complete');
    const onboardingCompleted = fs.existsSync(markerPath);
    // A folder Dex Desktop set up holds saved settings without the marker.
    // Recovery above has already rolled back anything an interrupted setup
    // wrote, so a profile holding saved settings was never left by a crash.
    let carriedFrom = null;
    if (onboardingCompleted) carriedFrom = 'completion-marker';
    else if (capabilityAuthority.profile_holds_answers === true) carriedFrom = 'filled-in-profile';
    let profile = freshProfile;
    let profileMode = 'create';
    provisionTransaction = options.dryRun ? null : new ProvisionTransaction(vaultRoot);

    if (fs.existsSync(profilePath)) {
      profile = yamlLib().load(fs.readFileSync(profilePath, 'utf8')) || {};
      if (options.adopt) {
        profile.capabilities ||= {};
        for (const [room, enabled] of Object.entries(
          reporter.summary.lifecycle_executor?.compatibility_states || {},
        )) {
          profile.capabilities[room] ||= {};
          profile.capabilities[room].enabled = enabled;
        }
      }
      if (options.onboard) {
        // 'replace' is left for a profile that holds no answers, such as an
        // untouched copy of the template.
        profileMode = carriedFrom ? 'merge' : 'replace';
        profile = carriedFrom
          ? carryForwardProfile(profile, template, overlay)
          : freshProfile;
        canonicalizeProfilePillars(profile);
        writeIfChanged(
          profilePath,
          yamlLib().dump(profile, { sortKeys: false, lineWidth: -1 }),
          reporter,
          options.dryRun,
          provisionTransaction,
        );
      } else if (options.adopt) {
        // Never inject entity_creation into an existing vault: a vault that
        // predates this key must keep the engine's suggest default, not be
        // flipped to auto-create. Only fresh provisions opt into auto.
        const gapDefaults = structuredClone(freshProfile);
        delete gapDefaults.entity_creation;
        delete gapDefaults.working_week;
        for (const [room, definition] of Object.entries(portableContract.capabilities || {})) {
          const explicit = profile.capabilities?.[room]?.enabled;
          if (typeof explicit === 'boolean') continue;
          const legacy = typeof definition.config === 'string'
            ? profile?.[definition.config]?.enabled
            : undefined;
          if (typeof legacy === 'boolean') {
            gapDefaults.capabilities[room].enabled = legacy;
          }
        }
        if (deepFillMissing(profile, gapDefaults)) {
          writeIfChanged(
            profilePath,
            yamlLib().dump(profile, { sortKeys: false, lineWidth: -1 }),
            reporter,
            options.dryRun,
            provisionTransaction,
          );
        } else reporter.skipped(profilePath);
      } else reporter.skipped(profilePath);
    } else {
      canonicalizeProfilePillars(freshProfile);
      writeIfMissing(
        profilePath,
        yamlLib().dump(freshProfile, { sortKeys: false, lineWidth: -1 }),
        reporter,
        options.dryRun,
        provisionTransaction,
      );
    }
    if (Array.isArray(profile.pillars)) {
      profile.pillars = canonicalPillars(profile.pillars);
    }
    if (options.onboard) {
      reporter.summary.profile_plan = {
        mode: profileMode,
        carried_from: profileMode === 'merge' ? carriedFrom : null,
        profile: structuredClone(profile),
      };
    }

    reconcileCapabilities(
      vaultRoot,
      profile,
      reporter,
      options.dryRun,
      capabilityAuthority,
      provisionTransaction,
    );

    const tasksPath = path.join(vaultRoot, ...contract.seed_files.tasks.split('/'));
    writeIfMissing(
      tasksPath,
      tasksContent(profile.pillars),
      reporter,
      options.dryRun,
      provisionTransaction,
    );
    const prioritiesPath = path.join(vaultRoot, ...contract.seed_files.week_priorities.split('/'));
    writeIfMissing(
      prioritiesPath,
      weekPrioritiesContent(),
      reporter,
      options.dryRun,
      provisionTransaction,
    );

    const pillarsPath = path.join(vaultRoot, 'System', 'pillars.yaml');
    const pillars = canonicalPillars(profile.pillars);
    const pillarsDocument = { pillars };
    if (options.onboard && carriedFrom && fs.existsSync(pillarsPath)) {
      // A kept pillar keeps its curated metadata; a rewrite that dropped
      // keywords would kill pillar inference until they were hand-restored.
      let existingPillarsDocument = {};
      try {
        const parsed = yamlLib().load(fs.readFileSync(pillarsPath, 'utf8'));
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
          existingPillarsDocument = parsed;
        }
      } catch (_) { /* unreadable file contributes nothing */ }
      const priorByName = new Map();
      for (const prior of Array.isArray(existingPillarsDocument.pillars)
        ? existingPillarsDocument.pillars
        : []) {
        if (prior && typeof prior === 'object' && prior.name) {
          priorByName.set(String(prior.name).toLowerCase(), prior);
        }
      }
      for (const pillar of pillars) {
        const prior = priorByName.get(pillar.name.toLowerCase());
        if (!prior) continue;
        if (prior.keywords !== undefined) pillar.keywords = structuredClone(prior.keywords);
        if (!pillar.description && typeof prior.description === 'string' && prior.description) {
          pillar.description = prior.description;
        }
      }
      if (existingPillarsDocument.priority_limits !== undefined) {
        pillarsDocument.priority_limits = structuredClone(existingPillarsDocument.priority_limits);
      }
    }
    const pillarsContent = yamlLib().dump(pillarsDocument, { sortKeys: false, lineWidth: -1 });
    if (options.onboard) {
      reporter.summary.pillars_plan = structuredClone(pillarsDocument);
      writeIfChanged(
        pillarsPath,
        pillarsContent,
        reporter,
        options.dryRun,
        provisionTransaction,
      );
    } else {
      writeIfMissing(
        pillarsPath,
        pillarsContent,
        reporter,
        options.dryRun,
        provisionTransaction,
      );
    }

    const claudePath = path.join(vaultRoot, 'CLAUDE.md');
    if (fs.existsSync(claudePath)) {
      const current = fs.readFileSync(claudePath, 'utf8');
      writeIfChanged(
        claudePath,
        updateClaudeContent(current, profile),
        reporter,
        options.dryRun,
        provisionTransaction,
      );
    }

    const mcpPath = path.join(vaultRoot, '.mcp.json');
    let mcp = configuredMcp(vaultRoot);
    if (fs.existsSync(mcpPath)) {
      const existing = JSON.parse(fs.readFileSync(mcpPath, 'utf8'));
      mcp = mergeMcp(existing, mcp);
    }
    writeIfChanged(
      mcpPath,
      `${JSON.stringify(mcp, null, 2)}\n`,
      reporter,
      options.dryRun,
      provisionTransaction,
    );

    const pathsPath = path.join(vaultRoot, 'core', 'paths.json');
    writeIfChanged(
      pathsPath,
      `${JSON.stringify(pathExports(vaultRoot), null, 2)}\n`,
      reporter,
      options.dryRun,
      provisionTransaction,
    );

    const harnessReceiptContent = options.onboard ? buildHarnessReceipt(vaultRoot, overlay) : null;
    if (harnessReceiptContent !== null) {
      writeIfChanged(
        path.join(vaultRoot, 'System', '.dex', 'harness-profile.json'),
        harnessReceiptContent,
        reporter,
        options.dryRun,
        provisionTransaction,
      );
    }
    const packagePath = path.join(vaultRoot, 'package.json');
    let version = null;
    try { version = JSON.parse(fs.readFileSync(packagePath, 'utf8')).version || null; } catch (_) { /* optional */ }
    if (options.onboard && onboardingCompleted) {
      // Re-finalizing over a completed vault refreshes the marker's identity
      // fields while retaining the original completed_at, so vault age stays
      // anchored to the first onboarding. Skipped when nothing changed, so
      // repeated finalization converges.
      let existingMarker = {};
      try {
        const parsed = JSON.parse(fs.readFileSync(markerPath, 'utf8'));
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
          existingMarker = parsed;
        }
      } catch (_) { /* rebuilt from current answers below */ }
      const identity = {
        user_name: profile.name || '',
        role: profile.role || '',
        email_domain: profile.email_domain || '',
        has_pillars: pillars.length > 0,
        version,
      };
      const identityChanged = Object.entries(identity)
        .some(([key, value]) => existingMarker[key] !== value);
      if (identityChanged) {
        writeIfChanged(
          markerPath,
          `${JSON.stringify({
            ...existingMarker,
            completed: true,
            completed_at: existingMarker.completed_at || new Date().toISOString(),
            provisioned_by: 'core/provision.cjs',
            ...identity,
            last_reconfigured_at: new Date().toISOString(),
          }, null, 2)}\n`,
          reporter,
          options.dryRun,
          provisionTransaction,
        );
      } else reporter.skipped(markerPath);
    } else {
      writeIfMissing(
        markerPath,
        `${JSON.stringify({
          completed: true,
          completed_at: new Date().toISOString(),
          provisioned_by: 'core/provision.cjs',
          adopted: options.adopt === true,
          version,
          ...(options.onboard ? {
            user_name: profile.name || '',
            role: profile.role || '',
            email_domain: profile.email_domain || '',
            has_pillars: pillars.length > 0,
            phase2_completed: false,
            pre_analysis_deferred: true,
          } : {}),
        }, null, 2)}\n`,
        reporter,
        options.dryRun,
        provisionTransaction,
      );
    }

    if (options.sessionFile) {
      const sessionPath = path.resolve(options.sessionFile);
      const relativeSession = path.relative(vaultRoot, sessionPath);
      if (
        relativeSession.startsWith(`..${path.sep}`)
        || relativeSession === '..'
        || path.isAbsolute(relativeSession)
      ) throw new Error('--session-file must stay inside the vault');
      if (fs.existsSync(sessionPath)) {
        if (fs.lstatSync(sessionPath).isSymbolicLink() || !fs.statSync(sessionPath).isFile()) {
          throw new Error('--session-file must name a regular file');
        }
        if (!options.dryRun) {
          provisionTransaction.stageDeleteFile(sessionPath);
        }
        reporter.removed(sessionPath);
      } else reporter.skipped(sessionPath);
    }

    if (provisionTransaction) {
      reporter.summary.provision_transaction = provisionTransaction.commit();
    }
  } catch (error) {
    if (provisionTransaction) rollbackProvision(provisionTransaction, reporter, error);
    else reporter.error(error.message);
  }

  reporter.summary.mutation_receipt = buildMutationReceipt(reporter, options);

  return reporter.summary;
}

function printSummary(summary, asJson) {
  if (asJson) {
    process.stdout.write(`${JSON.stringify(summary)}\n`);
    return;
  }
  process.stdout.write(`Dex vault provision ${summary.ok ? 'complete' : 'failed'}${summary.dry_run ? ' (dry run)' : ''}\n`);
  process.stdout.write(`  Path: ${summary.path}\n`);
  process.stdout.write(`  Created: ${summary.created.length}\n`);
  process.stdout.write(`  Skipped existing: ${summary['skipped-existing'].length}\n`);
  process.stdout.write(`  Errors: ${summary.errors.length}\n`);
  for (const error of summary.errors) process.stdout.write(`    - ${error}\n`);
  if (summary.lifecycle_executor) {
    const lifecycle = summary.lifecycle_executor;
    process.stdout.write(`  Lifecycle API: ${lifecycle.api_version || 'not activated'}\n`);
    process.stdout.write(`  Items previewed: ${(lifecycle.previewed || []).length}\n`);
    if (lifecycle.receipt) {
      process.stdout.write(`  Transaction receipt: ${lifecycle.receipt.transaction_id}\n`);
      process.stdout.write(`  Receipt-declared files: ${lifecycle.receipt.files_written.length}\n`);
    } else if (lifecycle.skipped) {
      process.stdout.write(`  Lifecycle route: ${lifecycle.skipped}\n`);
    }
  }
}

function usage() {
  return 'Usage: node core/provision.cjs --path <vault> [--profile <file.json>] [--adopt|--onboard|--harness-only] [--session-file <path>] [--install-config-only] [--lifecycle-only] [--enable-qmd] [--dry-run] [--json]\n';
}

if (require.main === module) {
  try {
    const options = parseArgs(process.argv.slice(2));
    if (options.help) {
      process.stdout.write(usage());
    } else {
      const summary = provision(options);
      printSummary(summary, options.json);
      if (!summary.ok) process.exitCode = 1;
    }
  } catch (error) {
    process.stderr.write(`${error.message}\n${usage()}`);
    process.exitCode = 1;
  }
}

module.exports = {
  contract,
  configuredMcp,
  deepFillMissing,
  jsonEscapeVaultPath,
  parseArgs,
  pathExports,
  provisionMutationTargets,
  provision,
  resolveStagePython,
  vaultPython,
  routeAdoptionThroughLifecycleService,
  routeCapabilityAuthority,
  reconcileCapabilities,
  updateClaudeContent,
};
