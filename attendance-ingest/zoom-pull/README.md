# MPG Zoom Pull (Apps Script)

Pulls the Zoom participant report for every meeting with 3 or more different
people and saves it as a CSV, every morning, in Google's cloud: the **7:00 AM
Prayer Gathering** into **MPG Zoom Reports**, the new Work Mission gathering into
**New WM Prayer Gathering Reports**, and everything else into **Other Meetings**
(Script Properties `REPORTS_FOLDER_ID`, `NEW_WM_FOLDER_ID`, `OTHER_FOLDER_ID`
override the built-in folder ids). It replaces the Mac job `~/Automation/zoom_participant_reports.py`
(LaunchAgent `com.anthony.zoom-reports`), so the Mac no longer has to be awake
at 9 AM. The attendance sheet's own script (`../attendance_ingest.gs`) keeps
reading the folder exactly as before.

The CSVs are byte-identical to the Python script's: same file name (UTC date
of the meeting start), same columns, same Pacific times, same rounding, same
skip rules (an existing file, a `DONE_` file or any file for that Pacific date;
fewer than 3 different people). The UTC-date name and the Pacific-date
fallback apply to the two prayer-gathering folders; "Other Meetings" files are
named with the Pacific date and time and only skip an exact-name match.
`test/zoom_pull.test.js` proves it by running
both on the same input.

## Why a separate project

Script Properties in a script bound to a spreadsheet can be read by anyone who
can edit that spreadsheet. The Zoom Server-to-Server secret can read every
meeting report in the Zoom account, so it lives in this standalone project that
only Anthony owns. The bound ingest script is not changed.

## Files

| File | What it is |
|---|---|
| `zoom_pull.gs` | The whole script. Paste it into the project's `Code.gs`. |
| `appsscript.json` | Manifest: Pacific time zone, V8, three scopes (Drive, external requests, triggers). |
| `test/zoom_pull.test.js` | Offline tests with faked Google and Zoom services, plus the Python parity check. Run `PYTHON=<python with requests> node --test attendance-ingest/zoom-pull/test/*.test.js`. |

## Setup (about 15 minutes, once)

1. Sign in as the Google account that owns the attendance spreadsheet and can
   add files to **MPG Zoom Reports** (folder id `1V1vkdJWFI_keONQWGUxsvt-L0nZH2xyq`).
2. Go to https://script.google.com, **New project**, rename it **MPG Zoom Pull**.
3. Project Settings (gear): tick **Show "appsscript.json" manifest file in editor**.
   Replace the manifest with `appsscript.json` and `Code.gs` with `zoom_pull.gs`. Save.
4. Project Settings, **Script Properties**, add:
   - `REPORTS_FOLDER_ID` = `1V1vkdJWFI_keONQWGUxsvt-L0nZH2xyq`
   - `ZOOM_ACCOUNT_ID`, `ZOOM_CLIENT_ID`, `ZOOM_CLIENT_SECRET`: copy each from the
     Mac Keychain one at a time, never into a file or chat:
     `security find-generic-password -s zoom-reports -a ZOOM_CLIENT_SECRET -w | pbcopy`,
     paste into the value box, then clear the clipboard with `pbcopy < /dev/null`.
   - Optional: `OPS_BEAT_URL` and `OPS_TOKEN_CLOUD` for the cloud monitor.
5. Pick **checkSetup** in the function menu, **Run**, and grant access. The log
   should say the folder is reachable and Zoom accepted the credentials.

## Parity backfill (before turning anything off)

The gathering is paused, so compare on past meetings instead of live ones:

1. Make an empty Drive folder, for example `MPG Zoom Reports (parity test)`, and
   copy its id (the part of its URL after `folders/`) into Script Property
   `TEST_FOLDER_ID`.
2. Run **backfillParity** (it pulls 2026-08-15 to 2026-09-10 into that folder
   only; change the two dates inside the function if Zoom no longer has them).
3. Compare with the Mac's files for the same dates. Every Mac file should have a
   same-named twin and the same rows. On the Mac, after Drive syncs the test folder:

   ```
   cd "$HOME/Library/CloudStorage/GoogleDrive-lovelace.aml@gmail.com/My Drive"
   for f in "MPG Zoom Reports (parity test)"/*.csv; do
     n=$(basename "$f"); m="Automation/Zoom Reports/MPG Zoom Reports/$n"
     if [ -f "$m" ]; then cmp -s "$f" "$m" && echo "same  $n" || echo "DIFF  $n"; else echo "MISSING ON MAC  $n"; fi
   done
   ```

   Byte-identical is expected. Mac files whose name starts with `DONE_` are the
   same report renamed; compare those by name without the prefix. If a file
   differs, `diff <(sort "$f") <(sort "$m")` shows whether only the row order
   changed (Zoom can return rows in a different order).
4. Delete the test folder afterwards.

## Go live

1. Run **setupTrigger** once. It installs one daily trigger that fires between
   9 and 10 AM Pacific (and removes any older copy of it).
2. Recommended: move the ingest trigger in the attendance sheet to 11 AM so a
   pull at 9:59 never races an ingest at 10:00 (in that project, run `setup()`
   after changing its `atHour(10)` to `atHour(11)`). Not required: the ingest's
   14-day lookback catches a late file the next day.
3. For the first five meetings after the gathering resumes, let the Mac job run
   too. Both skip a date that already has a file, so the second writer does
   nothing; the ingest only reads files named exactly
   `7-00 AM Prayer Gathering - YYYY-MM-DD.csv`, so a rare race copy
   `... (1).csv` is ignored.
4. Then turn the Mac job off (see the cutover steps in the lane's MAC-STEPS).

## Every day

Nothing to do. **LAST_RUN** in Script Properties shows the last result;
Executions (left sidebar) has the log; Apps Script emails the owner when a
trigger run fails. Rollback: run **removeTrigger** and turn the Mac job back on.

Free-tier fit: a daily run makes 5 to 40 URL fetches (limit 20,000 a day) and
takes seconds (limit 6 minutes per run, 90 minutes of triggers a day).
