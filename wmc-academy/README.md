# WMC Academy Automation

Canonical Google Drive library: `My Drive/WMC Academy` (`1O9PPWbOPfQA4Fx9gf-OLeNvELDHoloAo`)
Directory & Overview Sheet: `WMC Academy Directory 2026` (`1Bf1RIzXNDNg4KLuk-sH0Fr5a_ydDfgLPlALVd_gBki4`)

## Layout
- `1. My Sheep/` (+ `Audio/`)
- `2. Sermon Preaching/` (+ `Audio/`, `Video/`)
- `3. M.U. and Truth/` (+ `Audio/`, `Video/`)
- `4. Edu. Resources/`
- `5. Sabbath School/`

## Scripts

### `sync_wmc_academy.py` (One-command full sync + sheet refresh)
Checks the live WMC Academy V2 API (`napi.watv.org/academy/v1`), downloads any new assets, formats HTML to match the app, uploads to the flat `My Drive/WMC Academy` folders, and updates `WMC Academy Directory 2026` in place (including `Bible Verses` sorted Genesis to Revelation and `Verse Summary`).

```bash
python3 ~/Automation/wmc-academy/sync_wmc_academy.py --dry-run
python3 ~/Automation/wmc-academy/sync_wmc_academy.py
python3 ~/Automation/wmc-academy/sync_wmc_academy.py --rebuild-sheet-only
```

State file: `~/Library/Application Support/wmc-pull/wmc_academy_sync_state.json`

### `sabbath_weekly.py` (Weekly Sabbath School LaunchAgent)
Runs from LaunchAgent `com.anthony.wmc-sabbath-weekly` daily at 10:00 AM (does work on Mondays or catches up if Monday was missed).

- Reads the sign-in JWT saved by the WMC Academy V2 app on this Mac (never prints, logs, or stores it).
- Saves formatted HTML lessons directly to `My Drive/WMC Academy/5. Sabbath School/<num> [<Category>] <Title>.html`.
- Writes heartbeat job `wmc-sabbath-weekly` and raises a Heads Up dialog if signed out, expiring within 8 days, or Drive is unreachable.
- Manual run: `/usr/bin/python3 -I ~/Automation/wmc-academy/sabbath_weekly.py --now`
- Log: `~/Library/Logs/wmc-sabbath-weekly.log`

## Retired: `com.wmcacademy.filepull`
Unloaded on December 15, 2026 and marked `"loaded": false` in `~/.claude/scripts/fleet-manifest.json` so it does not recreate the retired `Church/WMC Academy/Lesson Library` duplicate folders. Replaced by `sync_wmc_academy.py` and `sabbath_weekly.py`.
