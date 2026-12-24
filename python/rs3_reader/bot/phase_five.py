"""Correlate P5 native animation stamps and player marks in live logs and replay.

The only labelled trace is a 100% handoff. These are candidate impact windows
on the client logic clock. No server prayer deadline or input is authorized.
"""

from __future__ import annotations

from ..native import Status

TELOS = 22908
GOLEM = 22911
MAGIC_CUE = 28950
MELEE_CUE = 28998
MAGIC_MARK = 139
MELEE_MARK = 133
INSTANCE_BIT = 1 << 29
STAGE_SHIFT = 21
STAGE_MASK = 7
MAX_STAMP_AGE = 15
NEAR = (25, 35)
FAR = (55, 65)
CLOCK_MASK = 0xFFFFFFFF


def _lookup(mapping, key):
    """Native state uses integer keys, JSON objects use strings."""
    return mapping.get(key, mapping.get(str(key)))


def _boss(state):
    raw = state.get("encounter_variables") or {}
    instance, stage = _lookup(raw, 6359), _lookup(raw, 6363)
    if (
        state.get("phase_candidate") != 5
        or state.get("status") not in (Status.AVAILABLE, Status.PARTIAL)
        or not state.get("session")
        or type(instance) is not int
        or not instance & INSTANCE_BIT
        or type(stage) is not int
        or (stage >> STAGE_SHIFT) & STAGE_MASK != 4
    ):
        return None
    bosses = [int(key) for key, actor in (state.get("actors") or {}).items() if actor[0] == TELOS]
    return bosses[0] if len(bosses) == 1 else None


def _anchor_distance(state, boss):
    player = state.get("tile")
    anchor = _lookup(state.get("actor_tiles") or {}, boss)
    if not player or not anchor or not anchor[3] or anchor[2] != player[2]:
        return None
    return max(abs(player[0] - anchor[0]), abs(player[1] - anchor[1]))


class PhaseFiveWindows:
    """Track competing Telos and golem hits without assigning an unobserved attacker."""

    def __init__(self):
        self.identity = None
        self.pending = {}
        self.last_cue = 0

    def clear(self, reason):
        """Close unresolved observations before a discontinuity or the end of a capture."""
        results = [
            dict(event="p5_window_closed", cue_native_sequence=cue, reason=reason)
            for cue in self.pending
        ]
        self.pending.clear()
        self.identity = None
        self.last_cue = 0
        return results

    def step(self, state, row):
        """Consume one decoded observation and emit only new timing evidence."""
        event = row["event"]
        if event in ("queue_loss", "encounter_reset", "attempt_ended"):
            return self.clear(event)
        if event not in ("state", "npc_animation", "player_hitmark", "received_tick"):
            return []
        if state.get("phase_candidate") != 5 and self.identity is None:
            return []
        boss = _boss(state)
        if boss is None:
            return self.clear("phase_or_actor_unavailable")
        identity = (state["session"], boss)
        results = []
        if identity != self.identity:
            results.extend(self.clear("session_or_boss_changed"))
            self.identity = identity
        now = row.get("client_logic_tick")
        if type(now) is not int:
            return results + self.clear("clock_unavailable")
        # A player mark can be drained after the sample in which it was queued.
        # Compare its native start tick before retiring any older cue.
        if event == "player_hitmark" and row.get("same_session") is True:
            hit = row["hit"]
            stamp = hit.get("start_client_tick")
            if hit["type_id"] in (MAGIC_MARK, MELEE_MARK) and type(stamp) is int:
                matches = [
                    cue
                    for cue, (start, windows, mark) in self.pending.items()
                    if mark == hit["type_id"]
                    and any(lo <= (stamp - start) & CLOCK_MASK <= hi for lo, hi in windows)
                ]
                results.append(
                    dict(
                        event="p5_impact_candidate",
                        player_hit_sequence=row["native_sequence"],
                        cue_native_sequences=matches,
                        delays_client_ticks=[
                            (stamp - self.pending[cue][0]) & CLOCK_MASK for cue in matches
                        ],
                        overhead_at_sample=row.get("overhead_at_sample"),
                        amount=hit["amount"],
                        type_id=hit["type_id"],
                        attacker_verified=False,
                        protection_verified=None,
                    )
                )
                if len(matches) == 1:
                    del self.pending[matches[0]]
        for cue, (start, windows, _) in list(self.pending.items()):
            if (now - start) & CLOCK_MASK > windows[-1][1] + MAX_STAMP_AGE:
                results.append(
                    dict(
                        event="p5_window_closed",
                        cue_native_sequence=cue,
                        reason="no_unique_matching_mark",
                    )
                )
                del self.pending[cue]
        if event != "npc_animation" or row.get("same_session") is not True:
            return results
        actor_id, config = row["instance_id"], row["config_id"]
        actor = _lookup(state["actors"], actor_id)
        cue, stamp = row["native_sequence"], row.get("application_stamp")
        if (
            cue <= self.last_cue
            or not actor
            or actor[0] != config
            or type(actor[1]) is not int
            or actor[1] <= 0
            or type(stamp) is not int
            or not 0 <= stamp <= CLOCK_MASK
            or (now - stamp) & CLOCK_MASK > MAX_STAMP_AGE
            or type(row.get("frame_sequence")) is not int
            or row.get("source_frame_sequence") != row.get("frame_sequence")
        ):
            return results
        distance = _anchor_distance(state, boss)
        if actor_id == boss and row["animation_id"] == MAGIC_CUE:
            mark, prayer = MAGIC_MARK, "magic"
            # Only these anchor distances occurred with type 139 marks.
            windows = (NEAR,) if distance in (1, 3) else (FAR,) if distance == 6 else (NEAR, FAR)
        elif config == GOLEM and row["animation_id"] == MELEE_CUE:
            mark, prayer, windows = MELEE_MARK, "melee", (NEAR,)
        else:
            return results
        self.last_cue = cue
        conflicts = []
        for other, (start, spans, other_mark) in self.pending.items():
            if other_mark == mark:
                continue
            # Events are queued in actor order. Two actors can have reversed stamp order.
            age = ((now - start) & CLOCK_MASK) - ((now - stamp) & CLOCK_MASK)
            if any(
                lo + age <= end and begin <= hi + age for lo, hi in windows for begin, end in spans
            ):
                conflicts.append(other)
        self.pending[cue] = stamp, windows, mark
        results.append(
            dict(
                event="p5_attack_candidate",
                cue_native_sequence=cue,
                instance_id=actor_id,
                animation_id=row["animation_id"],
                application_stamp=stamp,
                anchor_distance=distance,
                hit_offsets_client_ticks=windows,
                overlapping_other_style=conflicts,
                protection_candidate=prayer,
                target_at_sample=row.get("target_at_sample"),
                prayer_check_window=None,
                input_issued=False,
            )
        )
        return results
