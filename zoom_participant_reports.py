#!/usr/bin/env python3
"""
Zoom Server-to-Server OAuth: Pull participant reports for meetings
and save each as a CSV in the Google Drive folder.

Supports:
  - Checking for missing days (--check)
  - Backfilling missing days (--pull-missing)
  - Date ranges (--from / --to)
  - Automatic Lookback (default 14 days on cron run to self-heal missed days)
  - Robust duplicate prevention by matching date suffixes

Credentials (ZOOM_ACCOUNT_ID, ZOOM_CLIENT_ID, ZOOM_CLIENT_SECRET) are read
from the macOS login Keychain (service "zoom-reports"); environment
variables of the same names take precedence if set. To (re)store a value:
    security add-generic-password -U -s zoom-reports -a ZOOM_CLIENT_SECRET -w '<value>'
"""

import argparse
import csv
import errno
import os
import re
import sys
import time
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")

import requests

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def get_secret(name: str) -> str | None:
    """Env var if set, otherwise the macOS login Keychain (service zoom-reports)."""
    val = os.environ.get(name)
    if val:
        return val
    import subprocess
    try:
        return subprocess.run(
            ["security", "find-generic-password", "-w", "-s", "zoom-reports", "-a", name],
            capture_output=True, text=True, check=True,
        ).stdout.strip() or None
    except subprocess.CalledProcessError:
        return None


ACCOUNT_ID    = get_secret("ZOOM_ACCOUNT_ID")
CLIENT_ID     = get_secret("ZOOM_CLIENT_ID")
CLIENT_SECRET = get_secret("ZOOM_CLIENT_SECRET")

STORAGE_CONFIG = Path(os.environ.get(
    "ANTHONY_STORAGE_CONFIG",
    "/Users/anthony/Projects/docs/STORAGE-PATHS.json",
))


def storage_path(name: str, fallback: Path) -> Path:
    try:
        import json
        with STORAGE_CONFIG.open(encoding="utf-8") as handle:
            value = json.load(handle).get(name)
        return Path(value) if value else fallback
    except (OSError, ValueError, TypeError):
        return fallback


DRIVE_MY_DRIVE = storage_path(
    "googleDriveMyDrive",
    Path("/Users/anthony/Google Drive/My Drive"),
)
OUTPUT_DIR = DRIVE_MY_DRIVE / "Automation" / "Zoom Reports" / "MPG Zoom Reports"
# Every other meeting with enough people goes here, so its files never mix into
# the folder the attendance sheet reads.
OTHER_OUTPUT_DIR = DRIVE_MY_DRIVE / "Automation" / "Zoom Reports" / "Other Meetings"
# The new Work Mission's prayer gathering is a separate group with its own folder
# (Anthony, 2026-10-30); its files must never reach the old attendance sheet.
NEW_WM_OUTPUT_DIR = DRIVE_MY_DRIVE / "Automation" / "Zoom Reports" / "New WM Prayer Gathering Reports"


class DriveUnavailable(Exception):
    """The output folder lives in Google Drive and Drive would not answer."""


# Errors that mean "Google Drive did not answer", not "this is broken". Seen for
# real on 2026-08-04 and 2026-08-05, when this job ran at 09:00 while Drive was
# asleep: EDEADLK (11) "Resource deadlock avoided". EPERM and the timeouts are
# the same family. The folder reads in a tenth of a second once Drive is awake.
_TRANSIENT_ERRNOS = {errno.EDEADLK, errno.EPERM, errno.ETIMEDOUT, errno.EAGAIN}


def _drive_retry(func, *args, attempts=5, delay=2.0, **kwargs):
    """Run one Drive-backed filesystem call, retrying transient stalls."""
    last = None
    for attempt in range(1, attempts + 1):
        try:
            return func(*args, **kwargs)
        except OSError as exc:
            if exc.errno not in _TRANSIENT_ERRNOS:
                raise
            last = exc
            if attempt < attempts:
                print(f"Google Drive did not answer ({exc.strerror}) — "
                      f"attempt {attempt} of {attempts}, retrying in {delay:.0f}s.",
                      file=sys.stderr)
                time.sleep(delay)
                delay *= 1.5
    raise DriveUnavailable(f"Google Drive did not answer after {attempts} attempts: {last}")


def ensure_output_dir():
    """
    Create the Drive output folder, tolerating a sleeping Drive.

    This used to be a bare mkdir at import time, so a Drive stall killed the
    script before main() was ever reached — no heartbeat, no log line, just a
    traceback, and launchd recording a failure the Watchman then reported.
    """
    _drive_retry(OUTPUT_DIR.mkdir, parents=True, exist_ok=True)
    _drive_retry(OTHER_OUTPUT_DIR.mkdir, parents=True, exist_ok=True)
    _drive_retry(NEW_WM_OUTPUT_DIR.mkdir, parents=True, exist_ok=True)

BASE_URL = "https://api.zoom.us/v2"
# New Work Mission: meeting 88212834705 ("7:00 AM WM Prayer Gathering"), first
# held 2026-10-12. Matched by ID only.
NEW_WM_MEETING_IDS = {88212834705}
NEW_WM_FILE_TOPIC = "7:00 AM WM Prayer Gathering"
# Original prayer gathering (feeds the attendance sheet): meeting 82586736166,
# or any other meeting with "Prayer Gathering" in the topic.
PRAYER_MEETING_IDS = {82586736166}
PRAYER_TOPIC_KEY = "Prayer Gathering"
# The attendance sheet only reads files named "7-00 AM Prayer Gathering - <date>.csv",
# so prayer gathering files keep that name whatever the meeting topic says.
PRAYER_FILE_TOPIC = "7:00 AM Prayer Gathering"
MIN_PARTICIPANTS = 3  # skip any meeting with fewer different people than this (Anthony, 2026-10-30)

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def get_access_token(max_retries: int = 12, backoff_seconds: float = 10.0) -> str:
    """Exchange client credentials for a Server-to-Server OAuth access token.

    Retries on transient network errors (e.g. DNS not yet up right after
    the Mac wakes for the 9:00 AM launchd run) before giving up.
    """
    credentials = b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
    last_error = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.post(
                "https://zoom.us/oauth/token",
                params={"grant_type": "account_credentials", "account_id": ACCOUNT_ID},
                headers={"Authorization": f"Basic {credentials}"},
                timeout=30,
            )
            resp.raise_for_status()
            return resp.json()["access_token"]
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            last_error = e
            if attempt < max_retries:
                print(f"  Auth attempt {attempt} failed ({e.__class__.__name__}); "
                      f"retrying in {backoff_seconds:.0f}s...")
                time.sleep(backoff_seconds)
    raise last_error


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------

def paginate(url: str, headers: dict, params: dict) -> list[dict]:
    """Follow next_page_token pagination and return all records."""
    results = []
    params = dict(params)
    while True:
        resp = requests.get(url, headers=headers, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        # Different endpoints use different list keys
        for key in ("meetings", "participants", "users"):
            if key in data:
                results.extend(data[key])
                break

        next_token = data.get("next_page_token")
        if not next_token:
            break
        params["next_page_token"] = next_token

    return results


def get_users(headers: dict) -> list[dict]:
    """Return all active users in the account."""
    return paginate(
        f"{BASE_URL}/users",
        headers,
        {"status": "active", "page_size": 300},
    )


def get_meetings_for_user(user_id: str, headers: dict, from_date: str, to_date: str) -> list[dict]:
    """Return past meetings for a single user within the date range."""
    return paginate(
        f"{BASE_URL}/report/users/{user_id}/meetings",
        headers,
        {"from": from_date, "to": to_date, "page_size": 300, "type": "past"},
    )


def get_participants(meeting_uuid: str, headers: dict) -> list[dict]:
    """Return all participants for a past meeting (by UUID)."""
    # UUIDs containing / or // must be double-encoded
    if "/" in meeting_uuid or meeting_uuid.startswith("//"):
        from urllib.parse import quote
        meeting_uuid = quote(quote(meeting_uuid, safe=""), safe="")
    return paginate(
        f"{BASE_URL}/report/meetings/{meeting_uuid}/participants",
        headers,
        {"page_size": 300},
    )


# ---------------------------------------------------------------------------
# CSV output
# ---------------------------------------------------------------------------

def safe_filename(topic: str, start_time: str) -> str:
    """Build a filesystem-safe filename from meeting topic and start time."""
    # Parse ISO datetime and format as YYYY-MM-DD
    try:
        dt = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
        date_str = dt.strftime("%Y-%m-%d")
    except (ValueError, AttributeError):
        date_str = "unknown-date"

    return f"{clean_topic(topic)} - {date_str}.csv"


def clean_topic(topic: str) -> str:
    # Strip characters not allowed in macOS filenames
    safe_topic = re.sub(r'[/:*?"<>|\\]', "-", topic).strip()
    return re.sub(r"\s+", " ", safe_topic)[:80]  # cap length


def is_new_wm(meeting: dict) -> bool:
    return meeting.get("id") in NEW_WM_MEETING_IDS


def is_prayer_gathering(meeting: dict) -> bool:
    if is_new_wm(meeting):
        return False
    return (meeting.get("id") in PRAYER_MEETING_IDS
            or PRAYER_TOPIC_KEY in meeting.get("topic", ""))


def output_dir_for(meeting: dict) -> Path:
    if is_new_wm(meeting):
        return NEW_WM_OUTPUT_DIR
    return OUTPUT_DIR if is_prayer_gathering(meeting) else OTHER_OUTPUT_DIR


def report_filename(meeting: dict) -> str:
    """Prayer gatherings keep the name the attendance sheet reads; any other
    meeting gets its topic plus the Pacific start date and time, so two
    meetings on one day never share a file."""
    start = meeting.get("start_time", "")
    if is_new_wm(meeting):
        return safe_filename(NEW_WM_FILE_TOPIC, start)
    if is_prayer_gathering(meeting):
        return safe_filename(PRAYER_FILE_TOPIC, start)
    try:
        dt = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(PACIFIC)
        stamp = dt.strftime("%Y-%m-%d %H%M")
    except (ValueError, AttributeError):
        stamp = "unknown-date"
    return f"{clean_topic(meeting.get('topic', 'Untitled Meeting'))} - {stamp}.csv"


def count_people(participants: list[dict]) -> int:
    """Different people, not rows: someone who drops and rejoins has several rows."""
    keys = {(p.get("name") or p.get("user_email") or p.get("id") or "").strip().lower()
            for p in participants}
    keys.discard("")
    return len(keys)


def format_zoom_time(iso_str: str) -> str:
    """Convert Zoom UTC ISO timestamp to MM/DD/YYYY H:MM:SS AM/PM in US/Pacific time."""
    if not iso_str:
        return ""
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone(PACIFIC)
    # %m/%d/%Y gives zero-padded month/day; %-I removes leading zero from hour
    return dt.strftime("%m/%d/%Y %-I:%M:%S %p")


def format_duration_minutes(seconds) -> str:
    """Convert a duration value (seconds int or already minutes) to whole minutes."""
    if not seconds:
        return ""
    try:
        return str(round(int(seconds) / 60))
    except (ValueError, TypeError):
        return str(seconds)


def format_participant(p: dict) -> dict:
    """Return a copy of the participant dict with reformatted time/duration fields."""
    p = dict(p)
    if "join_time" in p:
        p["join_time"] = format_zoom_time(p["join_time"])
    if "leave_time" in p:
        p["leave_time"] = format_zoom_time(p["leave_time"])
    # Zoom returns duration in seconds for participant records
    if "duration" in p:
        p["duration"] = format_duration_minutes(p["duration"])
    return p


def save_participants_csv(meeting: dict, participants: list[dict], output_dir: Path) -> Path:
    """Write participant list to a CSV file and return the path."""
    filepath = output_dir / report_filename(meeting)

    if not participants:
        print(f"  (no participants recorded — skipping)")
        return filepath

    formatted = [format_participant(p) for p in participants]

    columns = [
        ("name",       "Name"),
        ("join_time",  "Join Time"),
        ("leave_time", "Leave Time"),
        ("duration",   "Duration (minutes)"),
    ]

    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([label for _, label in columns])
        for p in formatted:
            writer.writerow([p.get(key, "") for key, _ in columns])

    return filepath


def csv_exists_for_meeting(meeting: dict, output_dir: Path) -> bool:
    """Check if a participant report CSV already exists for the given meeting."""
    filename = report_filename(meeting)

    # 1. Direct match check
    if (output_dir / filename).exists():
        return True
    if (output_dir / f"DONE_{filename}").exists():
        return True
    if not (is_prayer_gathering(meeting) or is_new_wm(meeting)):
        return False

    # 2. Date-based fallback check, one file per day for the prayer gatherings (robust against topic adjustments or older naming styles)
    try:
        start_time = meeting.get("start_time", "")
        dt = datetime.fromisoformat(start_time.replace("Z", "+00:00")).astimezone(PACIFIC)
        date_str = dt.strftime("%Y-%m-%d")
        
        # Check if any file in output_dir ends with date_str.csv
        for p in output_dir.glob(f"*{date_str}.csv"):
            return True
    except Exception:
        pass
        
    return False


def get_date_chunks(from_date: str, to_date: str) -> list[tuple[str, str]]:
    """Split a date range into chunks of at most 30 days to satisfy Zoom API restrictions."""
    start = datetime.strptime(from_date, "%Y-%m-%d").date()
    end = datetime.strptime(to_date, "%Y-%m-%d").date()
    
    chunks = []
    curr_start = start
    while curr_start <= end:
        curr_end = min(curr_start + timedelta(days=29), end)
        chunks.append((str(curr_start), str(curr_end)))
        curr_start = curr_end + timedelta(days=1)
    return chunks


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Query Zoom meetings and fetch participant CSVs.")
    parser.add_argument("--date", help="Pull report for a single date (YYYY-MM-DD).")
    parser.add_argument("--days", type=int, help="Lookback window in days (default: 14 for pulls, 30 for --check).")
    parser.add_argument("--from", dest="from_date", help="Start date range (YYYY-MM-DD).")
    parser.add_argument("--to", dest="to_date", help="End date range (YYYY-MM-DD).")
    parser.add_argument("--check", action="store_true", help="Audit mode: show missing days without downloading.")
    parser.add_argument("--pull-missing", action="store_true", help="Specifically pull missing days in the range.")
    args = parser.parse_args()

    ensure_output_dir()

    # Validate credentials
    missing = [name for name, val in (("ZOOM_ACCOUNT_ID", ACCOUNT_ID),
                                      ("ZOOM_CLIENT_ID", CLIENT_ID),
                                      ("ZOOM_CLIENT_SECRET", CLIENT_SECRET))
               if not val]
    if missing:
        print("ERROR: Missing credentials (not in environment or Keychain):")
        for v in missing:
            print(f"  {v}")
        print("\nStore them in the Keychain, e.g.:")
        print("  security add-generic-password -U -s zoom-reports -a ZOOM_ACCOUNT_ID -w '<value>'")
        sys.exit(1)

    # Establish date range
    today_pacific = datetime.now(PACIFIC).date()
    
    if args.date:
        from_date = args.date
        to_date = args.date
    elif args.from_date or args.to_date:
        from_date = args.from_date or str(today_pacific - timedelta(days=30))
        to_date = args.to_date or str(today_pacific)
    else:
        # Default lookback
        lookback = args.days if args.days is not None else (30 if args.check else 14)
        from_date = str(today_pacific - timedelta(days=lookback))
        to_date = str(today_pacific)

    print(f"Timeframe: {from_date} to {to_date}")

    # Authenticate
    print("Authenticating with Zoom...")
    token = get_access_token()
    headers = {"Authorization": f"Bearer {token}"}

    # Gather users
    print("Fetching account users...")
    users = get_users(headers)
    print(f"  Found {len(users)} user(s)")

    # Date chunking (max 30 days per Zoom request)
    chunks = get_date_chunks(from_date, to_date)
    
    # Collect all meetings across users, deduplicated by meeting UUID
    seen_uuids: set[str] = set()
    all_meetings: list[dict] = []

    for start_d, end_d in chunks:
        print(f"Querying meetings from {start_d} to {end_d}...")
        for user in users:
            uid = user.get("id") or user.get("email")
            try:
                meetings = get_meetings_for_user(uid, headers, start_d, end_d)
            except requests.HTTPError as e:
                print(f"  Skipping user {uid}: {e}")
                continue
            for m in meetings:
                uuid = m.get("uuid")
                if uuid and uuid not in seen_uuids:
                    seen_uuids.add(uuid)
                    all_meetings.append(m)

    all_meetings.sort(key=lambda x: x.get("start_time", ""))
    print(f"Found {len(all_meetings)} matching meeting(s) in Zoom history.")

    if args.check:
        # AUDIT MODE
        print("\n=== Zoom Attendance Audit ===")
        missing_count = 0
        present_count = 0
        skipped_count = 0
        
        for meeting in all_meetings:
            start_time = meeting.get("start_time", "")
            dt = datetime.fromisoformat(start_time.replace("Z", "+00:00")).astimezone(PACIFIC)
            date_str = dt.strftime("%Y-%m-%d")
            
            exists = csv_exists_for_meeting(meeting, output_dir_for(meeting))
            topic = meeting.get("topic", "")

            if exists:
                present_count += 1
                # Detailed logging is skipped for present items to keep stdout clean
            else:
                # Retrieve participants list to verify it was a genuine meeting
                uuid = meeting.get("uuid")
                try:
                    p_count = count_people(get_participants(uuid, headers))
                except Exception:
                    p_count = 0

                if p_count < MIN_PARTICIPANTS:
                    skipped_count += 1
                    print(f"[-] Date: {date_str} | {topic} | Zoom Start: {start_time} | Skipped (only {p_count} people)")
                else:
                    missing_count += 1
                    print(f"[!] Date: {date_str} | {topic} | Zoom Start: {start_time} | MISSING | {p_count} people")
                    
        print("\n=== Audit Summary ===")
        print(f"  Total Checked: {len(all_meetings)}")
        print(f"  Present:       {present_count}")
        print(f"  Missing:       {missing_count}")
        print(f"  Low Part.:     {skipped_count}")
        return f"{missing_count} missing, {present_count} present, {skipped_count} low-participant"

    else:
        # PULL/DOWNLOAD MODE
        saved = 0
        skipped_existing = 0
        skipped_low = 0
        
        for meeting in all_meetings:
            topic = meeting.get("topic", "Untitled Meeting")
            start = meeting.get("start_time", "")
            uuid  = meeting.get("uuid", "")
            
            dt = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(PACIFIC)
            date_str = dt.strftime("%Y-%m-%d")
            
            # Check duplicate
            out_dir = output_dir_for(meeting)
            if csv_exists_for_meeting(meeting, out_dir):
                skipped_existing += 1
                continue
                
            # If we are in default mode or --pull-missing, pull it
            print(f"\nMeeting: {topic!r} ({start})")
            try:
                participants = get_participants(uuid, headers)
            except requests.HTTPError as e:
                print(f"  Could not fetch participants: {e}")
                continue

            people = count_people(participants)
            print(f"  {len(participants)} participant record(s), {people} different people")
            if people < MIN_PARTICIPANTS:
                print(f"  (fewer than {MIN_PARTICIPANTS} people — skipping)")
                skipped_low += 1
                continue

            filepath = save_participants_csv(meeting, participants, out_dir)
            if participants:
                print(f"  Saved → {filepath}")
                saved += 1

        print(f"\nDone. {saved} CSV file(s) written to: {OUTPUT_DIR}, {NEW_WM_OUTPUT_DIR} and {OTHER_OUTPUT_DIR}")
        print(f"  (Skipped existing: {skipped_existing}, Low participants: {skipped_low})")
        return f"{saved} files saved, {skipped_existing} existing skipped"


def write_heartbeat(job, ok, detail):
    """Append a one-line JSON status to the shared automation heartbeat file
    read by ~/Automation/dashboard. Never raises."""
    try:
        import json
        line = json.dumps({
            "job": job,
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "ok": ok,
            "detail": str(detail)[:200],
        })
        with open("/Users/anthony/Automation/heartbeats.jsonl", "a") as f:
            f.write(line + "\n")
    except Exception:
        pass


if __name__ == "__main__":
    try:
        result = main()
        write_heartbeat("zoom-reports", True, result or "completed")
    except SystemExit:
        raise
    except DriveUnavailable as e:
        # Not a failure of this job: the output folder is in Google Drive and
        # Drive was not answering. Record it honestly in the ledger, but exit 0
        # so launchd does not report a broken job for a transient cloud stall.
        # Tomorrow's 09:00 run picks up the same meetings — nothing is lost,
        # because the script skips meetings whose CSV already exists.
        write_heartbeat("zoom-reports", False, f"skipped: {e}")
        print(f"Skipped: {e}", file=sys.stderr)
        sys.exit(0)
    except Exception as e:
        write_heartbeat("zoom-reports", False, e)
        raise
