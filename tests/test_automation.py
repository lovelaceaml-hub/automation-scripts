import argparse
import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

import zoom_participant_reports as zoom

REPO = Path(__file__).resolve().parents[1]


def load_script(path):
    spec = importlib.util.spec_from_file_location(Path(path).stem, REPO / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


archive = load_script("session-log-archive/archive_logs.py")
sabbath = load_script("wmc-academy/sabbath_weekly.py")


class ZoomTests(unittest.TestCase):
    def test_prayer_duplicates_use_utc_filename_day(self):
        meeting = {"topic": "Prayer Gathering", "start_time": "2026-09-02T02:00:00Z"}
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "old name - 2026-09-01.csv").touch()
            self.assertFalse(zoom.csv_exists_for_meeting(meeting, folder))
            (folder / "old name - 2026-09-02.csv").touch()
            self.assertTrue(zoom.csv_exists_for_meeting(meeting, folder))

    def test_broken_row_does_not_publish_a_partial_csv(self):
        meeting = {"topic": "Prayer Gathering", "start_time": "2026-09-02T14:00:00Z"}
        rows = [{"name": "Participant"}, {"name": "Invalid row", "join_time": "broken"}]
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            with self.assertRaises(ValueError):
                zoom.save_participants_csv(meeting, rows, folder)
            self.assertEqual(list(folder.iterdir()), [])

    def test_pull_continues_after_an_http_failure_and_reports_partial_progress(self):
        meetings = [
            {"uuid": "invalid-start", "start_time": 123},
            {"uuid": "unavailable", "start_time": "2026-09-02T14:00:00Z"},
            {"uuid": "available", "start_time": "2026-09-02T15:00:00Z"},
        ]
        rows = [{"name": name} for name in ("One", "Two", "Three")]
        with (
            patch("sys.argv", ["report", "--date", "2026-09-02"]),
            patch.object(zoom, "get_secret", return_value="fake"),
            patch.object(zoom, "ensure_output_dir"),
            patch.object(zoom, "get_access_token", return_value="fake"),
            patch.object(zoom, "get_users", return_value=[{"id": "fake"}]),
            patch.object(zoom, "get_meetings_for_user", return_value=meetings),
            patch.object(zoom, "csv_exists_for_meeting", return_value=False),
            patch.object(zoom, "get_participants", side_effect=[requests.HTTPError("403"), rows]),
            patch.object(zoom, "save_participants_csv", return_value=Path("report.csv")) as save,
        ):
            with self.assertRaisesRegex(RuntimeError, r"Incomplete run.*1 meetings with invalid start times.*1 files saved"):
                zoom.main()
        self.assertEqual(save.call_args.args[:2], (meetings[2], rows))


class ArchiveTests(unittest.TestCase):
    def test_archive_move_requires_every_file_and_rechecks_the_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / "project/chat.jsonl"
            memory = root / "project/chat/memory"
            memory.mkdir(parents=True)
            log.write_text("original", encoding="utf-8")
            os.utime(log, (1, 1))
            relative = "project/chat.jsonl"
            stamp = log.stat()
            digest = archive.file_digest(log)
            manifest = {relative: {digest}}
            scan = {relative: [stamp.st_size, stamp.st_mtime_ns, digest]}
            with (
                patch.object(archive, "LOGROOT", directory),
                patch.object(archive, "load_manifest", return_value=manifest),
                patch.object(archive, "protected_sessions", return_value=(set(), 0)),
                patch.object(archive, "say"),
            ):
                self.assertEqual(archive.move_verified(scan, dry=True)[0], 0)
                memory.rmdir()
                self.assertEqual(archive.move_verified(scan, dry=True)[0], 1)
                log.write_text("modified", encoding="utf-8")
                os.utime(log, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                self.assertEqual(archive.move_verified(scan, dry=True)[0], 0)


    def test_archive_preserves_files_when_a_move_fails_or_the_session_changes(self):
        for failure in ("rename", "new file", "source recreated"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                logs = root / "logs"
                trash = root / "Trash"
                main_log = logs / "project/chat.jsonl"
                companion = logs / "project/chat"
                extra_log = companion / "extra.jsonl"
                added_log = companion / "late.jsonl"
                companion.mkdir(parents=True)
                scan = {}
                manifest = {}
                for log in (main_log, extra_log):
                    log.write_text("verified", encoding="utf-8")
                    os.utime(log, (1, 1))
                    stamp = log.stat()
                    relative = str(log.relative_to(logs))
                    digest = archive.file_digest(log)
                    scan[relative] = [stamp.st_size, stamp.st_mtime_ns, digest]
                    manifest[relative] = {digest}

                rename = os.rename

                def rename_with_race(source, destination):
                    if Path(source) == companion:
                        if failure == "rename":
                            raise PermissionError("companion could not be moved")
                        added_log.write_text("unarchived", encoding="utf-8")
                    rename(source, destination)
                    if Path(source) == main_log and failure == "source recreated":
                        main_log.write_text("recreated", encoding="utf-8")

                with (
                    patch.object(archive, "LOGROOT", str(logs)),
                    patch.object(archive, "TRASH", str(trash)),
                    patch.object(archive, "MOVELOG", str(root / "move-log.tsv")),
                    patch.object(archive, "load_manifest", return_value=manifest),
                    patch.object(archive, "protected_sessions", return_value=(set(), 0)),
                    patch.object(archive.os, "rename", side_effect=rename_with_race),
                    self.assertRaises((PermissionError, archive.Stop)),
                ):
                    archive.move_verified(scan)
                if failure == "source recreated":
                    self.assertEqual(main_log.read_text(encoding="utf-8"), "recreated")
                    self.assertEqual(next(trash.rglob("chat.jsonl")).read_text(encoding="utf-8"), "verified")
                    self.assertTrue(next(trash.rglob("late.jsonl")).is_file())
                else:
                    self.assertTrue(main_log.is_file())
                    self.assertTrue(extra_log.is_file())
                    if failure == "new file":
                        self.assertEqual(added_log.read_text(encoding="utf-8"), "unarchived")

    def test_archive_catches_up_once_and_then_waits_for_the_next_sunday(self):
        args = argparse.Namespace(command="run")
        # (last success, this start, should it run) in local time
        cases = (
            (None, (2026, 12, 16, 9), True),                    # never ran
            ((2026, 12, 6, 2), (2026, 12, 16, 9), True),        # missed December 13
            ((2026, 12, 13, 3), (2026, 12, 16, 9), False),      # a restart midweek
            ((2026, 12, 16, 9), (2026, 12, 20, 2), True),       # caught up, then Sunday as usual
            ((2026, 12, 13, 3), (2026, 12, 19, 23), False),     # Saturday night
        )
        for last, now, expected in cases:
            with self.subTest(last=last, now=now), tempfile.TemporaryDirectory() as directory:
                stamp = os.path.join(directory, "last-success")
                clock = time.mktime((*now, 30, 0, 0, 0, -1))
                if last:
                    Path(stamp).touch()
                    os.utime(stamp, (time.mktime((*last, 30, 0, 0, 0, -1)),) * 2)
                with (
                    patch.object(archive, "LAST_OK", stamp),
                    patch.object(archive, "RUNLOG", os.path.join(directory, "run-log.txt")),
                    patch.object(archive, "HEARTBEAT", os.path.join(directory, "heartbeats.jsonl")),
                    patch.object(archive.os, "nice"),
                    patch.object(archive.os, "getloadavg", return_value=(1, 1, 1)),
                    patch.object(archive.time, "localtime", side_effect=lambda *a, real=time.localtime: real(*(a or (clock,)))),
                    patch.object(archive, "scan", return_value={}),
                    patch.object(archive, "archive_new", return_value=0) as archived,
                    patch.object(archive, "move_verified", return_value=(0, 0, {})),
                ):
                    self.assertEqual(archive.run_command(args), 0)
                self.assertEqual(archived.called, expected)
                self.assertEqual(os.path.exists(os.path.join(directory, "heartbeats.jsonl")), expected)

    def test_a_failed_archive_is_tried_again(self):
        with tempfile.TemporaryDirectory() as directory:
            stamp = os.path.join(directory, "last-success")
            with (
                patch.object(archive, "LAST_OK", stamp),
                patch.object(archive.os, "nice"),
                patch.object(archive.os, "getloadavg", return_value=(1, 1, 1)),
                patch.object(archive, "scan", return_value={}),
                patch.object(archive, "archive_new", side_effect=archive.Stop("no upload")),
                self.assertRaises(archive.Stop),
            ):
                archive.run_command(argparse.Namespace(command="run"))
            self.assertFalse(os.path.exists(stamp))


class SabbathTests(unittest.TestCase):
    def test_missing_explanations_does_not_record_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "Drive"
            state_dir = root / "state"
            target.mkdir()
            with (
                patch.object(sabbath, "TARGET_DIR", str(target)),
                patch.object(sabbath, "STATE_DIR", str(state_dir)),
                patch.object(sabbath, "load_state", return_value={}),
                patch.object(sabbath, "read_signin", return_value="fake"),
                patch.object(sabbath, "get", return_value=b'[{"id": 1, "assets": []}]'),
                patch.object(sabbath, "save_state") as save,
                patch.object(sabbath.subprocess, "run") as copy,
            ):
                with self.assertRaisesRegex(sabbath.Stop, "no downloadable"):
                    sabbath.run(force=True)
            self.assertEqual(list(target.iterdir()), [])
            self.assertFalse(state_dir.exists())
        save.assert_not_called()
        copy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
