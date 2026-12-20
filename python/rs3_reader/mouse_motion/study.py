"""Randomized pointing trials and private, per-trial SQLite storage."""

from __future__ import annotations

import json
import math
import random
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

STUDY_ROOT = Path(__file__).resolve().parents[3] / "outputs" / "mouse_motion" / "studies"
STUDY_VERSION = 2
STUDY_SOURCE = "pointing_study"
DIAMETERS = (24, 48, 80)
BENCHMARKS = ((500, 500), (-500, -500), (1500, 500), (-1500, -500))
DISTANCE_BANDS = ((80, 160), (180, 400), (420, 850), (900, 1800))
ROUND_SIZE = len(DIAMETERS) * (len(BENCHMARKS) + len(DISTANCE_BANDS))
PRACTICE_COUNT = 4
RING_RADIUS = 24
MARGIN = RING_RADIUS + max(DIAMETERS) // 2 + 12
MIN_FIELD = (480, 320)


class Condition(NamedTuple):
    """Desired displacement in physical pixels and the target's full diameter."""

    dx: int
    dy: int
    diameter: int
    kind: str


def make_round(rng: random.Random):
    """Balance each target diameter across four fixed and four random reaches."""
    conditions = []
    for diameter in DIAMETERS:
        for dx, dy in BENCHMARKS:
            conditions.append(Condition(dx, dy, diameter, "fixed"))
        for lower, upper in DISTANCE_BANDS:
            angle = rng.uniform(0, math.tau)
            distance = rng.uniform(lower, upper)
            dx = round(math.cos(angle) * distance)
            dy = round(math.sin(angle) * distance)
            conditions.append(Condition(dx, dy, diameter, "random"))
    rng.shuffle(conditions)
    return conditions


class Field(NamedTuple):
    """Screen rectangle of the active canvas, including negative monitor origins."""

    left: int
    top: int
    width: int
    height: int

    def place(self, condition, rng):
        """Fit both endpoints, allowing for a release anywhere inside the ring."""
        if self.width < MIN_FIELD[0] or self.height < MIN_FIELD[1]:
            raise ValueError("Enlarge the window to continue.")
        available_x = self.width - 1 - 2 * MARGIN
        available_y = self.height - 1 - 2 * MARGIN
        scale = min(
            1.0,
            available_x / max(1, abs(condition.dx)),
            available_y / max(1, abs(condition.dy)),
        )
        dx, dy = round(condition.dx * scale), round(condition.dy * scale)
        x = self.left + MARGIN + rng.randint(max(0, -dx), available_x - max(0, dx))
        y = self.top + MARGIN + rng.randint(max(0, -dy), available_y - max(0, dy))
        return (x, y), (dx, dy)


@dataclass
class Trial:
    """One reach from release on the ring to the very first left press."""

    condition: Condition
    start: tuple[int, int]
    target: tuple[int, int]
    cue_ns: int
    samples: list[tuple[int, int, int, int]] = field(default_factory=list)

    def move(self, elapsed_ns, x, y, message_ms):
        """Retain changed positions and both the dispatch and platform clocks."""
        previous = self.samples[-1][1:3] if self.samples else self.start
        if (x, y) != previous:
            self.samples.append((elapsed_ns, x, y, message_ms))

    def hit(self, click):
        """Score the visible disk, including its boundary."""
        return math.dist(self.target, click) <= self.condition.diameter / 2


SCHEMA = """
CREATE TABLE session_metadata (id INTEGER PRIMARY KEY CHECK(id=1), json TEXT NOT NULL);
CREATE TABLE trials (
    trial_id INTEGER PRIMARY KEY, round_no INTEGER NOT NULL, kind TEXT NOT NULL,
    requested_dx INTEGER, requested_dy INTEGER, diameter_px INTEGER,
    start_x INTEGER, start_y INTEGER, target_x INTEGER, target_y INTEGER,
    cue_ns INTEGER, first_move_ns INTEGER, click_ns INTEGER, click_x INTEGER, click_y INTEGER,
    hit INTEGER NOT NULL CHECK(hit IN (0,1)), error_px REAL
);
CREATE TABLE samples (
    trial_id INTEGER REFERENCES trials(trial_id), sequence INTEGER,
    elapsed_ns INTEGER, x INTEGER, y INTEGER, message_ms INTEGER,
    PRIMARY KEY (trial_id, sequence)
) WITHOUT ROWID;
"""


class StudyFile:
    """Commit each finished trial atomically. Only a full session gets the training filename."""

    def __init__(self, directory, rounds, seed):
        now = datetime.now(timezone.utc)
        folder = Path(directory) / now.strftime("pointing_%Y%m%d_%H%M%S_%f")
        folder.mkdir(parents=True, exist_ok=False)
        self.path = folder / "partial.sqlite3"
        self.zero = time.perf_counter_ns()
        self.metadata = {
            "schema_version": STUDY_VERSION,
            "source": STUDY_SOURCE,
            "status": "recording",
            "start_utc": now.isoformat(),
            "timestamp_unit": "nanoseconds",
            "clock": "time.perf_counter_ns",
            "coordinates": "screen_pixels",
            "input": "Tk canvas events, device origin unverified",
            "seed": seed,
            "planned_trials": rounds * ROUND_SIZE,
            "completed_trials": 0,
        }
        self.connection = sqlite3.connect(self.path)
        try:
            self.connection.executescript(SCHEMA)
            with self.connection:
                self._metadata()
        except sqlite3.Error:
            self.connection.close()
            raise

    def _metadata(self):
        self.connection.execute(
            "INSERT OR REPLACE INTO session_metadata VALUES (1, ?)", (json.dumps(self.metadata),)
        )

    def now(self):
        """Return elapsed nanoseconds on the session's monotonic clock."""
        return time.perf_counter_ns() - self.zero

    def record(self, trial, click, click_ns):
        """Save the cue, observations and outcome together, including misses."""
        number = self.metadata["completed_trials"] + 1
        condition = trial.condition
        row = (
            number,
            (number - 1) // ROUND_SIZE + 1,
            condition.kind,
            condition.dx,
            condition.dy,
            condition.diameter,
            *trial.start,
            *trial.target,
            trial.cue_ns,
            trial.samples[0][0] if trial.samples else None,
            click_ns,
            *click,
            int(trial.hit(click)),
            math.dist(trial.target, click),
        )
        with self.connection:
            self.connection.execute(
                "INSERT INTO trials VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row
            )
            self.connection.executemany(
                "INSERT INTO samples VALUES (?,?,?,?,?,?)",
                ((number, index, *sample) for index, sample in enumerate(trial.samples)),
            )
            self.metadata["completed_trials"] = number
            self._metadata()

    def close(self):
        """Close a full or interrupted study without replacing other recordings."""
        complete = self.metadata["completed_trials"] == self.metadata["planned_trials"]
        self.metadata["status"] = "complete" if complete else "stopped"
        self.metadata["end_utc"] = datetime.now(timezone.utc).isoformat()
        try:
            with self.connection:
                self._metadata()
        finally:
            self.connection.close()
        if complete:
            self.path = self.path.rename(self.path.with_name("recording.sqlite3"))
        return self.path
