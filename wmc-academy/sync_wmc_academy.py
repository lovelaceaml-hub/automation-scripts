#!/usr/bin/env python3
"""
WMC Academy: One-command sync to Google Drive + WMC Academy Directory 2026 Sheet.

What it does:
1. Reads the WMC Academy V2 app's saved sign-in JWT (never prints, logs, or stores it)
   and fetches the live catalog from https://napi.watv.org/academy/v1.
2. Compares against persistent state (~/Library/Application Support/wmc-pull/wmc_academy_sync_state.json)
   and local app container files. Downloads any new or missing assets.
3. Formats HTML files in clean UTF-8 HTML5 matching the app's styling, names files
   "<Subject No.> <Subject Title> - <Type>.<ext>" (or "<Subject No.> <Subject Title>.<ext>"
   for Edu. Resources and Sabbath School), and uploads new files into the flat 5-category
   folder layout under My Drive/WMC Academy (with Audio/ and Video/ subfolders).
4. Rebuilds WMC Academy Directory 2026 (Overview, Bible Verses sorted Genesis->Revelation
   including Block Quotes + Inline References, Verse Summary with By Book & Top 50,
   the 5 section tabs, and All Files) and updates the Google Sheet in place.

Usage:
  python3 ~/Automation/wmc-academy/sync_wmc_academy.py --dry-run
  python3 ~/Automation/wmc-academy/sync_wmc_academy.py
  python3 ~/Automation/wmc-academy/sync_wmc_academy.py --rebuild-sheet-only
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import plistlib
import re
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections import Counter

import certifi
import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

USER_HOME = os.path.expanduser("~")
PREFS = (
    USER_HOME
    + "/Library/Containers/BC4B1C8B-805F-4664-A00F-0150A5EE93E2"
    "/Data/Library/Preferences/org.watv.wmcAcademyV2.plist"
)
APP_DOCS = (
    USER_HOME
    + "/Library/Containers/BC4B1C8B-805F-4664-A00F-0150A5EE93E2/Data/Documents"
)
STATE_DIR = USER_HOME + "/Library/Application Support/wmc-pull"
SYNC_STATE_PATH = os.path.join(STATE_DIR, "wmc_academy_sync_state.json")
LOCAL_DRIVE_ROOT = (
    USER_HOME
    + "/Library/CloudStorage/GoogleDrive-lovelace.aml@gmail.com/My Drive/WMC Academy"
)

API_BASE = "https://napi.watv.org/academy/v1"
LANG = "en"

ROOT_FOLDER_ID = "1O9PPWbOPfQA4Fx9gf-OLeNvELDHoloAo"
SHEET_FILE_ID = "1Bf1RIzXNDNg4KLuk-sH0Fr5a_ydDfgLPlALVd_gBki4"

SECTION_FOLDER_IDS = {
    "1. My Sheep": "1pD582rfOkpJGl0aYc4wQGjnzt9wz74D4",
    "2. Sermon Preaching": "14DZRtOKNW4MLkAO5KZnKa2W-W9_oIDMZ",
    "3. M.U. and Truth": "1h4nz4EL3wiaERAc1bQ792dIKwHsWGPgF",
    "4. Edu. Resources": "1kCJSbWioKdz63nhvPkG5JIxaIUlepqNx",
    "5. Sabbath School": "1JJefhWCxh23SkQq8qC-Po2ePfccNr-QA",
}

MEDIA_FOLDER_IDS = {
    "1. My Sheep/Audio": "12-6CwAD5f69qWg8HpNfqbDCrO-Vdpm0T",
    "2. Sermon Preaching/Audio": "1ALC7FsGfwmRVu5cuw7O7NgdP2HwPjBYJ",
    "2. Sermon Preaching/Video": "1m18W9qnKuLW_0WXzkvARE7mOU2cat55X",
    "3. M.U. and Truth/Audio": "1H9WkG4pvUrJkGbPIKvwcBN_Ph4aWFoZM",
    "3. M.U. and Truth/Video": "1wyU-2YeR3EDl4aszz-pW_IS6fHi2CnGX",
}

APP_ASSET_FILENAMES = {
    "explanation": "explanation.html",
    "verses": "verses.html",
    "brief": "brief.html",
    "diagram": "diagram.png",
    "pdf": "pdf.pdf",
    "explanationMaleAudio": "explanationMaleAudio.mp3",
    "briefMaleAudio": "briefMaleAudio.mp3",
    "video": "video.mp4",
}

HTML_CSS = """
:root { --bg:#ffffff; --text:#1f2328; --muted:#59636e; --accent:#1d4ed8; --bible-bg:#f6f8fa; --bible-border:#3b82f6; --quote-bg:#fdfaf3; --quote-border:#d97706; --border:#e5e7eb; }
* { box-sizing:border-box; }
body { margin:0; padding:28px 20px 64px; background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif; font-size:16px; line-height:1.72; }
main { max-width:820px; margin:0 auto; }
header.doc-header { border-bottom:2px solid var(--border); padding-bottom:16px; margin-bottom:24px; }
.doc-meta { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:10px; font-size:13px; color:var(--muted); }
.badge { display:inline-block; padding:2px 10px; border-radius:999px; font-weight:600; color:#fff; background:var(--accent); }
.badge-light { background:#eef2ff; color:#1e40af; }
header.doc-header h1 { margin:0; font-size:26px; line-height:1.3; color:#111827; }
.doc-source { margin-top:8px; font-size:14px; color:var(--muted); font-style:italic; }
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

BIBLE_BOOKS = [
    ("Genesis", "Old Testament", ["Genesis", "Gen", "Ge"]),
    ("Exodus", "Old Testament", ["Exodus", "Exod", "Exo", "Ex"]),
    ("Leviticus", "Old Testament", ["Leviticus", "Lev"]),
    ("Numbers", "Old Testament", ["Numbers", "Num", "Nu"]),
    ("Deuteronomy", "Old Testament", ["Deuteronomy", "Deut", "Deu", "Dt"]),
    ("Joshua", "Old Testament", ["Joshua", "Josh", "Jos"]),
    ("Judges", "Old Testament", ["Judges", "Judg", "Jdg"]),
    ("Ruth", "Old Testament", ["Ruth"]),
    ("1 Samuel", "Old Testament", ["1 Samuel", "1 Sam", "1Sam", "1 Sa", "1Sa"]),
    ("2 Samuel", "Old Testament", ["2 Samuel", "2 Sam", "2Sam", "2 Sa", "2Sa"]),
    ("1 Kings", "Old Testament", ["1 Kings", "1 Kgs", "1Kgs", "1 Ki", "1Ki"]),
    ("2 Kings", "Old Testament", ["2 Kings", "2 Kgs", "2Kgs", "2 Ki", "2Ki"]),
    ("1 Chronicles", "Old Testament", ["1 Chronicles", "1 Chron", "1 Chr", "1Chr", "1 Ch", "1Ch"]),
    ("2 Chronicles", "Old Testament", ["2 Chronicles", "2 Chron", "2 Chr", "2Chr", "2 Ch", "2Ch"]),
    ("Ezra", "Old Testament", ["Ezra", "Ezr", "Ez"]),
    ("Nehemiah", "Old Testament", ["Nehemiah", "Neh", "Ne"]),
    ("Esther", "Old Testament", ["Esther", "Esth", "Est"]),
    ("Job", "Old Testament", ["Job"]),
    ("Psalms", "Old Testament", ["Psalms", "Psalm", "Psa", "Ps"]),
    ("Proverbs", "Old Testament", ["Proverbs", "Prov", "Pro", "Pr"]),
    ("Ecclesiastes", "Old Testament", ["Ecclesiastes", "Eccles", "Eccl", "Ecc"]),
    ("Song of Songs", "Old Testament", ["Song of Songs", "Song of Solomon", "Sng"]),
    ("Isaiah", "Old Testament", ["Isaiah", "Isa", "lsa"]),
    ("Jeremiah", "Old Testament", ["Jeremiah", "Jer"]),
    ("Lamentations", "Old Testament", ["Lamentations", "Lam"]),
    ("Ezekiel", "Old Testament", ["Ezekiel", "Ezek", "Eze"]),
    ("Daniel", "Old Testament", ["Daniel", "Dan", "Da"]),
    ("Hosea", "Old Testament", ["Hosea", "Hos"]),
    ("Joel", "Old Testament", ["Joel"]),
    ("Amos", "Old Testament", ["Amos", "Amo", "Am"]),
    ("Obadiah", "Old Testament", ["Obadiah", "Obad", "Ob"]),
    ("Jonah", "Old Testament", ["Jonah", "Jon"]),
    ("Micah", "Old Testament", ["Micah", "Mic"]),
    ("Nahum", "Old Testament", ["Nahum", "Nah", "Na"]),
    ("Habakkuk", "Old Testament", ["Habakkuk", "Hab"]),
    ("Zephaniah", "Old Testament", ["Zephaniah", "Zeph", "Zep"]),
    ("Haggai", "Old Testament", ["Haggai", "Hag"]),
    ("Zechariah", "Old Testament", ["Zechariah", "Zech", "Zec"]),
    ("Malachi", "Old Testament", ["Malachi", "Mal"]),
    ("Matthew", "New Testament", ["Matthew", "Matt", "Mat", "Mt"]),
    ("Mark", "New Testament", ["Mark", "Mrk", "Mk"]),
    ("Luke", "New Testament", ["Luke", "Luk", "Lk"]),
    ("John", "New Testament", ["John", "Joh", "Jn"]),
    ("Acts", "New Testament", ["Acts", "Act", "Ac"]),
    ("Romans", "New Testament", ["Romans", "Rom", "Ro"]),
    ("1 Corinthians", "New Testament", ["1 Corinthians", "1 Cor", "1Cor", "1 Co", "1Co"]),
    ("2 Corinthians", "New Testament", ["2 Corinthians", "2 Cor", "2Cor", "2 Co", "2Co"]),
    ("Galatians", "New Testament", ["Galatians", "Gal"]),
    ("Ephesians", "New Testament", ["Ephesians", "Eph"]),
    ("Philippians", "New Testament", ["Philippians", "Phil", "Php"]),
    ("Colossians", "New Testament", ["Colossians", "Col"]),
    ("1 Thessalonians", "New Testament", ["1 Thessalonians", "1 Thess", "1Thess", "1 Th", "1Th"]),
    ("2 Thessalonians", "New Testament", ["2 Thessalonians", "2 Thess", "2Thess", "2 Th", "2Th"]),
    ("1 Timothy", "New Testament", ["1 Timothy", "1 Tim", "1Tim", "1 Ti", "1Ti"]),
    ("2 Timothy", "New Testament", ["2 Timothy", "2 Tim", "2Tim", "2 Ti", "2Ti"]),
    ("Titus", "New Testament", ["Titus", "Tit"]),
    ("Philemon", "New Testament", ["Philemon", "Phlm", "Phm"]),
    ("Hebrews", "New Testament", ["Hebrews", "Heb"]),
    ("James", "New Testament", ["James", "Jas"]),
    ("1 Peter", "New Testament", ["1 Peter", "1 Pet", "1Pet", "1 Pe", "1Pe"]),
    ("2 Peter", "New Testament", ["2 Peter", "2 Pet", "2Pet", "2 Pe", "2Pe"]),
    ("1 John", "New Testament", ["1 John", "1 Jn", "1Jn"]),
    ("2 John", "New Testament", ["2 John", "2 Jn", "2Jn"]),
    ("3 John", "New Testament", ["3 John", "3 Jn", "3Jn"]),
    ("Jude", "New Testament", ["Jude"]),
    ("Revelation", "New Testament", ["Revelation", "Rev"]),
]

ABBR_TO_BOOK = {}
_ALL_ABBRS = []
for _idx, (_full, _test, _abbrs) in enumerate(BIBLE_BOOKS, 1):
    for _a in _abbrs:
        ABBR_TO_BOOK[_a.lower()] = (_idx, _full, _test)
        _ALL_ABBRS.append(_a)

_BOOK_PATTERN = "|".join(re.escape(a).replace(r"\ ", r"\s+") for a in sorted(set(_ALL_ABBRS), key=lambda s: -len(s)))
INLINE_VERSE_RE = re.compile(
    rf"(?<![A-Za-z0-9])({_BOOK_PATTERN})\.?\s+(\d{{1,3}}:\d{{1,3}}(?:\s*[–-]\s*\d{{1,3}}(?::\d{{1,3}})?)?(?:\s*,\s*\d{{1,3}}(?:\s*[–-]\s*\d{{1,3}})?)?)"
)
POS_RE = re.compile(r'<p[^>]*class="[^"]*ac-pos[^"]*"[^>]*>(.*?)</p>', re.IGNORECASE | re.DOTALL)
BLOCKQUOTE_BIBLE_RE = re.compile(r'<blockquote[^>]*class="[^"]*ac-bible[^"]*"[^>]*>.*?</blockquote>', re.IGNORECASE | re.DOTALL)
ARTICLE_RE = re.compile(r"<article[^>]*>(.*?)</article>", re.IGNORECASE | re.DOTALL)
VERSE_PARSE_RE = re.compile(r"^([1-3]?\s*[A-Za-z]+(?:\s+of\s+[A-Za-z]+)?)\.?\s+(\d+)(?::(\d+))?(?:\s*[–-]\s*(\d+))?(.*)$")

COURSE_ORDER = {
    "My Sheep": 1,
    "Sermon Preaching": 2,
    "M.U. and Truth": 3,
    "Edu. Resources": 4,
    "Sabbath School": 5,
}


def safe_title(text: str, max_len: int = 110) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text)
    text = re.sub(r"\s+", " ", text).strip().rstrip(".")
    return (text[:max_len].strip().rstrip(".")) or "Untitled"


def load_prefs() -> tuple[str, dict]:
    with open(PREFS, "rb") as f:
        d = plistlib.load(f)
    token = d.get("flutter.auth.jwt", "").strip('"')
    trans = json.loads(d.get("flutter.i18n.translations.en", "{}"))
    return token, trans


def fetch_bytes(url: str, token: str) -> bytes:
    ctx = ssl.create_default_context(cafile=certifi.where())
    headers = {"Authorization": "Bearer " + token}
    if "napi.watv.org" in url:
        headers["Accept"] = "application/json"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60, context=ctx) as resp:
        return resp.read()


def run_gdrive(args: list[str], retries: int = 5) -> str:
    delay = 2.0
    for attempt in range(1, retries + 1):
        proc = subprocess.run(["gdrive"] + args, capture_output=True, text=True, timeout=600)
        if proc.returncode == 0:
            return proc.stdout
        err = (proc.stderr or proc.stdout).strip()
        if attempt < retries:
            time.sleep(max(delay, 15.0) if "RATE_LIMIT" in err else delay)
            delay = min(delay * 2, 30.0)
        else:
            raise RuntimeError(f"gdrive {' '.join(args[:3])} failed: {err}")


def parse_drive_id(output: str) -> str:
    m = re.search(r"\(ID:\s*([A-Za-z0-9_-]+)\)", output)
    if m:
        return m.group(1)
    raise RuntimeError(f"Could not parse Drive ID from: {output!r}")


def wrap_html(raw_html: str, title: str, section_label: str, group_label: str,
              doc_kind: str, accent_color: str | None = None, source: str | None = None) -> str:
    body = raw_html.strip()
    m = re.search(r"<body[^>]*>(.*)</body>", body, re.IGNORECASE | re.DOTALL)
    if m:
        body = m.group(1).strip()
    color_style = f' style="background:{html_lib.escape(accent_color)}"' if accent_color else ""
    source_html = f'<div class="doc-source">Source: {html_lib.escape(source)}</div>' if source else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html_lib.escape(title)} — {html_lib.escape(doc_kind)} | WMC Academy</title>
  <style>{HTML_CSS}</style>
</head>
<body>
  <main>
    <header class="doc-header">
      <div class="doc-meta">
        <span class="badge"{color_style}>{html_lib.escape(section_label)}</span>
        <span class="badge badge-light">{html_lib.escape(group_label)}</span>
        <span>{html_lib.escape(doc_kind)}</span>
      </div>
      <h1>{html_lib.escape(title)}</h1>
      {source_html}
    </header>
    <article>
{body}
    </article>
  </main>
</body>
</html>
"""


def detect_ext(data: bytes, fallback: str) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"%PDF"):
        return ".pdf"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        if data[8:12] in (b"M4A ", b"M4B ", b"mp42") and fallback in (".m4a", ".mp3"):
            return ".m4a"
        return ".mp4" if fallback == ".mp4" else ".m4a"
    return fallback


def load_state() -> dict:
    with open(SYNC_STATE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_state(state: dict) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = SYNC_STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
    os.replace(tmp, SYNC_STATE_PATH)


def normalize_ref_body(body: str) -> str:
    b = re.sub(r"\s*\([^)]*\)\s*$", "", body).strip()
    b = b.replace("–", "-").replace("—", "-")
    b = re.sub(r"\s*-\s*", "-", b)
    b = re.sub(r"\s*:\s*", ":", b)
    b = re.sub(r"\s*,\s*", ", ", b)
    return re.sub(r"\s+", " ", b).strip().rstrip(".,;")


def parse_verse_ref(raw: str):
    cleaned = re.sub(r"\s+", " ", raw).strip()
    m = VERSE_PARSE_RE.match(cleaned)
    if not m:
        return None
    info = ABBR_TO_BOOK.get(re.sub(r"\s+", " ", m.group(1).strip()).lower())
    if not info:
        return None
    book_idx, book_name, testament = info
    chap = int(m.group(2))
    if chap < 1 or chap > 150:
        return None
    v_start = int(m.group(3)) if m.group(3) else 0
    v_end = int(m.group(4)) if m.group(4) else v_start
    ref_body = normalize_ref_body(cleaned[len(m.group(1)):].lstrip(". "))
    return (book_idx, book_name, testament, chap, v_start, v_end, f"{book_name} {ref_body}")


def extract_verses_from_drive_mount(items: list[dict]) -> list[dict]:
    """Scan the formatted HTML files in My Drive/WMC Academy (synced locally) for all citations."""
    by_key = {}
    for item in items:
        course = item["section_label"]
        subj_num = item["subject_number"]
        chap_title = f"{subj_num} {item['title']}"
        volume = item["group_label"]

        by_type = {fl["asset_type"]: fl for fl in item["files"]}
        link_fl = by_type.get("explanation") or by_type.get("verses") or (item["files"][0] if item["files"] else None)
        link_fid = link_fl["file_id"] if link_fl else ""

        html_files = [
            fl for fl in item["files"]
            if fl["asset_type"] in ("verses", "explanation", "brief") and fl["filename"].endswith(".html")
        ]
        # Pass 1: Block quotes
        for fl in html_files:
            local_p = os.path.join(LOCAL_DRIVE_ROOT, fl["folder_key"], fl["filename"])
            if not os.path.isfile(local_p):
                continue
            with open(local_p, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            for m in POS_RE.finditer(content):
                raw = html_lib.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
                parsed = parse_verse_ref(raw)
                if not parsed:
                    continue
                book_idx, book_name, testament, chap, v_start, v_end, display_ref = parsed
                key = (display_ref.lower(), course, subj_num)
                if key not in by_key:
                    by_key[key] = {
                        "sort_key": (book_idx, chap, v_start, v_end, COURSE_ORDER.get(course, 99), subj_num),
                        "verse": display_ref,
                        "book": book_name,
                        "testament": testament,
                        "citation_type": "Block Quote",
                        "chapter_title": chap_title,
                        "course": course,
                        "volume": volume,
                        "file_id": link_fid,
                    }

        # Pass 2: Inline references
        for fl in html_files:
            if fl["asset_type"] == "verses":
                continue
            local_p = os.path.join(LOCAL_DRIVE_ROOT, fl["folder_key"], fl["filename"])
            if not os.path.isfile(local_p):
                continue
            with open(local_p, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            am = ARTICLE_RE.search(content)
            body = am.group(1) if am else content
            body = BLOCKQUOTE_BIBLE_RE.sub(" ", body)
            text = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", body)))
            for m in INLINE_VERSE_RE.finditer(text):
                parsed = parse_verse_ref(f"{m.group(1)} {m.group(2)}")
                if not parsed:
                    continue
                book_idx, book_name, testament, chap, v_start, v_end, display_ref = parsed
                key = (display_ref.lower(), course, subj_num)
                if key not in by_key:
                    by_key[key] = {
                        "sort_key": (book_idx, chap, v_start, v_end, COURSE_ORDER.get(course, 99), subj_num),
                        "verse": display_ref,
                        "book": book_name,
                        "testament": testament,
                        "citation_type": "Inline Reference",
                        "chapter_title": chap_title,
                        "course": course,
                        "volume": volume,
                        "file_id": link_fid,
                    }

    return sorted(by_key.values(), key=lambda r: r["sort_key"])


def sync_new_items(state: dict, dry_run: bool) -> int:
    """Check live API for any new lessons/assets not yet in state and upload them."""
    token, trans = load_prefs()
    pres = json.loads(fetch_bytes(f"{API_BASE}/presentations?languageGbSn={LANG}", token).decode("utf-8"))
    refs = json.loads(fetch_bytes(f"{API_BASE}/references?languageGbSn={LANG}", token).decode("utf-8"))
    ss = json.loads(fetch_bytes(f"{API_BASE}/sabbath-school?languageGbSn={LANG}", token).decode("utf-8"))

    existing_assets = {
        (it["section_label"], it["subject_number"], fl["asset_type"])
        for it in state["items"]
        for fl in it["files"]
    }
    items_by_key = {(it["section_label"], it["subject_number"]): it for it in state["items"]}

    added = 0

    def maybe_add_asset(sec_label, sec_folder, group_label, subj_num, title, source, accent,
                        asset_type, url, api_kind, api_id):
        nonlocal added
        suffix_map = {
            "explanation": ("Explanation", ".html"),
            "brief": ("Brief", ".html"),
            "verses": ("Bible Verses", ".html"),
            "diagram": ("Diagram", ".jpg"),
            "pdf": ("Slides" if sec_label != "Edu. Resources" else "Document", ".pdf"),
            "explanationMaleAudio": ("Explanation Audio", ".m4a"),
            "briefMaleAudio": ("Brief Audio", ".m4a"),
            "video": ("Video", ".mp4"),
        }
        if asset_type not in suffix_map:
            return
        label, default_ext = suffix_map[asset_type]
        if asset_type == "pdf":
            label_display = "Document PDF" if sec_label == "Edu. Resources" else "Slides PDF"
        else:
            label_display = label

        if sec_label in ("Edu. Resources", "Sabbath School"):
            fname = f"{subj_num} {safe_title(title)}{default_ext}"
        else:
            fname = f"{subj_num} {safe_title(title)} - {label}{default_ext}"

        if asset_type in ("explanationMaleAudio", "briefMaleAudio"):
            folder_key = f"{sec_folder}/Audio"
            folder_id = MEDIA_FOLDER_IDS[folder_key]
        elif asset_type == "video":
            folder_key = f"{sec_folder}/Video"
            folder_id = MEDIA_FOLDER_IDS[folder_key]
        else:
            folder_key = sec_folder
            folder_id = SECTION_FOLDER_IDS[sec_folder]

        if (sec_label, subj_num, asset_type) in existing_assets:
            return

        if dry_run:
            print(f"[DRY-RUN] New file: {folder_key}/{fname}")
            added += 1
            return

        # Fetch from local container or server
        local_src = os.path.join(APP_DOCS, api_kind, f"{api_id}_en", APP_ASSET_FILENAMES.get(asset_type, ""))
        if os.path.isfile(local_src) and os.path.getsize(local_src) > 0:
            with open(local_src, "rb") as f:
                raw_bytes = f.read()
        else:
            raw_bytes = fetch_bytes(url, token)
        if len(raw_bytes) < 20:
            return

        if asset_type in ("explanation", "brief", "verses"):
            out_bytes = wrap_html(
                raw_bytes.decode("utf-8", errors="replace"),
                title, sec_label, group_label, label, accent, source or None
            ).encode("utf-8")
            final_fname = fname
        else:
            real_ext = detect_ext(raw_bytes, default_ext)
            final_fname = os.path.splitext(fname)[0] + real_ext
            out_bytes = raw_bytes

        with tempfile.TemporaryDirectory() as td:
            tmp_path = os.path.join(td, final_fname)
            with open(tmp_path, "wb") as f:
                f.write(out_bytes)
            out = run_gdrive(["mutate", "upload", tmp_path, "--parent", folder_id])
            fid = parse_drive_id(out)

        item_obj = items_by_key.get((sec_label, subj_num))
        if item_obj is None:
            item_obj = {
                "section_folder": sec_folder,
                "section_label": sec_label,
                "section_folder_id": SECTION_FOLDER_IDS[sec_folder],
                "group_label": group_label,
                "subject_number": subj_num,
                "title": title,
                "source": source,
                "files": [],
            }
            state["items"].append(item_obj)
            items_by_key[(sec_label, subj_num)] = item_obj

        item_obj["files"].append({
            "asset_type": asset_type,
            "label": label_display,
            "filename": final_fname,
            "file_id": fid,
            "folder_key": folder_key,
            "folder_id": folder_id,
            "size_bytes": len(out_bytes),
        })
        existing_assets.add((sec_label, subj_num, asset_type))
        added += 1
        print(f"Uploaded new file: {folder_key}/{final_fname} ({fid})")

    # Check presentations
    type_map = {
        "truth": ("My Sheep", "1. My Sheep"),
        "preaching": ("Sermon Preaching", "2. Sermon Preaching"),
        "myths": ("M.U. and Truth", "3. M.U. and Truth"),
    }
    for x in pres:
        t = x.get("type")
        if t not in type_map:
            continue
        sec_label, sec_folder = type_map[t]
        grp = trans.get(x.get("sectionTransKey", ""), x.get("sectionTransKey", "Other"))
        dnum = x.get("displayNumber") or 0
        if t == "truth":
            vol = int(grp.split(".")[1].strip()) if grp.startswith("Vol. ") else 6
        elif t == "preaching":
            vol = int(grp.split(".")[1].strip())
        else:
            vol = 0 if grp == "The Staff of Moses" else int(grp.split(".")[1].strip())
        subj_num = f"{vol}-{dnum:02d}"
        for a in x.get("assets", []):
            maybe_add_asset(sec_label, sec_folder, grp, subj_num, x["title"], "",
                            x.get("sectionBookColor"), a["type"], a["url"], "presentations", x["id"])

    # Check Sabbath School
    for x in ss:
        num = int(x["id"])
        cat = trans.get(x.get("categoryTransKey", ""), "Other")
        title = (x.get("title") or "Lesson").strip()
        full_title = title if title.upper().startswith("QUIZ") else f"[{cat}] {title}"
        for a in x.get("assets", []):
            maybe_add_asset("Sabbath School", "5. Sabbath School", cat, f"{num:03d}", full_title, "",
                            "#7c3aed", a["type"], a["url"], "sabbath-schools", num)

    return added


def rebuild_and_upload_sheet(state: dict) -> None:
    items = state["items"]
    verse_rows = extract_verses_from_drive_mount(items)

    NAVY, SLATE, ALT_ROW, TOTAL_BG, BORDER_COLOR, LINK_COLOR = (
        "1B365D", "334155", "F1F5F9", "E2E8F0", "CBD5E1", "1155CC"
    )
    thin = Side(border_style="thin", color=BORDER_COLOR)
    med = Side(border_style="medium", color=NAVY)
    bdr = Border(left=thin, right=thin, top=thin, bottom=thin)
    tbdr = Border(top=Side(border_style="thin", color=NAVY), bottom=med, left=thin, right=thin)

    f_title = Font(name="Arial", size=16, bold=True, color="FFFFFF")
    f_sub = Font(name="Arial", size=10, italic=True, color="E2E8F0")
    f_sec = Font(name="Arial", size=12, bold=True, color=NAVY)
    f_th = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    f_body = Font(name="Arial", size=10, color="1E293B")
    f_bold = Font(name="Arial", size=10, bold=True, color="1E293B")
    f_link = Font(name="Arial", size=10, color=LINK_COLOR, underline="single")

    fill_navy = PatternFill("solid", fgColor=NAVY)
    fill_slate = PatternFill("solid", fgColor=SLATE)
    fill_alt = PatternFill("solid", fgColor=ALT_ROW)
    fill_tot = PatternFill("solid", fgColor=TOTAL_BG)
    fill_w = PatternFill("solid", fgColor="FFFFFF")

    def furl(fid): return f"https://drive.google.com/drive/folders/{fid}"
    def fileurl(fid): return f"https://drive.google.com/file/d/{fid}/view"
    def hlink(url, label): return f'=HYPERLINK("{url}", "{label.replace(chr(34), chr(34)*2)}")'

    def style_hdr(ws, r, n, fill=fill_slate, sc=1):
        ws.row_dimensions[r].height = 24
        for c in range(sc, sc + n):
            cell = ws.cell(row=r, column=c)
            cell.font, cell.fill, cell.border = f_th, fill, bdr
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def set_widths(ws, widths):
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

    wb = openpyxl.Workbook()
    wb.properties.creator = "Anthony Lovelace"
    wb.properties.lastModifiedBy = "Anthony Lovelace"
    wb.properties.title = "WMC Academy Directory 2026"

    ws_ov = wb.active
    ws_ov.title = "Overview"

    # Bible Verses tab
    ws_bv = wb.create_sheet("Bible Verses")
    bv_hdrs = ["Verse", "Book", "Testament", "Citation Type", "Chapter Title", "Education Course", "Volume / Category", "Open Lesson"]
    ws_bv.append(bv_hdrs)
    style_hdr(ws_bv, 1, len(bv_hdrs), fill_navy)
    bv_r = 1
    for vr in verse_rows:
        bv_r += 1
        ws_bv.append([vr["verse"], vr["book"], vr["testament"], vr["citation_type"], vr["chapter_title"], vr["course"], vr["volume"], hlink(fileurl(vr["file_id"]), "Open Lesson") if vr["file_id"] else ""])
        fl = fill_alt if bv_r % 2 == 1 else fill_w
        for c in range(1, 9):
            cell = ws_bv.cell(row=bv_r, column=c)
            cell.fill, cell.border = fl, bdr
            cell.font = f_link if (c == 8 and cell.value) else (f_bold if c == 1 else f_body)
            cell.alignment = Alignment(horizontal="center" if c in (3, 4, 8) else "left", vertical="center", wrap_text=(c in (5, 7)))
    last_bv_row = max(bv_r, 2)
    ws_bv.freeze_panes = "A2"
    ws_bv.auto_filter.ref = f"A1:H{last_bv_row}"
    set_widths(ws_bv, [26, 18, 16, 18, 52, 20, 24, 15])

    # Verse Summary tab
    ws_vs = wb.create_sheet("Verse Summary")
    ws_vs.merge_cells("A1:P1")
    ws_vs["A1"], ws_vs["A1"].font, ws_vs["A1"].fill = "WMC Academy — Bible Verse Frequency & Book Summary (2026)", f_title, fill_navy
    ws_vs["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_vs.row_dimensions[1].height = 32
    ws_vs.merge_cells("A2:P2")
    ws_vs["A2"], ws_vs["A2"].font, ws_vs["A2"].fill = "Live formulas backed by Bible Verses tab  |  Ordered Genesis to Revelation  |  Block Quotes & Inline References", f_sub, fill_navy
    ws_vs["A2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_vs.row_dimensions[2].height = 20

    bv_v, bv_b, bv_t, bv_c = f"'Bible Verses'!$A$2:$A${last_bv_row}", f"'Bible Verses'!$B$2:$B${last_bv_row}", f"'Bible Verses'!$D$2:$D${last_bv_row}", f"'Bible Verses'!$F$2:$F${last_bv_row}"
    ws_vs["A4"], ws_vs["A4"].font = "Citations by Bible Book (Genesis to Revelation)", f_sec
    bh = ["Book", "Testament", "Total Citations", "Block Quotes", "Inline Refs", "My Sheep", "Sermon Preaching", "M.U. and Truth", "Edu. Resources", "Sabbath School"]
    for c, h in enumerate(bh, 1):
        ws_vs.cell(row=5, column=c, value=h)
    style_hdr(ws_vs, 5, len(bh))

    cited_set = {v["book"] for v in verse_rows}
    cited_books = [(n, t) for (n, t, _) in BIBLE_BOOKS if n in cited_set]
    br = 5
    for bname, btest in cited_books:
        br += 1
        vals = [bname, btest, f"=COUNTIF({bv_b}, A{br})", f'=COUNTIFS({bv_b}, A{br}, {bv_t}, "Block Quote")', f'=COUNTIFS({bv_b}, A{br}, {bv_t}, "Inline Reference")', f'=COUNTIFS({bv_b}, A{br}, {bv_c}, "My Sheep")', f'=COUNTIFS({bv_b}, A{br}, {bv_c}, "Sermon Preaching")', f'=COUNTIFS({bv_b}, A{br}, {bv_c}, "M.U. and Truth")', f'=COUNTIFS({bv_b}, A{br}, {bv_c}, "Edu. Resources")', f'=COUNTIFS({bv_b}, A{br}, {bv_c}, "Sabbath School")']
        fl = fill_alt if br % 2 == 1 else fill_w
        for c, val in enumerate(vals, 1):
            cell = ws_vs.cell(row=br, column=c, value=val)
            cell.fill, cell.border, cell.font = fl, bdr, (f_bold if c == 1 else f_body)
            cell.alignment = Alignment(horizontal="left" if c == 1 else "center", vertical="center")
            if c >= 3:
                cell.number_format = "#,##0"
    last_book_row = max(br, 6)
    btot = last_book_row + 1
    ws_vs.cell(row=btot, column=1, value="Total")
    ws_vs.cell(row=btot, column=2, value=f'=COUNTA(A6:A{last_book_row}) & " Books"')
    for c in range(3, 11):
        ltr = get_column_letter(c)
        ws_vs.cell(row=btot, column=c, value=f"=SUM({ltr}6:{ltr}{last_book_row})")
    for c in range(1, 11):
        cell = ws_vs.cell(row=btot, column=c)
        cell.font, cell.fill, cell.border = f_bold, fill_tot, tbdr
        cell.alignment = Alignment(horizontal="left" if c == 1 else "center", vertical="center")
        if c >= 3:
            cell.number_format = "#,##0"

    ws_vs["L4"], ws_vs["L4"].font = "Top 50 Most-Cited Verses", f_sec
    for o, h in enumerate(["Rank", "Verse", "Book", "Citations", "Courses"]):
        ws_vs.cell(row=5, column=12 + o, value=h)
    style_hdr(ws_vs, 5, 5, sc=12)

    vcnts = Counter(v["verse"] for v in verse_rows)
    vmeta = {}
    for v in verse_rows:
        m = vmeta.setdefault(v["verse"], {"book": v["book"], "courses": set(), "sort_key": v["sort_key"]})
        m["courses"].add(v["course"])
    top50 = sorted(vcnts.items(), key=lambda kv: (-kv[1], vmeta[kv[0]]["sort_key"]))[:50]
    tr = 5
    for rank, (vref, _) in enumerate(top50, 1):
        tr += 1
        meta = vmeta[vref]
        cstr = ", ".join(sorted(meta["courses"], key=lambda x: COURSE_ORDER.get(x, 99)))
        for c, val in zip(range(12, 17), [rank, vref, meta["book"], f"=COUNTIF({bv_v}, M{tr})", cstr]):
            cell = ws_vs.cell(row=tr, column=c, value=val)
            cell.fill, cell.border = (fill_alt if tr % 2 == 1 else fill_w), bdr
            cell.font = f_bold if c in (13, 15) else f_body
            cell.alignment = Alignment(horizontal="center" if c in (12, 15) else "left", vertical="center", wrap_text=(c == 16))
            if c in (12, 15):
                cell.number_format = "#,##0"

    vch = BarChart()
    vch.type, vch.style, vch.title, vch.legend = "col", 10, "Total Bible Citations by Book (Genesis to Revelation)", None
    vch.y_axis.title, vch.x_axis.title = "Citations", "Book"
    vch.add_data(Reference(ws_vs, min_col=3, max_col=3, min_row=5, max_row=last_book_row), titles_from_data=True)
    vch.set_categories(Reference(ws_vs, min_col=1, min_row=6, max_row=last_book_row))
    vch.width, vch.height = 26, 12
    ws_vs.add_chart(vch, f"A{btot + 2}")
    set_widths(ws_vs, [18, 15, 14, 13, 12, 11, 16, 14, 14, 14, 3, 7, 24, 16, 11, 36])
    ws_vs.freeze_panes = "A6"

    # All Files tab
    ws_all = wb.create_sheet("All Files")
    ah = ["Section", "Volume / Category", "Subject No.", "Subject Title", "Asset Type", "Drive Folder", "File Name", "Size (MB)", "File Link", "Folder Link"]
    ws_all.append(ah)
    style_hdr(ws_all, 1, len(ah), fill_navy)
    ar = 1
    for item in items:
        for fl in item["files"]:
            ar += 1
            ws_all.append([item["section_label"], item["group_label"], item["subject_number"], item["title"], fl["label"], fl["folder_key"], fl["filename"], round(fl["size_bytes"] / (1024 * 1024), 3), hlink(fileurl(fl["file_id"]), "Open File"), hlink(furl(fl["folder_id"]), "Open Folder")])
            fill = fill_alt if ar % 2 == 1 else fill_w
            for c in range(1, 11):
                cell = ws_all.cell(row=ar, column=c)
                cell.fill, cell.border = fill, bdr
                cell.font = f_link if c in (9, 10) else f_body
                cell.alignment = Alignment(horizontal="center" if c in (3, 9, 10) else ("right" if c == 8 else "left"), vertical="center")
                if c == 8:
                    cell.number_format = "0.00"
    last_all_row = ar
    ws_all.freeze_panes = "A2"
    ws_all.auto_filter.ref = f"A1:J{last_all_row}"
    set_widths(ws_all, [20, 26, 12, 46, 19, 28, 56, 11, 13, 14])

    # 5 Section tabs
    SECTION_CONFIGS = [
        ("1. My Sheep", "My Sheep", "1. My Sheep", "Volume", [("Explanation", "explanation"), ("Brief", "brief"), ("Bible Verses", "verses"), ("Diagram", "diagram"), ("Explanation Audio", "explanationMaleAudio"), ("Brief Audio", "briefMaleAudio")], False),
        ("2. Sermon Preaching", "Sermon Preaching", "2. Sermon Preaching", "Volume", [("Slides PDF", "pdf"), ("Explanation", "explanation"), ("Bible Verses", "verses"), ("Explanation Audio", "explanationMaleAudio"), ("Video", "video")], False),
        ("3. M.U. and Truth", "M.U. and Truth", "3. M.U. and Truth", "Volume", [("Explanation", "explanation"), ("Bible Verses", "verses"), ("Slides PDF", "pdf"), ("Explanation Audio", "explanationMaleAudio"), ("Video", "video")], False),
        ("4. Edu. Resources", "Edu. Resources", "4. Edu. Resources", "Category", [("Explanation", "explanation"), ("Document PDF", "pdf")], True),
        ("5. Sabbath School", "Sabbath School", "5. Sabbath School", "Type", [("Explanation", "explanation")], False),
    ]
    tab_last = {}
    for tab, slbl, sfold, gcol, acols, inc_src in SECTION_CONFIGS:
        ws = wb.create_sheet(tab)
        hdrs = ["Subject No.", gcol, "Subject Title"] + (["Source"] if inc_src else []) + [lbl for lbl, _ in acols] + ["Files"]
        ws.append(hdrs)
        style_hdr(ws, 1, len(hdrs), fill_navy)
        r = 1
        fa = 4 + (1 if inc_src else 0)
        la = fa + len(acols) - 1
        for item in [x for x in items if x["section_label"] == slbl]:
            r += 1
            bt = {fl["asset_type"]: fl for fl in item["files"]}
            rv = [item["subject_number"], item["group_label"], item["title"]] + ([item.get("source", "")] if inc_src else [])
            for lbl, at in acols:
                fl = bt.get(at)
                rv.append(hlink(fileurl(fl["file_id"]), lbl) if fl else "")
            rv.append(f"=COUNTA({get_column_letter(fa)}{r}:{get_column_letter(la)}{r})")
            ws.append(rv)
            fill = fill_alt if r % 2 == 1 else fill_w
            for c in range(1, len(hdrs) + 1):
                cell = ws.cell(row=r, column=c)
                cell.fill, cell.border = fill, bdr
                cell.font = f_link if (fa <= c <= la and cell.value) else f_body
                cell.alignment = Alignment(horizontal="center" if (c == 1 or c >= fa) else "left", vertical="center", wrap_text=(c < fa))
        tab_last[slbl] = r
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(hdrs))}{r}"
        set_widths(ws, [12, 26 if inc_src else 20, 52] + ([36] if inc_src else []) + [17] * len(acols) + [9])

    wb._sheets = [wb[n] for n in ["Overview", "Bible Verses", "Verse Summary", "1. My Sheep", "2. Sermon Preaching", "3. M.U. and Truth", "4. Edu. Resources", "5. Sabbath School", "All Files"]]

    # Overview tab
    ws_ov.merge_cells("A1:N1")
    ws_ov["A1"], ws_ov["A1"].font, ws_ov["A1"].fill = "WMC Academy — Complete Library Directory & Overview (2026)", f_title, fill_navy
    ws_ov["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_ov.row_dimensions[1].height = 34
    ws_ov.merge_cells("A2:N2")
    ws_ov["A2"], ws_ov["A2"].font, ws_ov["A2"].fill = "Author: Anthony Lovelace  |  Flat 5-Category Structure with Audio & Video Subfolders  |  Genesis-to-Revelation Verse Index & Frequency Summary", f_sub, fill_navy
    ws_ov["A2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_ov.row_dimensions[2].height = 20

    ws_ov["A4"], ws_ov["A4"].font = "Top-Level Folder:", f_bold
    ws_ov["B4"], ws_ov["B4"].font = hlink(furl(ROOT_FOLDER_ID), "Open WMC Academy in Google Drive"), f_link
    ws_ov.merge_cells("B4:D4")
    ws_ov["F4"], ws_ov["F4"].font = "Total Verse Citations:", f_bold
    ws_ov.merge_cells("F4:G4")
    ws_ov["H4"], ws_ov["H4"].font, ws_ov["H4"].number_format = f"=COUNTA('Bible Verses'!A2:A{last_bv_row})", f_bold, "#,##0"
    ws_ov["I4"], ws_ov["I4"].font = "Block Quotes:", f_bold
    ws_ov["J4"], ws_ov["J4"].font, ws_ov["J4"].number_format = f'=COUNTIF(\'Bible Verses\'!D2:D{last_bv_row}, "Block Quote")', f_body, "#,##0"
    ws_ov["K4"], ws_ov["K4"].font = "Inline Refs:", f_bold
    ws_ov["L4"], ws_ov["L4"].font, ws_ov["L4"].number_format = f'=COUNTIF(\'Bible Verses\'!D2:D{last_bv_row}, "Inline Reference")', f_body, "#,##0"
    ws_ov["M4"], ws_ov["M4"].font = "Books Cited:", f_bold
    ws_ov["N4"], ws_ov["N4"].font, ws_ov["N4"].number_format = f"=COUNTA('Verse Summary'!A6:A{last_book_row})", f_bold, "#,##0"

    ws_ov["A6"], ws_ov["A6"].font = "Section Summary", f_sec
    oh = ["Section", "Main Folder", "Audio Folder", "Video Folder", "Subjects", "Total Files", "Explanation", "Brief", "Bible Verses", "PDFs", "Diagrams", "Audio", "Videos", "Size (MB)"]
    for c, h in enumerate(oh, 1):
        ws_ov.cell(row=7, column=c, value=h)
    style_hdr(ws_ov, 7, len(oh))

    as_r, at_r, af_r, az_r = f"'All Files'!$A$2:$A${last_all_row}", f"'All Files'!$E$2:$E${last_all_row}", f"'All Files'!$F$2:$F${last_all_row}", f"'All Files'!$H$2:$H${last_all_row}"
    for idx, (tab, slbl, sfold, _, _, _) in enumerate(SECTION_CONFIGS):
        r = 8 + idx
        afid = MEDIA_FOLDER_IDS.get(f"{sfold}/Audio", "")
        vfid = MEDIA_FOLDER_IDS.get(f"{sfold}/Video", "")
        vals = [slbl, hlink(furl(SECTION_FOLDER_IDS[sfold]), f"Open {slbl}"), hlink(furl(afid), "Audio") if afid else "—", hlink(furl(vfid), "Video") if vfid else "—", f"=COUNTA('{tab}'!$C$2:$C${tab_last[slbl]})", f"=COUNTIF({as_r}, A{r})", f'=COUNTIFS({as_r}, A{r}, {at_r}, "Explanation")', f'=COUNTIFS({as_r}, A{r}, {at_r}, "Brief")', f'=COUNTIFS({as_r}, A{r}, {at_r}, "Bible Verses")', f'=COUNTIFS({as_r}, A{r}, {at_r}, "*PDF*")', f'=COUNTIFS({as_r}, A{r}, {at_r}, "Diagram")', f'=COUNTIFS({as_r}, A{r}, {at_r}, "*Audio*")', f'=COUNTIFS({as_r}, A{r}, {at_r}, "Video")', f"=SUMIF({as_r}, A{r}, {az_r})"]
        fill = fill_alt if r % 2 == 1 else fill_w
        for c, val in enumerate(vals, 1):
            cell = ws_ov.cell(row=r, column=c, value=val)
            cell.fill, cell.border = fill, bdr
            cell.font = f_bold if c == 1 else (f_link if (c in (2, 3, 4) and str(val).startswith("=HYPERLINK")) else f_body)
            cell.alignment = Alignment(horizontal="left" if c == 1 else ("right" if c == 14 else "center"), vertical="center")
            if c == 14:
                cell.number_format = "#,##0.0"
            elif c >= 5:
                cell.number_format = "#,##0"

    ws_ov.cell(row=13, column=1, value="Total")
    for c in range(5, 15):
        ltr = get_column_letter(c)
        ws_ov.cell(row=13, column=c, value=f"=SUM({ltr}8:{ltr}12)")
    for c in range(1, 15):
        cell = ws_ov.cell(row=13, column=c)
        cell.font, cell.fill, cell.border = f_bold, fill_tot, tbdr
        cell.alignment = Alignment(horizontal="left" if c == 1 else ("right" if c == 14 else "center"), vertical="center")
        if c == 14:
            cell.number_format = "#,##0.0"
        elif c >= 5:
            cell.number_format = "#,##0"

    ch = BarChart()
    ch.type, ch.style, ch.title = "col", 10, "WMC Academy Subjects & Files by Section"
    ch.y_axis.title, ch.x_axis.title = "Count", "Section"
    ch.add_data(Reference(ws_ov, min_col=5, max_col=6, min_row=7, max_row=12), titles_from_data=True)
    ch.set_categories(Reference(ws_ov, min_col=1, min_row=8, max_row=12))
    ch.width, ch.height = 24, 10
    ws_ov.add_chart(ch, "A15")

    ws_ov.cell(row=32, column=1, value="Google Drive Folder Map").font = f_sec
    for c, h in enumerate(["Folder Path", "Link", "Files", "Size (MB)"], 1):
        ws_ov.cell(row=33, column=c, value=h)
    style_hdr(ws_ov, 33, 4)
    frows = []
    for sec in ("1. My Sheep", "2. Sermon Preaching", "3. M.U. and Truth", "4. Edu. Resources", "5. Sabbath School"):
        frows.append((sec, SECTION_FOLDER_IDS[sec]))
        if f"{sec}/Audio" in MEDIA_FOLDER_IDS:
            frows.append((f"{sec}/Audio", MEDIA_FOLDER_IDS[f"{sec}/Audio"]))
        if f"{sec}/Video" in MEDIA_FOLDER_IDS:
            frows.append((f"{sec}/Video", MEDIA_FOLDER_IDS[f"{sec}/Video"]))
    for idx, (fp, fid) in enumerate(frows, 34):
        fill = fill_alt if idx % 2 == 1 else fill_w
        for c, val in enumerate([fp, hlink(furl(fid), "Open Folder"), f"=COUNTIF({af_r}, A{idx})", f"=SUMIF({af_r}, A{idx}, {az_r})"], 1):
            cell = ws_ov.cell(row=idx, column=c, value=val)
            cell.fill, cell.border = fill, bdr
            cell.font = f_link if c == 2 else f_body
            cell.alignment = Alignment(horizontal="left" if c == 1 else ("right" if c == 4 else "center"), vertical="center")
            if c == 3:
                cell.number_format = "#,##0"
            elif c == 4:
                cell.number_format = "#,##0.0"

    set_widths(ws_ov, [28, 22, 13, 13, 11, 14, 12, 10, 14, 10, 12, 10, 12, 13])
    ws_ov.freeze_panes = "A8"

    with tempfile.TemporaryDirectory() as td:
        xlsx_path = os.path.join(td, "WMC Academy Directory 2026.xlsx")
        wb.save(xlsx_path)
        out = run_gdrive(["mutate", "update", SHEET_FILE_ID, xlsx_path, "--mime-type", "application/vnd.google-apps.spreadsheet"])
        print(out.strip())
    print(f"Sheet rebuilt: {len(items)} subjects, {last_all_row - 1} files, {len(verse_rows)} verse citations")


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync WMC Academy to Google Drive and refresh directory sheet.")
    parser.add_argument("--dry-run", action="store_true", help="Check for new items without uploading or updating the sheet.")
    parser.add_argument("--rebuild-sheet-only", action="store_true", help="Skip API sync and rebuild the Google Sheet from current state.")
    args = parser.parse_args()

    state = load_state()
    if args.rebuild_sheet_only:
        rebuild_and_upload_sheet(state)
        return 0

    added = sync_new_items(state, dry_run=args.dry_run)
    print(f"Sync check complete: {added} new file(s) found.")
    if not args.dry_run and added > 0:
        save_state(state)
        rebuild_and_upload_sheet(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
