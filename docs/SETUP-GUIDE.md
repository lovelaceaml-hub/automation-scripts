# SETUP GUIDE: Zoom Attendance Reports

Use this guide to set up the Mac fallback. For the scheduled cloud pull, see the [Apps Script setup](../attendance-ingest/zoom-pull/README.md).

---

## Prerequisites

Use Python 3.10 or later. From the repository, install the pinned runtime dependencies with `python3 -m pip install -r requirements.txt` in the environment that runs the script.

---

## 1. Credentials Setup (macOS Keychain)

The script does not store credentials in plain text. Instead, it securely reads them from your macOS login Keychain under the service name `zoom-reports`.

If you ever need to change or restore your Zoom API credentials:
1. Obtain the **Account ID**, **Client ID**, and **Client Secret** from your Zoom App Marketplace (Server-to-Server OAuth application).
2. Open **Terminal**, run each command, and enter its value at the Keychain password prompt:
   ```bash
   security add-generic-password -U -s zoom-reports -a ZOOM_ACCOUNT_ID
   security add-generic-password -U -s zoom-reports -a ZOOM_CLIENT_ID
   security add-generic-password -U -s zoom-reports -a ZOOM_CLIENT_SECRET
   ```
3. The script will now be able to fetch these credentials automatically.

---

## 2. Setting Up the Daily Scheduler (launchd)

The Mac fallback can run daily at 9:00 AM through a macOS LaunchAgent. Schedule only one Zoom writer per folder.

1. The LaunchAgent configuration file is located at:
   `$HOME/Library/LaunchAgents/com.anthony.zoom-reports.plist`
2. If that plist exists and the agent is unloaded, load it with:
   ```bash
   launchctl bootstrap gui/$(id -u) $HOME/Library/LaunchAgents/com.anthony.zoom-reports.plist
   ```
3. To test if the scheduler is loaded correctly:
   ```bash
   launchctl list | grep zoom-reports
   ```
4. If it fails or logs errors, they will be output to:
   `$HOME/Library/Logs/zoom_reports.log`

---

## 3. Google Drive Path

The script saves reports to your Google Drive. The script reads `googleDriveMyDrive` from `$HOME/Projects/docs/STORAGE-PATHS.json`, or from the file set in `ANTHONY_STORAGE_CONFIG`. If the setting is absent, it uses `$HOME/Google Drive/My Drive`. Its three output folders live under `Automation/Zoom Reports`.

Make sure you are logged into Google Drive for Desktop on your Mac so that this folder path is available.
