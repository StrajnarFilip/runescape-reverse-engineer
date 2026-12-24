"""Reconstruct the first P1 melee cycle from native attempt data, without issuing input.

The 2026-12-24 practice trace supplies the candidate tick offsets. A matching
client hitmark cannot identify its attacker or prove server-side protection.
"""

from __future__ import annotations

from ..native import Status
from ..telos_prayer import MELEE_AUTO_SEQUENCE

DORMANT = 22892
ACTIVE = 22891
WAKE = 28962
TENDRILS = 28931
OPENING_AUTOS = 7
AUTO_INTERVAL = 4
MELEE_MARK = 133
INSTANCE_BIT = 1 << 29
PHASE_BITS = 7 << 21
CLOCK_MASK = 0xFFFFFFFF
MAX_STAMP_AGE = 15
MIN_MARK_DELAY = 25
MAX_MARK_DELAY = 30
WAKE_OBSERVED_DELAY = 3


def _lookup(mapping, key):
    """Keys are integers in native frames and strings after JSON decoding."""
    return mapping.get(key, mapping.get(str(key)))


def _context(state):
    variables = state.get("encounter_variables") or {}
    instance, stage = _lookup(variables, 6359), _lookup(variables, 6363)
    if (
        state.get("status") not in (Status.AVAILABLE, Status.PARTIAL)
        or state.get("phase_candidate") != 1
        or not state.get("session")
        or type(instance) is not int
        or not instance & INSTANCE_BIT
        or type(stage) is not int
        or stage & PHASE_BITS
    ):
        return None
    actors = [
        (int(key), actor)
        for key, actor in (state.get("actors") or {}).items()
        if actor[0] in (DORMANT, ACTIVE)
    ]
    if len(actors) != 1:
        return None
    key, actor = actors[0]
    pose = _lookup(state.get("telos_targets") or {}, key)
    if not key or not pose or pose.get("reason") or type(pose.get("runtime_id")) is not int:
        return None
    target = pose.get("target") or {}
    if (
        target.get("kind") == "player"
        and type(target.get("instance_id")) is int
        and target["instance_id"] > 0
        and type(target.get("runtime_id")) is int
        and target["runtime_id"] >= 0
        and target["runtime_id"] == target.get("player_index")
    ):
        recipient = target["instance_id"], target["runtime_id"]
    elif target.get("kind") == "none":
        recipient = None
    else:
        return None
    return (state["session"], key, pose["runtime_id"]), actor, recipient


def _activation_details(state, row, identity, recipient):
    """Compare the C transition with the independently reconstructed opening if recorded."""
    edge = state.get("telos_activation")
    if edge is None:
        return {}
    source = edge.get("sample_sequence")
    stamp = edge.get("observed_ns")
    if (
        edge.get("valid") is not True
        or edge.get("reason") != 0
        or type(source) is not int
        or type(row.get("frame_sequence")) is not int
        or not 0 < source <= row["frame_sequence"]
        or type(stamp) is not int
        or type(row.get("observed_ns")) is not int
        or stamp > row["observed_ns"]
        or edge.get("game_tick") != row["game_tick"]
        or (edge.get("instance_id"), edge.get("runtime_id")) != identity[1:]
        or (edge.get("player_instance_id"), edge.get("player_index")) != recipient
    ):
        return {"native_activation_matched": False}
    return {
        "native_activation_matched": True,
        "activation_frame": source,
        "activation_age_at_sample_ns": row["observed_ns"] - stamp,
    }


class OpeningWindows:
    """Follow a single dormant-to-active lifetime through its first special."""

    def __init__(self):
        self._reset()

    def _reset(self):
        self.identity = self.recipient = None
        self.wake = self.activation = self.forecast = None
        self.pending = None
        self.marks = []
        self.last_tick = self.last_cue = None
        self.autos = 0

    def _finish_hit(self, reason):
        if self.pending is None:
            return []
        cue, tick, stamp = self.pending
        self.pending = None
        mark = self.marks[0] if len(self.marks) == 1 else None
        self.marks = []
        if not mark or reason:
            return [
                dict(
                    event="p1_window_closed",
                    cue_native_sequence=cue,
                    reason=reason or "no_unique_melee_mark",
                )
            ]
        hit = mark["hit"]
        delay = (hit["start_client_tick"] - stamp) & CLOCK_MASK
        return [
            dict(
                event="p1_impact_candidate",
                cue_native_sequence=cue,
                cue_tick=tick,
                impact_tick=mark["game_tick"],
                player_hit_sequence=mark["native_sequence"],
                delay_client_ticks=delay,
                within_observed_range=MIN_MARK_DELAY <= delay <= MAX_MARK_DELAY,
                amount=hit["amount"],
                overhead_at_sample=mark.get("overhead_at_sample"),
                prayer_request_sequence=mark.get("prayer_request_sequence"),
                prayer_ack_sequence=mark.get("prayer_ack_sequence"),
                attacker_verified=False,
                protection_verified=None,
            )
        ]

    def clear(self, reason):
        """Invalidate unanswered forecasts rather than crossing a gap or actor change."""
        results = self._finish_hit(reason)
        self._reset()
        return results

    def step(self, state, row):
        """Consume a source row once. A tick boundary closes the entire preceding hit tick."""
        event = row["event"]
        if event in ("queue_loss", "encounter_reset", "attempt_ended"):
            return self.clear(event)
        if event not in ("state", "received_tick", "npc_animation", "player_hitmark"):
            return []
        if self.identity is None and (
            event != "npc_animation"
            or row.get("animation_id") != WAKE
            or row.get("config_id") != DORMANT
        ):
            return []
        context = _context(state)
        tick = row.get("game_tick")
        if context is None or type(tick) is not int:
            return self.clear("missing_native_context")
        identity, actor, recipient = context
        if self.identity is not None and (
            self.identity != identity or not self.last_tick <= tick <= self.last_tick + 1
        ):
            return self.clear("session_actor_or_tick_gap")
        self.last_tick = tick
        results = []
        if (
            self.wake is not None
            and self.activation is None
            and tick > self.wake[1] + WAKE_OBSERVED_DELAY
        ):
            return self.clear("wake_window_elapsed")
        if self.pending and tick > self.pending[1] + 1:
            results.extend(self._finish_hit(None))

        if event == "state" and self.wake is not None and self.activation is None:
            if (
                actor[0] == ACTIVE
                and recipient
                and type(actor[1]) is int
                and type(actor[2]) is int
                and 0 < actor[1] <= actor[2]
                and actor[2] > 1
            ):
                self.activation = tick
                self.recipient = recipient
                self.forecast = tick + 1
                results.append(
                    dict(
                        event="p1_wake_candidate",
                        cue_native_sequence=self.wake[0],
                        dormant_tick=self.wake[1],
                        active_target_tick=tick,
                        observed_delay_ticks=tick - self.wake[1],
                        target_cycle_candidate_tick=tick,
                        next_auto_candidate_tick=self.forecast,
                        player_target_observed=state.get("combat_target"),
                        input_issued=False,
                        **_activation_details(state, row, identity, recipient),
                    )
                )
        if self.activation is not None and (
            actor[0] != ACTIVE
            or (
                recipient != self.recipient
                and not (
                    recipient is None and self.autos == OPENING_AUTOS and tick == self.forecast
                )
            )
        ):
            return results + self.clear("target_or_form_changed")
        if event not in ("npc_animation", "player_hitmark"):
            return results
        if (
            row.get("same_session") is not True
            or type(row.get("frame_sequence")) is not int
            or row.get("source_frame_sequence") != row["frame_sequence"]
        ):
            return results + self.clear("unmatched_source")
        if event == "player_hitmark":
            hit = row["hit"]
            if self.pending and tick == self.pending[1] + 1 and hit.get("type_id") == MELEE_MARK:
                if type(hit.get("start_client_tick")) is not int:
                    return results + self.clear("missing_hit_clock")
                self.marks.append(row)
            return results
        if row.get("instance_id") != identity[1]:
            return results
        cue = row["native_sequence"]
        stamp, now = row.get("application_stamp"), row.get("client_logic_tick")
        if (
            row.get("config_id") != actor[0]
            or type(cue) is not int
            or type(stamp) is not int
            or type(now) is not int
            or not 0 <= stamp <= CLOCK_MASK
            or (now - stamp) & CLOCK_MASK > MAX_STAMP_AGE
        ):
            return results + self.clear("stale_or_wrong_actor")
        if self.last_cue is not None and cue <= self.last_cue:
            return results
        self.last_cue = cue
        animation = row["animation_id"]
        if animation == WAKE:
            if actor[0] == DORMANT and not recipient and self.wake is None:
                self.identity = identity
                self.wake = cue, tick
            return results
        if self.activation is None:
            return results
        if animation == TENDRILS:
            results.append(
                dict(
                    event="p1_tendrils_candidate",
                    cue_native_sequence=cue,
                    opening_autos=self.autos,
                    forecast_tick=self.forecast if self.autos == OPENING_AUTOS else None,
                    observed_tick=tick,
                    target_cleared=recipient is None,
                    input_issued=False,
                )
            )
            return results + self.clear("tendrils")
        if (
            animation != MELEE_AUTO_SEQUENCE
            or recipient is None
            or row.get("target_at_sample") != _lookup(state["telos_targets"], identity[1])["target"]
            or self.autos >= OPENING_AUTOS
            or self.pending is not None
        ):
            return results + self.clear("opening_pattern_changed")
        self.autos += 1
        self.pending = cue, tick, stamp
        results.append(
            dict(
                event="p1_melee_candidate",
                cue_native_sequence=cue,
                number=self.autos,
                forecast_tick=self.forecast,
                observed_tick=tick,
                impact_candidate_tick=tick + 1,
                next_candidate_tick=tick + AUTO_INTERVAL,
                next_candidate="melee" if self.autos < OPENING_AUTOS else "tendrils",
                protection_candidate="melee",
                prayer_check_window=None,
                input_issued=False,
            )
        )
        self.forecast = tick + AUTO_INTERVAL
        return results
