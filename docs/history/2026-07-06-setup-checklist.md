# Your Setup Checklist — everything built on 2026-07-06 that needs your hands

All code is written, tested, and documented. These are the steps only you can do,
ordered so the highest-value items come first. Rough total: ~30 minutes plus the
cleanup decisions.

## 1. Attendance auto-ingest (~2 min) — biggest daily win
1. Open the [attendance spreadsheet](https://docs.google.com/spreadsheets/d/13vqeM9MmKAAG3uXyQFBYMvNFrr3bMbZuP2s5flNwHVk/edit)
2. Extensions → Apps Script → paste all of `~/Automation/attendance-ingest/attendance_ingest.gs` over Code.gs → Save
3. Run `setup()` once from the toolbar, grant access
4. Done — daily 10 AM trigger installed; check the new "Needs Review" tab occasionally.
   (Verified against your July 2 manual entry: identical 22/22.)

## 2. Deploy the app updates (~5 min)
```bash
cd ~/Projects/worship-duty-app && npx firebase-tools deploy          # hosting + functions + rules
cd ~/Projects/new-song-app    && npx firebase-tools deploy --only hosting
```
- Duty app gains: Manage → **Planning** tab (conflicts + one-tap subs + workload table),
  shared name map, `/ics/<member>` calendar feeds, 2-hourly server-side sheet sync.
- The functions deploy will ask to enable **Cloud Scheduler** — say yes, that's the 2-hour sync.
- Song app gains: name-variant unification in the presider dropdown and schedule matching.
- After deploy, spot-check on your phone: Manage → Planning should list the July
  double-bookings (D. Chris & D. Chloe on Jul 18, S. Paola Jul 25, D. Roza Jul 28, B. Davidson Jul 11).
- Calendar feed to share with presiders: `https://lv-zion-duties.web.app/ics/B.%20Anthony` (each member their own name).

## 3. Work-mission insights (~2 min)
Same flow as #1: open the **Form-linked responses Google Sheet** (in `Forms & Responses`,
NOT the xlsx exports) → Extensions → Apps Script → paste
`~/Automation/work-mission-insights/work_mission_insights.gs` → run `setup()`.
Creates the Insights tab now and refreshes on every submission. The Q1 baseline
report is already in `~/Automation/work-mission-insights/Work Mission Insights — Q1 2026 Report.md`.
Also: dedupe Artus Woodberry's double submission (Jan 15 + Jan 30) before Q2.

## 4. Rotate the exposed credentials (~10 min)
The old Zoom secret and Google API key sat in plaintext files for months. They now
live in the Keychain, but rotate them:
- Zoom Marketplace → your Server-to-Server OAuth app → regenerate client secret, then:
  `security add-generic-password -U -s zoom-reports -a ZOOM_CLIENT_SECRET -w '<new value>'`
- Google Cloud Console → regenerate the API key, then:
  `security add-generic-password -U -s google-api -a GOOGLE_API_KEY -w '<new value>'`

## 5. Exhibition tour booker (~10 min when you want it live)
`~/Projects/exhibition-tours/` is complete and sandbox-tested (booking flow,
PIN-gated admin, lobby TV at `?tv=1`). Its `README.md` walks through creating the
Firebase project, pasting the config into `firebase-config.js`, and deploying.
Point the lobby TV's browser at `https://<your-site>.web.app/?tv=1`.

## 6. Cleanup decisions (see `~/Downloads/_Cleanup Review 2026-07-05/Cleanup Review — Decision Report 2026-07-06.md`)
- ~4.1 GB verified **delete-safe** (installers with apps confirmed installed, duplicates
  with originals verified byte-for-byte, redundant zips with extracted folders present)
- 7 items need your judgment — most important:
  - **Merge the Redesign sheet's improvements** (Clean Schedule view, name fixes,
    Find My Duties tab) into Simon's master before deleting any copies — note the
    app's new Planning tab now covers the Coordinator-Planning-View part of that redesign
  - **Move `2025 W2.pdf` out of ~/Downloads** (tax doc with SSN)
  - Verify the master sheet has the July assignments from Copy #3 before trashing it

## 7. Glance at the dashboard occasionally
(Updated 2026-11-03: the HTML dashboard was retired on 2026-07-27; double-click `~/Automation/dashboard/Refresh Dashboard.command` instead, which runs the Watchman report.) Every job
now reports a heartbeat; red means failed or stale. The song-ingest job will show
"No heartbeat yet" until its next 12-hour run.

## Reading for later
- `~/Documents/Church & Ministry/Docs/Morning Prayer Gathering — Transcript Digest (Dec 2025–Mar 2026).md` — 46 meetings summarized; three loose
  threads surfaced (Passover-exhibit follow-through, the blood drive, the Walkathon festival)
- `~/Projects/worship-duty-app/docs/HANDOFF.md` — new dated section documenting
  everything added to the duty app today
