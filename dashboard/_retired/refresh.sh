#!/bin/bash
# refresh.sh - gathers live system/automation health data and writes data.js
# Defensive: missing files/folders produce null/0, never crash.

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
OUT="$DIR/data.js"
HOME_DIR="$HOME"

# --- helpers -----------------------------------------------------------------
# JSON-escape a string
json_escape() {
  python3 - "$1" <<'PY' 2>/dev/null || printf '""'
import json,sys
print(json.dumps(sys.argv[1]))
PY
}

# du in KB for a path; 0 if missing
du_kb() {
  local p="$1"
  if [ -e "$p" ]; then
    du -sk "$p" 2>/dev/null | awk '{print $1+0}' | head -n1
  else
    echo 0
  fi
}

# mtime of a file as ISO-ish string, or null
mtime_of() {
  local p="$1"
  if [ -e "$p" ]; then
    stat -f "%Sm" -t "%Y-%m-%d %H:%M:%S" "$p" 2>/dev/null
  else
    echo ""
  fi
}

# size of a file in bytes, or 0
size_of() {
  local p="$1"
  if [ -e "$p" ]; then
    stat -f "%z" "$p" 2>/dev/null | awk '{print $1+0}'
  else
    echo 0
  fi
}

# For a launchd label, emit a JSON object fragment
agent_json() {
  local label="$1"
  local line
  line="$(launchctl list 2>/dev/null | awk -v L="$label" '$3==L {print; found=1} END{}')"
  local loaded=false pid="null" exit="null"
  if [ -n "$line" ]; then
    loaded=true
    local p e
    p="$(echo "$line" | awk '{print $1}')"
    e="$(echo "$line" | awk '{print $2}')"
    if [ "$p" = "-" ]; then pid="null"; else pid="$p"; fi
    if [ "$e" = "-" ]; then exit="null"; else exit="$e"; fi
  fi
  printf '{"label":%s,"loaded":%s,"pid":%s,"exit":%s}' \
    "$(json_escape "$label")" "$loaded" "$pid" "$exit"
}

# list *.plist filenames in a dir as JSON array of strings
plists_in() {
  local d="$1"
  if [ -d "$d" ]; then
    ls -1 "$d" 2>/dev/null | grep -i '\.plist$' | python3 -c 'import sys,json; print(json.dumps([l.strip() for l in sys.stdin if l.strip()]))' 2>/dev/null || echo "[]"
  else
    echo "[]"
  fi
}

# --- collect: automations ----------------------------------------------------
LABELS=( com.anthony.organize-downloads com.anthony.timesheet com.anthony.zoom-reports com.anthony.song-ingest com.wmcacademy.filepull )
AGENTS_JSON=""
for L in "${LABELS[@]}"; do
  frag="$(agent_json "$L")"
  if [ -z "$AGENTS_JSON" ]; then AGENTS_JSON="$frag"; else AGENTS_JSON="$AGENTS_JSON,$frag"; fi
done

# --- collect: disabled / quarantined -----------------------------------------
DIS1="$(plists_in "$HOME_DIR/Automation/_disabled")"
DIS2="$(plists_in "$HOME_DIR/Automation/_archive")"
DIS3="$(plists_in "$HOME_DIR/Greathouse_QUARANTINE/Automation")"

# --- collect: script mtimes --------------------------------------------------
S_TIMESHEET="$(mtime_of "$HOME_DIR/timesheet.sh")"
S_ORGANIZE="$(mtime_of "$HOME_DIR/Downloads/organize_downloads.py")"
S_ZOOM="$(mtime_of "$HOME_DIR/Documents/zoom_participant_reports.py")"
S_SONG="$(mtime_of "$HOME_DIR/tools/song-ingest/run-ingest.sh")"
S_WMC="$(mtime_of "$HOME_DIR/Library/Scripts/wmc_pull.py")"

# --- collect: log activity ---------------------------------------------------
LOG_SONG="$HOME_DIR/tools/song-ingest/ingest.log"
LOG_ZOOM="$HOME_DIR/Library/Logs/zoom_reports.log"
LOG_ORG="$HOME_DIR/Library/Logs/organize_downloads.log"
LOG_SONG_MTIME="$(mtime_of "$LOG_SONG")"
LOG_SONG_SIZE="$(size_of "$LOG_SONG")"
LOG_ZOOM_MTIME="$(mtime_of "$LOG_ZOOM")"
LOG_ZOOM_SIZE="$(size_of "$LOG_ZOOM")"
LOG_ORG_MTIME="$(mtime_of "$LOG_ORG")"
LOG_ORG_SIZE="$(size_of "$LOG_ORG")"

# --- collect: heartbeats (last JSON line per job) ------------------------------
# Jobs append {"job","ts","ok","detail"} lines to ~/Automation/heartbeats.jsonl.
HEARTBEATS_JSON="$(python3 - "$HOME_DIR/Automation/heartbeats.jsonl" <<'PY' 2>/dev/null || echo '{}'
import json, sys
last = {}
try:
    with open(sys.argv[1]) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if isinstance(rec, dict) and rec.get("job"):
                    last[rec["job"]] = rec
            except ValueError:
                continue
except OSError:
    pass
print(json.dumps(last))
PY
)"
[ -z "$HEARTBEATS_JSON" ] && HEARTBEATS_JSON='{}'

# --- collect: storage (du -sk) -----------------------------------------------
ST_DESKTOP=$(du_kb "$HOME_DIR/Desktop")
ST_DOCUMENTS=$(du_kb "$HOME_DIR/Documents")
ST_DOWNLOADS=$(du_kb "$HOME_DIR/Downloads")
ST_PICTURES=$(du_kb "$HOME_DIR/Pictures")
ST_PROJECTS=$(du_kb "$HOME_DIR/Projects")
ST_TOOLS=$(du_kb "$HOME_DIR/tools")
ST_AUTOMATION=$(du_kb "$HOME_DIR/Automation")
ST_QUARANTINE=$(du_kb "$HOME_DIR/Greathouse_QUARANTINE")
ST_CLEANUP=$(du_kb "$HOME_DIR/Downloads/_Cleanup Review 2026-07-05")

# --- collect: disk free (df -k /) --------------------------------------------
DF_LINE="$(df -k / 2>/dev/null | tail -n1)"
DISK_TOTAL_KB="$(echo "$DF_LINE" | awk '{print $2+0}')"
DISK_USED_KB="$(echo "$DF_LINE" | awk '{print $3+0}')"
DISK_FREE_KB="$(echo "$DF_LINE" | awk '{print $4+0}')"
[ -z "$DISK_TOTAL_KB" ] && DISK_TOTAL_KB=0
[ -z "$DISK_FREE_KB" ] && DISK_FREE_KB=0

# --- collect: quarantine file count ------------------------------------------
if [ -d "$HOME_DIR/Greathouse_QUARANTINE" ]; then
  QCOUNT=$(find "$HOME_DIR/Greathouse_QUARANTINE" -type f 2>/dev/null | wc -l | awk '{print $1+0}')
else
  QCOUNT=0
fi

GEN="$(date "+%Y-%m-%d %H:%M:%S %Z")"

# --- write data.js -----------------------------------------------------------
{
echo "window.DASH = {"
echo "  \"generated\": $(json_escape "$GEN"),"
echo "  \"agents\": [${AGENTS_JSON}],"
echo "  \"disabled\": {"
echo "    \"_disabled\": ${DIS1},"
echo "    \"_archive\": ${DIS2},"
echo "    \"quarantine_automation\": ${DIS3}"
echo "  },"
echo "  \"scripts\": {"
echo "    \"timesheet\": $(json_escape "$S_TIMESHEET"),"
echo "    \"organize-downloads\": $(json_escape "$S_ORGANIZE"),"
echo "    \"zoom-reports\": $(json_escape "$S_ZOOM"),"
echo "    \"song-ingest\": $(json_escape "$S_SONG"),"
echo "    \"wmc-pull\": $(json_escape "$S_WMC")"
echo "  },"
echo "  \"logs\": {"
echo "    \"song_ingest\": {\"mtime\": $(json_escape "$LOG_SONG_MTIME"), \"size\": ${LOG_SONG_SIZE:-0}},"
echo "    \"zoom_reports\": {\"mtime\": $(json_escape "$LOG_ZOOM_MTIME"), \"size\": ${LOG_ZOOM_SIZE:-0}},"
echo "    \"organize_downloads\": {\"mtime\": $(json_escape "$LOG_ORG_MTIME"), \"size\": ${LOG_ORG_SIZE:-0}}"
echo "  },"
echo "  \"heartbeats\": ${HEARTBEATS_JSON},"
echo "  \"storage\": {"
echo "    \"Desktop\": ${ST_DESKTOP:-0},"
echo "    \"Documents\": ${ST_DOCUMENTS:-0},"
echo "    \"Downloads\": ${ST_DOWNLOADS:-0},"
echo "    \"Pictures\": ${ST_PICTURES:-0},"
echo "    \"Projects\": ${ST_PROJECTS:-0},"
echo "    \"tools\": ${ST_TOOLS:-0},"
echo "    \"Automation\": ${ST_AUTOMATION:-0},"
echo "    \"Greathouse_QUARANTINE\": ${ST_QUARANTINE:-0},"
echo "    \"Cleanup Review 2026-07-05\": ${ST_CLEANUP:-0}"
echo "  },"
echo "  \"disk\": {"
echo "    \"total_kb\": ${DISK_TOTAL_KB:-0},"
echo "    \"used_kb\": ${DISK_USED_KB:-0},"
echo "    \"free_kb\": ${DISK_FREE_KB:-0}"
echo "  },"
echo "  \"quarantine_count\": ${QCOUNT:-0}"
echo "};"
} > "$OUT"

echo "OK"
