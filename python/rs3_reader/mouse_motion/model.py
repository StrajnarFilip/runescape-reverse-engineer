"""Learn and sample point-to-point cursor paths without accessing the desktop."""

from __future__ import annotations

import gzip
import json
import math
import random
from bisect import bisect_left
from dataclasses import dataclass
from heapq import nsmallest
from pathlib import Path
from statistics import mean, quantiles
from typing import NamedTuple

DEFAULT_MODEL = Path(__file__).resolve().parents[3] / "outputs" / "mouse_motion" / "model.json.gz"
MODEL_VERSION = 1
NEIGHBORS = 32
HEADING_WEIGHT = 0.20
MAX_DURATION_MS = 2_000
MAX_SAMPLES = 512
MICRO_MOVE_PX = 2
STEP_BOUNDS_PX = (1.5, 2.5, 4.0)
TIMING_BINS = 256
MIN_BLEND, MAX_BLEND = 0.08, 0.24


class Point(NamedTuple):
    """A physical screen pixel and its deadline relative to movement onset."""

    ms: float
    x: int
    y: int

    @property
    def position(self):
        """Represent screen displacement and rotation with complex arithmetic."""
        return complex(self.x, self.y)


def _interpolate(values, index):
    lower = min(int(index), len(values) - 2)
    return values[lower] + (values[lower + 1] - values[lower]) * (index - lower)


@dataclass
class _Curve:
    """One component of the conditional density, in endpoint-relative coordinates."""

    log_distance: float
    heading: complex
    shape: list[complex]

    def __post_init__(self):
        self.count = len(self.shape) - 1
        # Arc length gives a shared progress coordinate even through overshoots.
        lengths = [0.0]
        for start, end in zip(self.shape, self.shape[1:]):
            lengths.append(lengths[-1] + abs(end - start))
        self.progress = [value / lengths[-1] for value in lengths]

    @classmethod
    def from_path(cls, path):
        """Rotate and scale a path so that it runs from zero to one."""
        if len(path) < 2 or path[0].ms != 0 or path[-1].position == path[0].position:
            raise ValueError("Training movements must start at time zero and span two pixels")
        if any(
            end.ms <= start.ms or start.position == end.position
            for start, end in zip(path, path[1:])
        ):
            raise ValueError("Expected distinct successive points and increasing timestamps")
        origin = path[0].position
        delta = path[-1].position - origin
        shape = [(point.position - origin) / delta for point in path]
        return cls(math.log(abs(delta)), delta / abs(delta), shape)

    def at(self, progress):
        """Interpolate shape at a fraction of total distance travelled."""
        right = min(bisect_left(self.progress, progress, lo=1), self.count)
        left = right - 1
        fraction = (progress - self.progress[left]) / (self.progress[right] - self.progress[left])
        return _interpolate(self.shape, left + fraction)


@dataclass
class MotionModel:
    """Conditional nearest-neighbor generator with a fitted event-count regression."""

    curves: list[_Curve]
    exponent: float
    period_ms: float
    timing: list[list[float]]

    @classmethod
    def fit(cls, paths):
        """Fit log event count against log distance and retain the joint path distribution."""
        curves = []
        onsets = []
        intervals = [[] for _ in range(len(STEP_BOUNDS_PX) + 1)]
        for path in paths:
            curves.append(_Curve.from_path(path))
            onsets.append(path[1].ms)
            for start, end in zip(path[1:], path[2:]):
                bucket = bisect_left(STEP_BOUNDS_PX, abs(end.position - start.position))
                intervals[bucket].append(end.ms - start.ms)
        if len(curves) < 2:
            raise ValueError("Need at least two usable movements")
        center = mean(curve.log_distance for curve in curves)
        variance = sum((curve.log_distance - center) ** 2 for curve in curves)
        if variance == 0:
            raise ValueError("Need movements at different distances")
        covariance = sum((curve.log_distance - center) * math.log(curve.count) for curve in curves)
        # Small corrective steps have longer tails between events. Learn a
        # separate inverse CDF for each step size, without keeping timestamp traces.
        period = mean(onsets)
        timing = [
            quantiles(group, n=TIMING_BINS, method="inclusive")
            if len(group) > 1
            else group or [period]
            for group in intervals
        ]
        # A tiny dataset at nearly identical distances can give an unstable slope.
        exponent = min(1.0, max(0.0, covariance / variance))
        return cls(curves, exponent, period, timing)

    def save(self, destination=DEFAULT_MODEL):
        """Store only relative curves, intervals and fitted parameters in a local model."""
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": MODEL_VERSION,
            "exponent": self.exponent,
            "period_ms": self.period_ms,
            "timing": self.timing,
            "curves": [
                [
                    curve.log_distance,
                    [curve.heading.real, curve.heading.imag],
                    [[value.real, value.imag] for value in curve.shape],
                ]
                for curve in self.curves
            ],
        }
        temporary = destination.with_suffix(".tmp")
        with gzip.open(temporary, "wt", encoding="utf-8", compresslevel=4) as output:
            json.dump(payload, output, separators=(",", ":"), allow_nan=False)
        temporary.replace(destination)

    @classmethod
    def load(cls, source=DEFAULT_MODEL):
        """Load a trusted local JSON model. No recording database is needed at runtime."""
        with gzip.open(source, "rt", encoding="utf-8") as stream:
            data = json.load(stream)
        if data["version"] != MODEL_VERSION:
            raise ValueError("Incompatible motion model. Retrain from the SQLite sessions.")
        curves = [
            _Curve(distance, complex(*heading), [complex(*point) for point in shape])
            for distance, heading, shape in data["curves"]
        ]
        return cls(curves, data["exponent"], data["period_ms"], data["timing"])

    def _neighbors(self, log_distance, heading):
        def distance(curve):
            return (curve.log_distance - log_distance) ** 2 + (
                HEADING_WEIGHT * abs(curve.heading - heading)
            ) ** 2

        return nsmallest(NEIGHBORS, self.curves, key=distance)

    def plan(self, start, target, *, rng=None):
        """Sample timed points including the start and exact target, with no system input."""
        if any(type(value) is not int for value in (*start, *target)):
            raise TypeError("Expected integer screen coordinates")
        first = Point(0.0, *start)
        delta = complex(*target) - first.position
        if not delta:
            return [first]
        if abs(delta) < MICRO_MOVE_PX:
            return [first, Point(self.period_ms, *target)]

        rng = rng or random
        log_distance = math.log(abs(delta))
        neighbors = self._neighbors(log_distance, delta / abs(delta))
        primary, secondary = rng.sample(neighbors, 2)
        blend = rng.uniform(MIN_BLEND, MAX_BLEND)

        # Keep the primary curve's event count residual at the new distance.
        scale = math.exp(self.exponent * (log_distance - primary.log_distance))
        count = min(MAX_SAMPLES, max(1, round(primary.count * scale)))
        path = [first]
        elapsed = 0.0
        for step in range(1, count + 1):
            progress = _interpolate(primary.progress, step * primary.count / count)
            # Mix the two shapes at equal arc progress, preserving the primary's
            # acceleration and braking even when the second curve is faster.
            shape = (1 - blend) * primary.at(progress) + blend * secondary.at(progress)
            position = first.position + delta * shape
            pixel = (round(position.real), round(position.imag)) if step < count else tuple(target)
            if pixel == path[-1][1:]:
                continue
            bucket = bisect_left(STEP_BOUNDS_PX, abs(complex(*pixel) - path[-1].position))
            elapsed += self.period_ms if len(path) == 1 else rng.choice(self.timing[bucket])
            path.append(Point(elapsed, *pixel))
        if elapsed > MAX_DURATION_MS:
            path = [point._replace(ms=point.ms * MAX_DURATION_MS / elapsed) for point in path]
        return path
