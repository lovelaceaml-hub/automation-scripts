# Session Log Archive

Every Sunday at 2:15 AM this sends new Claude session logs to Google Drive, encrypted, then moves the originals to the Trash.

If the Mac was off then, it catches up at the next login. Once a run has succeeded, it does nothing more until the next Sunday.

It is a Mac job because the logs exist only on this Mac and may hold patient details, so they must be encrypted here.

- **Drive folder:** lovelace.aml `My Drive/Archive/AI Session Logs`. Each archive has a checksum file beside it.
- **Key:** login Keychain item `claude-session-log-archive-weekly`, with a copy in 1Password (Employee vault, "Drive archive key: ..."). It never goes to Drive.
- **Stays on the Mac:** sessions with excluded or unverified files, including
  `memory/` and `MEMORY.md`, plus any session that is running, is from a
  scheduled task, or was used or changed in the last seven days.
- **Records:** `~/Library/Application Support/Anthony/session-log-archive/`.
- **Put one chat back from the Trash:** `/usr/bin/python3 -I archive_logs.py restore SESSION_ID`.
- **Preview a move:** `/usr/bin/python3 -I archive_logs.py dry-run`.

Each session is checked against the archive manifest and its live file digests
before any of its files move. It checks the relocated files and session
activity again and restores the moved files if the session changed. If the
source reappears, it keeps both copies for recovery. A failed run reports a
heartbeat to Watchman. It must start through `~/Automation/launchers/allow-drive-downloads.py`, or the download check fails with error -11 under launchd.
