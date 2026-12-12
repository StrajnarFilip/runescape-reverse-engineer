"""Public ABI and binding checks that do not need a running RS3 client."""

import ctypes
import io
import time
import unittest
from unittest.mock import patch

from rs3_reader.native import (
    SIZED_STRUCTURES,
    Ability,
    Event,
    Hazard,
    HazardFlags,
    HazardInfo,
    Hit,
    HitState,
    Info,
    Item,
    ItemEvent,
    NPC,
    Player,
    PlayerHitEvent,
    Position,
    Reader,
    Result,
    Status,
    library_path,
    load_library,
)
from rs3_reader.telemetry import NativeTelemetry, SnapshotEvents

# A PID that never belongs to a running client.
ABSENT_PID = 0xFFFFFFFF


@unittest.skipUnless(library_path().is_file(), "Build rs3_native to run ABI tests")
class NativeLibraryTests(unittest.TestCase):
    def test_scene_query_records_survive_attempt_log_deltas_without_classification(self):
        from rs3_reader.bot.telemetry_attempt import TelemetryAttemptLog, read_attempt_records

        info = HazardInfo(status=Status.PARTIAL, count=1, candidate_count=1)
        entry = Hazard(config_id=999999, flags=HazardFlags.TILE | HazardFlags.SCENE_LOCATION)
        entry.tile = Position(1, 100, 200, 0)
        with Reader(pid=ABSENT_PID, worker_hz=0) as reader:
            telemetry = NativeTelemetry(reader=reader, scene_location_radius=8)
            with patch.object(reader, "read_scene_locations", return_value=(info, (entry,))):
                first = telemetry.sample()
            info.count = 0
            info.candidate_count = 0
            with patch.object(reader, "read_scene_locations", return_value=(info, ())):
                second = telemetry.sample()
        candidate = first["scene_locations"]["entries"][0]
        self.assertEqual(candidate["config_id"], 999999)
        self.assertEqual(candidate["tile"], {"x": 100, "y": 200, "plane": 0})
        self.assertFalse(candidate["validated"])
        self.assertFalse(candidate["identity_validated"])
        self.assertEqual(candidate["kind"], "unknown")
        self.assertIsNone(candidate["dangerous"])
        self.assertEqual(second["scene_locations"]["entries"], [])
        stream = io.StringIO()
        log = TelemetryAttemptLog(stream)
        records = [{"telemetry": first}, {"telemetry": second}]
        for record in records:
            log.record(record)
        stream.seek(0)
        self.assertEqual(list(read_attempt_records(stream)), records)

    def test_scene_query_rejects_invalid_radius_and_unavailable_frame(self):
        with Reader(pid=ABSENT_PID, worker_hz=0) as reader:
            sequence = reader.info.sequence
            for value in (0, 25, -1, True, 1.5, "8"):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    reader.read_scene_locations(value)
            with self.assertRaises(RuntimeError):
                reader.read_scene_locations(8)
            self.assertEqual(reader.info.sequence, sequence)

    def test_current_snapshot_serialization_never_samples_drains_or_closes_borrowed_reader(self):
        from contextlib import ExitStack

        with Reader(pid=ABSENT_PID, worker_hz=0) as reader:
            reader.sample()
            telemetry = NativeTelemetry(reader=reader, scene_location_radius=8)
            events = SnapshotEvents((), 1, (), 2, (), 3, (), 4)
            with ExitStack() as stack:
                calls = [
                    stack.enter_context(
                        patch.object(
                            reader,
                            name,
                            side_effect=AssertionError("Unexpected acquisition: " + name),
                        )
                    )
                    for name in (
                        "sample",
                        "drain_events",
                        "drain_npc_action_events",
                        "drain_player_hit_events",
                        "drain_item_events",
                        "close",
                        "read_scene_locations",
                    )
                ]
                record = telemetry.record_current(events)
                telemetry.close()
                for call in calls:
                    call.assert_not_called()
            self.assertEqual(record["observed_ns"], reader.info.monotonic_ns)
            self.assertEqual(record["native"]["sample_sequence"], reader.info.sequence)
            self.assertEqual(record["npc_action_events_lost"], 2)
            self.assertEqual(record["hit_splats"]["events_lost"], 1)
            self.assertEqual(record["player_hit_splats"]["events_lost"], 3)
            self.assertEqual(record["inventory_changes"]["events_lost"], 4)
            self.assertIsNone(record["inventory"]["slots"])

    def test_metadata_lookup_has_no_live_inventory_identity_and_does_not_sample(self):
        with Reader(pid=ABSENT_PID, worker_hz=0) as reader:
            sequence = reader.info.sequence
            for invalid in (-1, True, 0x80000000, "49027"):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    reader.describe_item(invalid)
            with self.assertRaises(RuntimeError):
                reader.describe_item(0x7FFFFFFF)
            self.assertEqual(reader.info.sequence, sequence)

    def test_structure_sizes_and_field_offsets_match_the_c_abi(self):
        library = load_library()
        for structure_id, structure in SIZED_STRUCTURES.items():
            self.assertEqual(library.rs3_sizeof(structure_id), ctypes.sizeof(structure))
        self.assertEqual(Info.message.offset, 192)
        self.assertEqual(Player.gcd_reason.offset, 132)
        self.assertEqual(NPC.name.offset, 48)
        self.assertEqual(Event.hit.offset, 48)
        self.assertEqual(Event.name.offset, 88)
        self.assertEqual(Item.name.offset, 60)
        self.assertEqual(Ability.name.offset, 64)
        self.assertEqual(ItemEvent.before.offset, 40)
        self.assertEqual(ItemEvent.after.offset, 232)
        self.assertEqual(Position.plane.offset, 12)

    def test_missing_process_produces_null_values_and_closes(self):
        telemetry = NativeTelemetry(pid=ABSENT_PID, worker_hz=100)
        try:
            time.sleep(0.03)
            record = telemetry.sample(True)
            self.assertEqual(record["status"], "unavailable")
            self.assertIsNone(record["health"])
            self.assertIsNone(record["adrenaline_percent"])
            self.assertIsNone(record["npcs"])
            self.assertIsNone(record["position"])
            self.assertIsNone(record["inventory"]["slots"])
            self.assertEqual(record["equipment"]["configuration"], "unknown")
            self.assertEqual(record["abilities"]["entries"], [])
            self.assertEqual(telemetry.reader.drain_item_events(), ([], 0))
            self.assertGreater(record["native"]["sample_sequence"], 0)
            self.assertGreaterEqual(record["native"]["snapshot_age_ms"], 0)
            self.assertLess(record["native"]["snapshot_age_ms"], 1000)
            self.assertEqual(telemetry.reader.drain_events(), ([], 0))
        finally:
            telemetry.close()
        telemetry.close()
        with self.assertRaises(RuntimeError):
            telemetry.sample()

    def test_queued_player_hit_preserves_identity_after_frame_failure(self):
        telemetry = NativeTelemetry(pid=ABSENT_PID, worker_hz=0)
        event = PlayerHitEvent(
            sequence=7,
            observed_ns=123456,
            sample_sequence=9,
            scene_epoch=3,
            process_creation_time=100,
            instance_id=4,
            pid=22,
            player_index=5,
            hit=Hit(type_id=133, amount=224, state=HitState.ACTIVE),
        )
        try:
            with patch.object(
                telemetry.reader, "drain_player_hit_events", return_value=([event], 2)
            ):
                record = telemetry.sample()
            channel = record["player_hit_splats"]
            self.assertEqual(channel["status"], "unavailable")
            self.assertEqual(channel["hits"], [])
            self.assertEqual(channel["events_lost"], 2)
            self.assertIsNone(channel["attacker_identity"])
            hit = channel["newly_observed"][0]
            provenance = (
                hit["pid"],
                hit["process_creation_time"],
                hit["instance_id"],
                hit["scene_epoch"],
            )
            self.assertEqual(provenance, (22, 100, 4, 3))
            timing = (hit["observed_ns"], hit["sample_sequence"], hit["amount"])
            self.assertEqual(timing, (123456, 9, 224))
        finally:
            telemetry.close()

    def test_synchronous_sampling_and_the_worker_are_exclusive(self):
        with Reader(pid=ABSENT_PID, worker_hz=0) as reader:
            library = reader.library
            self.assertEqual(reader.sample()[0].status, Status.UNAVAILABLE)
            self.assertEqual(library.rs3_start(reader.context, 100), Result.OK)
            self.assertEqual(library.rs3_sample(reader.context, reader.snapshot), Result.STATE)
            self.assertEqual(library.rs3_start(reader.context, 100), Result.STATE)
            self.assertEqual(library.rs3_stop(reader.context), Result.OK)
            self.assertEqual(library.rs3_stop(reader.context), Result.OK)
            self.assertEqual(reader.sample()[0].status, Status.UNAVAILABLE)


if __name__ == "__main__":
    unittest.main()
