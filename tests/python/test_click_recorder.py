"""Verify window boundaries, click labels and SQLite import with no live mouse input."""

import ctypes
import json
import os
import queue
import runpy
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from rs3_reader.mouse_motion import capture
from rs3_reader.mouse_motion.clicks import ClickFile, Event
from rs3_reader.mouse_motion.train import read_session

BOUNDS = (-1920, 40, 1920, 1080)


def _packet(ms, x, kind="move", button="", *, bounds=BOUNDS, wheel=0):
    return bounds, Event(ms * 1_000_000, ms, kind, button, x, 210, wheel)


class StandaloneTests(unittest.TestCase):
    def test_isolated_export_can_write_and_read_a_compatible_session(self):
        exporter = Path(__file__).resolve().parents[2] / "tools" / "export_click_recorder.py"
        script = runpy.run_path(str(exporter))["build_script"]()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Click Recorder.pyw"
            path.write_text(script, encoding="utf-8")
            check = """
import runpy
from pathlib import Path
app = runpy.run_path("Click Recorder.pyw")
assert app["CLICK_ROOT"] == Path.home() / "Click Recordings"
file = app["ClickFile"](Path.cwd(), "test.exe", "Mixed")
events = []
for index, x in enumerate([20, 24, 32, 35, 35, 35]):
    kind = ["move", "move", "move", "move", "down", "up"][index]
    button = "" if kind == "move" else "left"
    sample = app["Event"](index * 8000000, index * 8, kind, button, x, 30)
    events.append(((0, 0, 800, 600), sample))
file.write(events)
assert len(app["read_session"](file.close())) == 1
"""
            subprocess.run([sys.executable, "-I", "-S", "-c", check], cwd=directory, check=True)
            session = next(Path(directory).rglob("recording.sqlite3"))
            self.assertEqual(read_session(session)[0][-1][1:], (35, 30))


class ClickFileTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.file = ClickFile(self.folder, "test.exe", "Mixed")
        self.addCleanup(self.file.db.close)

    def test_motion_click_release_and_stationary_repeat(self):
        self.file.write([_packet(0, -150), _packet(8, -146), _packet(16, -136)])
        self.file.write(
            [
                _packet(24, -120),
                _packet(32, -110),
                _packet(112, -108),
                _packet(113, -108),
                _packet(170, -108, "down", "right"),
            ]
        )
        self.file.write(
            [
                _packet(210, -107),
                _packet(235, -107, "up", "right"),
                _packet(290, -107, "down", "right"),
                _packet(350, -107, "up", "right"),
            ]
        )
        path = self.file.close()
        self.assertEqual(path.name, "recording.sqlite3")
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            rows = db.execute(
                "SELECT button, click_x, client_x, client_y, release_x, hold_ns, dwell_ns, "
                "start_sequence, last_move_sequence FROM clicks ORDER BY down_sequence"
            ).fetchall()
            self.assertEqual(rows[0], ("right", -108, 1812, 170, -107, 65000000, 58000000, 1, 6))
            self.assertEqual(rows[1][-3:], (None, None, None))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 12)
            info = json.loads(db.execute("SELECT json FROM session_metadata").fetchone()[0])
            self.assertEqual(info["counts"]["click"], 2)
            self.assertEqual(info["counts"]["approaches"], 1)
            self.assertEqual(info["application"], "test.exe")
        paths = read_session(path)
        self.assertEqual(len(paths), 1)
        self.assertEqual([point.ms for point in paths[0]], [0, 8, 16, 24, 32, 112])
        self.assertEqual(paths[0][-1][1:], (-108, 210))

    def test_drag_return_combined_scroll_and_interrupted_press(self):
        self.file.write(
            [
                _packet(0, -90),
                _packet(8, -88),
                _packet(16, -88, "down", "left"),
                _packet(20, -40),
                _packet(22, -88, "up", "left"),
                _packet(30, -87, "down", "right"),
                _packet(40, -87, "down", "left"),
                _packet(50, -87, "up", "right"),
                _packet(60, -87, "up", "left"),
                _packet(70, -75),
                _packet(80, -75, "wheel", wheel=-120),
                _packet(90, -75, "down", "middle"),
                _packet(96, -75, "up", "middle"),
                _packet(102, -75, "down", "left"),
                None,
                _packet(110, -75, "up", "left"),
                _packet(120, -75, "down", "x1"),
            ]
        )
        path = self.file.close()
        with closing(sqlite3.connect(path)) as db:
            kinds = [row[0] for row in db.execute("SELECT kind FROM clicks ORDER BY down_sequence")]
            self.assertEqual(
                kinds, ["drag", "combined", "combined", "click", "interrupted", "interrupted"]
            )
            self.assertEqual(db.execute("SELECT SUM(wheel) FROM events").fetchone()[0], -120)
        self.assertEqual(path.name, "events.sqlite3")
        self.assertEqual(read_session(path), [])

    def test_scope_and_idle_gaps_do_not_join_approaches(self):
        moved = (-1919, 40, 1920, 1080)
        self.file.write(
            [
                _packet(0, -400),
                _packet(8, -395),
                _packet(15, -390, "down", "left", bounds=moved),
                _packet(50, -390, "up", "left", bounds=moved),
                None,
                _packet(80, -100),
                _packet(88, -90),
                _packet(350, -81),
                _packet(358, -78),
                _packet(410, -78, "down", "left"),
                _packet(470, -78, "up", "left"),
                _packet(480, -75),
                _packet(488, -69),
                _packet(1900, -69, "down", "left"),
                _packet(1980, -69, "up", "left"),
            ]
        )
        rows = self.file.db.execute(
            "SELECT segment,start_sequence FROM clicks ORDER BY down_sequence"
        ).fetchall()
        self.assertEqual(rows, [(2, None), (3, 6), (3, None)])
        path = self.file.close()
        self.assertEqual([point.x for point in read_session(path)[0]], [-90, -81, -78])

    def test_failure_leaves_committed_rows_private_and_untrainable(self):
        self.file.write([_packet(20, -377)])
        with closing(sqlite3.connect(self.file.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
        path = self.file.close("queue full")
        self.assertEqual(path.name, "partial.sqlite3")
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            read_session(path)
        self.assertFalse(list(self.folder.rglob("recording.sqlite3")))


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.target = capture.Target(1, 2, "test.exe")
        self.worker = capture.Capture(self.target, 0)
        self.worker.desktop = Mock()
        self.worker.desktop.pressed.return_value = 0
        self.worker.desktop.bounds_at.return_value = BOUNDS
        self.mouse = capture._Mouse(capture.win.POINT(-120, 200), 0, 0, 500, 0)

    def test_injected_and_outside_samples_create_breaks_without_coordinates(self):
        worker = self.worker
        worker._sample(0x0200, self.mouse, 100)
        self.mouse.flags = 1
        worker._sample(0x0201, self.mouse, 200)
        self.mouse.flags = 0
        worker._sample(0x0200, self.mouse, 300)
        worker.desktop.bounds_at.return_value = None
        worker._sample(0x0201, self.mouse, 400)
        worker.paused = True
        worker.desktop.bounds_at.return_value = BOUNDS
        worker._sample(0x0200, self.mouse, 500)
        packets = [worker.pending.get_nowait() for _ in range(4)]
        self.assertTrue(worker.pending.empty())
        self.assertEqual(
            [packet and packet[1].elapsed_ns for packet in packets], [100, None, 300, None]
        )

    def test_callback_forwards_even_on_overflow(self):
        worker = self.worker
        worker.forward = Mock(return_value=4)
        worker.pending = queue.Queue(maxsize=1)
        pointer = ctypes.addressof(self.mouse)
        self.mouse.data = 0xFF880000
        self.assertEqual(worker._callback(0, 0x020A, pointer), 4)
        self.assertEqual(worker._callback(0, 0x0200, pointer), 4)
        self.assertEqual(worker.pending.get_nowait()[1].wheel, -120)
        self.assertTrue(worker.error)
        self.assertTrue(worker.stop_requested.is_set())
        self.assertEqual(worker.forward.call_count, 2)

    def test_auto_selection_never_follows_a_second_application(self):
        worker = self.worker
        worker.target = None
        desktop = worker.desktop
        desktop.current.return_value = self.target
        desktop.foreground.return_value = 1
        worker._poll()
        self.assertIsNone(worker.target)
        desktop.foreground.return_value = 5
        desktop.current.return_value = capture.Target(5, 6, "rs2client.exe")
        desktop.pid.return_value = 6
        desktop.cursor.return_value = False
        worker.install = Mock(return_value=7)
        worker.unhook = Mock()
        worker.callback = worker.module = None
        worker._poll()
        self.assertEqual(worker.target.window, 5)
        desktop.foreground.return_value = 1
        worker._poll()
        worker.unhook.assert_called_once_with(7)
        self.assertEqual(worker.target.window, 5)
        desktop.pid.return_value = os.getpid() + 100
        worker._poll()
        self.assertTrue(worker.stop_requested.is_set())

    def test_foreground_check_rejects_overlay_pid_change_and_nonclient_area(self):
        desktop = capture.Desktop.__new__(capture.Desktop)
        desktop.foreground = Mock(return_value=1)
        desktop.pid = Mock(return_value=2)
        desktop.window_at = Mock(return_value=3)
        desktop.ancestor = Mock(return_value=1)

        def rect(window, pointer):
            pointer._obj.right, pointer._obj.bottom = (640, 480)
            return True

        desktop.rect = rect
        desktop.origin = Mock(return_value=True)
        point = capture.win.POINT(20, 50)
        self.assertEqual(desktop.bounds_at(self.target, point), (0, 0, 640, 480))
        self.assertIsNone(desktop.bounds_at(self.target, capture.win.POINT(640, 80)))
        desktop.ancestor.return_value = 7
        self.assertIsNone(desktop.bounds_at(self.target, point))
        desktop.ancestor.return_value = 1
        desktop.pid.return_value = 8
        self.assertIsNone(desktop.bounds_at(self.target, point))
        desktop.pid.return_value = 2
        desktop.foreground.return_value = 9
        self.assertIsNone(desktop.bounds_at(self.target, point))
