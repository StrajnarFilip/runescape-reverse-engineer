"""Summarize one native player HP interval once, regardless of NPC mark count."""

from __future__ import annotations

MAX_INTERVAL_NS = 150_000_000
PLAYER_HEALTH_EVENTS = frozenset(
    ("npc_hitmark", "player_hitmark", "queue_loss", "inventory_change")
)
SOURCE_FIELDS = (
    "source_scene_epoch",
    "source_game_tick",
    "observed_ns",
    "sample_interval_ns",
    "previous_player_hp",
    "player_hp_at_sample",
    "player_max_hp_at_sample",
    "sample_hp_delta",
    "overhead_at_sample",
    "prayer_request_sequence",
    "prayer_ack_sequence",
)


def health_interval(rows):
    """Reduce a single drain frame. Never turn temporal coincidence into a verified heal."""
    marks = [r for r in rows if r["event"] == "npc_hitmark" and "sample_hp_delta" in r]
    if not marks:
        return None
    first = marks[0]
    frame = first.get("source_frame_sequence")
    player_marks = [r for r in rows if r["event"] == "player_hitmark"]
    reasons = []
    if any(r["event"] == "queue_loss" for r in rows):
        reasons.append("queue_loss")
    if (
        type(frame) is not int
        or frame <= 0
        or any(
            r.get("same_session") is not True
            or r.get("source_frame_sequence") != frame
            or r.get("frame_sequence") != frame
            for r in marks + player_marks
        )
    ):
        reasons.append("unmatched_frame")
    if any(
        r.get("adjacent_recipient_sample") is not True
        or any(r.get(field) != first.get(field) for field in SOURCE_FIELDS)
        for r in marks
    ):
        reasons.append("inconsistent_samples")
    interval = first.get("sample_interval_ns")
    if type(interval) is not int or not 0 < interval <= MAX_INTERVAL_NS:
        reasons.append("unavailable_or_stale_interval")
    before, after = first.get("previous_player_hp"), first.get("player_hp_at_sample")
    maximum, delta = first.get("player_max_hp_at_sample"), first.get("sample_hp_delta")
    if (
        not all(type(value) is int for value in (before, after, maximum, delta))
        or not 0 < before <= maximum
        or not 0 <= after <= maximum
        or after - before != delta
    ):
        reasons.append("invalid_hp_interval")
    consistent = not reasons
    if first.get("overhead_at_sample") != "soul_split":
        reasons.append("soul_split_not_observed")
    if player_marks:
        reasons.append("concurrent_player_mark")
    if any(r["event"] == "inventory_change" for r in rows):
        reasons.append("concurrent_inventory_change")
    if len(marks) > 1:
        reasons.append("multiple_npc_marks")
    if any(r["hit"].get("state") != "active" for r in marks):
        reasons.append("inactive_mark")
    if consistent:
        if before == maximum:
            reasons.append("already_at_max_hp")
        elif delta <= 0:
            reasons.append("no_net_gain")
    return dict(
        event="soul_split_evidence",
        source_frame_sequence=frame,
        source_game_tick=first.get("source_game_tick"),
        npc_hit_sequences=[r["native_sequence"] for r in marks],
        player_hit_sequences=[r["native_sequence"] for r in player_marks],
        overhead_at_sample=first.get("overhead_at_sample") if consistent else None,
        prayer_ack_sequence=first.get("prayer_ack_sequence") if consistent else None,
        sample_hp_delta=delta if consistent else None,
        isolated_positive_sample=not reasons,
        reasons=reasons,
        heal_verified=None,
    )
