# CREATION GUIDE: Zoom Attendance Reports

This document explains the technical architecture, file locations, and implementation details of the Zoom Attendance Report tool.

---

## 1. Technical Architecture

The Zoom attendance ingestion pipeline is split into two components:
1. **Local Python Script** (`zoom_participant_reports.py`): Fetches reports from the Zoom API and saves them to a Google Drive folder.
2. **Google Apps Script** (`attendance_ingest.gs`): Runs in the cloud daily, reads files from the Google Drive folder, normalizes participant names, and writes checkmarks to the Google Spreadsheet.

```mermaid
graph TD
    ZoomAPI[Zoom API] -->|1. Fetch Meetings & Participants| PyScript[zoom_participant_reports.py]
    PyScript -->|2. Write CSVs| GDrive[Google Drive Folder]
    GDrive -->|3. Read CSVs| AppsScript[Google Apps Script]
    AppsScript -->|4. Mark Attendance ✓| GSheet[Google Sheet]
```

---

## 2. File Locations

- **Python Script Location**: `/Users/anthony/Automation/zoom_participant_reports.py` (Tracked in Git repository `lovelaceaml-hub/automation-scripts`)
- **Symlink Location**: `/Users/anthony/Documents/zoom_participant_reports.py` (Points to the Automation folder to keep paths backward-compatible)
- **LaunchAgent Plist**: `/Users/anthony/Library/LaunchAgents/com.anthony.zoom-reports.plist`
- **Output Directories**: `My Drive/Automation/Zoom Reports/` (`MPG Zoom Reports`, `New WM Prayer Gathering Reports`, `Other Meetings`) under `/Users/anthony/Library/CloudStorage/GoogleDrive-lovelace.aml@gmail.com/`
- **Run Log Location**: `/Users/anthony/Library/Logs/zoom_reports.log`
- **Heartbeat Log Location**: `/Users/anthony/Automation/heartbeats.jsonl`

---

## 3. Design Decisions

### Self-Healing Daily Runs
Initially, the script only pulled reports for "today". If the Mac was asleep or there was a network/DNS resolution error at 9:00 AM, that day's file was never generated.
To resolve this, the default behavior was changed to search Zoom meetings for the last **14 days**. For each meeting found, it checks if a corresponding report already exists in Drive. If missing, it downloads it. This means the script automatically backfills any missed meetings the next time it runs successfully.

### Duplicate Prevention
Instead of exact file-path matching, duplicate checking for the two prayer-gathering folders is done using a date-suffix check (`*YYYY-MM-DD.csv`). This prevents duplicate downloads when files have been renamed (such as having a `DONE_` prefix appended by older workflows).

### Meeting Filtering
Every meeting in the date range is considered (updated 2026-10-30). Each report goes to one of three Drive folders under `My Drive/Automation/Zoom Reports/`:
- **MPG Zoom Reports**: the original prayer gathering (its meeting ID, or any topic containing "Prayer Gathering"). Files are always named `7-00 AM Prayer Gathering - YYYY-MM-DD.csv`, because that is the only name the attendance sheet reads.
- **New WM Prayer Gathering Reports**: the new Work Mission gathering (matched by meeting ID only, first held 2026-10-12).
- **Other Meetings**: everything else.

Any meeting with fewer than **3 different people** is skipped (`MIN_PARTICIPANTS` in the script; changed from 11 on 2026-10-30).

### Security
Credentials are not stored in the script file. Environment variables `ZOOM_ACCOUNT_ID`, `ZOOM_CLIENT_ID` and `ZOOM_CLIENT_SECRET` are used if set; otherwise they are read from the macOS Keychain service `zoom-reports` using `security find-generic-password`. The cloud replacement (`attendance-ingest/zoom-pull/`) keeps them in Script Properties.
