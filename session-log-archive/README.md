# Session Log Archive

Every Sunday at 2:15 AM this sends new Claude session logs to Google Drive, encrypted, then moves the originals to the Trash.

It is a Mac job because the logs exist only on this Mac and may hold patient details, so they must be encrypted here.

- **Drive folder:** lovelace.aml `My Drive/Archive/AI Session Logs`. Each archive has a checksum file beside it.
- **Key:** login Keychain item `claude-session-log-archive-weekly`, with a copy in 1Password (Employee vault, "Drive archive key: ..."). It never goes to Drive.
- **Stays on the Mac:** `memory/` folders, `MEMORY.md`, and sessions that are running, from a scheduled task, or used or changed in the last 7 days.
- **Records:** `~/Library/Application Support/Anthony/session-log-archive/`.
- **Put one chat back from the Trash:** `/usr/bin/python3 -I archive_logs.py restore SESSION_ID`.
- **Preview a move:** `/usr/bin/python3 -I archive_logs.py dry-run`.

If a check fails, no logs move and the heartbeat reports the failure to Watchman. It must start through `~/Automation/launchers/allow-drive-downloads.py`, or the download check fails with error -11 under launchd.
