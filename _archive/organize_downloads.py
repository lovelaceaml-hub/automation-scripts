#!/usr/bin/env python3
"""
organize_downloads.py
Automatically organizes ~/Downloads into folders by file type.
Runs nightly — safe to re-run anytime (idempotent).

Folder structure:
  Media/       — images, videos, audio
  Documents/   — PDFs, Word docs, text files, spreadsheets, presentations
  Web & Archives/ — HTML files, ZIP/archive files, downloaded folders
  Installers/  — DMG, PKG, EXE installer files
  Duplicates/  — exact byte-for-byte copies of other files
  Other/       — anything that doesn't fit above

Safety rules:
  - Never re-sorts anything inside "_Cleanup Review*" folders (human review area).
  - Never recurses into the typed folders it manages (Media/, Documents/, etc.)
    or into any other existing folder it didn't create — folders already at
    the top level of Downloads are either skipped or, if they match a known
    "extracted download" naming pattern, moved as a whole unit.
  - Skips hidden files/folders, in-progress downloads (.crdownload/.download/
    .part), Office lock files (~$...), and anything modified in the last
    2 minutes (likely still being written/downloaded).
  - Moves are collision-safe: if a same-named file already exists at the
    destination, a " (n)" suffix is appended rather than overwriting or
    silently skipping.

Usage:
  python3 organize_downloads.py            # normal run, moves files
  python3 organize_downloads.py --dry-run   # prints planned moves only, touches nothing
"""

import os
import shutil
import hashlib
import re
import sys
import time
import logging
from datetime import datetime

DOWNLOADS = os.path.expanduser("~/Downloads")

# Single log location — lives beside the script in ~/Automation.
LOG_FILE = os.path.expanduser("~/Automation/organize_downloads.log")

DRY_RUN = "--dry-run" in sys.argv or "-n" in sys.argv

# Files newer than this are considered "still being written" and skipped.
MIN_AGE_SECONDS = 120

# ── Folder definitions ────────────────────────────────────────────────────────
FOLDERS = ["Media", "Documents", "Web & Archives", "Installers", "Duplicates", "Other"]

TYPE_MAP = {
    # Media
    "Media": {
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp",
        ".tiff", ".tif", ".heic", ".heif", ".ai", ".pxd", ".raw",
        ".mp4", ".mov", ".avi", ".mkv", ".wmv", ".flv", ".webm", ".m4v",
        ".ogg", ".m4a", ".mp3", ".wav", ".flac", ".aac", ".opus",
    },
    # Documents
    "Documents": {
        ".pdf", ".docx", ".doc", ".rtf", ".pages", ".odt",
        ".txt", ".md", ".vtt", ".csv", ".xls", ".xlsx", ".xlsm",
        ".numbers", ".ods", ".pptx", ".ppt", ".key", ".odp",
        ".json", ".xml", ".yaml", ".yml",
    },
    # Web & Archives
    "Web & Archives": {
        ".html", ".htm", ".mhtml", ".webloc",
        ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz",
    },
    # Installers
    "Installers": {".dmg", ".pkg", ".exe", ".msi", ".deb", ".rpm"},
}

# Files/folders to always skip outright (never touched, never logged as moved)
SKIP_NAMES = {
    ".DS_Store", ".localized", ".tmp.drivedownload", ".tmp.driveupload",
    "organize_downloads.py", "organize_downloads.log",
}

# Any top-level name starting with one of these prefixes is skipped.
SKIP_PREFIXES = (".", "~$")

# Partial-download file extensions — never move a file still downloading.
PARTIAL_DOWNLOAD_EXTS = {".crdownload", ".download", ".part"}

# Folder name patterns that must NEVER be touched/re-sorted, no matter what.
# (Human review folders, e.g. "_Cleanup Review 2026-07-05".)
NEVER_TOUCH_DIR_PATTERNS = [
    re.compile(r"^_cleanup review", re.IGNORECASE),
]

# Folders that look like extracted downloads → Web & Archives
ARCHIVE_DIR_PATTERNS = [
    re.compile(r"^drive-download-", re.IGNORECASE),
    re.compile(r"^wetransfer_", re.IGNORECASE),
    re.compile(r"^gpt files", re.IGNORECASE),
    re.compile(r"^files$", re.IGNORECASE),
    re.compile(r"^download$", re.IGNORECASE),
    re.compile(r"_files$"),          # HTML companion folders
]

# ── Helpers ───────────────────────────────────────────────────────────────────
def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def categorize_file(fname):
    ext = os.path.splitext(fname)[1].lower()
    for folder, exts in TYPE_MAP.items():
        if ext in exts:
            return folder
    return "Other"


def categorize_dir(dname):
    for pat in ARCHIVE_DIR_PATTERNS:
        if pat.search(dname):
            return "Web & Archives"
    return None


def is_never_touch_dir(dname):
    return any(pat.search(dname) for pat in NEVER_TOUCH_DIR_PATTERNS)


def is_partial_download(fname):
    ext = os.path.splitext(fname)[1].lower()
    return ext in PARTIAL_DOWNLOAD_EXTS


def is_recently_modified(path):
    """True if the file/folder was modified within MIN_AGE_SECONDS (likely
    still being written to / downloaded)."""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return False
    return (time.time() - mtime) < MIN_AGE_SECONDS


def unique_destination(dst_dir, name):
    """Return a collision-safe destination path. If `name` already exists in
    dst_dir, append ' (n)' before the extension (or at the end for
    extension-less names/folders) until a free name is found."""
    dst = os.path.join(dst_dir, name)
    if not os.path.exists(dst):
        return dst
    base, ext = os.path.splitext(name)
    counter = 1
    while True:
        candidate = os.path.join(dst_dir, f"{base} ({counter}){ext}")
        if not os.path.exists(candidate):
            return candidate
        counter += 1

def safe_move(src, dst_dir, log):
    name = os.path.basename(src)
    dst = os.path.join(dst_dir, name)
    if os.path.abspath(src) == os.path.abspath(dst):
        return
    dst = unique_destination(dst_dir, name)
    final_name = os.path.basename(dst)
    if DRY_RUN:
        suffix = "  (renamed to avoid collision)" if final_name != name else ""
        log.info(f"  [DRY RUN] {name}  →  {os.path.basename(dst_dir)}/{final_name}{suffix}")
        return
    shutil.move(src, dst)
    suffix = "  (renamed to avoid collision)" if final_name != name else ""
    log.info(f"  {name}  →  {os.path.basename(dst_dir)}/{final_name}{suffix}")


def make_logger():
    """Configure a logger that writes to the single ~/Automation log."""
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

    log = logging.getLogger("organize_downloads")
    log.setLevel(logging.INFO)
    log.handlers.clear()  # avoid duplicate handlers if organize() is re-invoked

    fmt = logging.Formatter("%(asctime)s  %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    handler = logging.FileHandler(LOG_FILE)
    handler.setFormatter(fmt)
    log.addHandler(handler)

    return log

# ── Main ──────────────────────────────────────────────────────────────────────
def organize():
    log = make_logger()
    log.info(f"{'='*50}")
    log.info(f"Organize run started{'  [DRY RUN]' if DRY_RUN else ''}")

    # Create destination folders (skipped entirely in dry-run so a preview
    # run never creates anything on disk)
    if not DRY_RUN:
        for folder in FOLDERS:
            os.makedirs(os.path.join(DOWNLOADS, folder), exist_ok=True)

    # Build hash index of files already in destination folders (to detect dupes).
    # Only look at files directly inside the typed folders themselves — never
    # recurse further, so nothing nested inside them is ever touched again.
    hash_index = {}   # md5 → first-seen path
    for folder in FOLDERS:
        folder_path = os.path.join(DOWNLOADS, folder)
        if not os.path.isdir(folder_path):
            continue
        for fname in os.listdir(folder_path):
            fpath = os.path.join(folder_path, fname)
            if os.path.isfile(fpath):
                try:
                    h = md5(fpath)
                    hash_index.setdefault(h, fpath)
                except Exception:
                    pass

    moved = 0
    dupes = 0
    skipped = 0
    skip_reasons = {}

    def note_skip(reason):
        nonlocal skipped
        skipped += 1
        skip_reasons[reason] = skip_reasons.get(reason, 0) + 1

    items = os.listdir(DOWNLOADS)
    for item in items:
        item_path = os.path.join(DOWNLOADS, item)

        # Never touch the script itself, its backups, or known noise files
        if item in SKIP_NAMES or item.startswith("organize_downloads.py"):
            note_skip("script/self")
            continue

        # Never re-sort the typed folders we manage ourselves (idempotent —
        # do not recurse into them on subsequent runs)
        if item in FOLDERS:
            note_skip("own typed folder")
            continue

        # Never touch human review folders like "_Cleanup Review 2026-07-05"
        if os.path.isdir(item_path) and is_never_touch_dir(item):
            note_skip("cleanup review folder (protected)")
            continue

        # Hidden files/folders and Office lock files
        if any(item.startswith(p) for p in SKIP_PREFIXES):
            note_skip("hidden/lock file")
            continue

        # Partial downloads in progress
        if os.path.isfile(item_path) and is_partial_download(item):
            note_skip("partial download in progress")
            continue

        # Anything modified very recently — likely still being written/downloaded
        if is_recently_modified(item_path):
            note_skip("modified <2 min ago (in use)")
            continue

        # Directories
        if os.path.isdir(item_path):
            cat = categorize_dir(item)
            if cat:
                safe_move(item_path, os.path.join(DOWNLOADS, cat), log)
                moved += 1
            else:
                # Unknown folder that isn't one we created and doesn't match
                # a known "extracted download" pattern — leave it alone.
                # We never invent new categories or guess at folder contents.
                note_skip("unrecognized folder (left alone)")
            continue

        # Duplicate check (hash against already-organized files)
        try:
            h = md5(item_path)
            if h in hash_index:
                safe_move(item_path, os.path.join(DOWNLOADS, "Duplicates"), log)
                dupes += 1
                continue
            hash_index[h] = item_path
        except Exception:
            pass

        # Categorize and move
        cat = categorize_file(item)
        safe_move(item_path, os.path.join(DOWNLOADS, cat), log)
        moved += 1

    summary = f"Done — {moved} filed, {dupes} duplicates, {skipped} skipped"
    if skip_reasons:
        breakdown = ", ".join(f"{k}: {v}" for k, v in sorted(skip_reasons.items()))
        summary += f"  ({breakdown})"
    log.info(summary)

    mode_note = " [DRY RUN — nothing was moved]" if DRY_RUN else ""
    print(f"{summary}{mode_note}")
    print(f"Log: {LOG_FILE}")
    return summary


def write_heartbeat(job, ok, detail):
    """Append a one-line JSON status to the shared automation heartbeat file
    read by ~/Automation/dashboard. Never raises."""
    try:
        import json
        from datetime import datetime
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
        result = organize()
        write_heartbeat("organize-downloads", True, result or "completed")
    except Exception as e:
        write_heartbeat("organize-downloads", False, e)
        raise
