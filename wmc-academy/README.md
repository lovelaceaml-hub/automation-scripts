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
