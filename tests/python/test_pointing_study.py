"""Verify randomized pointing trials and labelled recording import without desktop input."""

import json
import random
import sqlite3
import unittest
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

from rs3_reader.mouse_motion.collect import StudyApp
from rs3_reader.mouse_motion.study import (
    BENCHMARKS,
    DIAMETERS,
    RING_RADIUS,
    ROUND_SIZE,
    Condition,
    Field,
    StudyFile,
    Trial,
    make_round,
)
from rs3_reader.mouse_motion.train import read_session


class ScheduleTests(unittest.TestCase):
    def test_round_balances_sizes_and_both_directions(self):
        conditions = make_round(random.Random(73))
        self.assertEqual(len(conditions), 24)
        self.assertEqual(Counter(item.diameter for item in conditions), {24: 8, 48: 8, 80: 8})
        for diameter in DIAMETERS:
            for dx, dy in BENCHMARKS:
                self.assertEqual(conditions.count(Condition(dx, dy, diameter, "fixed")), 1)
        self.assertEqual(conditions, make_round(random.Random(73)))
        self.assertNotEqual(conditions, make_round(random.Random(74)))

    def test_ring_and_all_possible_targets_stay_inside_field(self):
        rng = random.Random(7)
        large = Field(-3840, 100, 3840, 2000)
        small = Field(15, 70, 480, 320)
        for field in (large, small):
            for _ in range(10):
                for condition in make_round(rng):
                    (x, y), (dx, dy) = field.place(condition, rng)
                    if field == large:
                        self.assertEqual((dx, dy), (condition.dx, condition.dy))
                    margin = RING_RADIUS + condition.diameter // 2
                    for px, py in ((x, y), (x + dx, y + dy)):
                        self.assertTrue(
                            field.left + margin <= px < field.left + field.width - margin
                        )
                        self.assertTrue(
                            field.top + margin <= py < field.top + field.height - margin
                        )
        with self.assertRaises(ValueError):
            Field(0, 0, 120, 200).place(condition, rng)

    def test_hit_area_and_duplicate_notifications(self):
        trial = Trial(Condition(100, 0, 24, "random"), (10, 40), (110, 40), 0)
        trial.move(10, 10, 40, 100)
        trial.move(20, 12, 41, 101)
        trial.move(25, 12, 41, 102)
        self.assertEqual(trial.samples, [(20, 12, 41, 101)])
        self.assertTrue(trial.hit((122, 40)))
        self.assertFalse(trial.hit((122, 41)))


class StorageTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.study = StudyFile(self.folder, 1, 481)
        self.addCleanup(self.study.connection.close)

    def record(self, number, hit=True):
        cue = number * 1_000_000_000
        trial = Trial(Condition(60, 0, 24, "random"), (-70, 120), (-10, 120), cue)
        for ms, x in [(200, -68), (208, -56), (216, -40), (224, -24), (304, -12)]:
            trial.move(cue + ms * 1_000_000, x, 120, ms)
        click = (-12, 120) if hit else (10, 120)
        self.study.record(trial, click, cue + 480_000_000)

    def test_early_close_persists_finished_trials_but_skips_training(self):
        self.record(1)
        with closing(sqlite3.connect(self.study.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM trials").fetchone()[0], 1)
        path = self.study.close()
        self.assertEqual(path.name, "partial.sqlite3")
        self.assertFalse(list(self.folder.rglob("recording.sqlite3")))
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            read_session(path)

    def test_completed_session_preserves_intent_and_first_click(self):
        for number in range(ROUND_SIZE):
            self.record(number, hit=number != 0)
        path = self.study.close()
        self.assertEqual(path.name, "recording.sqlite3")
        with closing(sqlite3.connect(path)) as db:
            metadata = json.loads(db.execute("SELECT json FROM session_metadata").fetchone()[0])
            self.assertEqual(metadata["completed_trials"], ROUND_SIZE)
            self.assertEqual(metadata["status"], "complete")
            miss = db.execute(
                "SELECT target_x, click_x, diameter_px, hit, error_px, first_move_ns, click_ns "
                "FROM trials WHERE trial_id = 1"
            ).fetchone()
            self.assertEqual(miss, (-10, 10, 24, 0, 20, 200_000_000, 480_000_000))
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        paths = read_session(path)
        self.assertEqual(len(paths), ROUND_SIZE - 1)
        # Preserve the 80 ms corrective pause. Drop reaction and final click dwell.
        self.assertEqual([point.ms for point in paths[0]], [0, 8, 16, 24, 32, 112])
        self.assertEqual(paths[0][-1][1:], (-12, 120))


class InteractionTests(unittest.TestCase):
    def setUp(self):
        self.app = app = StudyApp.__new__(StudyApp)
        app.mode = "ring"
        app.field = Field(-1920, 90, 1920, 960)
        app._bounds = Mock(return_value=app.field)
        app.center = (-1800, 202)
        app.delta = (500, 500)
        app.schedule = [Condition(500, 500, 48, "fixed")] * 2
        app.warmup = False
        app.index = 0
        app.file = Mock()
        app.file.now.return_value = 120
        app.outcomes = []
        app.root, app.canvas, app.prompt = Mock(), Mock(), Mock()
        app._ring = Mock()
        app._page = Mock(side_effect=lambda *args: app._discard())
        app._actions = Mock()

    def test_release_point_defines_origin_and_first_miss_ends_reach(self):
        event = SimpleNamespace(x_root=-1798, y_root=212, x=122, y=122, time=10)
        self.app.press(event)
        self.app.release(event)
        self.assertEqual(self.app.trial.start, (-1798, 212))
        self.assertEqual(self.app.trial.target, (-1298, 712))
        self.app.press(event)
        self.assertEqual(self.app.index, 1)
        self.assertFalse(self.app.last_hit)
        self.app.file.record.assert_called_once()

    def test_leave_discards_in_progress_attempt(self):
        event = SimpleNamespace(x_root=-1800, y_root=202, x=120, y=112, time=10)
        self.app.press(event)
        self.app.release(event)
        self.app._leave(event)
        self.app.root.after_cancel.assert_called_once()
        self.assertIsNone(self.app.trial)
        self.assertEqual(self.app.index, 0)
        self.app.file.record.assert_not_called()
