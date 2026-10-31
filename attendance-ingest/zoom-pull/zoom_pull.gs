/**
 * MPG Zoom Pull
 * =============
 * Standalone Apps Script project (owned by Anthony only, NOT bound to the
 * attendance sheet). Every morning it pulls the Zoom participant report for
 * every meeting with at least 3 different people and saves it as a CSV in one
 * of three Drive folders:
 *
 *   original prayer gathering (meeting 82586736166, or "Prayer Gathering" in
 *     the topic)  -> "MPG Zoom Reports", read by the bound attendance_ingest.gs
 *   new Work Mission prayer gathering (meeting 88212834705)
 *                 -> "New WM Prayer Gathering Reports"
 *   anything else -> "Other Meetings"
 *
 * It replaces the Mac job ~/Automation/zoom_participant_reports.py
 * (launchd com.anthony.zoom-reports) and writes byte-identical CSVs:
 *
 *   file name  prayer gatherings: "7-00 AM [WM ]Prayer Gathering - <UTC date of start>.csv"
 *              others: "<topic, / : * ? " < > | \ replaced by -> - <Pacific yyyy-MM-dd HHmm>.csv"
 *   columns    Name, Join Time, Leave Time, Duration (minutes)
 *   times      Pacific, MM/dd/yyyy h:mm:ss AM
 *   duration   whole minutes, rounded half to even like Python's round()
 *   skips      a meeting whose file or DONE_ file already exists (for the two
 *              prayer gatherings, any "*<Pacific date>.csv" in its folder), and
 *              meetings with fewer than 3 different people
 *
 * Why standalone: Script Properties of a container-bound script are readable
 * by every editor of the spreadsheet. The Zoom Server-to-Server secret grants
 * account-wide report access, so it lives here, away from sheet editors.
 *
 * Script Properties (Project Settings > Script Properties), never in code:
 *   ZOOM_ACCOUNT_ID, ZOOM_CLIENT_ID, ZOOM_CLIENT_SECRET   required
 *   REPORTS_FOLDER_ID, NEW_WM_FOLDER_ID, OTHER_FOLDER_ID   optional, override
 *                       the folder ids in ZP.FOLDERS
 *   TEST_FOLDER_ID      optional, an empty folder for the parity backfill
 *   OPS_BEAT_URL, OPS_TOKEN_CLOUD   optional cloud monitor; skipped when unset
 *
 * Entry points:
 *   setup()           checkSetup() then setupTrigger(): the one function to run once
 *   checkSetup()      confirms the folders and the Zoom login, writes nothing
 *   dailyPull()       what the trigger runs (14-day lookback)
 *   backfillParity()  edit the dates inside, then run: writes into TEST_FOLDER_ID
 *   dryRunRecent()    logs what dailyPull would write, writes nothing
 *   setupTrigger()    installs the one daily trigger (fires between 9 and 10 AM)
 */

var ZP = {
  NEW_WM_MEETING_IDS: [88212834705],
  NEW_WM_FILE_TOPIC: '7:00 AM WM Prayer Gathering',
  PRAYER_MEETING_IDS: [82586736166],
  PRAYER_TOPIC_KEY: 'Prayer Gathering',
  PRAYER_FILE_TOPIC: '7:00 AM Prayer Gathering', // the name the attendance sheet reads
  MIN_PEOPLE: 3,
  // Folders in lovelace.aml@gmail.com's My Drive/Automation/Zoom Reports
  FOLDERS: {
    prayer: { prop: 'REPORTS_FOLDER_ID', id: '1V1vkdJWFI_keONQWGUxsvt-L0nZH2xyq' }, // MPG Zoom Reports
    newwm: { prop: 'NEW_WM_FOLDER_ID', id: '1h_mEMGqgUWbOM4khXrjMJNBoxFbhFVst' },   // New WM Prayer Gathering Reports
    other: { prop: 'OTHER_FOLDER_ID', id: '1o2xHPZDbBreFMLA8iC51qHVFamAqbf1C' }     // Other Meetings
  },
  LOOKBACK_DAYS: 14,
  TZ: 'America/Los_Angeles',
  API: 'https://api.zoom.us/v2',
  TOKEN_URL: 'https://zoom.us/oauth/token',
  CHUNK_DAYS: 30,
  PAGE_SIZE: 300,
  MAX_RETRIES: 4,
  JOB: 'zoom-reports',
  COLUMNS: [['name', 'Name'], ['join_time', 'Join Time'],
            ['leave_time', 'Leave Time'], ['duration', 'Duration (minutes)']]
};

function zpProps_() { return PropertiesService.getScriptProperties(); }

function zpLog_(message) { console.log('[zoom-pull] ' + message); }

/* ------------------------------------------------------------------ auth */

function zoomToken_() {
  var cache = CacheService.getScriptCache();
  var cached = cache.get('zoomToken');
  if (cached) return cached;
  var props = zpProps_();
  var accountId = props.getProperty('ZOOM_ACCOUNT_ID');
  var clientId = props.getProperty('ZOOM_CLIENT_ID');
  var clientSecret = props.getProperty('ZOOM_CLIENT_SECRET');
  var missing = [];
  if (!accountId) missing.push('ZOOM_ACCOUNT_ID');
  if (!clientId) missing.push('ZOOM_CLIENT_ID');
  if (!clientSecret) missing.push('ZOOM_CLIENT_SECRET');
  if (missing.length) throw new Error('Missing Script Properties: ' + missing.join(', '));
  var response = zpFetch_(ZP.TOKEN_URL + '?grant_type=account_credentials&account_id=' +
      encodeURIComponent(accountId), {
    method: 'post',
    headers: { Authorization: 'Basic ' + Utilities.base64Encode(clientId + ':' + clientSecret) }
  });
  var token = JSON.parse(response.getContentText()).access_token;
  if (!token) throw new Error('Zoom auth returned no access token');
  cache.put('zoomToken', token, 3000); // tokens live one hour
  return token;
}

/** UrlFetchApp with retries on 429 and 5xx. Never logs headers or bodies. */
function zpFetch_(url, options) {
  options = options || {};
  options.muteHttpExceptions = true;
  for (var attempt = 0; ; attempt++) {
    var response = UrlFetchApp.fetch(url, options);
    var code = response.getResponseCode();
    if (code >= 200 && code < 300) return response;
    var retryable = code === 429 || code >= 500;
    if (!retryable || attempt >= ZP.MAX_RETRIES) {
      var where = url.split('?')[0];
      throw new Error('Zoom HTTP ' + code + ' for ' + where);
    }
    var headers = response.getHeaders ? response.getHeaders() : {};
    var wait = Number(headers['Retry-After'] || headers['retry-after']) || Math.pow(2, attempt + 1);
    Utilities.sleep(Math.min(wait, 30) * 1000);
  }
}

/** GET every page of a Zoom list (follows next_page_token). */
function zoomGetAll_(path, params, listKey) {
  var headers = { Authorization: 'Bearer ' + zoomToken_() };
  var results = [];
  var query = {};
  for (var k in params) query[k] = params[k];
  while (true) {
    var qs = Object.keys(query).map(function (key) {
      return encodeURIComponent(key) + '=' + encodeURIComponent(query[key]);
    }).join('&');
    var data = JSON.parse(zpFetch_(ZP.API + path + (qs ? '?' + qs : ''), { headers: headers }).getContentText());
    var list = data[listKey] || [];
    for (var i = 0; i < list.length; i++) results.push(list[i]);
    if (!data.next_page_token) return results;
    query.next_page_token = data.next_page_token;
  }
}

/* --------------------------------------------------------------- formats */

function zpPacificDate_(iso) {
  return Utilities.formatDate(new Date(iso), ZP.TZ, 'yyyy-MM-dd');
}

function zpUtcDate_(iso) {
  return Utilities.formatDate(new Date(iso), 'UTC', 'yyyy-MM-dd');
}

/** Same as the Python clean_topic(): / : * ? " < > | \ become -, 80 chars. */
function zpCleanTopic_(topic) {
  var safe = String(topic || 'Untitled Meeting').replace(/[\/:*?"<>|\\]/g, '-').trim();
  return safe.replace(/\s+/g, ' ').substring(0, 80);
}

/** Same as the Python safe_filename(): UTC date, sanitized topic, 80 chars. */
function zpFileName_(topic, startTime) {
  var date = 'unknown-date';
  if (startTime) {
    var d = new Date(startTime);
    if (!isNaN(d.getTime())) date = zpUtcDate_(startTime);
  }
  return zpCleanTopic_(topic) + ' - ' + date + '.csv';
}

/** 'newwm', 'prayer' or 'other', like the Python is_new_wm()/is_prayer_gathering(). */
function zpKind_(meeting) {
  var id = Number(meeting.id);
  if (ZP.NEW_WM_MEETING_IDS.indexOf(id) !== -1) return 'newwm';
  if (ZP.PRAYER_MEETING_IDS.indexOf(id) !== -1 ||
      String(meeting.topic || '').indexOf(ZP.PRAYER_TOPIC_KEY) !== -1) return 'prayer';
  return 'other';
}

/** Same as the Python report_filename(). */
function zpReportName_(meeting) {
  var kind = zpKind_(meeting);
  if (kind === 'newwm') return zpFileName_(ZP.NEW_WM_FILE_TOPIC, meeting.start_time);
  if (kind === 'prayer') return zpFileName_(ZP.PRAYER_FILE_TOPIC, meeting.start_time);
  var stamp = 'unknown-date';
  var d = meeting.start_time ? new Date(meeting.start_time) : null;
  if (d && !isNaN(d.getTime())) stamp = Utilities.formatDate(d, ZP.TZ, 'yyyy-MM-dd HHmm');
  return zpCleanTopic_(meeting.topic) + ' - ' + stamp + '.csv';
}

/** Different people, not rows, like the Python count_people(). */
function zpCountPeople_(participants) {
  var keys = {};
  participants.forEach(function (p) {
    var key = String(p.name || p.user_email || p.id || '').trim().toLowerCase();
    if (key) keys[key] = true;
  });
  return Object.keys(keys).length;
}

function zpTime_(iso) {
  if (!iso) return '';
  return Utilities.formatDate(new Date(iso), ZP.TZ, 'MM/dd/yyyy h:mm:ss a');
}

/** Python's str(round(int(seconds) / 60)): half to even, '' for 0 or missing. */
function zpMinutes_(seconds) {
  if (!seconds) return '';
  var s = Number(seconds);
  if (isNaN(s)) return String(seconds);
  s = s < 0 ? Math.ceil(s) : Math.floor(s);
  var q = Math.floor(s / 60);
  var r = s - q * 60;
  if (r > 30) q += 1;
  else if (r === 30 && q % 2 !== 0) q += 1;
  return String(q);
}

/** Python csv.writer defaults: QUOTE_MINIMAL, "\r\n" after every row. */
function zpCsvField_(value) {
  var text = value === null || value === undefined ? '' : String(value);
  if (/[",\r\n]/.test(text)) return '"' + text.replace(/"/g, '""') + '"';
  return text;
}

function zpCsv_(participants) {
  var lines = [ZP.COLUMNS.map(function (c) { return zpCsvField_(c[1]); }).join(',')];
  participants.forEach(function (p) {
    var row = {
      name: p.name === undefined ? '' : p.name,
      join_time: 'join_time' in p ? zpTime_(p.join_time) : '',
      leave_time: 'leave_time' in p ? zpTime_(p.leave_time) : '',
      duration: 'duration' in p ? zpMinutes_(p.duration) : ''
    };
    lines.push(ZP.COLUMNS.map(function (c) { return zpCsvField_(row[c[0]]); }).join(','));
  });
  return lines.join('\r\n') + '\r\n';
}

/* ----------------------------------------------------------------- dates */

function zpAddDays_(ymd, days) {
  var p = ymd.split('-');
  var d = new Date(Date.UTC(Number(p[0]), Number(p[1]) - 1, Number(p[2]) + days));
  return Utilities.formatDate(d, 'UTC', 'yyyy-MM-dd');
}

/** Inclusive ranges of at most 30 days, like get_date_chunks(). */
function zpChunks_(from, to) {
  var chunks = [];
  var start = from;
  while (start <= to) {
    var end = zpAddDays_(start, ZP.CHUNK_DAYS - 1);
    if (end > to) end = to;
    chunks.push([start, end]);
    start = zpAddDays_(end, 1);
  }
  return chunks;
}

/* ------------------------------------------------------------------ main */

/**
 * Pull reports. opts: {from, to (yyyy-MM-dd, default: last 14 days through
 * today, Pacific), folderId (sends every kind into this one folder, for the
 * parity backfill), dryRun (write nothing; returns the files it would write)}.
 */
function pullZoomReports(opts) {
  opts = opts || {};
  var started = new Date();
  var today = Utilities.formatDate(started, ZP.TZ, 'yyyy-MM-dd');
  var from = opts.from || zpAddDays_(today, -ZP.LOOKBACK_DAYS);
  var to = opts.to || today;
  zpLog_('range ' + from + ' to ' + to + (opts.dryRun ? ' (dry run)' : ''));

  // One folder and one list of existing file names per kind, loaded on first use.
  var targets = {};
  function target(kind) {
    if (targets[kind]) return targets[kind];
    var folder = DriveApp.getFolderById(opts.folderId || zpFolderId_(kind));
    var existing = {};
    var files = folder.searchFiles('trashed = false');
    while (files.hasNext()) existing[files.next().getName()] = true;
    targets[kind] = { folder: folder, existing: existing };
    return targets[kind];
  }

  var users = zoomGetAll_('/users', { status: 'active', page_size: ZP.PAGE_SIZE }, 'users');
  var seen = {};
  var meetings = [];
  zpChunks_(from, to).forEach(function (range) {
    users.forEach(function (user) {
      var uid = user.id || user.email;
      var list;
      try {
        list = zoomGetAll_('/report/users/' + encodeURIComponent(uid) + '/meetings',
          { from: range[0], to: range[1], page_size: ZP.PAGE_SIZE, type: 'past' }, 'meetings');
      } catch (e) {
        zpLog_('skipping one user: ' + e.message);
        return;
      }
      list.forEach(function (m) {
        if (m.uuid && !seen[m.uuid]) {
          seen[m.uuid] = true;
          meetings.push(m);
        }
      });
    });
  });
  meetings.sort(function (a, b) {
    var x = a.start_time || '', y = b.start_time || '';
    return x < y ? -1 : x > y ? 1 : 0;
  });

  var result = { from: from, to: to, matched: meetings.length, saved: 0, existing: 0, low: 0, errors: 0, files: [] };
  meetings.forEach(function (m) {
    var kind = zpKind_(m);
    var t = target(kind);
    var existing = t.existing;
    var name = zpReportName_(m);
    var pacific = zpPacificDate_(m.start_time);
    var already = existing[name] || existing['DONE_' + name] || (kind !== 'other' &&
      Object.keys(existing).some(function (n) { return n.slice(-(pacific.length + 4)) === pacific + '.csv'; }));
    if (already) { result.existing++; return; }
    var uuid = String(m.uuid);
    if (uuid.indexOf('/') !== -1 || uuid.indexOf('//') === 0) {
      uuid = encodeURIComponent(encodeURIComponent(uuid));
    }
    var participants;
    try {
      participants = zoomGetAll_('/report/meetings/' + uuid + '/participants', { page_size: ZP.PAGE_SIZE }, 'participants');
    } catch (e) {
      result.errors++;
      zpLog_('could not fetch participants for ' + pacific + ': ' + e.message);
      return;
    }
    if (zpCountPeople_(participants) < ZP.MIN_PEOPLE) { result.low++; return; }
    var csv = zpCsv_(participants);
    if (opts.dryRun) {
      result.files.push({ name: name, kind: kind, rows: participants.length, csv: csv });
    } else {
      t.folder.createFile(name, csv, MimeType.CSV);
      existing[name] = true;
      result.files.push({ name: name, kind: kind, rows: participants.length });
    }
    result.saved++;
    zpLog_((opts.dryRun ? 'would write ' : 'wrote ') + name + ' (' + participants.length + ' rows)');
  });

  result.seconds = Math.round((new Date() - started) / 1000);
  zpLog_('done: ' + result.saved + ' saved, ' + result.existing + ' existing, ' + result.low +
         ' low-participant, ' + result.errors + ' errors');
  return result;
}

/** The trigger target. Records a short status and beats the cloud monitor. */
function dailyPull() {
  var started = new Date();
  zpBeat_('start', '', null);
  try {
    var r = pullZoomReports({});
    var detail = r.saved + ' files saved, ' + r.existing + ' existing skipped';
    zpProps_().setProperty('LAST_RUN', JSON.stringify({ at: started.toISOString(), ok: r.errors === 0, detail: detail }));
    zpBeat_(r.errors ? 'warn' : 'ok', detail, (new Date() - started) / 1000);
    return r;
  } catch (e) {
    zpProps_().setProperty('LAST_RUN', JSON.stringify({ at: started.toISOString(), ok: false, detail: String(e.message).slice(0, 200) }));
    zpBeat_('fail', String(e.message).slice(0, 200), (new Date() - started) / 1000);
    throw e; // Apps Script emails the owner about failed trigger runs
  }
}

/** Logs what dailyPull would write; writes nothing. */
function dryRunRecent() {
  var r = pullZoomReports({ dryRun: true });
  r.files.forEach(function (f) { zpLog_(f.name + ': ' + f.rows + ' rows'); });
  return r;
}

/**
 * Parity backfill (cutover step Z3): writes into the empty TEST_FOLDER_ID so
 * the files can be compared with the Mac's copies for the same dates. Edit
 * the dates if needed; Zoom keeps a limited report history.
 */
function backfillParity() {
  var testFolder = zpProps_().getProperty('TEST_FOLDER_ID');
  if (!testFolder) throw new Error('Set the TEST_FOLDER_ID Script Property to an empty folder first.');
  return pullZoomReports({ from: '2026-08-15', to: '2026-09-10', folderId: testFolder });
}

function zpFolderId_(kind) {
  var f = ZP.FOLDERS[kind];
  return zpProps_().getProperty(f.prop) || f.id;
}

/** Confirms the folders and Zoom login. Writes nothing. */
function checkSetup() {
  var names = Object.keys(ZP.FOLDERS).map(function (kind) {
    return DriveApp.getFolderById(zpFolderId_(kind)).getName();
  });
  zoomToken_();
  zpLog_('folders "' + names.join('", "') + '" are reachable and Zoom accepted the credentials');
  return names;
}

/** Run once after adding the three Zoom Script Properties. */
function setup() {
  checkSetup();
  setupTrigger();
}

/** Installs exactly one daily trigger (fires sometime between 9 and 10 AM Pacific). */
function setupTrigger() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'dailyPull') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('dailyPull').timeBased().everyDays(1).atHour(9).create();
  zpLog_('daily trigger installed for dailyPull at 9 AM ' + ZP.TZ);
}

/** Removes the trigger (rollback). */
function removeTrigger() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'dailyPull') ScriptApp.deleteTrigger(t);
  });
}

/** Cloud monitor heartbeat; a no-op (one log line) without the two properties. */
function zpBeat_(status, detail, durationS) {
  var props = zpProps_();
  var url = props.getProperty('OPS_BEAT_URL');
  var token = props.getProperty('OPS_TOKEN_CLOUD');
  if (!url || !token) { zpLog_('ops beat skipped (OPS_BEAT_URL or OPS_TOKEN_CLOUD not set): ' + status); return; }
  var body = { v: 1, job: ZP.JOB, host: 'apps-script', status: status,
               ts: Utilities.formatDate(new Date(), 'UTC', "yyyy-MM-dd'T'HH:mm:ss'+00:00'") };
  if (detail) body.detail = detail;
  if (durationS !== null && durationS !== undefined) body.duration_s = Math.round(durationS * 10) / 10;
  try {
    UrlFetchApp.fetch(url, { method: 'post', contentType: 'application/json',
      headers: { 'X-Ops-Token': token }, payload: JSON.stringify(body), muteHttpExceptions: true });
  } catch (e) {
    zpLog_('ops beat failed: ' + e.message);
  }
}
