"""Compare offline paths at matched start and end pixels across recording sessions."""

import random
from statistics import median

SEED = 42
PERMUTATIONS = 999


def _features(path):
    displacement = path[-1].position - path[0].position
    relative = [(point.position - path[0].position) / displacement for point in path]
    steps = [abs(end.position - start.position) for start, end in zip(path, path[1:])]
    periods = [end.ms - start.ms for start, end in zip(path, path[1:])]
    speeds = [distance / period for distance, period in zip(steps, periods)]
    peak = speeds.index(max(speeds))
    return {
        "duration_ms": path[-1].ms,
        "event_count": len(steps),
        "path_length_over_distance": sum(steps) / abs(displacement),
        "max_lateral_over_distance": max(abs(value.imag) for value in relative),
        "overshoot_over_distance": max(value.real for value in relative) - 1,
        "peak_px_per_ms": speeds[peak],
        "peak_time_fraction": (path[peak].ms + periods[peak] / 2) / path[-1].ms,
    }


def _paired_ranks(pairs):
    # Each endpoint contributes a signed step to the difference between the two
    # empirical CDFs. Apply tied steps together, especially for pixel counts.
    steps = {}
    for index, (observed, generated) in enumerate(pairs):
        if observed != generated:
            steps.setdefault(observed, []).append((index, 1))
            steps.setdefault(generated, []).append((index, -1))
    return [steps[value] for value in sorted(steps)]


def _ks_count(ranks, signs):
    total = largest = 0
    for group in ranks:
        for index, direction in group:
            total += direction * signs[index]
        largest = max(largest, abs(total))
    return largest


def compare(model, held_out):
    """Run one paired label-swap test for the maximum marginal KS distance."""
    rng = random.Random(SEED)
    measurements = []
    for recorded in held_out:
        planned = model.plan(recorded[0][1:], recorded[-1][1:], rng=rng)
        if planned[0] != recorded[0] or planned[-1][1:] != recorded[-1][1:]:
            raise ValueError("Generated path missed its endpoints")
        measurements.append((_features(recorded), _features(planned)))

    size = len(measurements)
    metrics = {}
    ranks = []
    largest = 0
    for name in measurements[0][0]:
        values = [(observed[name], generated[name]) for observed, generated in measurements]
        ranks.append(_paired_ranks(values))
        difference = _ks_count(ranks[-1], [1] * size)
        largest = max(largest, difference)
        metrics[name] = {
            "recorded_median": round(median(pair[0] for pair in values), 4),
            "planned_median": round(median(pair[1] for pair in values), 4),
            "ks": round(difference / size, 4),
        }

    # Keep a movement's features together during each permutation.
    extreme = 0
    for _ in range(PERMUTATIONS):
        signs = rng.choices((-1, 1), k=size)
        if any(_ks_count(feature, signs) >= largest for feature in ranks):
            extreme += 1
    return {
        "training_movements": len(model.curves),
        "held_out_movements": size,
        "seed": SEED,
        "metrics": metrics,
        "paired_max_ks_permutations": PERMUTATIONS,
        "paired_max_ks_p": (extreme + 1) / (PERMUTATIONS + 1),
    }
