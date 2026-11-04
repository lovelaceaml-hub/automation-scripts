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
import hashlib, json, os, re, secrets, shutil, subprocess, sys, time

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


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def walk_logs(root=LOGROOT):
    for d, _, files in os.walk(root):
        for name in files:
            full = os.path.join(d, name)
            rel = os.path.relpath(full, root)
            if is_log(rel) and not os.path.islink(full):
                yield rel, full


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
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    now = {}
    for rel, full in walk_logs():
        try:
            st = os.stat(full)
        except OSError:
            continue
        old = cache.get(rel)
        if old and old[0] == st.st_size and old[1] == st.st_mtime_ns:
            now[rel] = old
        else:
            try:
                now[rel] = [st.st_size, st.st_mtime_ns, sha(full)]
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
    subprocess.run(["hdiutil", "detach", "-quiet", point], check=False)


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
    back = md5(target)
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
            if subprocess.run(["/bin/cp", "-c", "-p", src, dst], capture_output=True).returncode == 0:
                rows[rel] = sha(dst)
        key = key_new(item)
        image = work + "/" + name
        subprocess.run(["hdiutil", "create", "-quiet", "-encryption", "AES-256", "-stdinpass", "-format", "ULFO",
                        "-volname", "Claude Session Logs", "-srcfolder", stage, image],
                       input=key + "\0", text=True, check=True)
        mount(image, key_read(item), point)
        try:
            bad = sum(1 for rel, digest in rows.items() if not os.path.exists(os.path.join(point, rel))
                      or sha(os.path.join(point, rel)) != digest)
        finally:
            unmount(point)
        if bad:
            raise Stop("%d files did not match inside the new archive" % bad)
        say("archive built and opened with the Keychain key: %d files, all match" % len(rows))
        digest_md5, digest_sha = md5(image), sha(image)
        send_to_drive(image, name, digest_md5, digest_sha, len(rows))
        with open(MANIFEST, "a") as f:
            for rel, digest in rows.items():
                f.write("%s\t%s\t%s\n" % (rel, digest, name))
        return len(rows)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def protected_sessions():
    """Sessions whose logs must stay: running, used in the last 7 days, or from a scheduled task."""
    keep, scheduled = set(), 0
    cmds = subprocess.run(["ps", "-axww", "-o", "command="], capture_output=True, text=True).stdout
    keep.update(UUID.findall(cmds))
    cutoff = (time.time() - IDLE_DAYS * 86400) * 1000
    for d, _, files in os.walk(APPDATA):
        for name in files:
            if not (name.startswith("local_") and name.endswith(".json")):
                continue
            try:
                rec = json.load(open(os.path.join(d, name)))
            except (OSError, ValueError):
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
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if name.endswith(".jsonl"):
                sid = name[:-6]
                parts = [project + "/" + name]
                if os.path.isdir(os.path.join(base, sid)):
                    parts.append(project + "/" + sid)
                yield sid, parts


def unit_files(parts):
    out = []
    for part in parts:
        full = os.path.join(LOGROOT, part)
        if os.path.isdir(full):
            for d, _, files in os.walk(full):
                for name in files:
                    out.append(os.path.relpath(os.path.join(d, name), LOGROOT))
        else:
            out.append(part)
    return out


def move_verified(current, dry=False):
    seen = load_manifest()
    keep, scheduled = protected_sessions()
    cutoff = time.time() - IDLE_DAYS * 86400
    bin_root = os.path.join(TRASH, "session-logs-" + time.strftime("%Y-%m-%d-%H%M"))
    moved = moved_bytes = 0
    stayed = {"running or scheduled or used in 7 days": 0, "changed in 7 days": 0, "not in a verified archive": 0}
    for sid, parts in units():
        if sid in keep:
            stayed["running or scheduled or used in 7 days"] += 1
            continue
        files = [f for f in unit_files(parts) if is_log(f)]
        newest = 0
        verified = True
        size = 0
        for rel in files:
            full = os.path.join(LOGROOT, rel)
            st = os.stat(full)
            newest = max(newest, st.st_mtime)
            size += st.st_size
            state = current.get(rel)
            if not state or state[0] != st.st_size or state[1] != st.st_mtime_ns or state[2] not in seen.get(rel, ()):
                verified = False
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
        for part in parts:
            src = os.path.join(LOGROOT, part)
            dst = os.path.join(bin_root, part)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.rename(src, dst)
            with open(MOVELOG, "a") as f:
                f.write("%s\t%s\t%s\t%s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), sid, src, dst))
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
                f.write("%s\t%s\t%s\n" % (rel, sha(full), os.path.basename(image)))
                count += 1
    finally:
        unmount(work)
        shutil.rmtree(work, ignore_errors=True)
    say("indexed %d files from %s" % (count, os.path.basename(image)))


def restore(sid):
    """Puts one session's log back from the Trash so its chat opens again."""
    back = 0
    rows = open(MOVELOG).read().splitlines() if os.path.exists(MOVELOG) else []
    for row in rows:
        _, rid, src, dst = row.split("\t")
        if rid == sid and os.path.exists(dst) and not os.path.exists(src):
            os.makedirs(os.path.dirname(src), exist_ok=True)
            os.rename(dst, src)
            back += 1
    print("put back %d items" % back if back else "not in the Trash; download the archive from Drive to get it back")


def main():
    os.makedirs(STATE, mode=0o700, exist_ok=True)
    os.nice(19)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "index-first":
        return index_first(sys.argv[2], sys.argv[3])
    if cmd == "restore":
        return restore(sys.argv[2])
    if cmd == "dry-run":
        return move_verified(scan(), dry=True)
    if cmd == "archive":
        return archive_new(scan())
    if cmd != "run":
        sys.exit(__doc__)
    try:
        for _ in range(24):
            if os.getloadavg()[0] < LOAD_LIMIT:
                break
            time.sleep(300)
        else:
            raise Stop("the Mac stayed too busy for 2 hours")
        added = archive_new(scan())
        moved, size, _ = move_verified(scan())
        heartbeat(True, "archived %d files, moved %d sessions (%.1f GB) to Trash" % (added, moved, size / 2**30))
    except Exception as err:  # Any failure leaves the logs in place and shows up in Watchman.
        msg = str(err).replace(HOME, "~")[:200]
        say("FAILED: " + msg)
        heartbeat(False, msg)
        sys.exit(1)


if __name__ == "__main__":
    main()
