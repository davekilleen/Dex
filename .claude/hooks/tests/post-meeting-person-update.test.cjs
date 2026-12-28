const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const {
  installEntityEngineStub,
} = require('../../../.scripts/lib/tests/entity-engine-test-helper.cjs');
const {
  parseEntityPage,
} = require('../../../.scripts/lib/entity-pages.cjs');
const {
  processEntityCreation,
} = require('../../../.scripts/meeting-intel/lib/entity-creation.cjs');

const HOOK = path.resolve(__dirname, '../post-meeting-person-update.cjs');
// The row for meetingNote()'s default note on a person page, which sits three
// folders down. 'attendees update an existing machine region and
// last_interaction' owns it; other tests read it to see the meeting landed.
const ROADMAP_ROW = '- [Roadmap Review](../../../00-Inbox/Meetings/roadmap.md) — 2026-07-10';

function createVault(t) {
  const vault = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-person-update-'));
  for (const directory of [
    '00-Inbox/Meetings',
    '05-Areas/People/Internal',
    '05-Areas/People/External',
    '05-Areas/People/CPO_Network',
    '05-Areas/Companies',
  ]) fs.mkdirSync(path.join(vault, directory), { recursive: true });
  installEntityEngineStub(vault);
  t.after(() => fs.rmSync(vault, { recursive: true, force: true }));
  return vault;
}

function runHook(vault, payload, extraEnv = {}) {
  return spawnSync(process.execPath, [HOOK], {
    cwd: vault,
    encoding: 'utf8',
    env: {
      ...process.env,
      CLAUDE_PROJECT_DIR: vault,
      DEX_HOOK_DEBUG: '1',
      DEX_PYTHON: path.join(vault, 'entity-engine-test-python'),
      PATH: '/usr/bin:/bin',
      VAULT_PATH: vault,
      ...extraEnv,
    },
    input: typeof payload === 'string' ? payload : JSON.stringify(payload),
  });
}

function personPage(name, region = true) {
  return [
    '---',
    'type: person',
    `name: ${name}`,
    'last_interaction: 2026-01-01',
    '---',
    `# ${name}`,
    '',
    region ? '## Recent Interactions' : '## Meetings',
    '',
    ...(region ? ['<!-- dex:auto:recent-interactions -->', '<!-- /dex:auto -->'] : ['- Older meeting']),
    '',
  ].join('\n');
}

function meetingNote(vault, name = 'roadmap.md', granolaId = null, extraFrontmatter = []) {
  const meeting = path.join(vault, '00-Inbox', 'Meetings', name);
  fs.mkdirSync(path.dirname(meeting), { recursive: true });
  fs.writeFileSync(meeting, [
    '---',
    'title: Roadmap Review',
    'date: 2026-07-10',
    ...(granolaId ? [`granola_id: ${granolaId}`] : []),
    ...extraFrontmatter,
    'attendees:',
    '  - name: Alice Smith',
    '    email: alice@example.com',
    '    location: internal',
    '---',
    '# Notes',
    '',
  ].join('\n'));
  return meeting;
}

// Finds a row's link as a Markdown reader does. A closing square bracket pairs
// with the nearest opener still waiting, and the pair is a link only when a
// target in round brackets follows at once; a backslash makes the character
// after it plain. Gives the words the link shows and its target, which ends at
// the first space, or null for a row a reader shows as raw text.
function rowLink(row) {
  const openers = [];
  for (let at = 0; at < row.length; at += 1) {
    if (row[at] === '\\') at += 1;
    else if (row[at] === '[') openers.push(at);
    else if (row[at] === ']' && openers.length > 0) {
      const opener = openers.pop();
      const target = /^\(((?:[^\s()]|\([^\s()]*\))+)\)/.exec(row.slice(at + 1));
      if (target) {
        return {
          words: row.slice(opener + 1, at).replace(/\\([\\[\]])/g, '$1'),
          target: target[1],
        };
      }
    }
  }
  return null;
}

// Follows each meeting row's link as a Markdown reader does: the target is
// percent-decoded and is looked for from the page's own folder. Gives the
// words each row's link shows with the vault path it reaches, or null when it
// reaches no file. A row with no link is given whole, with null.
function whereMeetingRowsLead(vault, person) {
  return fs.readFileSync(person, 'utf8')
    .split('\n')
    .filter((row) => row.startsWith('- ['))
    .map((row) => {
      const link = rowLink(row);
      if (!link) return [row, null];
      const note = path.resolve(path.dirname(person), decodeURIComponent(link.target));
      const fromVault = path.relative(vault, note).split(path.sep).join('/');
      const found = !fromVault.startsWith('..') && fs.existsSync(note) && fs.statSync(note).isFile();
      return [link.words, found ? fromVault : null];
    })
    .sort(([left], [right]) => (left < right ? -1 : 1));
}

test('a provider-neutral capture id becomes the meeting touch source', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, personPage('Alice Smith'));
  const meeting = meetingNote(vault, 'roadmap.md', null, [
    'source: wispr',
    'wispr_id: wispr-meeting-456',
  ]);

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  assert.equal(parseEntityPage(person).touches[0].source.id, 'wispr-meeting-456');
});

test('multiple provider capture ids fall back to path identity', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, personPage('Alice Smith'));
  const meeting = meetingNote(vault, 'roadmap.md', null, [
    'first_id: capture-one',
    'second_id: capture-two',
  ]);

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  assert.equal(
    parseEntityPage(person).touches[0].source.id,
    '00-Inbox/Meetings/roadmap.md',
  );
});

test('empty and non-scalar capture ids fall back to path identity', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, personPage('Alice Smith'));
  const meeting = meetingNote(vault, 'roadmap.md', null, [
    'wispr_id: ""',
    'other_id: [not, scalar]',
  ]);

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  assert.equal(
    parseEntityPage(person).touches[0].source.id,
    '00-Inbox/Meetings/roadmap.md',
  );
});

test('a source and capture-id key mismatch falls back to path identity', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, personPage('Alice Smith'));
  const meeting = meetingNote(vault, 'roadmap.md', null, [
    'source: wispr',
    'granola_id: granola-meeting-123',
  ]);

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  assert.equal(
    parseEntityPage(person).touches[0].source.id,
    '00-Inbox/Meetings/roadmap.md',
  );
});

test('same-basename notes in default and configured folders have distinct path identities', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, personPage('Alice Smith'));
  fs.mkdirSync(path.join(vault, 'System'), { recursive: true });
  fs.writeFileSync(
    path.join(vault, 'System', 'user-profile.yaml'),
    'meeting_sources:\n  primary: exported-folder\n  notes_folder: 00-Inbox/ClickUp\n',
  );
  const defaultMeeting = meetingNote(vault, 'roadmap.md');
  const configuredMeeting = meetingNote(vault, '../ClickUp/roadmap.md');

  assert.equal(runHook(vault, { tool_input: { file_path: defaultMeeting } }).status, 0);
  assert.equal(runHook(vault, { tool_input: { file_path: configuredMeeting } }).status, 0);

  const sourceIds = parseEntityPage(person).touches.map((touch) => touch.source.id);
  assert.deepEqual(new Set(sourceIds), new Set([
    '00-Inbox/Meetings/roadmap.md',
    '00-Inbox/ClickUp/roadmap.md',
  ]));
});

test('a configured vault-relative notes folder is a meeting source', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, personPage('Alice Smith'));
  fs.mkdirSync(path.join(vault, 'System'), { recursive: true });
  fs.writeFileSync(
    path.join(vault, 'System', 'user-profile.yaml'),
    'meeting_sources:\n  primary: exported-folder\n  notes_folder: 00-Inbox/ClickUp\n',
  );
  const meeting = meetingNote(
    vault,
    '../ClickUp/roadmap.md',
    null,
    ['source: wispr', 'wispr_id: wispr-meeting-789'],
  );

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  const updated = fs.readFileSync(person, 'utf8');
  assert.match(updated, /\(\.\.\/\.\.\/\.\.\/00-Inbox\/ClickUp\/roadmap\.md\)/);
  assert.equal(parseEntityPage(person).touches[0].source.id, 'wispr-meeting-789');
});

test('a symlink escape below the configured notes folder is ignored', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  const original = personPage('Alice Smith');
  fs.writeFileSync(person, original);
  fs.mkdirSync(path.join(vault, 'System'), { recursive: true });
  fs.mkdirSync(path.join(vault, '00-Inbox/ClickUp'), { recursive: true });
  fs.writeFileSync(
    path.join(vault, 'System', 'user-profile.yaml'),
    'meeting_sources:\n  primary: exported-folder\n  notes_folder: 00-Inbox/ClickUp\n',
  );
  const outside = path.join(path.dirname(vault), `${path.basename(vault)}-outside.md`);
  fs.writeFileSync(outside, [
    '---',
    'title: Roadmap Review',
    'date: 2026-07-10',
    'attendees:',
    '  - name: Alice Smith',
    '---',
    '# Notes',
  ].join('\n'));
  t.after(() => fs.rmSync(outside, { force: true }));
  const linked = path.join(vault, '00-Inbox/ClickUp/escaped.md');
  fs.symlinkSync(outside, linked);

  const result = runHook(vault, { tool_input: { file_path: linked } });

  assert.equal(result.status, 0, result.stderr);
  assert.equal(fs.readFileSync(person, 'utf8'), original);
});

test('attendees update an existing machine region and last_interaction', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, personPage('Alice Smith'));
  const meeting = meetingNote(vault);

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  const updated = fs.readFileSync(person, 'utf8');
  assert.match(updated, /last_interaction: '2026-07-10'/);
  assert.equal(
    /<!-- dex:auto:recent-interactions -->\n([\s\S]*?)<!-- \/dex:auto -->/.exec(updated)[1],
    `${ROADMAP_ROW}\n`,
  );
  assert.deepEqual(parseEntityPage(person).touches, [{
    ts: '2026-07-10',
    type: 'meeting',
    direction: 'none',
    source: { id: '00-Inbox/Meetings/roadmap.md', title: 'Roadmap Review' },
  }]);
  assert.match(updated, /meeting · two-way — Roadmap Review \[00-Inbox\/Meetings\/roadmap\.md\]/);
});

test('legacy page receives the interaction under its existing heading', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, personPage('Alice Smith', false));
  const meeting = meetingNote(vault);

  assert.equal(runHook(vault, { tool_input: { file_path: meeting } }).status, 0);
  const updated = fs.readFileSync(person, 'utf8');
  assert.match(updated, /## Meetings\n\n- \[Roadmap Review\]/);
});

test('a second run is idempotent', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, personPage('Alice Smith'));
  const meeting = meetingNote(vault);

  runHook(vault, { tool_input: { file_path: meeting } });
  const once = fs.readFileSync(person, 'utf8');
  runHook(vault, { tool_input: { file_path: meeting } });
  assert.equal(fs.readFileSync(person, 'utf8'), once);
});

test('batch and hook paths deduplicate a Granola meeting touch', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, personPage('Alice Smith'));
  const oldVault = process.env.VAULT_PATH;
  const oldProject = process.env.CLAUDE_PROJECT_DIR;
  const oldPython = process.env.DEX_PYTHON;
  process.env.VAULT_PATH = vault;
  delete process.env.CLAUDE_PROJECT_DIR;
  process.env.DEX_PYTHON = path.join(vault, 'entity-engine-test-python');
  t.after(() => {
    if (oldVault === undefined) delete process.env.VAULT_PATH;
    else process.env.VAULT_PATH = oldVault;
    if (oldProject === undefined) delete process.env.CLAUDE_PROJECT_DIR;
    else process.env.CLAUDE_PROJECT_DIR = oldProject;
    if (oldPython === undefined) delete process.env.DEX_PYTHON;
    else process.env.DEX_PYTHON = oldPython;
  });
  const granolaId = 'granola-meeting-123';
  const batch = [{
    id: granolaId,
    title: 'Roadmap Review',
    createdAt: '2026-07-10T10:00:00Z',
    filteredAttendees: [{
      name: 'Alice Smith',
      email: 'alice@example.com',
      location: 'internal',
    }],
  }];

  processEntityCreation(batch, { entity_creation: { mode: 'off' } });
  const meeting = meetingNote(vault, 'roadmap.md', granolaId);
  assert.equal(runHook(vault, { tool_input: { file_path: meeting } }).status, 0);

  const updated = fs.readFileSync(person, 'utf8');
  assert.equal(parseEntityPage(person).touches.length, 1);
  assert.equal(parseEntityPage(person).touches[0].source.id, granolaId);
  assert.equal(
    (updated.match(/meeting · two-way — Roadmap Review \[granola-meeting-123\]/g) || []).length,
    1,
  );
});

test('an unavailable engine leaves the page unchanged and persists a retry', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  const original = personPage('Alice Smith');
  fs.writeFileSync(person, original);
  const meeting = meetingNote(vault);

  const result = runHook(
    vault,
    { tool_input: { file_path: meeting } },
    { DEX_PYTHON: '/definitely/missing/dex-python' },
  );

  assert.equal(result.status, 0, result.stderr);
  assert.equal(fs.readFileSync(person, 'utf8'), original);
  const pending = JSON.parse(fs.readFileSync(
    path.join(vault, 'System', '.dex', 'entity-pending.json'),
    'utf8',
  ));
  assert.equal(pending.batches[0].scope, 'hook');
  assert.equal(pending.batches[0].ops.length, 1);
});

test('a deferred interaction rematerializes after a page edit and then lands', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  const original = personPage('Alice Smith');
  fs.writeFileSync(person, original);
  const meeting = meetingNote(vault);
  const pendingPath = path.join(vault, 'System', '.dex', 'entity-pending.json');

  assert.equal(runHook(
    vault,
    { tool_input: { file_path: meeting } },
    { DEX_PYTHON: '/definitely/missing/dex-python' },
  ).status, 0);
  const pending = JSON.parse(fs.readFileSync(pendingPath, 'utf8'));
  assert.deepEqual(pending.batches[0].ops[0].intent, {
    kind: 'hook-interaction',
    interaction: {
      path: '00-Inbox/Meetings/roadmap.md',
      title: 'Roadmap Review',
      line: ROADMAP_ROW,
      date: '2026-07-10',
      source_id: '00-Inbox/Meetings/roadmap.md',
    },
  });
  assert.equal(Object.hasOwn(pending.batches[0].ops[0], 'base_fingerprint'), false);
  pending.batches[0].ops[0].next_attempt_at = '2026-01-01T00:00:00.000Z';
  fs.writeFileSync(pendingPath, `${JSON.stringify(pending, null, 2)}\n`);

  fs.writeFileSync(
    person,
    original.replace('## Recent Interactions', 'A user-authored note.\n\n## Recent Interactions'),
  );
  assert.equal(runHook(vault, { tool_input: { file_path: meeting } }).status, 0);

  const updated = fs.readFileSync(person, 'utf8');
  assert.match(updated, /A user-authored note\./);
  assert.equal(updated.includes(ROADMAP_ROW), true, updated);
  assert.match(updated, /last_interaction: '2026-07-10'/);
  assert.equal(fs.existsSync(pendingPath), false);
});

test('non-meeting paths and malformed stdin exit zero without changes', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  const original = personPage('Alice Smith');
  fs.writeFileSync(person, original);
  const note = path.join(vault, 'ordinary.md');
  fs.writeFileSync(note, 'met with Alice Smith');

  assert.equal(runHook(vault, { tool_input: { file_path: note } }).status, 0);
  assert.equal(runHook(vault, '{oops').status, 0);
  assert.equal(fs.readFileSync(person, 'utf8'), original);
});

test('missing person pages are never created', (t) => {
  const vault = createVault(t);
  const meeting = meetingNote(vault);

  assert.equal(runHook(vault, { tool_input: { file_path: meeting } }).status, 0);
  assert.equal(fs.existsSync(path.join(vault, '05-Areas/People/Internal/Alice_Smith.md')), false);
  assert.deepEqual(fs.readdirSync(path.join(vault, '05-Areas/Companies')), []);
});

for (const [label, payloadFor] of [
  ['snake_case', (meeting) => ({ tool_input: { file_path: meeting } })],
  ['camelCase', (meeting) => ({ toolInput: { filePath: meeting } })],
]) {
  test(`${label} payload shape works`, (t) => {
    const vault = createVault(t);
    const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
    fs.writeFileSync(person, personPage('Alice Smith'));
    const meeting = meetingNote(vault);

    assert.equal(runHook(vault, payloadFor(meeting)).status, 0);
    assert.match(fs.readFileSync(person, 'utf8'), /Roadmap Review/);
  });
}

test('machine region keeps only the newest 20 interactions', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  const oldEntries = Array.from(
    { length: 20 },
    (_, index) => `- [Old ${index}](00-Inbox/Meetings/old-${index}.md) — 2026-06-${String(20 - index).padStart(2, '0')}`,
  );
  fs.writeFileSync(
    person,
    personPage('Alice Smith').replace(
      '<!-- dex:auto:recent-interactions -->\n',
      `<!-- dex:auto:recent-interactions -->\n${oldEntries.join('\n')}\n`,
    ),
  );
  const meeting = meetingNote(vault);

  assert.equal(runHook(vault, { tool_input: { file_path: meeting } }).status, 0);
  const region = /<!-- dex:auto:recent-interactions -->\n([\s\S]*?)<!-- \/dex:auto -->/
    .exec(fs.readFileSync(person, 'utf8'))[1]
    .trim()
    .split('\n');
  assert.equal(region.length, 20);
  assert.match(region[0], /Roadmap Review/);
  assert.doesNotMatch(region.join('\n'), /Old 19/);
});

test('an old-format person page receives the meeting and gains current frontmatter', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, [
    '# Alice Smith',
    '',
    '## Overview',
    '',
    '| Field | Value |',
    '|-------|-------|',
    '| **Phone** | 555-0100 |',
    '',
    '## Relationship Context',
    '',
    '**Last interaction:** 2026-01-01 — intro call',
    '',
    '## Meeting History',
    '',
    '| Date | Topic | Notes Link |',
    '|------|-------|------------|',
    '',
  ].join('\n'));
  const meeting = meetingNote(vault);

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  const updated = fs.readFileSync(person, 'utf8');
  assert.match(updated, /type: person/);
  assert.match(updated, /name: Alice Smith/);
  assert.match(updated, /last_touched: '2026-07-10'/);
  assert.equal(updated.includes(ROADMAP_ROW), true, updated);
  assert.match(updated, /## Relationship Context/);
  assert.match(updated, /intro call/);
  assert.equal(parseEntityPage(person).type, 'person');
  assert.equal(parseEntityPage(person).name, 'Alice Smith');
});

test('a location-type person page receives the meeting', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, [
    '---',
    'type: internal',
    'name: Alice Smith',
    '---',
    '# Alice Smith',
    '',
    '## Recent Interactions',
    '',
    '<!-- dex:auto:recent-interactions -->',
    '<!-- /dex:auto -->',
    '',
  ].join('\n'));
  const meeting = meetingNote(vault);

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  const updated = fs.readFileSync(person, 'utf8');
  assert.equal(updated.includes(ROADMAP_ROW), true, updated);
  assert.equal(parseEntityPage(person).type, 'person');
  assert.doesNotMatch(result.stderr, /skipped|unreadable/);
});

test('a note-typed page under People is named and left unchanged', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  const original = [
    '---',
    'type: note',
    'name: Alice Smith',
    '---',
    '# Alice Smith',
    '',
    'Standup reminder, not a person record.',
    '',
  ].join('\n');
  fs.writeFileSync(person, original);
  const meeting = meetingNote(vault);

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  assert.equal(fs.readFileSync(person, 'utf8'), original);
  assert.match(result.stderr, /Alice Smith/);
  assert.match(result.stderr, /05-Areas\/People\/Internal\/Alice_Smith\.md/);
  assert.match(result.stderr, /skipped/);
});

// Source: the changelog's "Older meeting links open the right note".
test('a meeting link that climbed too few folders is rewritten to open its note', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  fs.writeFileSync(person, [
    '---',
    'type: person',
    'name: Alice Smith',
    'last_interaction: 2026-07-10',
    '---',
    '# Alice Smith',
    '',
    '## Recent Interactions',
    '',
    '<!-- dex:auto:recent-interactions -->',
    '- [Roadmap Review](../../00-Inbox/Meetings/roadmap.md) — 2026-07-10',
    '<!-- /dex:auto -->',
    '',
  ].join('\n'));
  const meeting = meetingNote(vault);

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  const updated = fs.readFileSync(person, 'utf8');
  assert.equal(updated.includes(ROADMAP_ROW), true, updated);
  assert.deepEqual(whereMeetingRowsLead(vault, person), [
    ['Roadmap Review', '00-Inbox/Meetings/roadmap.md'],
  ]);
});

function datedNote(vault, relative, title, date, extraFrontmatter = []) {
  const meeting = path.join(vault, relative);
  fs.mkdirSync(path.dirname(meeting), { recursive: true });
  fs.writeFileSync(meeting, [
    '---',
    `title: ${JSON.stringify(title)}`,
    `date: ${date}`,
    ...extraFrontmatter,
    'attendees:',
    '  - name: Rita Lee',
    '    email: rita@example.com',
    '  - name: Omar Diaz',
    '    email: omar@example.org',
    '---',
    `# ${title}`,
    '',
  ].join('\n'));
  return meeting;
}

// Source: a fault found on 2026-12-23 by running this hook on a made-up vault.
// The hook wrote each link from the vault's top folder, unencoded. A Markdown
// reader follows a link from the page's own folder and ends a target at the
// first space, so no row opened its note, and a note named the way the guide
// names one, such as "2026-12-12 - Pricing review.md", showed as raw text.
test('every meeting row on a person page is a link that opens its note', (t) => {
  const vault = createVault(t);
  const current = path.join(vault, '05-Areas/People/External/Rita_Lee.md');
  const older = path.join(vault, '05-Areas/People/Internal/Omar_Diaz.md');
  fs.writeFileSync(current, personPage('Rita Lee'));
  fs.writeFileSync(older, personPage('Omar Diaz', false));
  const notes = [
    // As the background sync names a note: a dated folder, no spaces.
    datedNote(vault, '00-Inbox/Meetings/2026-12-03/acme-kickoff.md', 'Acme kickoff', '2026-12-03'),
    datedNote(vault, '00-Inbox/Meetings/2026-12-12 - Pricing review.md', 'Pricing review', '2026-12-12'),
    datedNote(
      vault,
      '00-Inbox/Meetings/2026-11-20 - Q4 plan (draft) & budget.md',
      'Q4 plan (draft) & budget',
      '2026-11-20',
    ),
    // A capture id keeps the note's path out of the page's update log, so the
    // link is the only place the page names this note.
    datedNote(
      vault,
      '00-Inbox/Meetings/2026-12-15 - Café catch-up.md',
      'Café catch-up',
      '2026-12-15',
      ['granola_id: granola-cafe-catch-up'],
    ),
  ];

  // The hook fires again on every later edit of a note.
  for (const round of [1, 2]) {
    for (const note of notes) {
      const result = runHook(vault, { tool_input: { file_path: note } });
      assert.equal(result.status, 0, `round ${round}: ${result.stderr}`);
    }
  }

  const opens = [
    ['Acme kickoff', '00-Inbox/Meetings/2026-12-03/acme-kickoff.md'],
    ['Café catch-up', '00-Inbox/Meetings/2026-12-15 - Café catch-up.md'],
    ['Pricing review', '00-Inbox/Meetings/2026-12-12 - Pricing review.md'],
    ['Q4 plan (draft) & budget', '00-Inbox/Meetings/2026-11-20 - Q4 plan (draft) & budget.md'],
  ];
  assert.deepEqual(whereMeetingRowsLead(vault, current), opens);
  assert.deepEqual(whereMeetingRowsLead(vault, older), opens);
});

// Source: the same fault. Pages written before the fix hold rows that open
// nothing; the row for a note is rewritten, not doubled, when its note is
// edited again, and a row is only rewritten when its note is still there.
test('rows written before the fix open their notes once a note is edited again', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/External/Rita_Lee.md');
  const lostRow = '- [Lost call](00-Inbox/Meetings/2026-10-01 - Lost call.md) — 2026-10-01';
  fs.writeFileSync(person, personPage('Rita Lee').replace(
    '<!-- dex:auto:recent-interactions -->\n',
    [
      '<!-- dex:auto:recent-interactions -->',
      '- [Pricing review](00-Inbox/Meetings/2026-12-12 - Pricing review.md) — 2026-12-12',
      '- [Acme kickoff](00-Inbox/Meetings/2026-12-03/acme-kickoff.md) — 2026-12-03',
      lostRow,
      '',
    ].join('\n'),
  ));
  datedNote(vault, '00-Inbox/Meetings/2026-12-03/acme-kickoff.md', 'Acme kickoff', '2026-12-03');
  const edited = datedNote(
    vault,
    '00-Inbox/Meetings/2026-12-12 - Pricing review.md',
    'Pricing review',
    '2026-12-12',
  );

  const result = runHook(vault, { tool_input: { file_path: edited } });

  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(whereMeetingRowsLead(vault, person), [
    [lostRow, null],
    ['Acme kickoff', '00-Inbox/Meetings/2026-12-03/acme-kickoff.md'],
    ['Pricing review', '00-Inbox/Meetings/2026-12-12 - Pricing review.md'],
  ]);
});

// Source: a fault found on 2026-12-24 by running this hook on a made-up vault.
// The hook wrote a title into its link as typed. A Markdown reader ends a
// link's words at a closing square bracket with no opener and reads a
// backslash before the last bracket as hiding it, so 'Review draft] v2' and
// 'Move to D:\' showed as raw text; it starts the link late at an opener with
// no closer, so 'Review [draft v3' linked only 'draft v3'.
test('a title holding square brackets shows whole as a link that opens its note', (t) => {
  const vault = createVault(t);
  const current = path.join(vault, '05-Areas/People/External/Rita_Lee.md');
  const older = path.join(vault, '05-Areas/People/Internal/Omar_Diaz.md');
  fs.writeFileSync(current, personPage('Rita Lee'));
  fs.writeFileSync(older, personPage('Omar Diaz', false));
  const titles = [
    ['2026-12-01 - Review draft v2.md', 'Review draft] v2'],
    ['2026-12-02 - Review draft v3.md', 'Review [draft v3'],
    ['2026-12-03 - Agenda items.md', 'Agenda ]old[ items'],
    ['2026-12-04 - Acme sync.md', '[EXT] Acme sync'],
    ['2026-12-06 - Folder move.md', 'Move to D:\\'],
  ];
  const notes = titles.map(([file, title]) => (
    datedNote(vault, `00-Inbox/Meetings/${file}`, title, file.slice(0, 10))
  ));

  // The hook fires again on every later edit of a note.
  for (const round of [1, 2]) {
    for (const note of notes) {
      const result = runHook(vault, { tool_input: { file_path: note } });
      assert.equal(result.status, 0, `round ${round}: ${result.stderr}`);
    }
  }

  const opens = titles
    .map(([file, title]) => [title, `00-Inbox/Meetings/${file}`])
    .sort(([left], [right]) => (left < right ? -1 : 1));
  assert.deepEqual(whereMeetingRowsLead(vault, current), opens);
  assert.deepEqual(whereMeetingRowsLead(vault, older), opens);
  // The update log names the meeting by its title, not by its note's file name.
  assert.equal(
    parseEntityPage(current).touches.find((touch) => touch.ts === '2026-12-01').source.title,
    'Review draft] v2',
  );
});

// Source: the same fault. A page written before the fix holds rows a reader
// shows as raw text; they are put right when a meeting is next added to the
// page, a row whose note has gone is left as it was, and a row already put
// right is not changed again.
test('rows with a stray bracket show as links once another meeting is added', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/External/Rita_Lee.md');
  const lostRow = '- [Lost] call](../../../00-Inbox/Meetings/2026-10-01%20-%20Lost%20call.md) — 2026-10-01';
  fs.writeFileSync(person, personPage('Rita Lee').replace(
    '<!-- dex:auto:recent-interactions -->\n',
    [
      '<!-- dex:auto:recent-interactions -->',
      '- [Review draft] v2](../../../00-Inbox/Meetings/2026-12-01%20-%20Review%20draft%20v2.md) — 2026-12-01',
      '- [Move to D:\\](00-Inbox/Meetings/2026-12-06 - Folder move.md) — 2026-12-06',
      lostRow,
      '',
    ].join('\n'),
  ));
  datedNote(vault, '00-Inbox/Meetings/2026-12-01 - Review draft v2.md', 'Review draft] v2', '2026-12-01');
  datedNote(vault, '00-Inbox/Meetings/2026-12-06 - Folder move.md', 'Move to D:\\', '2026-12-06');
  const added = [
    datedNote(vault, '00-Inbox/Meetings/2026-12-12 - Pricing review.md', 'Pricing review', '2026-12-12'),
    datedNote(vault, '00-Inbox/Meetings/2026-12-15 - Renewal.md', 'Renewal', '2026-12-15'),
  ];

  const pages = added.map((note) => {
    const result = runHook(vault, { tool_input: { file_path: note } });
    assert.equal(result.status, 0, result.stderr);
    return fs.readFileSync(person, 'utf8');
  });

  assert.deepEqual(whereMeetingRowsLead(vault, person), [
    [lostRow, null],
    ['Move to D:\\', '00-Inbox/Meetings/2026-12-06 - Folder move.md'],
    ['Pricing review', '00-Inbox/Meetings/2026-12-12 - Pricing review.md'],
    ['Renewal', '00-Inbox/Meetings/2026-12-15 - Renewal.md'],
    ['Review draft] v2', '00-Inbox/Meetings/2026-12-01 - Review draft v2.md'],
  ]);
  const rowFor = (page, note) => page.split('\n').find((row) => row.includes(note));
  for (const note of ['Review%20draft%20v2.md', 'Folder%20move.md']) {
    assert.equal(rowFor(pages[1], note), rowFor(pages[0], note));
  }
});

// Source: the same fault. A row waiting in the retry queue when Dex is updated
// was written by the older hook: no title beside it, and the title in its link
// as typed.
test('a row queued by an older version lands with its whole title as the link', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/External/Rita_Lee.md');
  fs.writeFileSync(person, personPage('Rita Lee'));
  const note = datedNote(
    vault,
    '00-Inbox/Meetings/2026-12-01 - Review draft v2.md',
    'Review draft] v2',
    '2026-12-01',
  );
  const pendingPath = path.join(vault, 'System', '.dex', 'entity-pending.json');
  assert.equal(runHook(
    vault,
    { tool_input: { file_path: note } },
    { DEX_PYTHON: '/definitely/missing/dex-python' },
  ).status, 0);
  const pending = JSON.parse(fs.readFileSync(pendingPath, 'utf8'));
  const queued = pending.batches[0].ops[0];
  delete queued.intent.interaction.title;
  queued.intent.interaction.line = (
    '- [Review draft] v2](00-Inbox/Meetings/2026-12-01 - Review draft v2.md) — 2026-12-01'
  );
  queued.next_attempt_at = '2026-01-01T00:00:00.000Z';
  fs.writeFileSync(pendingPath, `${JSON.stringify(pending, null, 2)}\n`);

  // A note whose only attendee has no page adds no row of its own, so the row
  // that lands is the queued one.
  const other = path.join(vault, '00-Inbox/Meetings/2026-12-02 - Other call.md');
  fs.writeFileSync(other, [
    '---', 'title: Other call', 'date: 2026-12-02', 'attendees:', '  - name: Nadia Pageless', '---', '',
  ].join('\n'));
  const result = runHook(vault, { tool_input: { file_path: other } });

  assert.equal(result.status, 0, result.stderr);
  assert.equal(fs.existsSync(pendingPath), false);
  assert.deepEqual(whereMeetingRowsLead(vault, person), [
    ['Review draft] v2', '00-Inbox/Meetings/2026-12-01 - Review draft v2.md'],
  ]);
});

// Source: the process-meetings skill, which has the assistant add the same row
// by hand and says "the entry cannot be added twice". An assistant may encode a
// link another valid way, here with the accent left as it is.
test('a row an assistant already wrote for the note is not added a second time', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/External/Rita_Lee.md');
  fs.writeFileSync(person, personPage('Rita Lee').replace(
    '<!-- dex:auto:recent-interactions -->\n',
    [
      '<!-- dex:auto:recent-interactions -->',
      '- [Café catch-up](../../../00-Inbox/Meetings/2026-12-15%20-%20Café%20catch-up.md) — 2026-12-15',
      '',
    ].join('\n'),
  ));
  const note = datedNote(
    vault,
    '00-Inbox/Meetings/2026-12-15 - Café catch-up.md',
    'Café catch-up',
    '2026-12-15',
    ['granola_id: granola-cafe-catch-up'],
  );

  const result = runHook(vault, { tool_input: { file_path: note } });

  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(whereMeetingRowsLead(vault, person), [
    ['Café catch-up', '00-Inbox/Meetings/2026-12-15 - Café catch-up.md'],
  ]);
});

test('an unparseable person page warns by name and is left unchanged', (t) => {
  const vault = createVault(t);
  const person = path.join(vault, '05-Areas/People/Internal/Alice_Smith.md');
  const original = [
    '---',
    'name: [broken',
    '---',
    '# Alice Smith',
    '',
    '**Company:** Acme',
    '',
  ].join('\n');
  fs.writeFileSync(person, original);
  const meeting = meetingNote(vault);

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  assert.equal(fs.readFileSync(person, 'utf8'), original);
  assert.match(result.stderr, /Alice Smith/);
  assert.match(result.stderr, /05-Areas\/People\/Internal\/Alice_Smith\.md/);
  assert.match(result.stderr, /unreadable/);
});

// DES-6201: turning on Obsidian mode writes links in tables as [[Page\\|Name]].
test('a person linked inside a table still gets the meeting on their page', (t) => {
  const vault = createVault(t);
  const page = path.join(vault, '05-Areas/People/External/Priya_Nair.md');
  fs.writeFileSync(page, personPage('Priya Nair'));
  const meeting = path.join(vault, '00-Inbox/Meetings/roadmap.md');
  fs.writeFileSync(meeting, [
    '---',
    'title: Roadmap Review',
    'date: 2026-07-10',
    '---',
    '| Who | Next step |',
    '|-----|-----------|',
    '| [[Priya_Nair\\|Priya Nair]] | Send the quote |',
    '',
  ].join('\n'));

  const result = runHook(vault, { tool_input: { file_path: meeting } });

  assert.equal(result.status, 0, result.stderr);
  assert.ok(fs.readFileSync(page, 'utf8').includes(ROADMAP_ROW));
});
