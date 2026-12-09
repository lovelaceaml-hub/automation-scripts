# MPG Attendance Auto-Ingest

Closes the last mile of the Zoom pipeline: the daily participant CSVs that
`~/Automation/zoom_participant_reports.py` already drops into Drive →
`IWBA - Las Vegas Work Mission/MPG Zoom Reports/` get ingested into the
**2026 Morning Prayer Gathering Attendance** sheet automatically. No more
hand-entering ~22 checkmarks every morning (~300+ times a year).

It's a Google Apps Script bound to the attendance spreadsheet, so it runs in
Google's cloud on a daily trigger — it works even when the Mac is asleep
(unlike the launchd jobs).

> **2026-10: the CSV source is moving to the cloud.** The Mac job that drops
> the CSVs is replaced by the standalone Apps Script project in
> [`zoom-pull/`](zoom-pull/README.md), which writes byte-identical files into
> the same folder (now `My Drive/Automation/Zoom Reports/MPG Zoom Reports`,
> folder id `1V1vkdJWFI_keONQWGUxsvt-L0nZH2xyq`). Nothing in this ingest script
> changes. Optional: move its daily trigger from 10 to 11 AM so it never races
> the 9 to 10 AM pull.

## One-time setup (~2 minutes)

1. Open the [attendance spreadsheet](https://docs.google.com/spreadsheets/d/13vqeM9MmKAAG3uXyQFBYMvNFrr3bMbZuP2s5flNwHVk/edit).
2. **Extensions → Apps Script**. Delete whatever is in `Code.gs` and paste in
   the entire contents of [`attendance_ingest.gs`](attendance_ingest.gs). Save.
3. In the toolbar function dropdown pick **`setup`** and click **Run**.
   Grant the access it asks for (Sheets + Drive, your own account).

That one run ingests the last 14 days of CSVs and installs a **daily 10 AM
trigger** (an hour after the Mac's 9 AM job uploads the CSV, with the trigger
retrying tomorrow if a day is ever missed — the 14-day lookback catches up).

## How it works

- Only files named `7-00 AM Prayer Gathering - YYYY-MM-DD.csv` are considered
  (your old `DONE_participants_*.csv` files are ignored).
- Participants' minutes are summed across drop/rejoin rows; anyone with
  **≥ 5 minutes** gets a ✓ in the month tab under that day. (Verified against
  your manual entry for Jul 2: identical 22/22, including excluding the
  0-minute join.)
- Zoom display names are normalized (strips `(Las Vegas)`, `| Las Vegas`,
  `B./S./D.` prefixes) and then mapped through the **Name Map** tab, which is
  seeded with every variant seen in the 2026 CSV history
  (`D. Aaron` → Aaron Dixon, `Angelique Ramsey` → Angel Ramsey, …).
- Unrecognized names (guests, `Zoom user`, `Chad Thomas`, `Simon Kwak`) land
  in the **Needs Review** tab. To fix one, add a Name Map row, remove the
  matching filename's row from **Ingest Log**, then run `ingestRecentReports`
  again. Use `catchUpMissedReports` for a report up to 75 days old. Confirm the
  attendance mark before clearing the review row.
- The **Ingest Log** skips processed files on later runs. Reprocessing only
  writes ✓ into empty cells without formulas.

The month tabs belong to one workbook year. On a yearly workbook copy, set the
`ATTENDANCE_YEAR` Script Property to the copy's year. The default is 2026.
Set `REPORTS_FOLDER_ID` when supplying a different Drive folder.

## Fixing the blank "% Attend" column

The `/ N meetings` sub-header on each month tab has read `/ 0 meetings` from March
onward, so **`% Attend` has been blank on every tab since April 2026**. The attendance
marks themselves were always fine — only the number the percentage divides by was wrong.

`attendance_repair.gs` fixes it. Add it as a **second file** in the same Apps Script
project (don't paste over `Code.gs` — the ingest lives there):

1. Open the workbook → **Extensions → Apps Script**
2. Click **+** next to *Files* → **Script**, name it `attendance_repair`
3. Paste in the contents of `attendance_repair.gs`, then **Save**
4. Pick **`auditAttendance`** in the function dropdown → **Run**
   → it changes nothing and prints what it found, month by month
5. If that looks right, pick **`repairAttendance`** → **Run**

It only ever writes the `/ N meetings` cell — never a name, a checkmark or a formula.
The real meeting count comes from the sheet's own data (the day columns that actually
contain a checkmark), so it cannot drift from reality. Running it twice is harmless:
the second run reports "already correct" and writes nothing.

## Ongoing

Nothing. Check **Needs Review** occasionally (new members and guests will
show up there until you map them). If a month tab is ever missing, the log
will say `month tab missing` and skip it harmlessly.
