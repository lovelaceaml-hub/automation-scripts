# CREATION GUIDE: Zoom Attendance Reports

This document explains the technical architecture, file locations, and implementation details of the Zoom Attendance Report tool.

---

## 1. Technical Architecture

The [Zoom pull](../attendance-ingest/zoom-pull/README.md) writes participant
reports to Drive. The Mac fallback (`zoom_participant_reports.py`) can write
the same reports for recovery. The [attendance ingest](../attendance-ingest/README.md)
reads the original gathering’s folder and writes checkmarks to the sheet.

```mermaid
flowchart TD
    Zoom[Zoom] --> Pull[Apps Script Zoom pull or Mac fallback]
    Pull --> Drive[Google Drive report CSVs]
    Drive --> Ingest[Attendance ingest]
    Ingest --> Sheet[Attendance workbook]
```

---

## 2. File Locations

- **Python Script Location**: `~/Automation/zoom_participant_reports.py` (Tracked in Git repository `lovelaceaml-hub/automation-scripts`)
- **Symlink Location**: `~/Documents/zoom_participant_reports.py` (Points to the Automation folder to keep paths backward-compatible)
- **LaunchAgent Plist**: `~/Library/LaunchAgents/com.anthony.zoom-reports.plist`
- **Output Directories**: `My Drive/Automation/Zoom Reports/` (`MPG Zoom Reports`, `New WM Prayer Gathering Reports`, `Other Meetings`) under `~/Library/CloudStorage/GoogleDrive-lovelace.aml@gmail.com/`
- **Run Log Location**: `~/Library/Logs/zoom_reports.log`
- **Heartbeat Log Location**: `~/Automation/heartbeats.jsonl`

---

## 3. Design Decisions

### Self-Healing Daily Runs
Initially, the script only pulled reports for "today". If the Mac was asleep or there was a network/DNS resolution error at 9:00 AM, that day's file was never generated.
To resolve this, the default behavior was changed to search Zoom meetings for the last **14 days**. For each meeting found, it checks if a corresponding report already exists in Drive. If missing, it downloads it. This means the script automatically backfills any missed meetings the next time it runs successfully.

### Duplicate Prevention
The pull looks for the expected file and the `DONE_` form. For prayer-gathering folders it also detects older names ending in the report’s UTC date.

### Meeting Filtering
Every meeting in the date range is considered (updated 2026-10-30). Each report goes to one of three Drive folders under `My Drive/Automation/Zoom Reports/`:
- **MPG Zoom Reports**: the original prayer gathering (its meeting ID, or any topic containing "Prayer Gathering"). Files are always named `7-00 AM Prayer Gathering - YYYY-MM-DD.csv`, because that is the only name the attendance sheet reads.
- **New WM Prayer Gathering Reports**: the new Work Mission gathering (matched by meeting ID only, first held 2026-10-12).
- **Other Meetings**: everything else.

Any meeting with fewer than **3 different people** is skipped (`MIN_PARTICIPANTS` in the script; changed from 11 on 2026-10-30).

### Security
Credentials are not stored in the script file. Environment variables `ZOOM_ACCOUNT_ID`, `ZOOM_CLIENT_ID` and `ZOOM_CLIENT_SECRET` are used if set; otherwise they are read from the macOS Keychain service `zoom-reports` using `security find-generic-password`. The cloud replacement (`attendance-ingest/zoom-pull/`) keeps them in Script Properties.
