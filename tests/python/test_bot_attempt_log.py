"""Preserve native observations and controller outcomes through compact logging."""

import copy
import io
import json
import unittest
from contextlib import ExitStack
from unittest.mock import patch

from rs3_reader.bot.attempt_log import AttemptLog
from rs3_reader.bot.healing import health_interval
from rs3_reader.bot.telemetry_attempt import TelemetryAttemptLog, read_attempt_records
from rs3_reader.native import (
    Event,
    ItemChange,
    ItemEvent,
    NPCFlags,
    NPCHitEvent,
    NPCHitFlags,
    PlayerHitEvent,
    Reader,
    SpatialFlags,
    SpatialTargetKind,
    library_path,
)
from rs3_reader.prayer import Prayer
from rs3_reader.telemetry import event_record, extend_encounter_record


class HealthIntervalTests(unittest.TestCase):
    def setUp(self):
        self.mark = dict(
            event="npc_hitmark",
            native_sequence=1,
            frame_sequence=15,
            source_frame_sequence=15,
            source_scene_epoch=4,
            source_game_tick=119,
            same_session=True,
            adjacent_recipient_sample=True,
            overhead_at_sample="soul_split",
            prayer_ack_sequence=10,
            sample_interval_ns=28_000_000,
            previous_player_hp=7100,
            player_hp_at_sample=7120,
            player_max_hp_at_sample=10400,
            sample_hp_delta=20,
            hit={"state": "active"},
        )

    def test_isolated_positive_sample_is_never_an_attributed_heal(self):
        row = health_interval([self.mark])
        self.assertTrue(row["isolated_positive_sample"])
        self.assertEqual(row["prayer_ack_sequence"], 10)
        self.assertIsNone(row["heal_verified"])
        self.assertIsNone(health_interval([{"event": "npc_hitmark"}]))

    def test_multiple_hits_keep_only_one_delta_and_dont_infer_a_heal(self):
        second = dict(self.mark, native_sequence=2)
        incoming = dict(self.mark, event="player_hitmark", native_sequence=3)
        row = health_interval([self.mark, second, incoming, {"event": "inventory_change"}])
        self.assertEqual(row["sample_hp_delta"], 20)
        self.assertEqual(row["npc_hit_sequences"], [1, 2])
        self.assertEqual(row["player_hit_sequences"], [3])
        self.assertFalse(row["isolated_positive_sample"])
        self.assertCountEqual(
            row["reasons"],
            ["multiple_npc_marks", "concurrent_player_mark", "concurrent_inventory_change"],
        )

    def test_unknown_stale_or_conflicting_samples_provide_no_hp_delta(self):
        for change in (
            dict(same_session=False),
            dict(source_frame_sequence=14),
            dict(adjacent_recipient_sample=False),
            dict(sample_interval_ns=150_000_001),
            dict(previous_player_hp=None),
            dict(sample_hp_delta=120),
        ):
            row = health_interval([dict(self.mark, **change)])
            self.assertIsNone(row["sample_hp_delta"])
            self.assertIsNone(row["prayer_ack_sequence"])
        for other in ({"event": "queue_loss"}, dict(self.mark, overhead_at_sample="melee")):
            row = health_interval([self.mark, other])
            self.assertIsNone(row["sample_hp_delta"])


@unittest.skipUnless(library_path().is_file(), "Build rs3_native to run ABI tests")
class NativeAttemptLogTests(unittest.TestCase):
    def test_activation_frame_is_absolute_in_telemetry_and_relative_in_attempts(self):
        stream = io.StringIO()
        attempt = AttemptLog(stream, mode="observation", enrage=300, monotonic_ns=lambda: 100)
        with Reader(pid=0xFFFFFFFF, worker_hz=0) as reader:
            info, *_ = reader.sample()
            edge = reader.telos_activation
            edge.valid, edge.reason, edge.sample_sequence = 1, 0, 2822
            edge.observed_ns, edge.game_tick = 500, 508
            edge.instance_id, edge.runtime_id = 1, 62
            edge.player_instance_id, edge.player_index = 1, 306
            record = extend_encounter_record({}, reader)["encounter"]["telos_activation"]
            for sequence in (2825, 2826, 2827):
                info.sequence = sequence
                if sequence == 2827:
                    edge.valid, edge.reason = 0, 1
                attempt.frame(reader, info, phase=1, actions=[], action_loss=0, hits=[], hit_loss=0)
        events = [
            row["changes"]["telos_activation"]
            for row in map(json.loads, stream.getvalue().splitlines())
            if "telos_activation" in row.get("changes", {})
        ]
        self.assertEqual(record["observed_ns"], 500)
        self.assertEqual(events, [dict(record, observed_ns=400), {"valid": False, "reason": 1}])

    def test_telos_target_changes_without_animation_require_matching_actor_and_plane(self):
        stream = io.StringIO()
        attempt = AttemptLog(stream, mode="observation", enrage=300)
        with Reader(pid=0xFFFFFFFF, worker_hz=0) as reader:
            info, *_ = reader.sample()
            info.npc_count = reader.spatial.npc_count = 1
            reader.position.valid = 1
            npc, pose = reader.npcs[0], reader.npc_spatial[0]
            npc.instance_id = pose.instance_id = 7
            npc.runtime_id = pose.runtime_id = 62
            npc.config_id, npc.flags = 22892, NPCFlags.CONFIG
            pose.valid_mask = SpatialFlags.TILE | SpatialFlags.SAME_WORLD | SpatialFlags.TARGET
            pose.target_kind = SpatialTargetKind.NONE
            for sequence, (runtime, plane) in enumerate(((62, 0), (63, 0), (62, 0), (62, 1)), 1):
                info.sequence = sequence
                pose.runtime_id, pose.tile.plane = runtime, plane
                attempt.frame(reader, info, phase=1, actions=[], action_loss=0, hits=[], hit_loss=0)
        targets = [
            row["changes"]["telos_targets"]["7"]
            for row in map(json.loads, stream.getvalue().splitlines())
            if "telos_targets" in row.get("changes", {})
        ]
        self.assertEqual([entry["target"] for entry in targets], [{"kind": "none"}, None] * 2)
        self.assertEqual(targets[1]["reason"], "source_pose_unavailable")

    def test_only_a_newer_same_session_frame_links_both_hit_queues_to_a_switch(self):
        stream = io.StringIO()
        now = 100
        attempt = AttemptLog(stream, mode="practice", enrage=300, monotonic_ns=lambda: now)
        with Reader(pid=0xFFFFFFFF, worker_hz=0) as reader:
            info, *_ = reader.sample()
            info.pid, info.process_creation_time = 22, 33
            reader.combat.scene_epoch = 9

            def sample(sequence, overhead, player_hits=(), npc_hits=()):
                info.monotonic_ns = now
                info.sequence = sequence
                with (
                    patch.object(reader, "drain_events", return_value=(npc_hits, 0)),
                    patch.object(reader, "active_prayer", return_value=overhead),
                ):
                    attempt.frame(
                        reader,
                        info,
                        phase=1,
                        actions=[],
                        action_loss=0,
                        hits=player_hits,
                        hit_loss=0,
                    )

            sample(10, Prayer.MELEE)
            now = 180
            attempt.write(
                "prayer_flick_sent",
                prayer="soul_split",
                dispatch_started_ns=10,
                dispatch_returned_ns=60,
                cue_native_sequence=72,
            )
            attempt.observe_prayer(181, "soul_split")
            self.assertIsNotNone(attempt.pending_prayer)
            now = 200
            source = dict(
                pid=22,
                process_creation_time=33,
                scene_epoch=9,
                sample_sequence=11,
                observed_ns=200,
                sequence=1,
            )
            incoming = PlayerHitEvent(**source)
            outgoing = NPCHitEvent(
                **source,
                active_prayer=Prayer.SOUL_SPLIT,
                flags=NPCHitFlags.ADJACENT,
                previous_sample_ns=100,
            )
            sample(11, Prayer.SOUL_SPLIT, [incoming], [outgoing])
            now = 220
            attempt.write("prayer_flick_sent", prayer="melee", cue_native_sequence=73)
            reader.combat.scene_epoch = 10
            now = 260
            sample(12, Prayer.MELEE)
        rows = list(map(json.loads, stream.getvalue().splitlines()))
        evidence = [row for row in rows if row["event"] == "soul_split_evidence"]
        self.assertEqual(len(evidence), 1)
        self.assertIsNone(evidence[0]["sample_hp_delta"])
        outcomes = [row for row in rows if row["event"] == "prayer_flick_outcome"]
        self.assertEqual([row["outcome"] for row in outcomes], ["acknowledged", "session_changed"])
        self.assertEqual(outcomes[0]["acknowledgement_delay_ns"], 40)
        self.assertEqual(outcomes[0]["sent_frame_sequence"], 10)
        self.assertEqual(outcomes[0]["frame_sequence"], 11)
        self.assertIsNone(outcomes[1]["acknowledgement_delay_ns"])
        for event in ("npc_hitmark", "player_hitmark"):
            mark = next(row for row in rows if row["event"] == event)
            self.assertEqual(mark["prayer_request_sequence"], outcomes[0]["request_sequence"])
            self.assertEqual(mark["prayer_ack_sequence"], outcomes[0]["sequence"])
            self.assertEqual(mark["prayer_ack_observed_ns"], 100)

    def test_npc_hits_keep_source_prayer_tick_hp_and_separate_clocks(self):
        stream = io.StringIO()
        origin = 2_000_000_000
        unix_ns = 1_800_000_000_000_000_000
        flags = (
            NPCHitFlags.ADJACENT
            | NPCHitFlags.PLAYER_HP
            | NPCHitFlags.PLAYER_MAX_HP
            | NPCHitFlags.PREVIOUS_HP
            | NPCHitFlags.GAME_TICK
        )
        event = NPCHitEvent(
            sequence=7,
            sample_sequence=4,
            scene_epoch=9,
            observed_ns=origin + 30_000_000,
            observed_at_ns=unix_ns,
            previous_sample_ns=origin + 20_000_000,
            active_prayer=Prayer.SOUL_SPLIT,
            config_id=22891,
            game_tick=45,
            logic_tick=1234,
            player_hp=8450,
            previous_player_hp=8200,
            player_max_hp=10400,
            flags=flags,
        )
        with Reader(pid=0xFFFFFFFF, worker_hz=0) as reader:
            info, *_ = reader.sample()
            info.pid, info.process_creation_time = 22, 33
            event.pid, event.process_creation_time = 22, 33
            reader.combat.scene_epoch = 10
            attempt = AttemptLog(
                stream, mode="observation", enrage=None, monotonic_ns=lambda: origin
            )
            with patch.object(reader, "drain_events", return_value=([event], 1)):
                attempt.frame(
                    reader, info, phase=None, actions=[], action_loss=0, hits=[], hit_loss=0
                )
        rows = [json.loads(line) for line in stream.getvalue().splitlines()]
        row = next(item for item in rows if item["event"] == "npc_hitmark")
        self.assertEqual(row["event_timestamp_ns"], unix_ns)
        self.assertEqual(row["observed_ns"], 30_000_000)
        self.assertEqual(row["sample_interval_ns"], 10_000_000)
        self.assertTrue(row["same_process"])
        self.assertFalse(row["same_session"])
        self.assertEqual(row["source_frame_sequence"], 4)
        self.assertEqual(row["source_game_tick"], 45)
        self.assertEqual(row["overhead_at_sample"], "soul_split")
        self.assertEqual(row["sample_hp_delta"], 250)
        self.assertEqual(event_record(event)["observed_ns"], origin + 30_000_000)
        self.assertEqual(event_record(event)["sample_hp_delta"], 250)
        event.flags = NPCHitFlags.PLAYER_HP
        self.assertIsNone(event_record(event)["sample_hp_delta"])
        self.assertIsNone(event_record(event)["source_game_tick"])
        self.assertIsNone(event_record(Event(observed_at_ns=unix_ns))["observed_ns"])
        self.assertIsNone(event_record(Event())["overhead_at_sample"])

    def test_frame_drains_each_queue_once_and_preserves_unknown_initial_inventory(self):
        stream = io.StringIO()
        with Reader(pid=0xFFFFFFFF, worker_hz=0) as reader:
            reader.sample()
            info = reader.info
            attempt = AttemptLog(stream, mode="observation", enrage=None)
            names = (
                "drain_npc_action_events",
                "drain_player_hit_events",
                "drain_events",
                "drain_item_events",
            )
            with ExitStack() as stack:
                drains = {
                    name: stack.enter_context(
                        patch.object(reader, name, wraps=getattr(reader, name))
                    )
                    for name in names
                }
                actions, action_loss = reader.drain_npc_action_events()
                hits, hit_loss = reader.drain_player_hit_events()
                attempt.frame(
                    reader,
                    info,
                    phase=None,
                    actions=actions,
                    action_loss=action_loss,
                    hits=hits,
                    hit_loss=hit_loss,
                )
                for drain in drains.values():
                    drain.assert_called_once_with()
            self.assertEqual(attempt.inventory_events, [])
            self.assertEqual(attempt.inventory_lost, 0)
        rows = [json.loads(line) for line in stream.getvalue().splitlines()]
        initial = next(row["changes"] for row in rows if row["event"] == "state")
        self.assertIsNone(initial["inventory"])
        self.assertIsNone(initial["equipment"])
        self.assertIsNone(initial["hp"])
        self.assertEqual([row["sequence"] for row in rows], list(range(1, len(rows) + 1)))

    def test_inventory_wall_clock_identity_and_loss_are_preserved(self):
        stream = io.StringIO()
        event = ItemEvent(
            sequence=91,
            observed_at_ns=1_800_000_000_000_000_000,
            pid=22,
            process_creation_time=33,
            kind=ItemChange.DOSES_CHANGED,
        )
        event.before.item_id, event.after.item_id = 49027, 49025
        event.before.doses, event.after.doses = 6, 5
        with Reader(pid=0xFFFFFFFF, worker_hz=0) as reader:
            reader.sample()
            info = reader.info
            attempt = AttemptLog(stream, mode="observation", enrage=None)
            with patch.object(reader, "drain_item_events", return_value=([event], 2)) as drain:
                attempt.frame(
                    reader, info, phase=None, actions=[], action_loss=0, hits=[], hit_loss=0
                )
                drain.assert_called_once_with()
            self.assertEqual(attempt.inventory_events, [event])
        rows = [json.loads(line) for line in stream.getvalue().splitlines()]
        loss = next(row for row in rows if row["event"] == "queue_loss")
        self.assertEqual(loss["inventory_changes"], 2)
        change = next(row for row in rows if row["event"] == "inventory_change")
        self.assertEqual(change["native_sequence"], 91)
        self.assertEqual(change["event_timestamp_ns"], event.observed_at_ns)
        self.assertEqual(change["change"]["observed_at_ms"], 1_800_000_000_000)
        self.assertFalse(change["same_process"])
        self.assertEqual(change["change"]["after"]["doses"], 5)


class TelemetryAttemptLogTests(unittest.TestCase):
    def test_round_trip_preserves_unknowns_events_removals_and_numeric_types(self):
        records = [
            {"kind": "p1_preflight", "bindings": {"renewal": [2, 8, "PgDn"]}},
            {
                "kind": "supervised_p1",
                "observed_ns": 100000000,
                "telemetry": {
                    "timestamp_ms": 1234,
                    "native": {"sample_sequence": 10},
                    "freshness": {"client_logic_tick": 50},
                    "adrenaline_percent": {"value": 120.0, "reason": None},
                    "inventory": [{"item_id": 49079, "doses": 4}],
                    "npc_action_events": [{"sequence": 9, "animation_id": 28962}],
                    "npc_action_events_lost": 0,
                    "unknown": None,
                    "typed": True,
                },
                "events": [{"event": "action_attempted", "action": "renewal"}],
            },
        ]
        changed = copy.deepcopy(records[-1])
        changed["telemetry"]["native"]["sample_sequence"] = 11
        changed["telemetry"]["npc_action_events"] = []
        changed["telemetry"]["npc_action_events_lost"] = 1
        changed["telemetry"]["typed"] = 1  # Python equality must not erase a type change.
        del changed["telemetry"]["unknown"]
        records.extend([changed, copy.deepcopy(changed)])
        stream = io.StringIO()
        writer = TelemetryAttemptLog(stream, wall_clock_ns=lambda: 9000000)
        for record in records:
            writer.record(record)
        packets = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertIsNone(packets[0]["timestamp_ms"])
        self.assertEqual(packets[0]["timestamp_reason"], "source_timestamp_unavailable")
        self.assertEqual(packets[1]["timestamp_ms"], 1234)
        self.assertEqual(packets[1]["recorded_at_ms"], 9)
        self.assertEqual(packets[1]["client_logic_tick"], 50)
        self.assertEqual(packets[-1]["set"], [])
        reconstructed = list(read_attempt_records(io.StringIO(stream.getvalue())))
        self.assertEqual(reconstructed, records)
        self.assertIs(type(reconstructed[2]["telemetry"]["typed"]), int)
        reconstructed[-1]["telemetry"]["inventory"].clear()
        self.assertEqual(len(reconstructed[-2]["telemetry"]["inventory"]), 1)

    def test_record_owns_its_copy_and_rejects_nonfinite_values_before_writing(self):
        stream = io.StringIO()
        writer = TelemetryAttemptLog(stream)
        record = {"items": [{"doses": 4}]}
        writer.record(record)
        record["items"][0]["doses"] = 3
        writer.record(record)
        with self.assertRaises(ValueError):
            writer.record({"adrenaline": float("nan")})
        self.assertEqual(writer.sequence, 2)
        self.assertEqual(
            list(read_attempt_records(io.StringIO(stream.getvalue()))),
            [{"items": [{"doses": 4}]}, {"items": [{"doses": 3}]}],
        )

    def test_truncated_reordered_and_invalid_paths_are_rejected(self):
        stream = io.StringIO()
        writer = TelemetryAttemptLog(stream)
        writer.record({"items": [1]})
        writer.record({"items": [2]})
        packets = [json.loads(line) for line in stream.getvalue().splitlines()]
        for mutation in (
            lambda values: values.pop(0),
            lambda values: values[1].update(sequence=3),
            lambda values: values[1].update(set=[[["items", 4], 2]]),
            lambda values: values[1].update(remove=[["items", 0]]),
        ):
            changed = copy.deepcopy(packets)
            mutation(changed)
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                list(read_attempt_records(io.StringIO("\n".join(map(json.dumps, changed)))))


if __name__ == "__main__":
    unittest.main()
