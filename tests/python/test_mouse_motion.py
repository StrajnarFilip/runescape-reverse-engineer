"""Fit synthetic movements and test playback without touching the system pointer."""

import json
import random
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from rs3_reader.mouse_motion import MotionModel, MovementCancelledError, Point, move_to
from rs3_reader.mouse_motion import windows as win
from rs3_reader.mouse_motion.model import MAX_DURATION_MS
from rs3_reader.mouse_motion.train import evaluate, read_session
from rs3_reader.mouse_motion.validation import compare


def _paths():
    return [
        [Point(0, 0, 0), Point(8, 2, 0), Point(24, 4, 0)],
        [Point(0, 0, 0), Point(8, 1, 0), Point(16, 10, 4), Point(24, 20, 0)],
        [Point(0, 0, 0), Point(8, 3, 0), Point(16, 14, -3), Point(24, 19, 0), Point(32, 24, 0)],
    ]


class TrainingTests(unittest.TestCase):
    def test_extract_only_active_unassisted_motion(self):
        metadata = {
            "status": "complete",
            "schema_version": 1,
            "timestamp_unit": "nanoseconds",
            "initial_physical_buttons_down": [],
            "initial_cursor_position": [-10, 0],
            "desktop": {"monitors": [{"bounds": [-100, 0, 100, 50]}]},
        }
        events = [
            (10000, "move", -8, 0),
            (10008, "move", -6, 0),
            (10016, "down", -6, 0),
            (10024, "move", 0, 0),
            (10032, "up", 0, 0),
            (10040, "move", 2, 1),
            (10048, "move", 4, 0),
            (10056, "move", 6, 0),
            (10064, "scroll", 6, 0),
            (10128, "move", 8, 0),
            (10136, "move", 10, 0),
            (20000, "move", 12, 0),
            (20008, "move", 12, 0),
            (20016, "move", 14, 0),
        ]
        with TemporaryDirectory() as folder:
            database = Path(folder) / "recording.sqlite3"
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute("CREATE TABLE session_metadata (id, json)")
                connection.execute(
                    "INSERT INTO session_metadata VALUES (1, ?)", (json.dumps(metadata),)
                )
                connection.execute(
                    "CREATE TABLE cursor (sequence, elapsed_ns, event, button, x, y,"
                    " injected, interval_ns)"
                )
                connection.executemany(
                    "INSERT INTO cursor VALUES (?, ?, ?, 'left', ?, 0, ?, 8000000)",
                    [
                        (index, ms * 1_000_000, event, x, injected)
                        for index, (ms, event, x, injected) in enumerate(events)
                    ],
                )
            original = database.read_bytes()
            paths = read_session(database)
            self.assertEqual(database.read_bytes(), original)
            self.assertEqual(
                [[p.x for p in path] for path in paths],
                [[-10, -8, -6], [2, 4, 6], [6, 8, 10], [10, 12, 14]],
            )
            self.assertEqual([path[-1].ms for path in paths], [16, 16, 16, 24])

    def test_reject_incomplete_and_missing_database(self):
        with TemporaryDirectory() as folder:
            database = Path(folder) / "recording.sqlite3"
            with self.assertRaises(FileNotFoundError):
                read_session(database)
            self.assertFalse(database.exists())
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute("CREATE TABLE session_metadata (id, json)")
                connection.execute(
                    'INSERT INTO session_metadata VALUES (1, \'{"status":"recording"}\')'
                )
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                read_session(database)

    def test_model_round_trip_and_reproducibility(self):
        model = MotionModel.fit(_paths())
        with TemporaryDirectory() as folder:
            filename = Path(folder) / "model.gz"
            model.save(filename)
            loaded = MotionModel.load(filename)
        route = ((-249, 124), (591, 438))
        self.assertEqual(
            model.plan(*route, rng=random.Random(16)), loaded.plan(*route, rng=random.Random(16))
        )
        self.assertEqual(compare(model, _paths()), compare(loaded, _paths()))
        with self.assertRaises(ValueError):
            MotionModel.fit([])

    def test_targets_and_variation(self):
        model = MotionModel.fit(_paths())
        rng = random.Random(123)
        self.assertEqual(model.plan((1, 5), (1, 5)), [Point(0, 1, 5)])
        self.assertEqual(model.plan((2, 2), (1, 1))[-1], Point(8, 1, 1))
        for target in [(-3840, 0), (0, 2159), (3840, 2159), (0, 3), (2, -81)]:
            path = model.plan((0, 0), target, rng=rng)
            self.assertEqual(path[0], Point(0, 0, 0))
            self.assertEqual(path[-1][1:], target)
            self.assertLessEqual(path[-1].ms, MAX_DURATION_MS)
            for start, end in zip(path, path[1:]):
                self.assertGreater(end.ms, start.ms)
                self.assertNotEqual(start.position, end.position)
        variants = {tuple(model.plan((0, 0), (480, 128), rng=rng)) for _ in range(20)}
        self.assertGreater(len(variants), 1)

    def test_validation_keeps_sessions_and_time_order_separate(self):
        report = evaluate([_paths() * 2, _paths()])
        session = report["smallest_session_held_out"]
        self.assertEqual((session["training_movements"], session["held_out_movements"]), (6, 3))
        later = report["last_fifth_of_each_session_held_out"]
        self.assertEqual((later["training_movements"], later["held_out_movements"]), (6, 3))
        self.assertEqual(later["metrics"]["duration_ms"]["recorded_median"], 32)

    def test_paired_statistics_with_ties(self):
        model = Mock(curves=[None, None])
        model.plan.side_effect = _paths()
        identical = compare(model, _paths())
        self.assertTrue(all(entry["ks"] == 0 for entry in identical["metrics"].values()))
        self.assertEqual(identical["paired_max_ks_p"], 1.0)


class DesktopTests(unittest.TestCase):
    def setUp(self):
        desktop = self.desktop = win._Desktop.__new__(win._Desktop)
        metrics = {
            win.SM_XVIRTUALSCREEN: -3840,
            win.SM_YVIRTUALSCREEN: 0,
            win.SM_CXVIRTUALSCREEN: 7680,
            win.SM_CYVIRTUALSCREEN: 2160,
        }
        desktop.metrics = metrics.__getitem__
        desktop.monitor = lambda point, flags: point.x != 101
        desktop.key = Mock(return_value=0)
        desktop.position = Mock(return_value=(0, 20))
        desktop.send = Mock(return_value=1)
        self.model = MotionModel.fit(_paths())

    def test_absolute_pixels_round_trip_across_both_monitors(self):
        for x in range(-3840, 3840):
            encoded = win._absolute(x, -3840, 7680)
            self.assertEqual(encoded * 7680 // win.ABSOLUTE_RANGE - 3840, x)

    def test_reject_bad_targets_and_handle_no_op(self):
        for x in (-3841, 3840, 101):
            with self.assertRaises(ValueError):
                self.desktop.follow(self.model, (x, 20))
        with self.assertRaises(TypeError):
            move_to(1.0, 2)
        self.desktop.follow(self.model, (0, 20))
        self.desktop.send.assert_not_called()

    def test_escape_button_and_manual_takeover_abort_before_send(self):
        for pressed in (win.ESCAPE, *win.MOUSE_BUTTONS):
            self.desktop.key.side_effect = lambda key, down=pressed: -1 if key == down else 0
            with self.assertRaises(MovementCancelledError):
                self.desktop.check((0, 20))
        self.desktop.key.side_effect = None
        with self.assertRaises(MovementCancelledError):
            self.desktop.check((1, 20))
        self.desktop.send.assert_not_called()

    def test_move_only_with_dpi_restore_and_checked_delivery(self):
        desktop = self.desktop
        desktop.dpi = Mock(return_value=77)
        desktop.position.side_effect = [(0, 20), (0, 20), (-1, 20), (-1, 20)]
        with patch.object(win, "_Desktop", return_value=desktop), patch.object(win.time, "sleep"):
            win.play(self.model, (-1, 20))
        desktop.dpi.assert_called_with(77)
        desktop.send.assert_called_once()
        event = desktop.send.call_args.args[1]._obj
        self.assertEqual(event.type, win.INPUT_MOUSE)
        self.assertEqual(event.data.mouse.flags, win.MOVE | win.ABSOLUTE | win.VIRTUAL_DESKTOP)
        desktop.send.return_value = 0
        with self.assertRaises(OSError):
            desktop.emit((0, 20), (-3840, 0, 7680, 2160))

    def test_interruption_restores_context_and_releases_lock(self):
        desktop = self.desktop
        desktop.dpi = Mock(return_value=77)
        desktop.key.return_value = -1
        with patch.object(win, "_Desktop", return_value=desktop), patch.object(win.time, "sleep"):
            with self.assertRaises(MovementCancelledError):
                win.play(self.model, (0, 21))
            desktop.dpi.assert_called_with(77)
            win.play(self.model, (0, 20))
        desktop.send.assert_not_called()
