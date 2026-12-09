# WMC Academy file pull (placeholder)

`wmc_pull.py` is the Mac job behind LaunchAgent `com.wmcacademy.filepull`. It
watches the WMC Academy app's three local folders, hashes the app's own files,
copies new or changed lessons into Drive `Church/WMC Academy`, and writes
`wmc-filepull` heartbeats (Watchman expects one every 360 minutes). It stays on
the Mac because its source is the app's local files.

The script itself is not in this folder yet: it lives at
`~/Library/Scripts/wmc_pull.py`, which the cloud session that prepared this
folder could not read. It will be added from the Mac:

1. Copy `~/Library/Scripts/wmc_pull.py` and
   `~/Library/LaunchAgents/com.wmcacademy.filepull.plist` here.
2. Before committing, scan both for secrets and personal paths; add the
   script's state and log files to `.gitignore`.
3. Smallest change on the Mac: replace `~/Library/Scripts/wmc_pull.py` with a
   symlink to `~/Automation/wmc-academy/wmc_pull.py`, so the LaunchAgent and
   its interpreter (and any privacy permission attached to it) stay the same.
4. `launchctl kickstart -k gui/$(id -u)/com.wmcacademy.filepull` and check for a
   new `wmc-filepull` heartbeat with `ok`.
5. Follow-up (separate change): make the script refuse to create its Drive
   destination when the Drive root is not mounted (a stray dated Drive folder
   from 2026-08-05 matches this job's old path).

Rollback: remove the symlink and put the original file back (it is kept as
`wmc_pull.py.pre-repo` during step 3).

## Weekly Sabbath School download (added October 14, 2026)

`sabbath_weekly.py` runs from LaunchAgent `com.anthony.wmc-sabbath-weekly`
(copy of the plist in this folder) every day at 10:00 AM. It does real work on
Mondays. It retries after a missed or incomplete download until the week's
lessons are confirmed in Drive.

- Reads the sign-in the WMC Academy V2 app saved on this Mac and uses it only
  to call `napi.watv.org`. It never prints, logs or stores it (Anthony's
  approval, October 14, 2026).
- Downloads the current week's lessons. The server only serves the current
  week, so a missed week cannot be recovered later.
- Saves to Drive `Church/WMC Academy/Lesson Library/Sabbath School/NNN - Title`
  plus `Txt/Sabbath School`, by running `wmc_pull.py` on a staging copy.
- Heartbeat job `wmc-sabbath-weekly`. A Heads Up dialog appears when the app
  is signed out, the sign-in expires within 8 days (it lasts 30 days from the
  last app sign-in), or Drive is unreachable.
- Run it by hand: `/usr/bin/python3 -I ~/Automation/wmc-academy/sabbath_weekly.py --now`
- Log: `~/Library/Logs/wmc-sabbath-weekly.log`

The LaunchAgent calls `/usr/bin/python3` directly instead of a named launcher:
a launcher script was refused by macOS when reading the app's container,
while `/usr/bin/python3` already has that access (same as `com.wmcacademy.filepull`).

Since October 14, 2026 `com.wmcacademy.filepull` also sets `WMC_WORKSPACE`
to `Church/WMC Academy/Lesson Library` in its LaunchAgent.
