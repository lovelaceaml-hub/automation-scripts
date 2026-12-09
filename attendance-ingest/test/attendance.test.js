'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

function loadScripts(globals = {}) {
  const context = vm.createContext(globals);
  for (const name of ['attendance_ingest.gs', 'attendance_repair.gs']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '..', name), 'utf8'), context);
  }
  return context;
}

test('ingest and repair use the same day columns without inherited roster keys', () => {
  const g = loadScripts();
  const values = [
    ['Member', 'Team', '01', 2, 'Total', '% Attend'],
    ['Member 1', '1', '✓', 'X', 2, '100%'],
  ];
  const tab = { getDataRange: () => ({ getValues: () => values }) };
  const grid = g.locateGrid(tab, 1);
  assert.equal(grid.dayCol, 3);
  assert.equal(grid.rowByName['Member 1'], 2);
  assert.equal(grid.rowByName.constructor, undefined);
  assert.equal(g.countMeetingsHeld_(g.readAttendanceGrid_(tab)), 2);
});

test('normalization handles a location on either side of a display name', () => {
  const g = loadScripts();
  const map = Object.assign(Object.create(null), { 'Participant': 'Roster name' });
  assert.equal(g.canonicalize('Las Vegas | Participant', map), 'Roster name');
  assert.equal(g.canonicalize('Participant | Las Vegas', map), 'Roster name');
});

test('one run skips duplicate filenames and reports from other workbook years', () => {
  const filenames = [
    '7-00 AM Prayer Gathering - 2026-12-08.csv',
    '7-00 AM Prayer Gathering - 2026-12-08.csv',
    '7-00 AM Prayer Gathering - 2025-12-09.csv',
    '7-00 AM Prayer Gathering - 2026-12-32.csv',
  ];
  const events = [];
  const g = loadScripts({
    Date: class extends Date {
      constructor(...args) { super(...(args.length ? args : [2026, 11, 9])); }
    },
    LockService: { getDocumentLock: () => ({
      waitLock: () => events.push('lock'),
      releaseLock: () => events.push('release'),
    }) },
    SpreadsheetApp: {
      getActive: () => ({ getSheetByName: () => null }),
      flush: () => events.push('flush'),
    },
    PropertiesService: { getScriptProperties: () => ({ getProperty: () => null }) },
  });
  const files = filenames.map((name) => ({ getName: () => name }));
  g.reportsFolder = () => ({ getFiles: () => ({
    hasNext: () => files.length > 0,
    next: () => files.shift(),
  }) });
  g.loadNameMap = () => Object.create(null);
  g.ingestOneCsv = () => ({ note: '' });
  g.appendLog = (_, filename) => events.push(filename);
  g.ingestRecentReports(400);
  assert.deepEqual(events, ['lock', filenames[0], 'flush', 'release']);
});
