# SETUP GUIDE: Zoom Attendance Reports

This guide walks you through setting up the Zoom Attendance Report downloader from scratch on a new Mac or troubleshooting credentials.

---

## Prerequisites

Before running the script, make sure you have python3 and the `requests` library installed.

---

## 1. Credentials Setup (macOS Keychain)

The script does not store credentials in plain text. Instead, it securely reads them from your macOS login Keychain under the service name `zoom-reports`.

If you ever need to change or restore your Zoom API credentials:
1. Obtain the **Account ID**, **Client ID**, and **Client Secret** from your Zoom App Marketplace (Server-to-Server OAuth application).
2. Open **Terminal** and run the following three commands, replacing the text in single quotes with your actual credentials:
   ```bash
   security add-generic-password -U -s zoom-reports -a ZOOM_ACCOUNT_ID -w 'YOUR_ACCOUNT_ID'
   security add-generic-password -U -s zoom-reports -a ZOOM_CLIENT_ID -w 'YOUR_CLIENT_ID'
   security add-generic-password -U -s zoom-reports -a ZOOM_CLIENT_SECRET -w 'YOUR_CLIENT_SECRET'
   ```
3. The script will now be able to fetch these credentials automatically.

---

## 2. Setting Up the Daily Scheduler (launchd)

The script is scheduled to run daily at 9:00 AM using a macOS LaunchAgent.

1. The LaunchAgent configuration file is located at:
   `/Users/anthony/Library/LaunchAgents/com.anthony.zoom-reports.plist`
2. If this file was deleted or is not running, you can create it or load it by running:
   ```bash
   launchctl bootstrap gui/$(id -u) /Users/anthony/Library/LaunchAgents/com.anthony.zoom-reports.plist
   ```
3. To test if the scheduler is loaded correctly:
   ```bash
   launchctl list | grep zoom-reports
   ```
4. If it fails or logs errors, they will be output to:
   `/Users/anthony/Library/Logs/zoom_reports.log`

---

## 3. Google Drive Path

The script saves reports to your Google Drive. The default path is:
`/Users/anthony/Library/CloudStorage/GoogleDrive-lovelace.aml@gmail.com/My Drive/Automation/Zoom Reports/` (three folders: `MPG Zoom Reports`, `New WM Prayer Gathering Reports`, `Other Meetings`)

Make sure you are logged into Google Drive for Desktop on your Mac so that this folder path is available.
