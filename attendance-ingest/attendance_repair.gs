/**
 * Attendance workbook repair — audit first, fix only when you say so.
 *
 * WHY THIS EXISTS
 * The "/ N meetings" sub-header on each month tab reads "/ 0 meetings" from
 * March onward, so the "% Attend" column has been blank on every tab since
 * April 2026. Nothing was wrong with the attendance marks themselves — only
 * the denominator that the percentage divides by.
 *
 * HOW TO USE IT
 *   1. Run  auditAttendance()   — changes NOTHING. Prints what it found and
 *      what it would change, for every month tab.
 *   2. Read the log (View → Logs, or the execution log panel).
 *   3. If it looks right, run  repairAttendance()  — writes the corrected
 *      meeting counts and nothing else.
 *
 * It is deliberately conservative: it only ever writes the "/ N meetings"
 * cell. It never touches a member's name, a checkmark, or a formula. If the
 * "% Attend" column is a formula that divides by that cell, it recalculates
 * on its own the moment the denominator is right.
 *
 * Safe to run twice — the second run reports "already correct" and writes
 * nothing.
 */

var REPAIR = {
  MEETINGS_PATTERN: /^\s*\/\s*(\d+)\s*meetings?\s*$/i,
  HEADER_SEARCH_ROWS: 10,   // same ceiling locateGrid() uses
  MAX_PREAMBLE_ROWS: 8      // how far above the header to look for the sub-header
};

/** Read-only. Reports what is wrong and what would change. */
function auditAttendance() {
  runRepair_(true);
}

/** Writes the corrected meeting counts. Run auditAttendance() first. */
function repairAttendance() {
  runRepair_(false);
}

function runRepair_(dryRun) {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var log = [];
  log.push(dryRun
    ? '=== AUDIT ONLY — nothing will be changed ==='
    : '=== REPAIR — writing corrected meeting counts ===');
  log.push('Workbook: ' + ss.getName());
  log.push('');

  var fixed = 0, alreadyOk = 0, skipped = 0;

  CONFIG.MONTH_TABS.forEach(function (monthName) {
    var tab = ss.getSheetByName(monthName);
    if (!tab) { log.push(monthName + ': no tab — skipped'); skipped++; return; }

    var grid = readGrid_(tab);
    if (!grid) {
      log.push(monthName + ': could not find a "Member" header row in the first ' +
               REPAIR.HEADER_SEARCH_ROWS + ' rows — skipped (the ingest would skip it too)');
      skipped++;
      return;
    }

    var actual = countMeetingsHeld_(grid);
    var cell = findMeetingsCell_(grid);

    if (!cell) {
      log.push(monthName + ': ' + actual + ' meetings held, but no "/ N meetings" cell found — skipped');
      skipped++;
      return;
    }

    if (cell.value === actual) {
      log.push(monthName + ': already correct (' + actual + ' meetings)');
      alreadyOk++;
      return;
    }

    log.push(monthName + ': says "/ ' + cell.value + ' meetings", actual is ' + actual +
             '  →  ' + (dryRun ? 'would fix' : 'FIXED') +
             '   [' + cell.a1 + ']');

    if (!dryRun) {
      tab.getRange(cell.row, cell.col).setValue('/ ' + actual + ' meetings');
    }
    fixed++;
  });

  log.push('');
  log.push('Summary: ' + fixed + (dryRun ? ' would be fixed' : ' fixed') +
           ', ' + alreadyOk + ' already correct, ' + skipped + ' skipped.');
  if (dryRun && fixed > 0) {
    log.push('');
    log.push('If that looks right, run repairAttendance() to apply it.');
  }

  var text = log.join('\n');
  Logger.log(text);
  return text;
}

/** Grab the whole tab once, plus where the header and day columns are. */
function readGrid_(tab) {
  var values = tab.getDataRange().getValues();
  var headerRow = -1;
  for (var r = 0; r < Math.min(values.length, REPAIR.HEADER_SEARCH_ROWS); r++) {
    if (String(values[r][0]).trim() === 'Member') { headerRow = r; break; }
  }
  if (headerRow < 0) return null;

  // Day columns are the bare integers 1..31 in the header row. Both the
  // Jan-Mar layout (Member|Total|%|1..N) and the Apr-Dec one
  // (Member|Team|1..N|Total|%) are handled, because we look at the values
  // rather than assuming a position.
  var dayCols = [];
  for (var c = 1; c < values[headerRow].length; c++) {
    var raw = String(values[headerRow][c]).trim();
    var n = Number(raw);
    if (raw !== '' && String(parseInt(raw, 10)) === raw && n >= 1 && n <= 31) {
      dayCols.push(c);
    }
  }
  return { values: values, headerRow: headerRow, dayCols: dayCols };
}

/**
 * How many gatherings actually happened: day columns holding at least one
 * checkmark. Derived from the sheet's own data, so it cannot drift from it.
 */
function countMeetingsHeld_(grid) {
  var held = 0;
  grid.dayCols.forEach(function (c) {
    for (var r = grid.headerRow + 1; r < grid.values.length; r++) {
      var v = String(grid.values[r][c]).trim();
      if (v === CONFIG.CHECK_MARK || v === '✓' || v === 'x' || v === 'X') { held++; return; }
    }
  });
  return held;
}

/** Find the "/ N meetings" cell anywhere in the rows around the header. */
function findMeetingsCell_(grid) {
  var from = Math.max(0, grid.headerRow - REPAIR.MAX_PREAMBLE_ROWS);
  var to = Math.min(grid.values.length, grid.headerRow + 3);
  for (var r = from; r < to; r++) {
    for (var c = 0; c < grid.values[r].length; c++) {
      var m = REPAIR.MEETINGS_PATTERN.exec(String(grid.values[r][c]));
      if (m) {
        return {
          row: r + 1, col: c + 1,
          value: Number(m[1]),
          a1: columnLetter_(c + 1) + (r + 1)
        };
      }
    }
  }
  return null;
}

function columnLetter_(col) {
  var s = '';
  while (col > 0) { var m = (col - 1) % 26; s = String.fromCharCode(65 + m) + s; col = (col - m - 1) / 26; }
  return s;
}
