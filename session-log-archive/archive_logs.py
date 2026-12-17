#!/usr/bin/python3
"""Sends Claude session logs to Google Drive, encrypted, then moves the originals to the Trash.

Why this is a Mac job: the logs exist only on this Mac and may hold patient details,
so they must be encrypted here before anything leaves.

Order of work, each step only if the one before passed:
  1. Clone new or changed logs to a private work folder. memory/ and MEMORY.md are skipped.
  2. Build an AES-256 disk image. The key stays only in the login Keychain and is never printed.
  3. Open the image with the Keychain key and compare every file.
  4. Move the image into Drive so no copy stays behind, wait for the upload, remove the local
     copy, download it back from Google and match its MD5, then remove the local copy again.
  5. Move to the Trash only sessions whose every file is in a verified archive, unchanged for
     7 days, not running, and not from a scheduled task. It never empties the Trash.

Run under ~/Automation/launchers/allow-drive-downloads.py, or the read-back fails with error -11 under launchd.
Commands: run | archive | dry-run | restore <session id> | index-first <image> <keychain item>
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import time

HOME = os.path.expanduser("~")
LOGROOT = HOME + "/.claude/projects"
STATE = HOME + "/Library/Application Support/Anthony/session-log-archive"
APPDATA = HOME + "/Library/Application Support/Claude/claude-code-sessions"
DRIVE = HOME + "/Library/CloudStorage/GoogleDrive-lovelace.aml@gmail.com/My Drive/Archive/AI Session Logs"
TRASH = HOME + "/.Trash"
HEARTBEAT = HOME + "/Automation/heartbeats.jsonl"
MANIFEST = STATE + "/manifest.tsv"
CACHE = STATE + "/hash-cache.json"
MOVELOG = STATE + "/moved-to-trash.tsv"
RUNLOG = STATE + "/run-log.txt"
IDLE_DAYS = 7
LOAD_LIMIT = 20
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
LAST_OK = STATE + "/last-success"
KEY_ITEM = "claude-session-log-archive-weekly"


class Stop(Exception):
    pass


def say(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    with open(RUNLOG, "a") as f:
        f.write(line + "\n")


def heartbeat(ok, detail):
    row = {"job": "session-log-archive", "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "ok": ok, "detail": detail}
    with open(HEARTBEAT, "a") as f:
        f.write(json.dumps(row) + "\n")


def is_log(rel):
    parts = rel.split(os.sep)
    return "memory" not in parts and parts[-1] not in ("MEMORY.md", ".DS_Store")


def file_digest(path, algorithm="sha256"):
    digest = hashlib.new(algorithm)
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def walk_logs(root=LOGROOT):
    for directory, children, files in os.walk(root):
        children[:] = [name for name in children if name != "memory"]
        for name in files:
            full = os.path.join(directory, name)
            rel = os.path.relpath(full, root)
            try:
                if is_log(rel) and stat.S_ISREG(os.lstat(full).st_mode):
                    yield rel, full
            except FileNotFoundError:
                continue


def load_manifest():
    seen = {}
    if os.path.exists(MANIFEST):
        with open(MANIFEST) as f:
            for line in f:
                rel, digest = line.rstrip("\n").split("\t")[:2]
                seen.setdefault(rel, set()).add(digest)
    return seen


def scan():
    """Current hash of every log, reusing earlier hashes when size and date are unchanged."""
    try:
        with open(CACHE, encoding="utf-8") as handle:
            cache = json.load(handle)
    except (FileNotFoundError, ValueError):
        cache = {}
    if not isinstance(cache, dict):
        cache = {}
    now = {}
    for rel, full in walk_logs():
        try:
            st = os.stat(full)
        except OSError:
            continue
        old = cache.get(rel)
        if isinstance(old, list) and len(old) == 3 and old[:2] == [st.st_size, st.st_mtime_ns]:
            now[rel] = old
        else:
            try:
                now[rel] = [st.st_size, st.st_mtime_ns, file_digest(full)]
            except OSError:
                continue
    tmp = CACHE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(now, f)
    os.replace(tmp, CACHE)
    return now


def key_read(item):
    return subprocess.run(["security", "find-generic-password", "-a", "anthony", "-s", item, "-w"],
                          capture_output=True, text=True, check=True).stdout.strip()


def key_new(item):
    """One key for every weekly archive, so a saved copy of it never goes stale."""
    try:
        return key_read(item)
    except subprocess.CalledProcessError:
        pass
    key = secrets.token_hex(32)
    cmd = 'add-generic-password -a anthony -s %s -l "Claude session log archive" -w %s\n' % (item, key)
    subprocess.run(["security", "-i"], input=cmd, text=True, capture_output=True)
    if key_read(item) != key:
        raise Stop("the key did not save in the Keychain")
    return key


def mount(image, key, point):
    subprocess.run(["hdiutil", "attach", "-quiet", "-stdinpass", "-readonly", "-nobrowse", "-mountpoint", point, image],
                   input=key + "\0", text=True, check=True)


def unmount(point):
    subprocess.run(["hdiutil", "detach", "-quiet", point], check=True)


def jxa(script, path):
    r = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", script, path], capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"ok": False, "error": (r.stderr or "no answer")[:200]}


# osascript is used because a home-built evict program worked from a terminal but failed
# under launchd (tested 2026-11-04). The church backup job uses this same call every night.
EVICT_JS = """
ObjC.import("Foundation");
function run(argv) {
  const e = Ref();
  const ok = $.NSFileManager.defaultManager.evictUbiquitousItemAtURLError($.NSURL.fileURLWithPath(argv[0]), e);
  return JSON.stringify({ok: ok === true, error: ok === true || !e[0] ? "" : ObjC.unwrap(e[0].localizedDescription)});
}"""

UPLOADED_JS = """
ObjC.import("Foundation");
function run(argv) {
  const v = Ref(); const e = Ref();
  const ok = $.NSURL.fileURLWithPath(argv[0]).getResourceValueForKeyError(v, $.NSURLUbiquitousItemIsUploadedKey, e);
  return JSON.stringify({ok: ok && ObjC.deepUnwrap(v[0]) === true});
}"""


def wait_uploaded(path, minutes):
    """Drive's own upload flag. The item id alone is not reliable (church backup finding, 2026-10-02)."""
    end = time.time() + minutes * 60
    while time.time() < end:
        if jxa(UPLOADED_JS, path).get("ok"):
            return True
        time.sleep(15)
    return False


def evict(path, minutes=20):
    end = time.time() + minutes * 60
    last = ""
    while time.time() < end:
        last = jxa(EVICT_JS, path).get("error") or last
        time.sleep(5)
        if os.stat(path).st_blocks == 0:
            return True
        time.sleep(25)
    say("could not remove local copy: " + last)
    return False


def write_checksums(name, size, digest_md5, digest_sha, count):
    """Puts checksums beside the image in Drive. No key, no file names."""
    path = os.path.join(DRIVE, name.rsplit(".", 1)[0] + " checksums.txt")
    with open(path, "w") as f:
        f.write("%s\nbytes %d\nmd5 %s\nsha256 %s\nfiles %d\n" % (name, size, digest_md5, digest_sha, count))
    if wait_uploaded(path, 15):
        evict(path, 5)
    return path


def send_to_drive(image, name, digest_md5, digest_sha, count):
    """Moves the image into Drive, proves the cloud copy by download, leaves no local copy."""
    size = os.path.getsize(image)
    target = os.path.join(DRIVE, name)
    if os.path.exists(target):
        raise Stop("an archive with this name is already in Drive")
    shutil.move(image, target)
    if not wait_uploaded(target, 180):
        raise Stop("the upload did not finish in 3 hours; nothing was moved to the Trash")
    if not evict(target):
        raise Stop("could not remove the local copy to test the upload")
    back = file_digest(target, "md5")
    if back != digest_md5:
        raise Stop("the copy downloaded from Drive does not match; nothing was moved to the Trash")
    if not evict(target):
        raise Stop("the archive is verified but a local copy is still on the Mac")
    write_checksums(name, size, digest_md5, digest_sha, count)
    say("Drive copy confirmed by download: %s, %.2f GB, %d files" % (name, size / 2**30, count))


def archive_new(current):
    seen = load_manifest()
    fresh = [r for r, v in current.items() if v[2] not in seen.get(r, ())]
    if not fresh:
        say("no new or changed logs to archive")
        return 0
    stamp = time.strftime("%Y-%m-%d-%H%M")
    name = "Claude Session Logs %s.dmg" % stamp
    item = KEY_ITEM
    work = os.path.join(STATE, "work-" + stamp)
    os.makedirs(work, mode=0o700)
    stage, point = work + "/logs", work + "/open"
    os.makedirs(point)
    try:
        rows = {}
        for rel in fresh:
            dst = os.path.join(stage, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            src = os.path.join(LOGROOT, rel)
            subprocess.run(["/bin/cp", "-c", "-p", src, dst], check=True)
            rows[rel] = file_digest(dst)
        key = key_new(item)
        image = work + "/" + name
        subprocess.run(["hdiutil", "create", "-quiet", "-encryption", "AES-256", "-stdinpass", "-format", "ULFO",
                        "-volname", "Claude Session Logs", "-srcfolder", stage, image],
                       input=key + "\0", text=True, check=True)
        mount(image, key_read(item), point)
        try:
            bad = sum(1 for rel, digest in rows.items() if not os.path.exists(os.path.join(point, rel))
                      or file_digest(os.path.join(point, rel)) != digest)
        finally:
            unmount(point)
        if bad:
            raise Stop("%d files did not match inside the new archive" % bad)
        say("archive built and opened with the Keychain key: %d files, all match" % len(rows))
        digest_md5, digest_sha = file_digest(image, "md5"), file_digest(image)
        send_to_drive(image, name, digest_md5, digest_sha, len(rows))
        with open(MANIFEST, "a") as f:
            for rel, digest in rows.items():
                f.write("%s\t%s\t%s\n" % (rel, digest, name))
        return len(rows)
    finally:
        if not os.path.ismount(point):
            shutil.rmtree(work, ignore_errors=True)


def raise_walk_error(error):
    raise error


def protected_sessions():
    """Sessions whose logs must stay: running, used in the last 7 days, or from a scheduled task."""
    keep, scheduled = set(), 0
    cmds = subprocess.run(["ps", "-axww", "-o", "command="], capture_output=True, text=True, check=True).stdout
    keep.update(UUID.findall(cmds))
    cutoff = (time.time() - IDLE_DAYS * 86400) * 1000
    try:
        os.stat(APPDATA)
    except FileNotFoundError:
        # CLI-only installs have no desktop session metadata.
        return keep, scheduled
    for d, _, files in os.walk(APPDATA, onerror=raise_walk_error):
        for name in files:
            if not (name.startswith("local_") and name.endswith(".json")):
                continue
            try:
                with open(os.path.join(d, name), encoding="utf-8") as handle:
                    rec = json.load(handle)
            except FileNotFoundError:
                continue
            cli = rec.get("cliSessionId")
            if not cli:
                continue
            active = rec.get("lastActivityAt") or 0
            if rec.get("scheduledTaskId") or rec.get("scheduledRunContinued"):
                keep.add(cli)
                scheduled += 1
            elif isinstance(active, (int, float)) and active > cutoff:
                keep.add(cli)
    return keep, scheduled


def units():
    """One session is its log file plus its folder of the same name."""
    for project in sorted(os.listdir(LOGROOT)):
        base = os.path.join(LOGROOT, project)
        if os.path.islink(base) or not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if name.endswith(".jsonl"):
                sid = name[:-6]
                parts = [project + "/" + name]
                if os.path.isdir(os.path.join(base, sid)):
                    parts.append(project + "/" + sid)
                yield sid, parts


def unit_files(parts, root):
    """Return every file in a unit, or None if it contains unarchived content."""
    files = []
    for part in parts:
        full = os.path.join(root, part)
        if os.path.islink(full):
            return None
        if not os.path.isdir(full):
            files.append(part)
            continue
        for directory, children, names in os.walk(full, onerror=raise_walk_error):
            if any(name == "memory" or os.path.islink(os.path.join(directory, name))
                   for name in children):
                return None
            files.extend(os.path.relpath(os.path.join(directory, name), root) for name in names)
    if any(not is_log(rel) or not stat.S_ISREG(os.lstat(os.path.join(root, rel)).st_mode)
           for rel in files):
        return None
    return files


def move_verified(current, dry=False):
    seen = load_manifest()
    keep, scheduled = protected_sessions()
    cutoff = time.time() - IDLE_DAYS * 86400
    bin_root = None
    moved = moved_bytes = 0
    stayed = {"running or scheduled or used in 7 days": 0, "changed in 7 days": 0, "not in a verified archive": 0}
    for sid, parts in units():
        if sid in keep:
            stayed["running or scheduled or used in 7 days"] += 1
            continue
        try:
            files = unit_files(parts, LOGROOT)
        except FileNotFoundError:
            files = None
        if not files:
            stayed["not in a verified archive"] += 1
            continue
        newest = 0
        verified = True
        size = 0
        for rel in files:
            full = os.path.join(LOGROOT, rel)
            try:
                st = os.lstat(full)
                state = current.get(rel)
                newest = max(newest, st.st_mtime)
                size += st.st_size
                if (not stat.S_ISREG(st.st_mode) or not state
                        or state[:2] != [st.st_size, st.st_mtime_ns]
                        or state[2] not in seen.get(rel, ())):
                    verified = False
                    break
                # Cache metadata is useful when scanning. Recheck the actual data before moving it.
                if file_digest(full) != state[2]:
                    verified = False
                    break
            except FileNotFoundError:
                verified = False
                break
        if newest > cutoff:
            stayed["changed in 7 days"] += 1
            continue
        if not verified:
            stayed["not in a verified archive"] += 1
            continue
        if dry:
            moved += 1
            moved_bytes += size
            continue
        if bin_root is None:
            stamp = time.strftime("%Y-%m-%d-%H%M")
            bin_root = os.path.join(TRASH, f"session-logs-{stamp}-{secrets.token_hex(4)}")
        moved_parts = []
        try:
            for part in parts:
                src = os.path.join(LOGROOT, part)
                dst = os.path.join(bin_root, part)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                # Record where the file will go before moving it.
                with open(MOVELOG, "a", encoding="utf-8") as handle:
                    handle.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')}\t{sid}\t{src}\t{dst}\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.rename(src, dst)
                moved_parts.append((src, dst))
            expected = set(files)
            relocated = unit_files(parts, bin_root)
            if relocated is None or set(relocated) != expected:
                raise Stop(f"session {sid} file list changed during the move")
            for rel in files:
                destination = os.path.join(bin_root, rel)
                size_before, mtime_before, digest = current[rel]
                after = os.lstat(destination)
                if ((after.st_size, after.st_mtime_ns) != (size_before, mtime_before)
                        or file_digest(destination) != digest):
                    raise Stop(f"session {sid} contents changed during the move")
            active, _ = protected_sessions()
            if sid in active or any(os.path.lexists(src) for src, _ in moved_parts):
                raise Stop(f"session {sid} became active during the move")
            relocated = unit_files(parts, bin_root)
            if relocated is None or set(relocated) != expected:
                raise Stop(f"session {sid} file list changed during verification")
        except Exception as error:
            if any(os.path.lexists(src) for src, _ in moved_parts):
                raise Stop(f"{error}; preserved the source and Trash copies under {bin_root}") from error
            for src, dst in reversed(moved_parts):
                if not os.path.lexists(src):
                    os.rename(dst, src)
            raise
        moved += 1
        moved_bytes += size
    say("%s %d sessions, %.2f GB; stayed: %s; scheduled-task sessions on record: %d" % (
        "would move" if dry else "moved to Trash", moved, moved_bytes / 2**30,
        ", ".join("%s %d" % kv for kv in stayed.items()), scheduled))
    return moved, moved_bytes, stayed


def index_first(image, item):
    """Registers an archive made before this job existed."""
    work = os.path.join(STATE, "index-" + time.strftime("%H%M%S"))
    os.makedirs(work, mode=0o700)
    count = 0
    mount(image, key_read(item), work)
    try:
        with open(MANIFEST, "a") as f:
            for rel, full in walk_logs(work):
                f.write("%s\t%s\t%s\n" % (rel, file_digest(full), os.path.basename(image)))
                count += 1
    finally:
        unmount(work)
        shutil.rmtree(work, ignore_errors=True)
    say("indexed %d files from %s" % (count, os.path.basename(image)))


def restore(sid):
    """Puts one session's log back from the Trash so its chat opens again."""
    back = 0
    try:
        with open(MOVELOG, encoding="utf-8") as handle:
            rows = handle.read().splitlines()
    except FileNotFoundError:
        rows = []
    for row in reversed(rows):
        fields = row.split("\t")
        if len(fields) != 4:
            continue  # An interrupted journal append did not precede a move.
        _, rid, src, dst = fields
        if rid == sid and os.path.exists(dst) and not os.path.lexists(src):
            os.makedirs(os.path.dirname(src), exist_ok=True)
            os.rename(dst, src)
            back += 1
    print("put back %d items" % back if back else "not in the Trash; download the archive from Drive to get it back")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command")
    for command in ("run", "archive", "dry-run"):
        commands.add_parser(command)
    commands.add_parser("restore").add_argument("session_id")
    index = commands.add_parser("index-first")
    index.add_argument("image")
    index.add_argument("keychain_item")
    args = parser.parse_args()

    os.makedirs(STATE, mode=0o700, exist_ok=True)
    try:
        with open(os.path.join(STATE, "run.lock"), "a", encoding="utf-8") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Stop("another session log archive command is in progress") from None
            return run_command(args)
    except Exception as err:
        msg = str(err).replace(HOME, "~")[:200]
        say("FAILED: " + msg)
        if args.command in (None, "run"):
            heartbeat(False, msg)
        return 1


def done_this_week():
    """True when a full run has succeeded since Sunday began, so a restart does not repeat it."""
    now = time.localtime()
    sunday = time.mktime((now.tm_year, now.tm_mon, now.tm_mday - (now.tm_wday + 1) % 7, 0, 0, 0, 0, 0, -1))
    return os.path.exists(LAST_OK) and os.path.getmtime(LAST_OK) >= sunday


def run_command(args):
    os.nice(19)
    if args.command == "index-first":
        index_first(args.image, args.keychain_item)
    elif args.command == "restore":
        restore(args.session_id)
    elif args.command == "dry-run":
        move_verified(scan(), dry=True)
    elif args.command == "archive":
        archive_new(scan())
    elif done_this_week():
        say("already done this week")
    else:
        for _ in range(24):
            if os.getloadavg()[0] < LOAD_LIMIT:
                break
            time.sleep(300)
        else:
            raise Stop("the Mac stayed too busy for 2 hours")
        added = archive_new(scan())
        moved, size, _ = move_verified(scan())
        heartbeat(True, f"archived {added} files, moved {moved} sessions ({size / 2**30:.1f} GB) to Trash")
        with open(LAST_OK, "w"):
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
