"""Local, click-labelled mouse data from one selected application window."""

from __future__ import annotations

import json
import math
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

CLICK_ROOT = Path(__file__).resolve().parents[3] / "outputs" / "mouse_motion" / "live"
CLICK_VERSION = 3
CLICK_SOURCE = "window_clicks"
MOTION_GAP_NS = 250_000_000
MAX_DWELL_NS = 1_000_000_000
DRAG_PX = 5


class Event(NamedTuple):
    """A filtered event, timestamped on the capture thread before any disk I/O."""

    elapsed_ns: int
    windows_ms: int
    event: str
    button: str
    x: int
    y: int
    wheel: int = 0


@dataclass
class _Press:
    sequence: int
    point: tuple[int, int]
    approach: int | None
    last_move: int | None
    kind: str = "click"


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE session_metadata (id INTEGER PRIMARY KEY CHECK(id=1), json TEXT NOT NULL);
CREATE TABLE segments (
    segment INTEGER PRIMARY KEY, left_px INTEGER, top_px INTEGER, width INTEGER, height INTEGER
);
CREATE TABLE events (
    sequence INTEGER PRIMARY KEY, segment INTEGER NOT NULL REFERENCES segments,
    elapsed_ns INTEGER NOT NULL, windows_ms INTEGER NOT NULL,
    event TEXT NOT NULL, button TEXT NOT NULL, x INTEGER, y INTEGER, wheel INTEGER
);
CREATE TABLE presses (
    down_sequence INTEGER PRIMARY KEY REFERENCES events,
    up_sequence INTEGER REFERENCES events, kind TEXT NOT NULL,
    start_sequence INTEGER REFERENCES events, last_move_sequence INTEGER REFERENCES events
);
CREATE VIEW clicks AS
SELECT p.*, d.segment, d.button, d.x AS click_x, d.y AS click_y,
       d.x - s.left_px AS client_x, d.y - s.top_px AS client_y,
       u.x AS release_x, u.y AS release_y, d.elapsed_ns AS down_ns, u.elapsed_ns AS up_ns,
       u.elapsed_ns - d.elapsed_ns AS hold_ns, d.elapsed_ns - m.elapsed_ns AS dwell_ns
FROM presses p JOIN events d ON d.sequence = p.down_sequence
JOIN segments s ON s.segment = d.segment
LEFT JOIN events u ON u.sequence = p.up_sequence
LEFT JOIN events m ON m.sequence = p.last_move_sequence;
"""


class ClickFile:
    """Write scoped mouse events and index every press without inventing target labels."""

    def __init__(self, directory, application, activity):
        now = datetime.now(timezone.utc)
        folder = Path(directory) / now.strftime("clicks_%Y%m%d_%H%M%S_%f")
        folder.mkdir(parents=True, exist_ok=False)
        self.path = folder / "partial.sqlite3"
        self.zero = time.perf_counter_ns()
        self.metadata = {
            "schema_version": CLICK_VERSION,
            "source": CLICK_SOURCE,
            "application": application,
            "activity": activity,
            "status": "recording",
            "start_utc": now.isoformat(),
            "timestamp_unit": "nanoseconds",
            "clock": "time.perf_counter_ns",
            "coordinates": "physical_screen_pixels",
            "motion_gap_ns": MOTION_GAP_NS,
            "max_dwell_ns": MAX_DWELL_NS,
            "drag_px": DRAG_PX,
        }
        self.counts = Counter()
        self.held = {}
        self.sequence = self.segment = 0
        self.bounds = self.previous = self.start = self.last_move = None
        self.db = sqlite3.connect(self.path)
        try:
            self.db.executescript(SCHEMA)
            with self.db:
                self._metadata()
        except sqlite3.Error:
            self.db.close()
            raise

    def _metadata(self):
        self.metadata["counts"] = dict(self.counts)
        self.db.execute(
            "INSERT OR REPLACE INTO session_metadata VALUES (1, ?)", (json.dumps(self.metadata),)
        )

    def _finish_press(self, press, up_sequence=None):
        kind = press.kind if up_sequence else "interrupted"
        self.db.execute(
            "INSERT INTO presses VALUES (?,?,?,?,?)",
            (press.sequence, up_sequence, kind, press.approach, press.last_move),
        )
        self.counts[kind] += 1
        if kind == "click" and press.approach is not None:
            self.counts["approaches"] += 1

    def _boundary(self):
        for press in self.held.values():
            self._finish_press(press)
        self.held.clear()
        self.bounds = self.previous = self.start = self.last_move = None

    def _observe(self, sample):
        point = sample.x, sample.y
        for press in self.held.values():
            if sample.event in ("down", "wheel", "horizontal_wheel"):
                press.kind = "combined"
            elif press.kind == "click" and math.dist(press.point, point) >= DRAG_PX:
                press.kind = "drag"

        if sample.event == "move":
            if not self.held and self.previous and self.previous[1] != point:
                if not self.last_move or sample.elapsed_ns - self.last_move[0] > MOTION_GAP_NS:
                    self.start = self.previous[0]
                self.last_move = sample.elapsed_ns, self.sequence
        else:
            if sample.event == "down":
                if sample.button in self.held:
                    self._finish_press(self.held.pop(sample.button))
                recent = self.last_move and sample.elapsed_ns - self.last_move[0] <= MAX_DWELL_NS
                self.held[sample.button] = _Press(
                    self.sequence,
                    point,
                    self.start if recent else None,
                    self.last_move[1] if recent else None,
                    "combined" if self.held else "click",
                )
            elif sample.event == "up" and sample.button in self.held:
                self._finish_press(self.held.pop(sample.button), self.sequence)
            self.start = self.last_move = None
        self.previous = self.sequence, point

    def write(self, batch):
        """Commit a batch. A boundary always breaks motion and any pending press."""
        with self.db:
            for packet in batch:
                if packet is None:
                    self._boundary()
                    continue
                bounds, sample = packet
                if self.bounds != bounds:
                    self._boundary()
                    self.bounds = bounds
                    self.segment += 1
                    self.db.execute(
                        "INSERT INTO segments VALUES (?,?,?,?,?)", (self.segment, *bounds)
                    )
                self.sequence += 1
                self.db.execute(
                    "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?)",
                    (self.sequence, self.segment, *sample),
                )
                self.counts[sample.event] += 1
                self._observe(sample)
            self._metadata()

    def close(self, error=None):
        """Finalize pending presses. Keep interrupted or failed files out of training."""
        try:
            with self.db:
                self._boundary()
                self.metadata["end_utc"] = datetime.now(timezone.utc).isoformat()
                self.metadata["status"] = "error" if error else "complete"
                self._metadata()
        finally:
            self.db.close()
        if not error:
            filename = "recording.sqlite3" if self.counts["approaches"] else "events.sqlite3"
            self.path = self.path.rename(self.path.with_name(filename))
        return self.path


def click_reaches(connection):
    """Yield inferred motion before a completed single-button click, excluding the hold."""
    clicks = connection.execute(
        "SELECT start_sequence, last_move_sequence, click_x, click_y, down_ns "
        "FROM clicks WHERE kind='click' AND start_sequence IS NOT NULL ORDER BY down_sequence"
    )
    for start, end, x, y, down_ns in clicks:
        rows = connection.execute(
            "SELECT elapsed_ns, x, y FROM events WHERE sequence BETWEEN ? AND ? ORDER BY sequence",
            (start, end),
        )
        _, start_x, start_y = next(rows)
        previous = start_x, start_y
        samples = []
        for timestamp, px, py in rows:
            if (px, py) != previous:
                samples.append((timestamp, px, py))
                previous = px, py
        yield (start_x, start_y), samples, (down_ns, x, y)
