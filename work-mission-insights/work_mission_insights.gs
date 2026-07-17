/**
 * Work Mission Insights
 * =====================
 * Container-bound Apps Script for the "Work Mission Workplace Status Update
 * (Responses)" spreadsheet. Rebuilds an "Insights" tab with per-team rollups,
 * work-condition breakdown, challenge themes, and venue opportunities —
 * the aggregation that until now required scanning ~53 raw rows by hand.
 *
 * Setup (one time):
 *   1. Open the RESPONSES spreadsheet (the Form-linked Google Sheet in
 *      "Forms & Responses", not the xlsx exports) > Extensions > Apps Script.
 *   2. Paste this file over Code.gs, save, run setup() once and grant access.
 *      That builds the Insights tab now, then refreshes it automatically on
 *      every new form submission.
 *
 * Quarter-over-quarter: each refresh also appends a snapshot row (per team,
 * per quarter) to a "History" tab, so deltas accumulate as future quarterly
 * forms come in.
 */

var CONFIG = {
  RESPONSES_TAB: 'Form Responses 1',
  INSIGHTS_TAB: 'Insights',
  HISTORY_TAB: 'History',
  COLS: {
    team: 'Team',
    name: 'Fu', // the form's short-labeled full-name column
    workplace: 'Workplace Name',
    condition: 'Work Condition',
    simple: 'How many# Simple Preaching Completed',
    valid: 'What is the # of Valid Preaching you completed at your workplace?',
    baptisms: 'What is the # of Baptisms you completed at your workplace?',
    goals: 'What are your 2026 goals for completing the gospel at your workplace?',
    challenges: 'What challenges, if any, are you currently facing in your workplace mission efforts?',
    facilities: 'Does your job have facilities to potentially host Bible seminars, gatherings, forums, etc. for WM & ASEZ WAO activities?'
  }
};

var CHALLENGE_THEMES = [
  ['Time / schedule conflicts', ['time', 'schedule', 'shift', 'hours', 'busy', 'ocopado']],
  ['Remote isolation', ['remote', 'different states', 'travel']],
  ['Religion restricted at work', ['not allowed', 'religion', 'frowned', 'government', 'termination', 'rule', 'non religious']],
  ['Relationship-building', ['relationship', 'bond', 'rapport']],
  ['Gossip / slander', ['gossip', 'slander']],
  ['Works alone / no coworkers', ['work alone', 'no direct', 'no co-workers', 'no coworkers', 'myself']]
];

function setup() {
  refreshInsights();
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'refreshInsights') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('refreshInsights')
    .forSpreadsheet(SpreadsheetApp.getActive()).onFormSubmit().create();
}

/* Lenient numeric parse: "5"->5, "About 12"->12, "Approx 100-200"->100,
   "1,500"->1500, "3.5"->4, "Two"->2, "Zero"/"None"/"O"->0, "Yes"/blank->null. */
function leni(v) {
  if (v == null || v === '') return null;
  if (typeof v === 'number') return Math.round(v);
  var s = String(v).trim().toLowerCase().replace(/,/g, ''); // drop thousands separators
  var words = { zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, none: 0, o: 0 };
  if (s in words) return words[s];
  var m = s.match(/\d+(\.\d+)?/); // full number, not just the first digit run
  return m ? Math.round(parseFloat(m[0])) : null;
}

function conditionBucket(raw) {
  var s = String(raw || '').toLowerCase();
  if (s.indexOf('hybrid') !== -1) return 'Hybrid';
  if (s.indexOf('remote') !== -1) return 'Remote';
  if (s.indexOf('on-site') !== -1 || s.indexOf('in-person') !== -1) return 'On-site';
  return s ? 'Mobile / other' : 'Unspecified';
}

function refreshInsights() {
  var ss = SpreadsheetApp.getActive();
  var src = ss.getSheetByName(CONFIG.RESPONSES_TAB) || ss.getSheets()[0];
  var values = src.getDataRange().getValues();
  if (values.length < 2) return;
  var header = values[0].map(String);
  var idx = {};
  Object.keys(CONFIG.COLS).forEach(function (k) { idx[k] = header.indexOf(CONFIG.COLS[k]); });

  var teams = {}, conditions = {}, themes = {}, facilities = [];
  var noChallenge = 0, withChallenge = 0;
  CHALLENGE_THEMES.forEach(function (t) { themes[t[0]] = 0; });

  // Dedup repeat submissions: keep only the LATEST row per person (form
  // responses are chronological, so a later row wins), keyed by email if
  // present else by name. Prevents double-counting (e.g. two Artus rows).
  var emailIdx = header.indexOf('Email Address');
  var keyIdx = emailIdx >= 0 ? emailIdx : idx.name;
  var latest = {};
  values.slice(1).forEach(function (row, i) {
    if (!row.join('')) return;
    var k = (keyIdx >= 0 ? String(row[keyIdx] || '').trim().toLowerCase() : '') || ('__row' + i);
    latest[k] = row;
  });

  Object.keys(latest).forEach(function (lk) {
    var row = latest[lk];
    var get = function (k) { return idx[k] >= 0 ? row[idx[k]] : ''; };
    var team = String(get('team') || '?').trim() || '?';
    var t = teams[team] || (teams[team] = { n: 0, simple: 0, valid: 0, bapt: 0, unparseable: 0 });
    t.n++;
    ['simple', 'valid', 'baptisms'].forEach(function (k, i) {
      var v = leni(get(k));
      if (v == null) { t.unparseable++; return; }
      t[['simple', 'valid', 'bapt'][i]] += v;
    });
    var cond = conditionBucket(get('condition'));
    conditions[cond] = (conditions[cond] || 0) + 1;

    var ch = String(get('challenges') || '').trim();
    var chl = ch.toLowerCase();
    if (!ch || chl === 'none' || chl === 'n/a' || chl === 'na' || chl === 'none at the moment') {
      noChallenge++;
    } else {
      withChallenge++;
      CHALLENGE_THEMES.forEach(function (th) {
        if (th[1].some(function (kw) { return chl.indexOf(kw) !== -1; })) themes[th[0]]++;
      });
    }
    var fac = String(get('facilities') || '').trim();
    if (fac && ['no', 'n', '.', ''].indexOf(fac.toLowerCase()) === -1) {
      facilities.push(String(get('name')).trim() + ' — ' + String(get('workplace')).trim() + ' (' + fac + ')');
    }
  });

  /* ---- write the Insights tab ---- */
  var out = ss.getSheetByName(CONFIG.INSIGHTS_TAB) || ss.insertSheet(CONFIG.INSIGHTS_TAB);
  out.clear();
  var rows = [];
  rows.push(['Work Mission Insights — refreshed ' +
    Utilities.formatDate(new Date(), Session.getScriptTimeZone(), 'yyyy-MM-dd HH:mm')]);
  rows.push([]);
  rows.push(['Team', 'Responses', 'Simple preaching', 'Valid preaching', 'Baptisms', 'Unparseable answers']);
  var teamNames = Object.keys(teams).sort();
  var tot = { n: 0, simple: 0, valid: 0, bapt: 0, unparseable: 0 };
  teamNames.forEach(function (name) {
    var t = teams[name];
    rows.push([name, t.n, t.simple, t.valid, t.bapt, t.unparseable || '']);
    Object.keys(tot).forEach(function (k) { tot[k] += t[k] || 0; });
  });
  rows.push(['TOTAL', tot.n, tot.simple, tot.valid, tot.bapt, tot.unparseable || '']);
  rows.push([]);
  rows.push(['Work condition', 'Count']);
  Object.keys(conditions).sort().forEach(function (c) { rows.push([c, conditions[c]]); });
  rows.push([]);
  rows.push(['Challenge themes (' + withChallenge + ' reported, ' + noChallenge + ' said none)', 'Count']);
  CHALLENGE_THEMES.forEach(function (th) { if (themes[th[0]]) rows.push([th[0], themes[th[0]]]); });
  rows.push([]);
  rows.push(['Venue opportunities (' + facilities.length + ')']);
  facilities.forEach(function (f) { rows.push([f]); });

  var width = 6;
  out.getRange(1, 1, rows.length, width).setValues(rows.map(function (r) {
    while (r.length < width) r.push('');
    return r.slice(0, width);
  }));
  out.getRange(1, 1).setFontWeight('bold');
  out.setColumnWidth(1, 320);

  /* ---- append per-team snapshot to History for quarter-over-quarter ---- */
  var hist = ss.getSheetByName(CONFIG.HISTORY_TAB) || ss.insertSheet(CONFIG.HISTORY_TAB);
  if (hist.getLastRow() === 0) {
    hist.appendRow(['Quarter', 'Team', 'Responses', 'Simple', 'Valid', 'Baptisms']);
    hist.getRange(1, 1, 1, 6).setFontWeight('bold');
  }
  var now = new Date();
  var quarter = now.getFullYear() + '-Q' + (Math.floor(now.getMonth() / 3) + 1);
  // one snapshot per quarter: replace this quarter's rows if they exist
  var histVals = hist.getDataRange().getValues();
  for (var r = histVals.length - 1; r >= 1; r--) {
    if (String(histVals[r][0]) === quarter) hist.deleteRow(r + 1);
  }
  teamNames.forEach(function (name) {
    var t = teams[name];
    hist.appendRow([quarter, name, t.n, t.simple, t.valid, t.bapt]);
  });
}
