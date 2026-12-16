#!/usr/bin/env python3
"""
WMC Academy: weekly Sabbath School download to Google Drive.

Runs from LaunchAgent com.anthony.wmc-sabbath-weekly (daily at 10:00 AM).
It does real work on Monday, and on later days only when no run has
succeeded since the most recent Monday 10:00 AM (catch-up after sleep).

1. Reads the sign-in the WMC Academy app already saved on this Mac. The
   value is used only in the request header to napi.watv.org; it is never
   printed, logged or written anywhere.
2. Downloads this week's Sabbath School lessons (the server only serves the
   current week) into a staging folder laid out like the app's own folder.
3. Pre-creates each lesson's Drive folder named after the official title,
   then runs wmc_pull.py against the staging folder, which copies the
   lesson, writes the Txt version and records it in its ledger.
4. Checks every lesson landed in Drive, writes a `wmc-sabbath-weekly`
   heartbeat, and raises a Heads Up dialog when it cannot finish (signed out,
   sign-in about to expire, server or Drive error).

Uses only the system Python (/usr/bin/python3): the framework Python on this
Mac fails certificate checks against napi.watv.org.
"""

from __future__ import annotations

import argparse
import base64
import html as html_lib
import json
import logging
import os
import plistlib
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta

USER_DIRECTORY = os.path.expanduser("~")
PREFS = (USER_DIRECTORY + "/Library/Containers/BC4B1C8B-805F-4664-A00F-0150A5EE93E2"
         "/Data/Library/Preferences/org.watv.wmcAcademyV2.plist")
API = "https://napi.watv.org/academy/v1"
LANG = "en"
STATE_DIR = USER_DIRECTORY + "/Library/Application Support/wmc-pull"
STATE_FILE = os.path.join(STATE_DIR, "sabbath-weekly.json")
TARGET_DIR = (USER_DIRECTORY + "/Library/CloudStorage/GoogleDrive-lovelace.aml@gmail.com"
              "/My Drive/WMC Academy/5. Sabbath School")
HEARTBEATS = USER_DIRECTORY + "/Automation/heartbeats.jsonl"
HEADSUP = USER_DIRECTORY + "/Projects/heads-up/bin/headsup"
JOB = "wmc-sabbath-weekly"
EXPIRY_WARN_DAYS = 8

HTML_CSS = """
:root { --bg:#ffffff; --text:#1f2328; --muted:#59636e; --accent:#7c3aed; --bible-bg:#f6f8fa; --bible-border:#3b82f6; --quote-bg:#fdfaf3; --quote-border:#d97706; --border:#e5e7eb; }
* { box-sizing:border-box; }
body { margin:0; padding:28px 20px 64px; background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif; font-size:16px; line-height:1.72; }
main { max-width:820px; margin:0 auto; }
header.doc-header { border-bottom:2px solid var(--border); padding-bottom:16px; margin-bottom:24px; }
.doc-meta { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:10px; font-size:13px; color:var(--muted); }
.badge { display:inline-block; padding:2px 10px; border-radius:999px; font-weight:600; color:#fff; background:var(--accent); }
.badge-light { background:#eef2ff; color:#1e40af; }
header.doc-header h1 { margin:0; font-size:26px; line-height:1.3; color:#111827; }
h2,h3,.ac-subtitle { margin-top:28px; margin-bottom:10px; font-size:19px; line-height:1.4; color:#111827; }
p { margin:0 0 14px; }
blockquote.ac-bible { margin:16px 0; padding:12px 16px; background:var(--bible-bg); border-left:4px solid var(--bible-border); border-radius:0 6px 6px 0; }
blockquote.ac-bible p.ac-pos { margin:0 0 4px; font-weight:700; font-size:14px; color:#1d4ed8; }
blockquote.ac-bible p.ac-verse { margin:0; color:#1f2937; }
blockquote.ac-quote { margin:16px 0; padding:12px 16px; background:var(--quote-bg); border-left:4px solid var(--quote-border); border-radius:0 6px 6px 0; }
blockquote.ac-quote p.ac-src { margin:0 0 4px; font-weight:700; font-size:14px; color:#92400e; }
blockquote.ac-quote p.ac-quotemsg { margin:0; color:#374151; }
.ac-small-caps { font-variant:small-caps; }
"""

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")


class Stop(Exception):
    """Ends the run with a heartbeat and, when alert is set, a Heads Up dialog."""

    def __init__(self, detail: str, alert: tuple[str, str] | None = None):
        super().__init__(detail)
        self.detail = detail
        self.alert = alert


def heartbeat(ok: bool, detail: str) -> None:
    entry = {"job": JOB, "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
             "ok": ok, "detail": detail}
    with open(HEARTBEATS, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def headsup(title: str, message: str) -> None:
    try:
        subprocess.run(["/usr/bin/python3", HEADSUP, "--title", title,
                        "--message", message, "--source", JOB], timeout=30, check=False)
    except Exception as exc:
        logging.warning("Heads Up failed: %s", exc)


def load_state() -> dict:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, STATE_FILE)


def last_monday_10am(now: datetime) -> datetime:
    monday = (now - timedelta(days=now.weekday())).replace(hour=10, minute=0, second=0, microsecond=0)
    return monday if now >= monday else monday - timedelta(days=7)


def due(now: datetime, state: dict, force: bool) -> bool:
    if force:
        return True
    try:
        last = datetime.fromisoformat(state.get("last_success", ""))
        return last < last_monday_10am(now)
    except (TypeError, ValueError):
        return True


def read_signin() -> str:
    try:
        with open(PREFS, "rb") as f:
            token = plistlib.load(f).get("flutter.auth.jwt", "").strip('"')
    except OSError as exc:
        raise Stop(f"cannot read app settings: {exc.__class__.__name__}")
    if token.count(".") != 2:
        raise Stop("app is signed out",
                   ("WMC Academy is signed out",
                    "The weekly Sabbath School download could not run. Open the "
                    "WMC Academy V2 app, sign in once, and it will work again next Monday."))
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    exp = datetime.fromtimestamp(json.loads(base64.urlsafe_b64decode(payload))["exp"])
    left = exp - datetime.now()
    if left <= timedelta(0):
        raise Stop(f"app sign-in expired {exp:%Y-%m-%d}",
                   ("WMC Academy sign-in expired",
                    "The weekly Sabbath School download could not run. Open the "
                    "WMC Academy V2 app and sign in again."))
    if left < timedelta(days=EXPIRY_WARN_DAYS):
        headsup("WMC Academy sign-in expires soon",
                f"It expires {exp:%A, %B %-d}. Open the WMC Academy V2 app once before "
                "then (sign in if it asks) so the Monday Sabbath School download keeps working.")
    return token


def get(path: str, token: str) -> bytes:
    req = urllib.request.Request(API + path, headers={"Accept": "application/json"})
    req.add_unredirected_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise Stop(f"server refused the sign-in (HTTP {exc.code})",
                       ("WMC Academy sign-in was refused",
                        "Open the WMC Academy V2 app and sign in again so the "
                        "Monday Sabbath School download can run."))
        raise Stop(f"server error HTTP {exc.code} on {path.split('?')[0]}")
    except (urllib.error.URLError, TimeoutError) as exc:
        raise Stop(f"network error: {exc}")


def safe_name(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r'[<>:"/\\|?*]', "", text)).strip()[:110].strip().rstrip(".")


def read_translations() -> dict:
    try:
        with open(PREFS, "rb") as f:
            return json.loads(plistlib.load(f).get("flutter.i18n.translations.en", "{}"))
    except Exception:
        return {}


def wrap_html(raw_html: str, title: str, cat_label: str) -> str:
    body = raw_html.strip()
    m = re.search(r"<body[^>]*>(.*)</body>", body, re.IGNORECASE | re.DOTALL)
    if m:
        body = m.group(1).strip()
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html_lib.escape(title)} — Explanation | WMC Academy</title>
  <style>{HTML_CSS}</style>
</head>
<body>
  <main>
    <header class="doc-header">
      <div class="doc-meta">
        <span class="badge">Sabbath School</span>
        <span class="badge badge-light">{html_lib.escape(cat_label)}</span>
        <span>Explanation</span>
      </div>
      <h1>{html_lib.escape(title)}</h1>
    </header>
    <article>
{body}
    </article>
  </main>
</body>
</html>
"""


def run(force: bool) -> str:
    now = datetime.now()
    state = load_state()
    if not due(now, state, force):
        return ""

    if not os.path.isdir(TARGET_DIR):
        raise Stop("Google Drive folder not available",
                   ("Sabbath School download could not reach Google Drive",
                    "Make sure Google Drive is running and signed in. "
                    "It will try again tomorrow at 10 AM."))

    token = read_signin()
    trans = read_translations()
    lessons = json.loads(get(f"/sabbath-school?languageGbSn={LANG}", token))
    if not lessons:
        state.update(last_success=now.isoformat(timespec="seconds"),
                     last_week="none published", last_lessons=[])
        save_state(state)
        return "no Sabbath School lessons published this week"

    week = f"week {lessons[0].get('weekNo')} (weekId {lessons[0].get('weekId')})"
    saved = []
    for lesson in lessons:
        num = int(lesson["id"])
        explanation = next((a for a in lesson.get("assets", []) if a.get("type") == "explanation"), None)
        if not explanation:
            continue
        body = get(f"/sabbath-schools/{num}/content?languageGbSn={LANG}", token)
        if len(body) < 50:
            raise Stop(f"lesson {num} came back empty")
        cat = trans.get(lesson.get("categoryTransKey", ""), "Lesson")
        title = (lesson.get("title") or "Lesson").strip()
        if title.upper().startswith("QUIZ"):
            fname = f"{num:03d} {safe_name(title)}.html"
        else:
            fname = f"{num:03d} [{safe_name(cat)}] {safe_name(title)}.html"
        out_path = os.path.join(TARGET_DIR, fname)
        formatted = wrap_html(body.decode("utf-8", errors="replace"), title, cat)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(formatted)
        if not os.path.isfile(out_path) or os.path.getsize(out_path) < 100:
            raise Stop(f"lesson {num} did not land cleanly in Drive")
        saved.append(num)

    if not saved:
        raise Stop(f"{week}: server listed no downloadable Sabbath School explanations")

    # Best-effort directory sheet refresh when gdrive CLI is available on PATH
    sync_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sync_wmc_academy.py")
    py313 = "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3"
    if os.path.isfile(sync_script) and os.path.isfile(py313):
        try:
            ref = subprocess.run([py313, sync_script], capture_output=True, text=True, timeout=300, check=False)
            if ref.returncode == 0:
                logging.info("Directory sheet refreshed after Sabbath School sync.")
            else:
                logging.info("Skipped directory sheet refresh (gdrive unavailable outside agent session).")
        except Exception as exc:
            logging.info("Skipped directory sheet refresh: %s", exc)

    state.update(last_success=now.isoformat(timespec="seconds"),
                 last_week=week, last_lessons=saved)
    save_state(state)
    return f"{week}: lessons {saved} saved to WMC Academy/5. Sabbath School"


def main() -> int:
    parser = argparse.ArgumentParser(description="Download this week’s Sabbath School lessons.")
    parser.add_argument("--now", action="store_true", help="Run again even if this week succeeded.")
    force = parser.parse_args().now
    try:
        detail = run(force)
    except Stop as stop:
        logging.error("%s", stop.detail)
        heartbeat(False, stop.detail)
        if stop.alert:
            headsup(*stop.alert)
        return 1
    except Exception as exc:
        logging.exception("unexpected failure")
        heartbeat(False, f"unexpected: {exc.__class__.__name__}: {exc}"[:300])
        headsup("Sabbath School download failed",
                "Something unexpected went wrong. Ask Claude to check the "
                "wmc-sabbath-weekly log.")
        return 1
    if not detail:
        logging.info("Not due: this week's lessons are already in Drive.")
        return 0
    logging.info("%s", detail)
    heartbeat(True, detail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
