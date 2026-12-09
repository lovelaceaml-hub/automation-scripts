// Offline checks for zoom_pull.gs: Apps Script services are faked, Zoom is
// faked, and the CSV is compared byte for byte with what the Mac's Python
// script (zoom_participant_reports.py) writes for the same input.
//
// Run: make check
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { spawnSync } = require('node:child_process');

const HERE = __dirname;
const GS = fs.readFileSync(path.join(HERE, '..', 'zoom_pull.gs'), 'utf8');
const REPO = path.resolve(HERE, '..', '..', '..');

// ---- Apps Script fakes -----------------------------------------------------

function formatDate(date, tz, pattern) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-US', {
    timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  }).formatToParts(date).map((p) => [p.type, p.value]));
  const h24 = Number(parts.hour) % 24;
  const h12 = h24 % 12 === 0 ? 12 : h24 % 12;
  const out = pattern
    .replace(/'([^']*)'/g, (_, lit) => `\u0000${Buffer.from(lit).toString('hex')}\u0000`)
    .replace('yyyy', parts.year).replace('MM', parts.month).replace('dd', parts.day)
    .replace('HH', String(h24).padStart(2, '0')).replace('mm', parts.minute).replace('ss', parts.second)
    .replace(/\bh\b/, String(h12)).replace(/\ba\b/, h24 < 12 ? 'AM' : 'PM');
  return out.replace(/\u0000([0-9a-f]*)\u0000/g, (_, hex) => Buffer.from(hex, 'hex').toString());
}

function makeEnv({ zoom, props = {}, folderFiles = [] }) {
  const calls = { fetch: [], created: [], logs: [], sleeps: [], triggers: [] };
  const store = { ...props };
  const cache = {};
  const files = folderFiles.map((name) => ({ name }));
  const response = (code, body, headers = {}) => ({
    getResponseCode: () => code,
    getContentText: () => (typeof body === 'string' ? body : JSON.stringify(body)),
    getHeaders: () => headers,
  });
  const folder = {
    getName: () => 'MPG Zoom Reports',
    searchFiles: (q) => {
      assert.equal(q, 'trashed = false');
      let i = 0;
      return { hasNext: () => i < files.length, next: () => ({ getName: () => files[i++].name }) };
    },
    createFile: (name, content, mime) => {
      calls.created.push({ name, content, mime });
      files.push({ name });
    },
  };
  const triggers = [];
  const sandbox = {
    console: { log: (m) => calls.logs.push(m) },
    PropertiesService: { getScriptProperties: () => ({
      getProperty: (k) => (k in store ? store[k] : null),
      setProperty: (k, v) => { store[k] = v; },
    }) },
    LockService: { getScriptLock: () => ({ waitLock() {}, releaseLock() {} }) },
    CacheService: { getScriptCache: () => ({ get: (k) => cache[k] || null, put: (k, v) => { cache[k] = v; }, remove: (k) => { delete cache[k]; } }) },
    Utilities: {
      base64Encode: (s) => Buffer.from(s).toString('base64'),
      formatDate,
      sleep: (ms) => calls.sleeps.push(ms),
    },
    UrlFetchApp: { fetch: (url, opts) => { calls.fetch.push({ url, opts }); return zoom(url, opts, response); } },
    DriveApp: { getFolderById: (id) => { calls.folderId = id; (calls.folderIds = calls.folderIds || []).push(id); return folder; } },
    MimeType: { CSV: 'text/csv' },
    ScriptApp: {
      getProjectTriggers: () => triggers.slice(),
      deleteTrigger: (t) => { triggers.splice(triggers.indexOf(t), 1); },
      newTrigger: (fn) => ({ timeBased: () => ({ everyDays: (n) => ({ atHour: (h) => ({ create: () => {
        const t = { fn, n, h, getHandlerFunction: () => fn };
        triggers.push(t); calls.triggers.push(t); return t;
      } }) }) }) }),
    },
  };
  vm.createContext(sandbox);
  vm.runInContext(GS, sandbox);
  return { g: sandbox, calls, store, triggers };
}

const PROPS = {
  ZOOM_ACCOUNT_ID: 'acct', ZOOM_CLIENT_ID: 'cid', ZOOM_CLIENT_SECRET: 'csecret',
  REPORTS_FOLDER_ID: 'folder-main', TEST_FOLDER_ID: 'folder-test',
};

function participants(n, extra = []) {
  const rows = [];
  for (let i = 0; i < n; i++) {
    rows.push({ name: `Member ${i}`, join_time: '2026-09-01T14:00:05Z', leave_time: '2026-09-01T14:45:35Z', duration: 2730 + i * 30 });
  }
  return rows.concat(extra);
}

const EXTRA = [
  { name: 'Smith, John "JJ"', join_time: '2026-09-01T13:59:00Z', leave_time: '2026-09-01T14:01:30Z', duration: 150 },
  { name: 'Zero Duration', join_time: '2026-09-01T14:10:00Z', leave_time: '2026-09-01T14:10:00Z', duration: 0 },
  { name: '김영재 (Las Vegas)', join_time: '2026-09-01T19:59:59Z', leave_time: '', duration: 90 },
];

function fakeZoom({ meetings, participantsByUuid, fail = {} }) {
  return (url, opts, response) => {
    if (url.startsWith('https://zoom.us/oauth/token')) {
      assert.equal(opts.method, 'post');
      assert.equal(opts.headers.Authorization, 'Basic ' + Buffer.from('cid:csecret').toString('base64'));
      return response(200, { access_token: 'zoom-access' });
    }
    assert.equal(opts.headers.Authorization, 'Bearer zoom-access');
    if (fail[url] && fail[url].length) return response(fail[url].shift(), {}, { 'Retry-After': '1' });
    const u = new URL(url);
    if (u.pathname === '/v2/users') return response(200, { users: [{ id: 'u1' }, { id: 'u2' }] });
    let m = u.pathname.match(/^\/v2\/report\/users\/([^/]+)\/meetings$/);
    if (m) {
      const list = (meetings[m[1]] || []).filter((x) => x.start_time.slice(0, 10) >= u.searchParams.get('from') && x.start_time.slice(0, 10) <= u.searchParams.get('to'));
      if (!u.searchParams.get('next_page_token') && list.length > 1) {
        return response(200, { meetings: list.slice(0, 1), next_page_token: 'p2' });
      }
      return response(200, { meetings: u.searchParams.get('next_page_token') ? list.slice(1) : list });
    }
    m = url.match(/\/v2\/report\/meetings\/(.+)\/participants\?/);
    if (m) return response(200, { participants: participantsByUuid[m[1]] || [] });
    throw new Error('unexpected Zoom call ' + url);
  };
}

// ---- tests -------------------------------------------------------------------

test('pulls matching meetings, skips existing, low and unrelated ones', () => {
  const meetings = {
    u1: [
      { uuid: 'A1', topic: '7:00 AM Prayer Gathering', start_time: '2026-09-01T14:00:00Z' },
      { uuid: 'A2', topic: '7:00 AM Prayer Gathering', start_time: '2026-09-02T14:00:00Z' },
      { uuid: 'X', topic: 'Choir practice', start_time: '2026-09-02T02:00:00Z' },
    ],
    u2: [
      { uuid: 'A1', topic: '7:00 AM Prayer Gathering', start_time: '2026-09-01T14:00:00Z' }, // duplicate uuid
      { uuid: 'ab/cd==', topic: '7:00 AM Prayer Gathering', start_time: '2026-09-03T14:00:00Z' },
      { uuid: 'LOW', topic: '7:00 AM Prayer Gathering', start_time: '2026-09-04T14:00:00Z' },
    ],
  };
  const env = makeEnv({
    zoom: fakeZoom({ meetings, participantsByUuid: {
      A1: participants(12, EXTRA), A2: participants(11), [encodeURIComponent(encodeURIComponent('ab/cd=='))]: participants(15),
      LOW: [{ name: 'Host' }, { name: 'host' }, { name: 'Guest' }], // 3 rows, 2 people
      X: participants(1),
    } }),
    props: PROPS,
    folderFiles: ['DONE_7-00 AM Prayer Gathering - 2026-09-02.csv'],
  });
  const r = env.g.pullZoomReports({ from: '2026-08-30', to: '2026-09-05' });
  assert.deepEqual([r.matched, r.saved, r.existing, r.low, r.errors], [5, 2, 1, 2, 0]);
  assert.deepEqual(env.calls.created.map((c) => c.name), [
    '7-00 AM Prayer Gathering - 2026-09-01.csv',
    '7-00 AM Prayer Gathering - 2026-09-03.csv',
  ]);
  assert.equal(env.calls.created[0].mime, 'text/csv');
  assert.deepEqual(env.calls.folderIds, ['folder-main', '1o2xHPZDbBreFMLA8iC51qHVFamAqbf1C']);
  const zoomCalls = env.calls.fetch.map((c) => c.url).join('\n');
  assert.ok(!zoomCalls.includes('csecret'), 'the secret never appears in a URL');
  assert.ok(!env.calls.logs.join('\n').includes('csecret'), 'the secret is never logged');
});

test('dry run writes nothing and returns the CSV text', () => {
  const env = makeEnv({
    zoom: fakeZoom({ meetings: { u1: [{ uuid: 'A1', topic: '7:00 AM Prayer Gathering', start_time: '2026-09-01T14:00:00Z' }] },
      participantsByUuid: { A1: participants(11) } }),
    props: PROPS,
  });
  const r = env.g.pullZoomReports({ from: '2026-09-01', to: '2026-09-01', dryRun: true });
  assert.equal(env.calls.created.length, 0);
  assert.equal(r.files.length, 1);
  assert.match(r.files[0].csv, /^Name,Join Time,Leave Time,Duration \(minutes\)\r\n/);
});

test('folderId option sends the parity backfill to the test folder', () => {
  const env = makeEnv({ zoom: fakeZoom({ meetings: { u1: [{ uuid: 'A1', topic: '7:00 AM Prayer Gathering', start_time: '2026-09-01T14:00:00Z' }] },
    participantsByUuid: { A1: participants(3) } }), props: PROPS });
  const r = env.g.backfillParity();
  assert.equal(env.calls.folderId, 'folder-test');
  assert.deepEqual([r.from, r.to], ['2026-08-15', '2026-09-10']);
});

test('sorts the old gathering, the new WM gathering and other meetings into their own folders', () => {
  const meetings = { u1: [
    { uuid: 'OLD', id: 82586736166, topic: '7:00 AM Prayer Gathering', start_time: '2026-10-09T14:02:48Z' },
    { uuid: 'NEW', id: 88212834705, topic: '7:00 AM WM Prayer Gathering', start_time: '2026-10-29T13:57:49Z' },
    { uuid: 'S5', id: 87583443562, topic: 'Step 5 - Elohim Academy Education ', start_time: '2026-10-30T02:46:50Z' },
  ] };
  const env = makeEnv({ zoom: fakeZoom({ meetings, participantsByUuid: { OLD: participants(13), NEW: participants(13), S5: participants(4) } }),
    props: { ZOOM_ACCOUNT_ID: 'acct', ZOOM_CLIENT_ID: 'cid', ZOOM_CLIENT_SECRET: 'csecret' } });
  const folders = [];
  const getFolder = env.g.DriveApp.getFolderById;
  env.g.DriveApp.getFolderById = (id) => { folders.push(id); return getFolder(id); };
  const r = env.g.pullZoomReports({ from: '2026-10-01', to: '2026-10-30' });
  assert.deepEqual(JSON.parse(JSON.stringify(r.files.map((f) => [f.kind, f.name]))), [
    ['prayer', '7-00 AM Prayer Gathering - 2026-10-09.csv'],
    ['newwm', '7-00 AM WM Prayer Gathering - 2026-10-29.csv'],
    ['other', 'Step 5 - Elohim Academy Education - 2026-10-29 1946.csv'],
  ]);
  assert.deepEqual(folders, ['1V1vkdJWFI_keONQWGUxsvt-L0nZH2xyq', '1h_mEMGqgUWbOM4khXrjMJNBoxFbhFVst', '1o2xHPZDbBreFMLA8iC51qHVFamAqbf1C']);
});

test('file names match the Mac Python script for all three kinds', () => {
  const python = process.env.PYTHON || 'python3';
  const cases = [
    { id: 82586736166, topic: '7:00 AM Prayer Gathering', start_time: '2026-10-09T14:02:48Z' },
    { id: 88212834705, topic: '7:00 AM WM Prayer Gathering', start_time: '2026-10-29T13:57:49Z' },
    { id: 1, topic: 'Step 5 - Elohim Academy Education ', start_time: '2026-10-30T02:46:50Z' },
    { id: 2, topic: 'Bible Study: Group A', start_time: '2026-11-03T03:30:00Z' },
  ];
  const script = `
import json, sys
sys.path.insert(0, ${JSON.stringify(REPO)})
import zoom_participant_reports as z
print(json.dumps([z.report_filename(m) for m in json.loads(sys.argv[1])]))
`;
  const run = spawnSync(python, ['-c', script, JSON.stringify(cases)], {
    env: { ...process.env, ZOOM_ACCOUNT_ID: 'x', ZOOM_CLIENT_ID: 'x', ZOOM_CLIENT_SECRET: 'x', ANTHONY_STORAGE_CONFIG: '/nonexistent.json' },
    encoding: 'utf8',
  });
  assert.equal(run.status, 0, run.stderr || String(run.error || 'Python parity subprocess failed'));
  const env = makeEnv({ zoom: () => { throw new Error('no network'); }, props: PROPS });
  assert.deepEqual(cases.map((m) => env.g.zpReportName_(m)), JSON.parse(run.stdout));
});

test('date chunks are inclusive and at most 30 days, like the Python', () => {
  const env = makeEnv({ zoom: () => { throw new Error('no network'); }, props: PROPS });
  assert.deepEqual(JSON.parse(JSON.stringify(env.g.zpChunks_('2026-07-01', '2026-09-10'))), [
    ['2026-07-01', '2026-07-30'], ['2026-07-31', '2026-08-29'], ['2026-08-30', '2026-09-10'],
  ]);
});

test('retries 429 and 5xx, then succeeds', () => {
  const usersUrl = 'https://api.zoom.us/v2/users?status=active&page_size=300';
  const env = makeEnv({ zoom: fakeZoom({ meetings: {}, participantsByUuid: {}, fail: { [usersUrl]: [429, 503] } }), props: PROPS });
  env.g.pullZoomReports({ from: '2026-09-01', to: '2026-09-01' });
  assert.deepEqual(env.calls.sleeps, [1000, 1000]);
});

test('missing secrets fail clearly', () => {
  const env = makeEnv({ zoom: () => { throw new Error('no network'); }, props: { REPORTS_FOLDER_ID: 'f' } });
  assert.throws(() => env.g.pullZoomReports({}), /Missing Script Properties: ZOOM_ACCOUNT_ID, ZOOM_CLIENT_ID, ZOOM_CLIENT_SECRET/);
});

test('setupTrigger leaves exactly one 9 AM daily trigger', () => {
  const env = makeEnv({ zoom: () => { throw new Error('no network'); }, props: PROPS });
  env.g.setupTrigger();
  env.g.setupTrigger();
  assert.equal(env.triggers.length, 1);
  assert.deepEqual([env.triggers[0].fn, env.triggers[0].n, env.triggers[0].h], ['dailyPull', 1, 9]);
});

test('dailyPull records LAST_RUN and skips the beat without monitor properties', () => {
  const env = makeEnv({ zoom: fakeZoom({ meetings: {}, participantsByUuid: {} }), props: PROPS });
  env.g.dailyPull();
  const last = JSON.parse(env.store.LAST_RUN);
  assert.equal(last.ok, true);
  assert.ok(env.calls.logs.some((l) => l.includes('ops beat skipped')));
});

test('dailyPull beats the cloud monitor when configured', () => {
  const beats = [];
  const zoom = fakeZoom({ meetings: {}, participantsByUuid: {} });
  const env = makeEnv({
    zoom: (url, opts, response) => {
      if (url === 'https://beat.example/functions/v1/beat') { beats.push({ opts, body: JSON.parse(opts.payload) }); return response(200, {}); }
      return zoom(url, opts, response);
    },
    props: { ...PROPS, OPS_BEAT_URL: 'https://beat.example/functions/v1/beat', OPS_TOKEN_CLOUD: 'tok' },
  });
  env.g.dailyPull();
  assert.deepEqual(beats.map((b) => b.body.status), ['start', 'ok']);
  assert.equal(beats[1].body.host, 'apps-script');
  assert.equal(beats[1].body.job, 'zoom-reports');
  assert.equal(beats[1].opts.headers['X-Ops-Token'], 'tok');
  assert.match(beats[1].body.ts, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$/);
});

test('CSV and file name are byte-identical to the Mac Python script', (t) => {
  const python = process.env.PYTHON || 'python3';
  const rows = participants(12, EXTRA);
  const meeting = { topic: '7:00 AM Prayer Gathering', start_time: '2026-09-01T14:00:00Z' };
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'zoom-parity-'));
  t.after(() => fs.rmSync(tmp, { recursive: true, force: true }));
  const script = `
import json, sys, pathlib
sys.path.insert(0, ${JSON.stringify(REPO)})
import zoom_participant_reports as z
meeting = json.loads(sys.argv[1]); rows = json.loads(sys.argv[2]); out = pathlib.Path(sys.argv[3])
path = z.save_participants_csv(meeting, rows, out)
print(path.name)
`;
  const run = spawnSync(python, ['-c', script, JSON.stringify(meeting), JSON.stringify(rows), tmp], {
    env: { ...process.env, ZOOM_ACCOUNT_ID: 'x', ZOOM_CLIENT_ID: 'x', ZOOM_CLIENT_SECRET: 'x', ANTHONY_STORAGE_CONFIG: path.join(tmp, 'none.json') },
    encoding: 'utf8',
  });
  assert.equal(run.status, 0, run.stderr || String(run.error || 'Python parity subprocess failed'));
  const pyName = run.stdout.trim();
  const pyCsv = fs.readFileSync(path.join(tmp, pyName), 'utf8');
  const env = makeEnv({ zoom: () => { throw new Error('no network'); }, props: PROPS });
  assert.equal(env.g.zpFileName_(meeting.topic, meeting.start_time), pyName);
  assert.equal(env.g.zpCsv_(rows), pyCsv);
});

test('prayer gathering duplicate checks use the UTC date in its filename', () => {
  const meetings = { u1: [
    { uuid: 'evening', topic: 'Prayer Gathering', start_time: '2026-09-01T02:00:00Z' },
    { uuid: 'morning', topic: 'Prayer Gathering', start_time: '2026-09-02T14:00:00Z' },
  ] };
  const env = makeEnv({
    zoom: fakeZoom({ meetings, participantsByUuid: { evening: participants(3), morning: participants(3) } }),
    props: PROPS,
    folderFiles: ['old name - 2026-09-01.csv'],
  });
  const result = env.g.pullZoomReports({ from: '2026-09-01', to: '2026-09-02' });
  assert.equal(result.existing, 1);
  assert.equal(result.saved, 1);
  assert.equal(result.files[0].name, '7-00 AM Prayer Gathering - 2026-09-02.csv');
});

test('refreshes an expired Zoom token and records a failed user listing', () => {
  const userUrl = 'https://api.zoom.us/v2/report/users/u1/meetings';
  const usersUrl = 'https://api.zoom.us/v2/users?status=active&page_size=300';
  const zoom = fakeZoom({ meetings: {}, participantsByUuid: {}, fail: { [usersUrl]: [401] } });
  const env = makeEnv({
    props: PROPS,
    zoom: (url, opts, response) => url.startsWith(userUrl) ? response(403, {}) : zoom(url, opts, response),
  });
  const result = env.g.dailyPull();
  assert.equal(result.errors, 1);
  assert.equal(JSON.parse(env.store.LAST_RUN).ok, false);
  assert.equal(env.calls.fetch.filter(({ url }) => url.startsWith('https://zoom.us/oauth/token')).length, 2);
});

test('a malformed participant timestamp leaves other reports available', () => {
  const meetings = { u1: [
    { uuid: 'malformed', topic: 'Malformed', start_time: '2026-09-01T14:00:00Z' },
    { uuid: 'available', topic: 'Available', start_time: '2026-09-01T15:00:00Z' },
  ] };
  const env = makeEnv({
    props: PROPS,
    zoom: fakeZoom({
      meetings,
      participantsByUuid: {
        malformed: participants(3, [{ name: 'Invalid', join_time: 123 }]),
        available: participants(3),
      },
    }),
  });
  const result = env.g.pullZoomReports({ from: '2026-09-01', to: '2026-09-01' });
  assert.equal(result.errors, 1);
  assert.equal(result.saved, 1);
  assert.match(result.files[0].name, /^Available/);
});
