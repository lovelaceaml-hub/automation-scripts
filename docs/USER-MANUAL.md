# USER MANUAL: Zoom Attendance Reports

This tool manages the process of downloading participant attendance lists from Zoom and saving them as CSV files in your Google Drive. A separate system (Google Apps Script) then reads these files and automatically marks attendance in your spreadsheet.

---

## 1. How the Automated Pipeline Works

1. **Daily Zoom Fetch (9:00 AM)**: Every morning at 9:00 AM, your Mac automatically runs this script. It connects to the Zoom API, searches the last **14 days** of Zoom meetings (the prayer gathering, the new Work Mission gathering, and any other meeting with 3 or more people), and checks if they are saved in Google Drive. If any day is missing, it downloads it.
2. **Daily Sheet Ingest (10:00 AM)**: Every morning at 10:00 AM, Google Sheets reads the CSV files from Drive and inserts checkmarks (✓) for participants who attended for **5 minutes or more**.

---

## 2. Checking for Missing Days

If you suspect some days have been missed, you can run an audit/check to see exactly what meetings exist on Zoom but are missing from your Google Drive folder:

1. Open your Terminal application on your Mac (you can search for "Terminal" using Spotlight).
2. Type or paste the following command and press **Enter**:
   ```bash
   python3 /Users/anthony/Automation/zoom_participant_reports.py --check --days 60
   ```
3. This will scan the last 60 days of Zoom history. It will output a clean report showing:
   - `[!] MISSING` for genuine meetings that have no file in Google Drive.
   - `[-] Skipped` for sessions that had fewer than 3 different people (typically connection tests or quick restarts).

---

## 3. Backfilling Missing Days

If the check command shows that some days are missing, you can easily download all missing reports for those days:

1. Open Terminal.
2. Type or paste the following command and press **Enter**:
   ```bash
   python3 /Users/anthony/Automation/zoom_participant_reports.py --pull-missing --days 60
   ```
3. The script will automatically fetch and download only the missing CSV files into your Google Drive folder.
4. **Note**: The next time the Google Sheets daily trigger runs (or if you manually trigger `ingestRecentReports` from the Apps Script toolbar), it will scan the newly added files and automatically check them off on your attendance sheet.

---

## 4. Specifying Custom Date Ranges

If you want to check or download files for a specific period in the past:

- **To check a specific date range**:
  ```bash
  python3 /Users/anthony/Automation/zoom_participant_reports.py --check --from 2026-05-01 --to 2026-05-31
  ```
- **To pull missing files for a specific date range**:
  ```bash
  python3 /Users/anthony/Automation/zoom_participant_reports.py --pull-missing --from 2026-05-01 --to 2026-05-31
  ```
- **To pull a single date explicitly** (even if it already exists or has low participants):
  ```bash
  python3 /Users/anthony/Automation/zoom_participant_reports.py --date 2026-07-14
  ```
