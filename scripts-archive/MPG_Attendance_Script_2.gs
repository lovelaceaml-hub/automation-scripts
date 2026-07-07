/**
 * MPG Attendance Automation Script (Auto-Watcher Version)
 *
 * SETUP (one time only):
 * 1. Open your "2026 MPG Attendance" Google Sheet
 * 2. Click Extensions > Apps Script
 * 3. Delete any existing code and paste this entire script
 * 4. Click Save (floppy disk icon)
 * 5. Click the menu "🙏 MPG Attendance" > "Setup Auto-Import"
 *    → This creates a trigger that checks for new files every morning at 8 AM
 *
 * AFTER SETUP:
 * Every time Zapier drops a new CSV into your "MPG Zoom Reports" folder,
 * the script will automatically process it and add rows to your Attendance Data sheet.
 * You don't have to do anything!
 */

// ──────────────────────────────────────────────
// CONFIGURATION — adjust these if needed
// ──────────────────────────────────────────────
const DATA_SHEET_NAME  = "Attendance Data";   // Sheet tab where rows are logged
const MEETING_START    = "06:55";             // Earliest allowed join time
const MEETING_END      = "07:35";             // Latest allowed leave time
const DRIVE_FOLDER     = "MPG Zoom Reports";  // Your Google Drive folder name
const PROCESSED_PREFIX = "DONE_";            // Prefix added to files after processing

// ──────────────────────────────────────────────
// AUTO-WATCHER — runs on a timer (set up once)
// ──────────────────────────────────────────────
function autoImportNewFiles() {
  // Find the "MPG Zoom Reports" folder
  const folders = DriveApp.getFoldersByName(DRIVE_FOLDER);
  if (!folders.hasNext()) {
    console.log("Folder '" + DRIVE_FOLDER + "' not found.");
    return;
  }
  const folder = folders.next();

  // Look for CSV files that haven't been processed yet
  const files = folder.getFilesByType(MimeType.CSV);
  let count = 0;

  while (files.hasNext()) {
    const file = files.next();
    const fileName = file.getName();

    // Skip already-processed files
    if (fileName.startsWith(PROCESSED_PREFIX)) continue;

    try {
      const csvContent = file.getBlob().getDataAsString();
      const rows = processCSV(csvContent);

      if (rows.length > 0) {
        appendToDataSheet(rows);
        count += rows.length;
      }

      // Rename file to mark as processed (e.g. "DONE_participants_...")
      file.setName(PROCESSED_PREFIX + fileName);
      console.log("Processed: " + fileName);

    } catch (e) {
      console.error("Error processing " + fileName + ": " + e.message);
    }
  }

  if (count > 0) {
    console.log("✅ Auto-import complete: " + count + " records added.");
  } else {
    console.log("No new files found.");
  }
}

// ──────────────────────────────────────────────
// SETUP TRIGGER — run this once from the menu
// ──────────────────────────────────────────────
function setupAutoImport() {
  // Remove any existing triggers for autoImportNewFiles
  ScriptApp.getProjectTriggers().forEach(trigger => {
    if (trigger.getHandlerFunction() === "autoImportNewFiles") {
      ScriptApp.deleteTrigger(trigger);
    }
  });

  // Create a new daily trigger at 8:00 AM
  ScriptApp.newTrigger("autoImportNewFiles")
    .timeBased()
    .everyDays(1)
    .atHour(8)
    .create();

  SpreadsheetApp.getUi().alert(
    "✅ Auto-import is set up!\n\n" +
    "Every morning at 8 AM, this script will automatically check your\n" +
    "\"" + DRIVE_FOLDER + "\" folder and process any new Zoom CSV files.\n\n" +
    "You don't have to do anything after your meetings!"
  );
}

// ──────────────────────────────────────────────
// MANUAL IMPORT — backup option from the menu
// ──────────────────────────────────────────────
function manualImport() {
  autoImportNewFiles();
  SpreadsheetApp.getUi().alert("✅ Manual import complete! Check your Attendance Data sheet.\n\nTip: Open Apps Script → Execution Log to see any names that didn't match the roster.");
}

// ──────────────────────────────────────────────
// PROCESS CSV → clean rows
// ──────────────────────────────────────────────
function processCSV(csvContent) {
  // Remove BOM if present
  csvContent = csvContent.replace(/^\uFEFF/, "");

  const lines = Utilities.parseCsv(csvContent);
  if (lines.length < 2) return [];

  // Find column indexes from header row
  const header = lines[0].map(h => h.trim().toLowerCase());
  const nameIdx  = header.findIndex(h => h.includes("name"));
  const joinIdx  = header.findIndex(h => h.includes("join"));
  const leaveIdx = header.findIndex(h => h.includes("leave"));
  const durIdx   = header.findIndex(h => h.includes("duration"));

  if (nameIdx === -1 || joinIdx === -1 || leaveIdx === -1) {
    throw new Error("Could not find required columns (Name, Join time, Leave time) in the CSV.");
  }

  // Parse meeting date from first data row — use local date constructor to avoid UTC offset bug
  const firstRow = lines[1];
  const rawDateStr = firstRow[joinIdx] ? firstRow[joinIdx].trim() : "";
  const dateMatch = rawDateStr.match(/(\d{2})\/(\d{2})\/(\d{4})/);
  if (!dateMatch) throw new Error("Could not parse meeting date from: " + rawDateStr);

  const dateYear  = parseInt(dateMatch[3]);
  const dateMonth = parseInt(dateMatch[1]);   // 1-based
  const dateDay   = parseInt(dateMatch[2]);

  // Use local constructor (year, month-1, day) so timezone doesn't shift the date
  const dateObj = new Date(dateYear, dateMonth - 1, dateDay);

  // Calculate week number
  const weekNum = getWeekNumber(dateObj);
  const weekLabel = "W" + String(weekNum).padStart(2, "0");

  // Get weekday
  const weekday = dateObj.toLocaleDateString("en-US", { weekday: "long" });

  // Format display date e.g. "02/27/2026"
  const month      = String(dateMonth).padStart(2, "0");
  const day        = String(dateDay).padStart(2, "0");
  const displayDate = `${month}/${day}/${dateYear}`;

  // Deduplicate: merge multiple sessions per person
  const memberMap = {};
  const unmatchedNames = [];

  for (let i = 1; i < lines.length; i++) {
    const row = lines[i];
    if (!row || row.length < 3) continue;

    const rawName = cleanName(row[nameIdx]);
    if (!rawName) continue;

    // Match to official roster
    const rosterName = matchToRoster(rawName);
    if (!rosterName) {
      if (!unmatchedNames.includes(rawName)) unmatchedNames.push(rawName);
      continue; // Skip non-members (guests, etc.)
    }

    const joinRaw  = row[joinIdx]  ? row[joinIdx].trim()  : "";
    const leaveRaw = row[leaveIdx] ? row[leaveIdx].trim() : "";

    const joinTime  = extractTime(joinRaw);
    const leaveTime = extractTime(leaveRaw);

    if (!joinTime || !leaveTime) continue;

    // Cap times to meeting window
    const cappedJoin  = capTime(joinTime,  MEETING_START, MEETING_END, "start");
    const cappedLeave = capTime(leaveTime, MEETING_START, MEETING_END, "end");

    if (!memberMap[rosterName]) {
      memberMap[rosterName] = { join: cappedJoin, leave: cappedLeave };
    } else {
      // Merge: earliest join, latest leave
      if (timeToMinutes(cappedJoin) < timeToMinutes(memberMap[rosterName].join)) {
        memberMap[rosterName].join = cappedJoin;
      }
      if (timeToMinutes(cappedLeave) > timeToMinutes(memberMap[rosterName].leave)) {
        memberMap[rosterName].leave = cappedLeave;
      }
    }
  }

  // Log unmatched names for review
  if (unmatchedNames.length > 0) {
    console.log("⚠️ Unmatched names (not on roster): " + unmatchedNames.join(", "));
  }

  // Build output rows — order matches "Attendance Data" sheet:
  // Week | Date | Weekday | Member | Team | Join Time | Leave Time | Duration (Min)
  const outputRows = [];
  for (const [name, times] of Object.entries(memberMap)) {
    const duration = timeToMinutes(times.leave) - timeToMinutes(times.join);
    if (duration <= 0) continue;

    outputRows.push([
      weekLabel,                    // A: Week
      displayDate,                  // B: Date
      weekday,                      // C: Weekday
      name,                         // D: Member
      getMemberTeam(name),          // E: Team
      formatTime12h(times.join),    // F: Join Time
      formatTime12h(times.leave),   // G: Leave Time
      duration                      // H: Duration (Min)
    ]);
  }

  // Sort by join time
  outputRows.sort((a, b) => {
    const tA = timeToMinutes(parse12hTime(a[5]));
    const tB = timeToMinutes(parse12hTime(b[5]));
    return tA - tB;
  });

  return outputRows;
}

// ──────────────────────────────────────────────
// APPEND ROWS TO ATTENDANCE DATA SHEET
// ──────────────────────────────────────────────
function appendToDataSheet(rows) {
  const ss  = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(DATA_SHEET_NAME);

  if (!sheet) {
    sheet = ss.insertSheet(DATA_SHEET_NAME);
    sheet.appendRow(["Week", "Date", "Weekday", "Member", "Team", "Join Time", "Leave Time", "Duration (Min)"]);
  }

  rows.forEach(row => sheet.appendRow(row));
}

// ──────────────────────────────────────────────
// OFFICIAL MEMBER ROSTER & TEAM ASSIGNMENTS
// ──────────────────────────────────────────────
const MEMBER_ROSTER = [
  // Team 1
  "Anthony Lovelace", "Brent Barcelo", "Christian Ruiz", "Clyde Fletcher",
  "Drew Harbinson", "James Samuels", "Jarviss McDuffie", "Paul Jasinto",
  "Rodrigo Avalos", "Young Jae Kim",
  // Team 2
  "Aaron Dixon", "Artus Woodberry Jr.", "Cesar Orozco", "Daniel Cho",
  "Denzel Martin", "George Toutoulis", "Jason Solis", "Joshua Furlough",
  "Justin Smith", "Kristopher Simmons",
  // Team 3
  "Anthone Allison", "Elias Irias", "Gabriel Floyd", "Giomar Diez",
  "Jalyn Dixon", "James Dixon", "Marcus Battle", "Shahiem Robinson",
  // Team 4
  "Angel Ramsey", "Ellie Charo", "Imani Garland", "Ivorey Veals",
  "Jaelin White-Dixon", "Kiana Davis", "Melissa Jasinto", "Mercie Davis",
  "Patricia Munguia", "Shanece Crosby", "Sydney Troy",
  // Team 5
  "Anessa Samuels", "Desiree Diez", "Jasmine Moreno", "Jasmine Shaw",
  "Jenna Hinahon", "Leslie Ramirez", "Lupita Quisehuatl", "Rollena Bloodworth",
  "Rumbidzai Muchirahondo", "Sarina Rodriguez",
  // Team 6
  "Cecilia Contreras", "Christiana Usigbe", "Christin Dixon",
  "Devoni Mills-Catchings", "Fikir Sileshi", "Hana Cho", "Marlyne Ulysse",
  "Marquetta Boyd", "Skye Lovelace", "Zahra Bilal",
  // Team CM
  "Alexus Christie", "Delvin Davis", "Eli Bey", "Estefany Rodriguez",
  "Jonathan Solis-Quisehuatl", "Philip Ulysse", "Rhode Benjamin",
  // X - Inactive (still matched if they attend, just logged as inactive)
  "Miche Ulysse", "Christian Cabrera", "Diamond Jackson", "Dominique Jackson",
  "Hailey Irias", "Jennifer Vazquez", "Jinkai Edens", "Monica Salazar",
  "Natalie Anguiano"
];

const MEMBER_TEAMS = {
  "Anthony Lovelace": "Team 1", "Brent Barcelo": "Team 1", "Christian Ruiz": "Team 1",
  "Clyde Fletcher": "X - Inactive", "Drew Harbinson": "Team 1", "James Samuels": "Team 1",
  "Jarviss McDuffie": "Team 1", "Paul Jasinto": "Team 1", "Rodrigo Avalos": "Team 1",
  "Young Jae Kim": "Team 1",
  "Aaron Dixon": "Team 2", "Artus Woodberry Jr.": "Team 2", "Cesar Orozco": "Team 2",
  "Daniel Cho": "Team 2", "Denzel Martin": "Team 2", "George Toutoulis": "Team 2",
  "Jason Solis": "Team 2", "Joshua Furlough": "Team 2", "Justin Smith": "Team 2",
  "Kristopher Simmons": "Team 2",
  "Anthone Allison": "Team 3", "Elias Irias": "Team 3", "Gabriel Floyd": "Team 3",
  "Giomar Diez": "Team 3", "Jalyn Dixon": "Team 3", "James Dixon": "Team 3",
  "Marcus Battle": "Team 3", "Shahiem Robinson": "Team 3",
  "Angel Ramsey": "Team 4", "Ellie Charo": "Team 4", "Imani Garland": "Team 4",
  "Ivorey Veals": "Team 4", "Jaelin White-Dixon": "Team 4", "Kiana Davis": "Team 4",
  "Melissa Jasinto": "Team 4", "Mercie Davis": "Team 4", "Patricia Munguia": "Team 4",
  "Shanece Crosby": "Team 4", "Sydney Troy": "Team 4",
  "Anessa Samuels": "Team 5", "Desiree Diez": "Team 5", "Jasmine Moreno": "Team 5",
  "Jasmine Shaw": "Team 5", "Jenna Hinahon": "Team 5", "Leslie Ramirez": "Team 5",
  "Lupita Quisehuatl": "Team 5", "Rollena Bloodworth": "Team 5",
  "Rumbidzai Muchirahondo": "Team 5", "Sarina Rodriguez": "Team 5",
  "Cecilia Contreras": "Team 6", "Christiana Usigbe": "Team 6", "Christin Dixon": "Team 6",
  "Devoni Mills-Catchings": "Team 6", "Fikir Sileshi": "Team 6", "Hana Cho": "Team 6",
  "Marlyne Ulysse": "Team 6", "Marquetta Boyd": "Team 6", "Skye Lovelace": "Team 6",
  "Zahra Bilal": "Team 6",
  "Alexus Christie": "Team CM", "Delvin Davis": "Team CM", "Eli Bey": "Team CM",
  "Estefany Rodriguez": "Team CM", "Jonathan Solis-Quisehuatl": "Team CM",
  "Philip Ulysse": "Team CM", "Rhode Benjamin": "Team CM",
  "Miche Ulysse": "X - Inactive", "Christian Cabrera": "X - Inactive",
  "Diamond Jackson": "X - Inactive", "Dominique Jackson": "X - Inactive",
  "Hailey Irias": "X - Inactive", "Jennifer Vazquez": "X - Inactive",
  "Jinkai Edens": "X - Inactive", "Monica Salazar": "X - Inactive",
  "Natalie Anguiano": "X - Inactive"
};

function getMemberTeam(name) {
  return MEMBER_TEAMS[name] || "";
}

// ──────────────────────────────────────────────
// FUZZY NAME MATCHING
// ──────────────────────────────────────────────
function matchToRoster(displayName) {
  const cleaned = displayName.toLowerCase().trim();

  // 1. Exact match first
  for (const member of MEMBER_ROSTER) {
    if (member.toLowerCase() === cleaned) return member;
  }

  // 2. Check if all words of the display name appear in a roster name (or vice versa)
  const displayWords = cleaned.split(/\s+/).filter(w => w.length > 1);
  let bestMatch = null;
  let bestScore = 0;

  for (const member of MEMBER_ROSTER) {
    const memberLower = member.toLowerCase();
    const memberWords = memberLower.split(/\s+/);

    let matches = 0;
    for (const word of displayWords) {
      if (memberWords.some(mw => mw.startsWith(word) || word.startsWith(mw))) {
        matches++;
      }
    }

    const score = matches / Math.max(displayWords.length, memberWords.length);
    if (score > bestScore) {
      bestScore = score;
      bestMatch = member;
    }
  }

  // Only accept if score is strong enough (at least 50% word overlap)
  return bestScore >= 0.5 ? bestMatch : null;
}

function cleanName(raw) {
  if (!raw) return "";
  let name = raw.trim();
  // Remove suffixes like "| Las Vegas", "(LV Zion)", "(Las Vegas)"
  name = name.replace(/\s*[\|\(].*$/g, "").trim();
  return name;
}

// ──────────────────────────────────────────────
// TIME UTILITIES
// ──────────────────────────────────────────────
function extractTime(dateTimeStr) {
  // Input: "02/25/2026 07:01:02 AM" → "07:01"
  const match = dateTimeStr.match(/(\d{1,2}):(\d{2}):\d{2}\s*(AM|PM)/i);
  if (!match) return null;
  let hours = parseInt(match[1]);
  const mins = match[2];
  const ampm = match[3].toUpperCase();
  if (ampm === "PM" && hours !== 12) hours += 12;
  if (ampm === "AM" && hours === 12) hours = 0;
  return String(hours).padStart(2, "0") + ":" + mins;
}

function capTime(time, start, end, mode) {
  const t = timeToMinutes(time);
  const s = timeToMinutes(start);
  const e = timeToMinutes(end);
  if (mode === "start") return minutesToTime(Math.max(t, s));
  if (mode === "end")   return minutesToTime(Math.min(t, e));
  return time;
}

function timeToMinutes(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
}

function minutesToTime(mins) {
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return String(h).padStart(2, "0") + ":" + String(m).padStart(2, "0");
}

function formatTime12h(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  const ampm = h >= 12 ? "PM" : "AM";
  const hour = h % 12 || 12;
  return `${hour}:${String(m).padStart(2, "0")} ${ampm}`;
}

function parse12hTime(timeStr) {
  // "7:01 AM" → "07:01"
  const match = timeStr.match(/(\d{1,2}):(\d{2})\s*(AM|PM)/i);
  if (!match) return "00:00";
  let h = parseInt(match[1]);
  const m = match[2];
  const ampm = match[3].toUpperCase();
  if (ampm === "PM" && h !== 12) h += 12;
  if (ampm === "AM" && h === 12) h = 0;
  return String(h).padStart(2, "0") + ":" + m;
}

function getWeekNumber(date) {
  const startOfYear = new Date(date.getFullYear(), 0, 1);
  const dayOfYear = Math.floor((date - startOfYear) / 86400000);
  return Math.ceil((dayOfYear + startOfYear.getDay() + 1) / 7);
}

// ──────────────────────────────────────────────
// ADD MENU TO SHEET
// ──────────────────────────────────────────────
function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu("🙏 MPG Attendance")
    .addItem("1. Setup Auto-Import (run once)", "setupAutoImport")
    .addSeparator()
    .addItem("Manual Import Now", "manualImport")
    .addToUi();
}
