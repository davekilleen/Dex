'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { parseEntityPage, renderCompanyPage } = require('../../lib/entity-pages.cjs');
const { processEntityCreation } = require('../lib/entity-creation.cjs');

// Meeting-sync bug report: readers of the company field saw no company even
// when the same sync wrote a suggested link from the attendee's work email.
test('meeting sync names the company without promoting its domain guess', (t) => {
  const vault = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-sync-company-'));
  t.after(() => fs.rmSync(vault, { recursive: true, force: true }));
  const repo = path.resolve(__dirname, '../../..');
  const env = { VAULT_PATH: vault, CLAUDE_PROJECT_DIR: '', DEX_REPO_ROOT: repo };
  const original = Object.fromEntries(Object.keys(env).map(key => [key, process.env[key]]));
  Object.assign(process.env, env);
  t.after(() => {
    for (const [key, value] of Object.entries(original)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  });
  const companies = path.join(vault, '05-Areas', 'Companies');
  fs.mkdirSync(companies, { recursive: true });
  fs.writeFileSync(path.join(companies, 'Northwind_Studio.md'),
    renderCompanyPage('Northwind Studio', ['example.org']));
  const attendees = [{ name: 'Rita Lee', email: 'rita@example.org', location: 'external' }];
  const meetings = ['2026-06-01', '2026-06-08'].map(date => ({
    id: `design-review-${date}`,
    createdAt: `${date}T10:00:00Z`,
    title: 'Design review',
    filteredAttendees: attendees,
  }));

  const result = processEntityCreation(meetings, {
    entity_creation: { mode: 'auto' },
    capabilities: { companies: { enabled: true } },
  });

  assert.deepEqual(result.errors, []);
  const people = path.join(vault, '05-Areas', 'People', 'External');
  const rita = parseEntityPage(path.join(people, 'Rita_Lee.md'));
  assert.equal(rita.company, 'Northwind Studio (suggested)');
  assert.deepEqual(rita.relationships.filter(edge => edge.type === 'works_at').map(
    edge => [edge.target, edge.status],
  ), [['[[Northwind_Studio]]', 'suggested']]);
});
