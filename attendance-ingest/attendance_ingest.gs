/**
 * MPG Attendance Auto-Ingest
 * ==========================
 * Container-bound Apps Script for the "2026 Morning Prayer Gathering
 * Attendance" spreadsheet. Every day it reads the participant CSVs that
 * zoom_participant_reports.py drops into the Drive folder "MPG Zoom Reports",
 * canonicalizes Zoom display names, and marks a ✓ for each member in the
 * matching month tab / day column — the same thing done by hand until now.
 *
 * Runs in Google's cloud, so it works even when the Mac is asleep.
 *
 * Tabs it manages (created automatically on first run):
 *   Name Map      Zoom display name -> roster name. Edit freely.
 *   Needs Review  names it could not match, one row per (date, name).
 *   Ingest Log    one row per processed CSV — this is what makes re-runs safe.
 *
 * Setup (one time):
 *   1. Open the attendance spreadsheet > Extensions > Apps Script.
 *   2. Paste this whole file over Code.gs and save.
 *   3. Run setup() once from the toolbar and grant access when asked.
 *      That processes the last 14 days and installs a daily 10 AM trigger.
 */

var CONFIG = {
  // "MPG Zoom Reports". The folder was recreated in early Aug 2026 and got a
  // new ID (the old one, 14lOH4cbvN9z2tfALxcLsvJlk7Iy1ZSRi, stopped receiving
  // files after Jul 31). If the ID ever stops matching again, the script
  // falls back to the newest folder with this name; see reportsFolder().
  REPORTS_FOLDER_ID: '1V1vkdJWFI_keONQWGUxsvt-L0nZH2xyq',
  REPORTS_FOLDER_NAME: 'MPG Zoom Reports',
  FILE_PATTERN: /^7-00 AM Prayer Gathering - (\d{4})-(\d{2})-(\d{2})\.csv$/,
  MIN_MINUTES: 5,          // total minutes in the meeting to count as attended
  LOOKBACK_DAYS: 14,       // how far back to look for unprocessed CSVs
  CHECK_MARK: '✓',
  MONTH_TABS: ['January','February','March','April','May','June',
               'July','August','September','October','November','December'],
  TAB_NAME_MAP: 'Name Map',
  TAB_REVIEW: 'Needs Review',
  TAB_LOG: 'Ingest Log'
};

/* Zoom display name -> attendance roster name. Seeded into the "Name Map"
   tab on first run; after that the TAB is the source of truth — edit it, not
   this constant. Built from every variant seen in the 2026 CSV history. */
var DEFAULT_NAME_MAP = {
  'Artus Woodberry': 'Artus Woodberry Jr.',
  'D. Aaron': 'Aaron Dixon',
  'Rhode Aly Benjamin': 'Rhode Benjamin',
  'Devoni': 'Devoni Mills-Catchings',
  'Christin Duggins': 'Christin Dixon',
  'Cesar Yair Orozco': 'Cesar Orozco',
  'Alexus Christie Ulysse': 'Alexus Christie',
  'Lupita Q.': 'Lupita Quisehuatl',
  'Angelique Ramsey': 'Angel Ramsey',
  'Youngjae Kim': 'Young Jae Kim'
};

/** One-time: process recent files now, then install the daily trigger. */
function setup() {
  ingestRecentReports();
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'ingestRecentReports') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('ingestRecentReports')
    .timeBased().everyDays(1).atHour(10).create(); // after the 9 AM Mac job uploads
}

/** Main entry point — also safe to run by hand any time. */
function ingestRecentReports(lookbackDays) {
  var days = (typeof lookbackDays === 'number') ? lookbackDays : CONFIG.LOOKBACK_DAYS;
  var ss = SpreadsheetApp.getActive();
  var nameMap = loadNameMap(ss);
  var processed = loadProcessedSet(ss);
  var cutoff = new Date(Date.now() - days * 86400000);

  var folder = reportsFolder();
  var files = folder.getFiles();
  var todo = [];
  while (files.hasNext()) {
    var f = files.next();
    var m = CONFIG.FILE_PATTERN.exec(f.getName());
    if (!m) continue;                                  // ignore DONE_*, templates, etc.
    if (processed[f.getName()]) continue;              // already ingested
    var meetingDate = new Date(+m[1], +m[2] - 1, +m[3]);
    if (meetingDate < cutoff) continue;
    todo.push({ file: f, date: meetingDate });
  }
  todo.sort(function (a, b) { return a.date - b.date; });

  todo.forEach(function (item) {
    var result = ingestOneCsv(ss, item.file, item.date, nameMap);
    // Only mark a file processed (log it) when the grid was actually found.
    // A transient error — month tab not created yet, grid not located — is
    // left UNlogged so it retries next run instead of being silently lost.
    if (result.note === '') {
      appendLog(ss, item.file.getName(), item.date, result);
    } else {
      Logger.log('attendance: deferring ' + item.file.getName() + ' — ' + result.note + ' (will retry)');
    }
  });
}

/** One-off catch-up: ingest everything from the last 75 days. Safe to rerun. */
function catchUpMissedReports() {
  ingestRecentReports(75);
}

/** The reports folder: by ID when it holds report CSVs, else the newest folder
    named REPORTS_FOLDER_NAME that does. Logs loudly when it had to fall back. */
function reportsFolder() {
  function hasReports(folder) {
    var files = folder.getFiles();
    while (files.hasNext()) {
      if (CONFIG.FILE_PATTERN.test(files.next().getName())) return true;
    }
    return false;
  }
  try {
    var byId = DriveApp.getFolderById(CONFIG.REPORTS_FOLDER_ID);
    if (!byId.isTrashed() && hasReports(byId)) return byId;
  } catch (e) { /* missing or no access: fall through to the name lookup */ }
  var best = null;
  var it = DriveApp.getFoldersByName(CONFIG.REPORTS_FOLDER_NAME);
  while (it.hasNext()) {
    var f = it.next();
    if (f.isTrashed() || !hasReports(f)) continue;
    if (!best || f.getLastUpdated() > best.getLastUpdated()) best = f;
  }
  if (!best) throw new Error('attendance: no "' + CONFIG.REPORTS_FOLDER_NAME + '" folder with report CSVs found');
  Logger.log('attendance: REPORTS_FOLDER_ID is stale, using folder ' + best.getId() + ' found by name');
  return best;
}

/** Parse one CSV and mark attendance. Returns counts for the log. */
function ingestOneCsv(ss, file, meetingDate, nameMap) {
  var rows = Utilities.parseCsv(file.getBlob().getDataAsString('UTF-8'));
  if (!rows.length) return { matched: 0, marked: 0, review: 0, note: 'empty file' };

  var header = rows[0].map(function (h) { return String(h).trim().toLowerCase(); });
  var iName = header.indexOf('name');
  var iDur = -1;
  header.forEach(function (h, i) { if (iDur < 0 && h.indexOf('duration') === 0) iDur = i; });
  if (iName < 0) return { matched: 0, marked: 0, review: 0, note: 'no Name column' };

  // Sum minutes per raw name — people who drop and rejoin appear on several rows.
  var minutes = {};
  rows.slice(1).forEach(function (r) {
    var raw = String(r[iName] || '').trim();
    if (!raw) return;
    minutes[raw] = (minutes[raw] || 0) + (iDur >= 0 ? (parseInt(r[iDur], 10) || 0) : CONFIG.MIN_MINUTES);
  });

  var tab = ss.getSheetByName(CONFIG.MONTH_TABS[meetingDate.getMonth()]);
  if (!tab) return { matched: 0, marked: 0, review: 0, note: 'month tab missing' };

  var grid = locateGrid(tab, meetingDate.getDate());
  if (!grid) return { matched: 0, marked: 0, review: 0, note: 'could not locate Member/day grid' };

  var matched = 0, marked = 0, review = 0;
  Object.keys(minutes).forEach(function (raw) {
    if (minutes[raw] < CONFIG.MIN_MINUTES) return;
    var canonical = canonicalize(raw, nameMap);
    var row = canonical ? grid.rowByName[canonical] : null;
    if (row) {
      matched++;
      var cell = tab.getRange(row, grid.dayCol);
      if (String(cell.getValue()) === '') { cell.setValue(CONFIG.CHECK_MARK); marked++; }
    } else {
      review += addReviewRow(ss, meetingDate, raw, minutes[raw]) ? 1 : 0;
    }
  });
  return { matched: matched, marked: marked, review: review, note: '' };
}

/** Find the header row ("Member" in col A), the day column, and name->row map. */
function locateGrid(tab, dayOfMonth) {
  var values = tab.getDataRange().getValues();
  var headerRow = -1;
  for (var r = 0; r < Math.min(values.length, 10); r++) {
    if (String(values[r][0]).trim() === 'Member') { headerRow = r; break; }
  }
  if (headerRow < 0) return null;

  var dayCol = -1;
  for (var c = 1; c < values[headerRow].length; c++) {
    if (Number(values[headerRow][c]) === dayOfMonth) { dayCol = c + 1; break; } // 1-indexed
  }
  if (dayCol < 0) return null;

  var rowByName = {};
  for (var r2 = headerRow + 1; r2 < values.length; r2++) {
    var name = String(values[r2][0]).trim();
    // skip section rows like "Team 1  •  9 members" and blanks
    if (name && name.indexOf('•') === -1 && name.indexOf('/') !== 0) {
      rowByName[name] = r2 + 1; // 1-indexed sheet row
    }
  }
  return { rowByName: rowByName, dayCol: dayCol };
}

/** Normalize a Zoom display name, then apply the Name Map tab. */
function canonicalize(raw, nameMap) {
  if (nameMap[raw]) return nameMap[raw];
  var n = raw
    .replace(/\(.*?\)/g, ' ')          // "(Las Vegas)"
    .replace(/\|.*$/, ' ')             // "... | Las Vegas"
    .replace(/^.*?\|/, ' ')            // "Las Vegas | ..."
    .replace(/^[BSDEM]\.\s*/, '')      // "B. " / "S. " title prefixes
    .replace(/\s+/g, ' ').trim();
  return nameMap[n] || n || null;
}

/* ----------------------- managed tabs ----------------------- */

function loadNameMap(ss) {
  var tab = ss.getSheetByName(CONFIG.TAB_NAME_MAP);
  if (!tab) {
    tab = ss.insertSheet(CONFIG.TAB_NAME_MAP);
    var seed = [['Zoom Name', 'Roster Name']];
    Object.keys(DEFAULT_NAME_MAP).forEach(function (k) { seed.push([k, DEFAULT_NAME_MAP[k]]); });
    tab.getRange(1, 1, seed.length, 2).setValues(seed);
    tab.getRange(1, 1, 1, 2).setFontWeight('bold');
  }
  var map = {};
  tab.getDataRange().getValues().slice(1).forEach(function (r) {
    var from = String(r[0]).trim(), to = String(r[1]).trim();
    if (from && to) map[from] = to;
  });
  return map;
}

/** Append to Needs Review unless that (date, name) is already there. */
function addReviewRow(ss, meetingDate, raw, mins) {
  var tab = ss.getSheetByName(CONFIG.TAB_REVIEW);
  if (!tab) {
    tab = ss.insertSheet(CONFIG.TAB_REVIEW);
    tab.getRange(1, 1, 1, 4)
      .setValues([['Date', 'Zoom Name', 'Minutes', 'How to fix']])
      .setFontWeight('bold');
  }
  var dateStr = Utilities.formatDate(meetingDate, Session.getScriptTimeZone(), 'yyyy-MM-dd');
  var existing = tab.getDataRange().getValues();
  for (var r = 1; r < existing.length; r++) {
    if (String(existing[r][0]) === dateStr && String(existing[r][1]) === raw) return false;
  }
  tab.appendRow([dateStr, raw, mins,
    'Add a "Name Map" row for this Zoom name, then delete this line and re-run ingestRecentReports']);
  return true;
}

function loadProcessedSet(ss) {
  var tab = ss.getSheetByName(CONFIG.TAB_LOG);
  var set = {};
  if (tab) {
    tab.getDataRange().getValues().slice(1).forEach(function (r) {
      if (r[0]) set[String(r[0])] = true;
    });
  }
  return set;
}

function appendLog(ss, fileName, meetingDate, result) {
  var tab = ss.getSheetByName(CONFIG.TAB_LOG);
  if (!tab) {
    tab = ss.insertSheet(CONFIG.TAB_LOG);
    tab.getRange(1, 1, 1, 7)
      .setValues([['File', 'Meeting Date', 'Matched', 'Marked', 'Needs Review', 'Note', 'Run At']])
      .setFontWeight('bold');
  }
  tab.appendRow([
    fileName,
    Utilities.formatDate(meetingDate, Session.getScriptTimeZone(), 'yyyy-MM-dd'),
    result.matched, result.marked, result.review, result.note,
    Utilities.formatDate(new Date(), Session.getScriptTimeZone(), 'yyyy-MM-dd HH:mm:ss')
  ]);
}
