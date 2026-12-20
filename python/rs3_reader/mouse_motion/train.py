"""Fit the local pointer model from completed SQLite mouse recordings."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from statistics import median

from .clicks import CLICK_SOURCE, CLICK_VERSION, click_reaches
from .model import DEFAULT_MODEL, MICRO_MOVE_PX, MotionModel, Point
from .study import STUDY_SOURCE, STUDY_VERSION
from .validation import compare

NS_PER_MS = 1_000_000
PAUSE_MS = 48
MAX_STROKE_MS = 1_500
MAX_STRETCH = 1.5
MAX_STEP_PX = 240
MAX_BOUNDARY_STEP_PX = 16
MAX_MEAN_STEP_PX = 32
LONG_STROKE_STEPS = 12
TRAIN_FRACTION = 0.8


def _usable(path):
    displacement = abs(path[-1].position - path[0].position)
    if displacement < MICRO_MOVE_PX or path[-1].ms > MAX_STROKE_MS:
        return False
    steps = [abs(end.position - start.position) for start, end in zip(path, path[1:])]
    # Discard warps, incomplete fast passes and wandering searches for a target.
    return (
        max(steps) <= MAX_STEP_PX
        and max(steps[0], steps[-1]) <= MAX_BOUNDARY_STEP_PX
        and len(steps) >= min(displacement / MAX_MEAN_STEP_PX, LONG_STROKE_STEPS)
        and sum(steps) <= displacement * MAX_STRETCH
    )


def _period_ns(periods):
    # Do not impute sub-microsecond differences between sessions at every onset.
    return max(0.01, round(median(periods) / NS_PER_MS, 2)) * NS_PER_MS


def _study_reaches(connection):
    trials = connection.execute(
        "SELECT trial_id, start_x, start_y, click_x, click_y, click_ns FROM trials "
        "WHERE hit = 1 ORDER BY trial_id"
    )
    for number, start_x, start_y, click_x, click_y, click_ns in trials:
        samples = connection.execute(
            "SELECT elapsed_ns, x, y FROM samples WHERE trial_id = ? ORDER BY sequence",
            (number,),
        ).fetchall()
        yield (start_x, start_y), samples, (click_ns, click_x, click_y)


def _labelled_paths(records):
    """Keep each approach together. Exclude reaction time and stationary click dwell."""
    reaches = []
    periods = []
    for start, samples, (click_ns, click_x, click_y) in records:
        if not samples:
            continue
        if samples[-1][1:] != (click_x, click_y):
            samples.append((click_ns, click_x, click_y))
        intervals = [end[0] - start[0] for start, end in zip(samples, samples[1:])]
        if any(interval <= 0 for interval in intervals):
            continue
        periods.extend(interval for interval in intervals if interval < PAUSE_MS * NS_PER_MS)
        reaches.append((start, samples))
    if not periods:
        return []
    period = _period_ns(periods)
    paths = []
    for start, samples in reaches:
        onset = samples[0][0] - period
        path = [Point(0.0, *start)]
        path.extend(Point((timestamp - onset) / NS_PER_MS, x, y) for timestamp, x, y in samples)
        if _usable(path):
            paths.append(path)
    return paths


def _strokes(connection, metadata):
    # The first move after a pause has no measurable onset time. Give it one
    # typical device interval instead of charging the preceding idle time.
    intervals = connection.execute(
        "SELECT interval_ns FROM cursor WHERE event='move' AND injected=0 "
        "AND interval_ns > 0 AND interval_ns < ?",
        (PAUSE_MS * NS_PER_MS,),
    )
    periods = [row[0] for row in intervals]
    if not periods:
        return
    period = _period_ns(periods)
    held = set(metadata["initial_physical_buttons_down"])
    previous = tuple(metadata["initial_cursor_position"])
    last_time = 0
    path = []
    monitors = [monitor["bounds"] for monitor in metadata["desktop"]["monitors"]]
    rows = connection.execute(
        "SELECT elapsed_ns, event, button, x, y, injected FROM cursor ORDER BY sequence"
    )
    for timestamp, event, button, x, y, injected in rows:
        position = (x, y)
        if event == "down":
            held.add(button)
        elif event == "up":
            held.discard(button)
        visible = any(
            left <= x < right and top <= y < bottom for left, top, right, bottom in monitors
        )
        moving = event == "move" and not injected and not held and visible
        gap = timestamp - last_time
        if path and (not moving or gap <= 0 or gap >= PAUSE_MS * NS_PER_MS):
            yield path
            path = []
        if moving and previous is not None and position != previous:
            if not path:
                onset = timestamp - period
                path.append(Point(0.0, *previous))
            path.append(Point((timestamp - onset) / NS_PER_MS, x, y))
            last_time = timestamp
        previous = position if visible else None
    if path:
        yield path


def read_session(database):
    """Extract independent button-free movements from one closed, complete recording."""
    database = Path(database).resolve(strict=True)
    wal = database.with_name(database.name + "-wal")
    if wal.exists() and wal.stat().st_size:
        raise ValueError(f"Finish recording and close the database before fitting {database}")
    uri = database.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        row = connection.execute("SELECT json FROM session_metadata WHERE id=1").fetchone()
        metadata = json.loads(row[0]) if row else {}
        if metadata.get("status") != "complete" or metadata.get("timestamp_unit") != "nanoseconds":
            raise ValueError(f"Incomplete or unsupported recording in {database}")
        version = metadata.get("schema_version")
        if version == CLICK_VERSION and metadata.get("source") == CLICK_SOURCE:
            return _labelled_paths(click_reaches(connection))
        if version == STUDY_VERSION and metadata.get("source") == STUDY_SOURCE:
            return _labelled_paths(_study_reaches(connection))
        if version != 1:
            raise ValueError(f"Unsupported recording in {database}")
        return [path for path in _strokes(connection, metadata) if _usable(path)]


def evaluate(sessions):
    """Test a separate session and later movements within each session before refitting."""
    sessions = sorted(sessions, key=len)
    report = {}
    if len(sessions) > 1:
        training = MotionModel.fit(path for session in sessions[1:] for path in session)
        report["smallest_session_held_out"] = compare(training, sessions[0])
    splits = [int(len(session) * TRAIN_FRACTION) for session in sessions]
    if min(splits) >= 2:
        training = MotionModel.fit(
            path for session, split in zip(sessions, splits) for path in session[:split]
        )
        later = [path for session, split in zip(sessions, splits) for path in session[split:]]
        report["last_fifth_of_each_session_held_out"] = compare(training, later)
    return report


def main():
    """Evaluate the generator offline, then refit with every complete session."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "recordings", type=Path, nargs="+", help="Folders containing recording.sqlite3 files"
    )
    args = parser.parse_args()
    databases = sorted(
        {path.resolve() for folder in args.recordings for path in folder.rglob("recording.sqlite3")}
    )
    if not databases:
        parser.error("No recording.sqlite3 files found")
    sessions = []
    for path in databases:
        paths = read_session(path)
        if paths:
            sessions.append(paths)
        else:
            print(f"Skipped {path.parent.name} because no movements passed the filters.")
    if not sessions:
        parser.error("No usable movements in these recordings")
    report = evaluate(sessions)
    if report:
        print(json.dumps(report, indent=2))
    model = MotionModel.fit(path for session in sessions for path in session)
    model.save()
    print(f"Fitted {len(model.curves)} movements across {len(sessions)} sessions.")
    print(f"Saved {DEFAULT_MODEL}")


if __name__ == "__main__":
    main()
