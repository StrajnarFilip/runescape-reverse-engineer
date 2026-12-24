"""Supervisor watchdogs release a fake device; no game or hotkey is opened."""

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from types import ModuleType
from unittest.mock import patch

from rs3_reader.bot.actuator import RecordingActuator
from rs3_reader.bot.replay import replay
from rs3_reader.bot.supervisor import (
    DEFAULT_KILL_KEY,
    P1Attempt,
    Supervisor,
    create_shadow_supervisor,
    hotkey_codes,
    load_producers,
    readiness_record,
)
from rs3_reader.bot.world_state import WorldState

ROOT = Path(__file__).resolve().parents[2]
MS = 1_000_000


def row(sequence=1, time_ms=1000):
    return {
        "schema_version": 1,
        "source": "synthetic_fixture",
        "status": "available",
        "pid": 1,
        "process_creation_time": 2,
        "executable_sha256": "a" * 64,
        "monotonic_ms": time_ms,
        "native": {"sample_sequence": sequence, "snapshot_age_ms": 0},
        "combat": {"scene_epoch": 3},
        "npcs": {"status": "available", "entities": []},
        "npc_action_events": [],
        "npc_action_events_lost": 0,
        "hit_splats": {"newly_observed": [], "events_lost": 0},
        "player_hit_splats": {"newly_observed": [], "events_lost": 0},
        "inventory_changes": {"newly_observed": [], "events_lost": 0},
    }


def world(**kwargs):
    return WorldState.from_telemetry(row(**kwargs))


class HeldRecordingDevice(RecordingActuator):
    def __init__(self):
        super().__init__()
        self.held, self.closes = {"synthetic-held-key"}, 0

    def close(self):
        self.held.clear()
        self.closes += 1
        super().close()


class SupervisorTests(unittest.TestCase):
    def test_delayed_replay_does_not_make_old_result_fresh_again(self):
        record = row()
        record["encounter_result"] = {
            "value": {"kind": "kill", "id": "old", "validated": True},
            "age_ms": 100,
            "source": "synthetic_result",
        }
        value = WorldState.from_telemetry(record, now_ns=1100 * MS)
        controller, device = self.make()
        controller.step(value)
        self.assertEqual(controller.kills, 0)

    def make(self, **kwargs):
        device = HeldRecordingDevice()
        controller = Supervisor(actuator=device, **kwargs)
        self.addCleanup(controller.close)
        return controller, device

    def assert_stopped(self, controller, device, reason):
        self.assertTrue(controller.stopped)
        self.assertIn(reason, controller.reason)
        self.assertFalse(device.held)
        self.assertEqual(device.closes, 1)
        controller.step(world())
        self.assertEqual(device.closes, 1)

    def test_stale_snapshot_stops_and_releases(self):
        controller, device = self.make(native_clock=lambda: 1300 * MS)
        controller.step(world())
        self.assert_stopped(controller, device, "stale")

    def test_all_four_native_queue_gaps_and_unknown_counters_stop(self):
        for section in (
            "npc_action_events_lost",
            "hit_splats",
            "player_hit_splats",
            "inventory_changes",
        ):
            for loss in (None, 1):
                record = row()
                if section == "npc_action_events_lost":
                    record[section] = loss
                else:
                    record[section]["events_lost"] = loss
                controller, device = self.make()
                controller.step(WorldState.from_telemetry(record))
                self.assert_stopped(controller, device, "event_queue_loss")

    def test_process_scene_and_build_changes_stop(self):
        for key in ("pid", "process_creation_time", "epoch", "executable_sha256"):
            controller, device = self.make()
            controller.step(world())
            record = row(2, 1010)
            if key == "epoch":
                record["combat"]["scene_epoch"] = 4
            elif key == "executable_sha256":
                record[key] = "b" * 64
            else:
                record[key] += 1
            controller.step(WorldState.from_telemetry(record))
            self.assert_stopped(controller, device, "changed")

    def test_lost_focus_and_kill_switch_stop(self):
        for options, reason in (
            ({"focus_checker": lambda _: False}, "focus"),
            ({"kill_switch": lambda: True}, "kill_switch"),
        ):
            controller, device = self.make(**options)
            controller.step(world())
            self.assert_stopped(controller, device, reason)

    def test_planner_fault_stops_before_dispatch(self):
        class FaultProducer:
            last_report = None

            def step(self, value):
                self.last_report = SimpleNamespace(fault="planner_fault")
                return ()

        controller, device = self.make(producers={"prayer": FaultProducer()})
        controller.step(world())
        self.assert_stopped(controller, device, "producer_fault:prayer")

    def test_unknown_telos_sequence_never_becomes_safe_by_default(self):
        record = row()
        record["npcs"]["entities"] = [{"instance_id": 4, "config_id": 22891, "name": "Telos"}]
        record["npc_action_events"] = [
            {
                "pid": 1,
                "process_creation_time": 2,
                "scene_epoch": 3,
                "instance_id": 4,
                "action_sequence": 999,
            }
        ]
        controller, device = self.make()
        controller.step(WorldState.from_telemetry(record))
        self.assert_stopped(controller, device, "unknown_telos_sequence")
        controller, device = self.make(attack_validator=lambda *_: True)
        controller.step(WorldState.from_telemetry(record))
        self.assertFalse(controller.stopped)

    def test_arbiter_confirmation_timeout_stops_and_releases(self):
        device = HeldRecordingDevice()

        class FakeArbiter:
            actuator = device

            def step(self, value, proposals):
                return SimpleNamespace(fault="confirmation_timeout")

            def close(self):
                self.actuator.close()

        controller = Supervisor(actuator=device, arbiter=FakeArbiter())
        self.addCleanup(controller.close)
        controller.step(world())
        self.assert_stopped(controller, device, "confirmation_timeout")

    def test_real_arbiter_reported_transport_fault_stops_the_supervisor(self):
        from rs3_reader.bot.arbiter import Arbiter
        from rs3_reader.bot.intents import ActionLane, ActivateAbility, Evidence, Intent, Priority

        record = row()
        record.update(
            health={"current": 8000, "max": 10000},
            gcd={"remaining_ms": 0, "reason": None},
            game_tick={"value": {"index": 20}, "age_ms": 0, "source": "synthetic_tick"},
            abilities={
                "status": "available",
                "entries": [
                    {
                        "struct_id": 10,
                        "castable": True,
                        "cooldown": {"remaining_ms": 0, "reason": None},
                    },
                ],
            },
        )
        value = WorldState.from_telemetry(record)

        class FaultRecordingDevice(RecordingActuator):
            def __init__(self):
                super().__init__(clock=lambda: value.now_ns, accept=False)
                self.fault, self.closes = None, 0
                self.held = {"synthetic-held-key"}

            def send(self, proposal):
                result = super().send(proposal)
                self.fault = "synthetic_transport_uncertain"
                return result

            def close(self):
                self.held.clear()
                self.closes += 1
                super().close()

        device = FaultRecordingDevice()
        proposal = Intent(
            "fault-test",
            "rotation",
            ActivateAbility(10),
            Priority.ROTATION,
            ActionLane.GCD,
            value.now_ns,
            value.now_ns + 100 * MS,
            value.session,
            value.sample_sequence,
            (Evidence("health", value.player.health.current),),
            value.observed_ns,
        )
        arbiter = Arbiter(device, clock=lambda: value.now_ns, enabled=True)
        controller = Supervisor(
            actuator=device,
            arbiter=arbiter,
            native_clock=lambda: value.now_ns,
            producers={"rotation": SimpleNamespace(step=lambda current: (proposal,))},
        )
        self.addCleanup(controller.close)
        controller.step(value)
        self.assert_stopped(controller, device, "actuator_fault:synthetic_transport_uncertain")
        self.assertEqual(len(device.attempts), 1)
        self.assertFalse(device.attempts[0].result.accepted)
        self.assertFalse(controller.last_log["input_sent"])

    def test_clock_regression_stops(self):
        controller, device = self.make()
        controller.step(world())
        controller.step(world(sequence=2, time_ms=900))
        self.assert_stopped(controller, device, "regressed")

    def test_wall_time_and_verified_kill_caps_are_normal_stops(self):
        clock = [0]
        controller, device = self.make(wall_clock=lambda: clock[0], maximum_seconds=10)
        clock[0] = 10
        controller.step(world())
        self.assert_stopped(controller, device, "wall_time_cap")
        self.assertEqual(controller.watchdog_trips, [])
        controller, device = self.make(maximum_kills=1)
        record = row()
        record["encounter_result"] = {
            "value": {"kind": "kill", "id": "synthetic-kill", "validated": True},
            "age_ms": 0,
            "source": "synthetic_confirmed_result",
        }
        controller.step(WorldState.from_telemetry(record))
        self.assert_stopped(controller, device, "kill_count_cap")
        self.assertEqual(controller.report()["verified_kills"], 1)
        self.assertEqual(controller.report()["kill_reports"][0]["verified"], True)

    def test_npc_zero_health_and_unvalidated_result_do_not_count_kills(self):
        record = row()
        record["npcs"]["entities"] = [{"instance_id": 4, "name": "Telos", "health": {"current": 0}}]
        record["encounter_result"] = {
            "value": {"kind": "kill", "id": "unmapped", "validated": False},
            "age_ms": 0,
            "source": "guide_lead",
        }
        controller, device = self.make()
        controller.step(WorldState.from_telemetry(record))
        self.assertEqual(controller.kills, 0)

    def test_verified_death_and_missing_postconditions_are_not_success(self):
        controller, device = self.make()
        record = row()
        record["encounter_result"] = {
            "value": {"kind": "death", "id": "synthetic-death", "validated": True},
            "age_ms": 0,
            "source": "synthetic_confirmed_result",
        }
        controller.step(WorldState.from_telemetry(record))
        self.assert_stopped(controller, device, "player_death")
        self.assertEqual(controller.deaths, 1)

    def test_assist_full_and_nonrecording_shadow_backends_are_blocked(self):
        with self.assertRaises(ValueError):
            load_producers(("unmapped_producer",))
        for mode in ("assist", "full"):
            with self.assertRaisesRegex(ValueError, "track L"):
                Supervisor(mode=mode)
        with self.assertRaisesRegex(ValueError, "recording"):
            Supervisor(actuator=object())

    def test_hotkey_is_configurable_without_registering_os_input(self):
        self.assertEqual(DEFAULT_KILL_KEY, "Ctrl+Shift+F12")
        self.assertEqual(hotkey_codes("Ctrl+Alt+Pause"), (0x4003, 0x13))
        self.assertEqual(hotkey_codes("Ctrl+Shift+F12"), (0x4006, 0x7B))
        for label in ("F1", "Ctrl+Ctrl+Pause", "Ctrl+Anything"):
            with self.assertRaises(ValueError):
                hotkey_codes(label)

    def test_replay_capture_and_cli_never_import_native_input(self):
        controller, device = self.make()
        output = io.StringIO()
        replay(io.StringIO(json.dumps(row()) + "\n"), output, controller)
        self.assertFalse(json.loads(output.getvalue())["input_sent"])
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "synthetic.jsonl"
            capture.write_text(json.dumps(row()) + "\n")
            script = "import sys; from rs3_reader.bot.supervisor import main; r=main(); assert 'rs3_reader.native' not in sys.modules; raise SystemExit(r)"
            result = subprocess.run(
                [sys.executable, "-c", script, "--capture", str(capture), "--enable", ""],
                env=dict(os.environ, PYTHONPATH=str(ROOT / "python")),
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout.splitlines()[-1])["kind"], "session_report")

    def test_shadow_composition_shares_recording_backend_and_keeps_dispatch_disabled(self):
        class FakeArbiter:
            def __init__(self, actuator, *, clock, producers, enabled):
                self.actuator, self.clock = actuator, clock
                self.enabled, self.producers, self.last_log = enabled, producers, None

            def step(self, value, proposals):
                self.clock_seen = self.clock()
                self.last_log = SimpleNamespace(to_record=lambda: {"decisions": []})
                return SimpleNamespace(fault=None)

            def close(self):
                self.actuator.close()

        calls = []
        producer = SimpleNamespace(step=lambda value: calls.append(value) or ())
        fake_module = ModuleType("rs3_reader.bot.arbiter")
        fake_module.Arbiter = FakeArbiter
        with patch.dict(sys.modules, {"rs3_reader.bot.arbiter": fake_module}):
            controller = create_shadow_supervisor(arbitrate=True, producers={"fixture": producer})
        self.addCleanup(controller.close)
        self.assertIs(controller.actuator, controller.arbiter.actuator)
        self.assertIs(controller.arbiter.enabled, False)
        controller.native_clock = lambda: 1001 * MS
        controller.step(world())
        self.assertEqual(len(calls), 1)
        self.assertEqual(controller.arbiter.clock_seen, 1001 * MS)
        self.assertEqual(controller.last_log["arbitration"], {"decisions": []})
        self.assertIs(controller.last_log["dispatch_enabled"], False)
        self.assertIs(controller.report()["shadow_arbitration"], True)
        self.assertFalse(controller.actuator.attempts)

    def test_missing_optional_D6_is_an_explicit_error(self):
        with patch.dict(sys.modules, {"rs3_reader.bot.arbiter": None}):
            with self.assertRaisesRegex(RuntimeError, "D6"):
                create_shadow_supervisor(arbitrate=True)
        with self.assertRaises(ValueError):
            create_shadow_supervisor(arbitrate="yes")
        with self.assertRaises(ValueError):
            create_shadow_supervisor(arbitrate=True, actuator=RecordingActuator())

    def test_encounter_runs_before_consumers_and_forwards_same_frame_state(self):
        observer = SimpleNamespace(state=None)
        calls = []

        def observe(value):
            observer.state = value.sample_sequence
            return ()

        observer.step = observe
        prayer = SimpleNamespace(encounter_provider=None)
        prayer.step = lambda value: calls.append(("prayer", prayer.encounter_provider())) or ()
        survival = SimpleNamespace(
            step=lambda value, encounter=None: calls.append(("survival", encounter)) or (),
            can_send=lambda intent, value: True,
        )
        controller = create_shadow_supervisor(
            producers={
                "survival": survival,
                "prayer": prayer,
                "encounter": observer,
            }
        )
        self.addCleanup(controller.close)
        controller.step(world(sequence=7))
        self.assertEqual(calls, [("survival", 7), ("prayer", 7)])
        self.assertIs(controller.producers["survival"].can_send(None, None), True)

    def test_arbitrated_CLI_is_recording_only_or_reports_missing_D6(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "synthetic.jsonl"
            capture.write_text(json.dumps(row()) + "\n")
            script = (
                "import sys; from rs3_reader.bot.supervisor import main; r=main(); "
                "assert 'rs3_reader.native' not in sys.modules; "
                "assert 'rs3_reader.bot.actuator_sendinput' not in sys.modules; "
                "assert 'rs3_reader.bot.actuator_serial' not in sys.modules; raise SystemExit(r)"
            )
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    script,
                    "--capture",
                    str(capture),
                    "--enable",
                    "",
                    "--arbitrate",
                ],
                env=dict(os.environ, PYTHONPATH=str(ROOT / "python")),
                capture_output=True,
                text=True,
                timeout=10,
            )
            if (ROOT / "python/rs3_reader/bot/arbiter.py").exists():
                self.assertEqual(result.returncode, 0, result.stderr)
                records = [json.loads(line) for line in result.stdout.splitlines()]
                self.assertIs(records[0]["dispatch_enabled"], False)
                self.assertIs(records[-1]["shadow_arbitration"], True)
                self.assertIs(records[-1]["input_sent"], False)
            else:
                self.assertEqual(result.returncode, 2)
                self.assertIn("D6", result.stderr)

    def test_broken_producer_or_kill_switch_releases_keys(self):
        class BrokenProducer:
            def step(self, value):
                raise RuntimeError("synthetic failure")

        controller, device = self.make(producers={"broken": BrokenProducer()})
        controller.step(world())
        self.assert_stopped(controller, device, "supervisor_exception")

    def test_real_capture_watchdogs_and_no_intent_replay_have_a_golden_log(self):
        path = ROOT / "work/prayer_research/telos-session-native-hits-2026-11-10.jsonl"
        if not path.exists():
            self.skipTest("Raw captures intentionally stay local")
        controller, device = self.make()
        output = io.StringIO()
        with path.open() as stream:
            replay(stream, output, controller)
        self.assertFalse(device.attempts)
        self.assertTrue(controller.stopped)  # Legacy capture lacks some queue counters.
        self.assertEqual(
            hashlib.sha256(output.getvalue().encode()).hexdigest(),
            "f2c9a0cfceb6535913e930fe99d9314ea5a734a5355845087eabfaceb046e54b",
        )


class ReadinessTests(unittest.TestCase):
    def test_received_counter_does_not_establish_timing_or_enable_input(self):
        record = row()
        record["game_tick"] = {
            "value": {"index": 123, "phase_ms": None, "uncertainty_ms": None},
            "age_ms": 0,
            "source": "native_received_tick",
        }
        report = readiness_record(WorldState.from_telemetry(record))
        self.assertTrue(report["checks"]["received_tick_ordinal"]["available"])
        self.assertFalse(report["attack_timing_assessed"])
        self.assertFalse(report["dispatch_enabled"] or report["input_sent"])
        self.assertIn("sampled_ability_castability", report["unobserved_fields"])
        self.assertEqual(report["counts"]["active_telos"], 0)

    def test_invalid_root_frame_cannot_be_rescued_by_nested_values(self):
        for mutate in (
            lambda record: record.pop("executable_sha256"),
            lambda record: record["native"].pop("snapshot_age_ms"),
            lambda record: record["native"].update(snapshot_age_ms=151),
            lambda record: record.update(status="unavailable"),
        ):
            record = row()
            mutate(record)
            report = readiness_record(WorldState.from_telemetry(record))
            self.assertFalse(any(value["available"] for value in report["checks"].values()))

    def test_missing_and_lost_queues_remain_explicit(self):
        record = row()
        record.pop("inventory_changes")
        record["npc_action_events_lost"] = 1
        report = readiness_record(WorldState.from_telemetry(record))
        self.assertFalse(report["checks"]["queue_inventory_changes"]["available"])
        self.assertFalse(report["checks"]["queue_npc_actions"]["available"])
        self.assertTrue(report["checks"]["queue_player_hits"]["available"])

    def test_sampled_castability_requires_known_booleans_not_equipment_match(self):
        record = row()
        record["abilities"] = {
            "status": "available",
            "entries": [
                {"struct_id": 103, "castable": None, "equipment_match": "matched"},
                {"struct_id": 104, "castable": False},
            ],
        }
        report = readiness_record(WorldState.from_telemetry(record))
        self.assertFalse(report["checks"]["sampled_ability_castability"]["available"])
        self.assertEqual(report["counts"]["known_castability"], 1)
        record["abilities"]["entries"][0]["castable"] = True
        report = readiness_record(WorldState.from_telemetry(record))
        self.assertTrue(report["checks"]["sampled_ability_castability"]["available"])
        self.assertFalse(report["availability_is_live_validation"] or report["dispatch_enabled"])

    def test_active_telos_reference_requires_exact_local_index_and_one_actor(self):
        record = row()
        record["player_hit_splats"]["player_index"] = 17
        npc = {
            "config_id": 22891,
            "target": {
                "value": {"kind": "player", "player_index": 17, "runtime_id": 17, "instance_id": 2},
                "source": "native_spatial",
                "age_ms": 0,
            },
        }
        record["npcs"]["entities"] = [npc]
        self.assertTrue(
            readiness_record(WorldState.from_telemetry(record))["checks"][
                "active_telos_local_player_reference"
            ]["available"]
        )
        record["player_hit_splats"]["player_index"] = 18
        self.assertFalse(
            readiness_record(WorldState.from_telemetry(record))["checks"][
                "active_telos_local_player_reference"
            ]["available"]
        )
        record["player_hit_splats"]["player_index"] = 17
        record["npcs"]["entities"] = [npc, npc]
        self.assertFalse(
            readiness_record(WorldState.from_telemetry(record))["checks"][
                "active_telos_local_player_reference"
            ]["available"]
        )

    def test_result_requires_provenance_and_ages_during_delayed_replay(self):
        record = row()
        record["encounter_result"] = {
            "value": {"kind": "kill", "id": "synthetic-kill", "validated": True},
            "source": "synthetic_result",
            "age_ms": 100,
        }
        report = readiness_record(WorldState.from_telemetry(record))
        self.assertTrue(report["checks"]["validated_encounter_result"]["available"])
        delayed = WorldState.from_telemetry(record, now_ns=1100 * MS)
        self.assertFalse(
            readiness_record(delayed)["checks"]["validated_encounter_result"]["available"]
        )
        record["encounter_result"].pop("source")
        self.assertFalse(
            readiness_record(WorldState.from_telemetry(record))["checks"][
                "validated_encounter_result"
            ]["available"]
        )

    def test_readiness_cli_is_bounded_without_loading_controllers_or_devices(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "synthetic.jsonl"
            capture.write_text(
                json.dumps(row()) + "\n" + json.dumps(row(2)) + "\ninvalid beyond limit\n"
            )
            script = (
                "import sys; from rs3_reader.bot.supervisor import main; r=main(); "
                "assert not any(name in sys.modules for name in "
                "('rs3_reader.native','rs3_reader.bot.actuator_sendinput',"
                "'rs3_reader.bot.actuator_serial','rs3_reader.bot.encounter_tracker',"
                "'rs3_reader.bot.prayer_executor','rs3_reader.bot.arbiter')); raise SystemExit(r)"
            )
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    script,
                    "--capture",
                    str(capture),
                    "--readiness",
                    "--readiness-samples",
                    "2",
                ],
                env=dict(os.environ, PYTHONPATH=str(ROOT / "python")),
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            records = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual(len(records), 2)
            self.assertTrue(
                all(record["inspection_source"] == "capture_replay" for record in records)
            )
            self.assertFalse(any(record["input_sent"] for record in records))

    def test_readiness_cannot_bypass_live_mode_or_overwrite_its_capture(self):
        from rs3_reader.bot.supervisor import main

        with tempfile.TemporaryDirectory() as directory, patch("sys.stderr", io.StringIO()):
            capture = Path(directory) / "synthetic.jsonl"
            capture.write_text(json.dumps(row()) + "\n")
            for extra in (
                ["--mode", "full"],
                ["--readiness-samples", "0"],
                ["--max-seconds", "nan"],
                ["--output", str(capture)],
            ):
                with self.assertRaises(SystemExit):
                    main(["--capture", str(capture), "--readiness", *extra])
            self.assertEqual(capture.read_text(), json.dumps(row()) + "\n")


class P1AttemptTests(unittest.TestCase):
    def test_setup_failure_preserves_incomplete_training_log_without_opening_device(self):
        from rs3_reader.bot.supervisor import _run_p1_attempt
        from rs3_reader.bot.telemetry_attempt import read_attempt_records

        arguments = SimpleNamespace(kill_key="Ctrl+Shift+F12", pid=123)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            with (
                patch("rs3_reader.bot.supervisor.GlobalKillSwitch") as hotkey,
                patch("rs3_reader.telemetry.NativeTelemetry", side_effect=RuntimeError("offline")),
                patch("rs3_reader.bot.actuator_sendinput.NativeSnapshotDevice") as device,
            ):
                with self.assertRaisesRegex(RuntimeError, "offline"):
                    _run_p1_attempt(arguments, io.StringIO(), training_directory=directory)
            device.assert_not_called()
            hotkey.return_value.close.assert_called_once()
            paths = list(directory.glob("telos-p1-*.jsonl"))
            self.assertEqual(len(paths), 1)
            with paths[0].open(encoding="utf-8") as stream:
                records = list(read_attempt_records(stream))
            self.assertEqual(records[0]["kind"], "p1_report")
            self.assertEqual(records[0]["reason"], "runner_exception:RuntimeError")
            self.assertEqual(records[0]["sent"], [])

    def setUp(self):
        from rs3_reader.bot.arbiter import P1BatchArbiter

        self.now, self.focus, self.kill, self.start = 10000 * MS, True, False, True
        self.calls, self.releases, self.labels = [], [], {}
        self.device = SimpleNamespace(
            dispatch_key_batch=lambda actions, current: self.calls.append(tuple(actions)),
            release_all=lambda: self.releases.append(True),
        )
        self.writer = P1BatchArbiter(
            self.device,
            lambda: self.now,
            lambda: self.kill,
            lambda current: self.focus,
            enabled=True,
        )
        self.attempt = P1Attempt(
            self.writer,
            self.label,
            lambda: self.now,
            lambda: self.kill,
            lambda current: self.focus,
            start_switch=lambda: self.start,
        )
        actions = [
            a
            for s in self.attempt.template.document["steps"]
            for a in s["actions"]
            if a["kind"] != "target_cycle"
        ]
        for index, action in enumerate(actions):
            self.labels[(1, index + 1)] = action
        self.attempt.discover_bindings()
        self.sample = 0

    def label(self, bar, slot):
        action = self.labels.get((bar, slot))
        if action is None:
            raise RuntimeError("empty fixture slot")
        name = action.get(
            "name", "Adrenaline renewal" if action["id"] == "renewal" else "Vulnerability bomb"
        )
        # Intentionally reverse the stale plan's EoF keys, just like the live bars.
        key = (
            "6"
            if action["kind"] == "eof_special"
            else "7" if action["id"] == "equip_red_eof" else action["key"]
        )
        vk = {"PgUp": 0x21, "PgDn": 0x22, "=": 0xBB, "Alt+G": ord("G")}.get(key)
        return SimpleNamespace(
            name=name.encode(),
            key_label=key.encode(),
            flags=15,
            item_id=action.get("item_id") or -1,
            virtual_key=vk if vk is not None else ord(key),
            modifiers=4 if key == "Alt+G" else 0,
            sample_sequence=self.current.sample_sequence if hasattr(self, "current") else 1,
            pid=1,
            process_creation_time=2,
            observed_ns=self.now,
        )

    def frame(self, *, dormant=True, selected=False, time_ms=None, **changes):
        self.sample += 1
        self.now = (time_ms if time_ms is not None else 10000 + self.sample * 50) * MS
        record = row(self.sample, self.now / MS)
        record.update(
            {
                "executable_sha256": self.attempt.template.document["client_sha256"],
                "combat": {"scene_epoch": 4, "active_prayer": "melee"},
                "health": {"current": 10000, "max": 10000},
                "prayer": {"current": 990, "max": 990},
                "adrenaline_percent": 120,
                "gcd": {"remaining_ms": 0, "reason": None},
                "game_tick": {
                    "value": {"index": 20},
                    "age_ms": 0,
                    "source": "synthetic_received_tick",
                },
                "telos": {"phase": None if dormant else 1},
                "player": {
                    "tile": {
                        "value": {"x": 1012, "y": 995, "plane": 0},
                        "age_ms": 0,
                        "source": "synthetic_spatial",
                    },
                    "effects": {
                        "status": "partial",
                        "source": "native_memory",
                        "reason": "unvalidated_source",
                        "entries": [
                            {
                                "id": name,
                                "source": "native_memory",
                                "active": None,
                                "reason": "effect_presence_unmapped",
                                "remaining_ms": 0,
                                "candidate": {
                                    "domain": "varclient",
                                    "expiry_var": variable,
                                    "raw_expiry": 0,
                                    "expiry_validated": True,
                                    "presence_validated": False,
                                },
                            }
                            for name, variable in (
                                ("igneous_showdown_cooldown", 8301),
                                ("dragon_scimitar", 7092),
                            )
                        ],
                    },
                    "target": (
                        {"kind": "npc", "instance_id": 4, "runtime_id": 7, "config_id": 22891}
                        if selected
                        else {"kind": "none"}
                    ),
                },
                "npcs": {
                    "status": "available",
                    "entities": [
                        {
                            "instance_id": 4,
                            "runtime_id": 7,
                            "config_id": 22892 if dormant else 22891,
                            "health": {"current": 100000, "max": 100000},
                            "tile": {
                                "value": {"x": 1000, "y": 1000, "plane": 0},
                                "age_ms": 0,
                                "source": "synthetic_spatial",
                            },
                            "facing": {
                                "value": {"angle": 0, "unit": "degrees"},
                                "age_ms": 0,
                                "source": "synthetic_spatial",
                            },
                        }
                    ],
                },
                "equipment": {
                    "status": "available",
                    "slots": [
                        dict(slot=slot, item_id=item, quantity=1, identity_ambiguous=False)
                        for slot, item in ((3, 52061), (5, 52063))
                    ],
                },
                "inventory": {
                    "status": "available",
                    "slots": [
                        dict(
                            slot=1,
                            item_id=49079,
                            quantity=1,
                            tracking_token=2,
                            identity_ambiguous=False,
                            name="Adrenaline renewal potion (4)",
                        ),
                        dict(
                            slot=5,
                            item_id=48951,
                            quantity=10,
                            tracking_token=6,
                            identity_ambiguous=False,
                            name="Vulnerability bomb",
                        ),
                        dict(
                            slot=10,
                            item_id=52543,
                            quantity=1,
                            tracking_token=10,
                            identity_ambiguous=False,
                            name="Augmented Ek-ZekKil",
                        ),
                        dict(
                            slot=22,
                            item_id=51065,
                            quantity=1,
                            tracking_token=22,
                            identity_ambiguous=False,
                            name="red EoF",
                        ),
                    ],
                },
                "abilities": {
                    "status": "available",
                    "entries": [
                        dict(
                            struct_id=a["ability_id"],
                            in_ability_book=True,
                            castable=None,
                            equipment_match="allowed",
                            cooldown=dict(remaining_ms=None, reason="not_set", start_tick=None),
                            requirements=dict(adrenaline_raw=1000 if a["id"] == "berserk" else 0),
                        )
                        for s in self.attempt.template.document["steps"]
                        for a in s["actions"]
                        if "ability_id" in a
                    ],
                },
            }
        )
        record.update(changes)
        record.setdefault(
            "encounter",
            {
                "pid": 1,
                "process_creation_time": 2,
                "scene_epoch": record["combat"]["scene_epoch"],
                "sample_sequence": self.sample,
                "status": "partial",
                "raw_candidates": {
                    "6359": {
                        "value": (1 << 29) | 300,
                        "source": "native_encounter",
                        "age_ms": 0,
                        "reason": None,
                    }
                },
            },
        )
        if not dormant:
            record["encounter"]["telos_activation"] = dict(
                valid=True,
                reason=0,
                sample_sequence=self.sample,
                observed_ns=int(self.now),
                instance_id=4,
                runtime_id=7,
                game_tick=20,
                player_instance_id=8,
                player_index=306,
            )
        self.current = WorldState.from_telemetry(record)
        return record

    def step(self, record):
        self.current = WorldState.from_telemetry(record)
        return self.attempt.step(self.current)

    def cooldown(self, record, ability_id):
        for ability in record["abilities"]["entries"]:
            if ability["struct_id"] == ability_id:
                ability["cooldown"] = dict(remaining_ms=60000, reason=None, start_tick=500)

    def opening(self):
        self.step(self.frame())
        self.assertEqual(self.attempt.sent, ["devotion"])
        record = self.frame()
        self.cooldown(record, 25028)
        self.step(record)
        self.assertEqual(self.attempt.sent, ["devotion", "berserk", "renewal"])
        record = self.frame()
        self.cooldown(record, 14707)
        record["inventory"]["slots"][0].update(item_id=49081, name="Adrenaline renewal potion (3)")
        self.step(record)
        self.assertEqual(self.attempt.engine.index, 2)

    def test_opening_and_asg_use_one_batch_each_and_individual_readback(self):
        self.opening()
        self.assertEqual([len(call) for call in self.calls], [1, 2])
        self.step(self.frame(dormant=False))
        self.assertEqual([a.kind for a in self.calls[-1]], [3, 2, 1])
        self.assertEqual([a.virtual_key for a in self.calls[-1]], list(map(ord, "ASG")))
        self.assertEqual(self.attempt.engine.index, 2)
        record = self.frame(dormant=False, selected=True)
        record["inventory"]["slots"][1]["quantity"] = 9
        self.cooldown(record, 14678)
        # Prevent the next step while checking the three independent confirmations.
        record["gcd"] = dict(remaining_ms=1200, reason=None)
        self.step(record)
        self.assertEqual(self.attempt.engine.index, 3)
        self.assertEqual(
            self.attempt.confirmed[-3:], ["target_cycle", "vulnerability", "greater_barge"]
        )

    def test_full_adrenaline_and_unchanged_renewal_dose_do_not_block_wake_batch(self):
        self.step(self.frame())
        record = self.frame()
        self.cooldown(record, 25028)
        sent = self.step(record)
        self.assertEqual(self.attempt.sent, ["devotion", "berserk", "renewal"])
        self.assertEqual(sent["attempted_without_required_effect"], ["renewal"])
        self.assertEqual(
            [event["action"] for event in sent["events"] if event["event"] == "action_attempted"],
            ["renewal"],
        )
        self.assertEqual([action.virtual_key for action in self.calls[-1]], [ord("F"), 0x22])
        record = self.frame()
        self.cooldown(record, 14707)
        self.step(record)
        self.assertEqual(record["adrenaline_percent"], 120)
        self.assertEqual(record["inventory"]["slots"][0]["item_id"], 49079)
        self.assertEqual(self.attempt.engine.index, 2)
        self.assertNotIn("renewal", self.attempt.confirmed)
        # Retain the dose throughout the old failure window. No retry, inferred
        # consumption or assumed Relentless proc is needed to continue.
        result = self.step(self.frame(time_ms=self.now / MS + 2600))
        self.assertFalse(self.attempt.stopped)
        outcome = next(
            event for event in result["events"] if event["event"] == "optional_item_outcome"
        )
        self.assertEqual(outcome["outcome"], "consumption_not_observed")
        self.assertIsNone(outcome["perk_proc"])
        self.step(self.frame(dormant=False, time_ms=self.now / MS + 50))
        self.assertEqual(self.attempt.sent[-3:], ["target_cycle", "vulnerability", "greater_barge"])
        self.assertEqual(self.attempt.sent.count("renewal"), 1)

    def test_optional_renewal_does_not_replace_berserk_cast_acknowledgement(self):
        self.step(self.frame())
        record = self.frame()
        self.cooldown(record, 25028)
        self.step(record)
        self.step(self.frame(time_ms=self.now / MS + 2600))
        self.assertEqual(self.attempt.reason, "acknowledgement_timeout")
        self.assertNotIn("berserk", self.attempt.confirmed)
        self.assertNotIn("target_cycle", self.attempt.sent)

    def test_optional_renewal_consumption_is_logged_when_observed(self):
        self.opening()
        self.assertIn("renewal", self.attempt.confirmed)
        outcome = next(
            event
            for event in self.attempt.last_log["events"]
            if event["event"] == "optional_item_outcome"
        )
        self.assertEqual(outcome["outcome"], "consumption_confirmed")
        self.assertIsNone(outcome["perk_proc"])

    def test_gcd_or_input_acceptance_alone_does_not_confirm_or_retry(self):
        self.step(self.frame())
        self.assertEqual(self.attempt.engine.index, 0)
        self.step(self.frame(gcd=dict(remaining_ms=1800, reason=None)))
        self.assertEqual(self.attempt.confirmed, [])
        self.step(self.frame(time_ms=12600))
        self.assertTrue(self.attempt.stopped)
        self.assertEqual(self.attempt.reason, "acknowledgement_timeout")
        self.assertEqual(len(self.calls), 1)

    def test_outside_scene_is_not_pinned_and_low_adrenaline_does_not_arm(self):
        self.step(self.frame(status="unavailable"))
        self.assertFalse(self.attempt.stopped)
        self.assertEqual(self.calls, [])
        self.step(
            self.frame(npcs={"status": "available", "entities": []}, combat={"scene_epoch": 3})
        )
        self.step(self.frame(adrenaline_percent=34))
        self.assertIsNone(self.attempt.engine)
        self.assertEqual(self.calls, [])
        self.step(self.frame())
        self.assertEqual(self.attempt.engine.session.scene_epoch, 4)

    def test_native_role_change_blocks_batch_and_does_not_skip(self):
        action = next(a for a in self.labels.values() if a["id"] == "devotion")
        action = dict(action, name="Wrong ability")
        location = self.attempt.locations["devotion"][:2]
        self.labels[location] = action
        self.step(self.frame())
        self.assertTrue(self.attempt.stopped)
        self.assertEqual(self.calls, [])
        self.assertIn("role_or_readiness_changed", self.attempt.reason)

    def test_current_eof_roles_override_stale_plan_keys(self):
        self.assertEqual(self.attempt.locations["equip_red_eof"][2], "7")
        self.assertEqual(self.attempt.locations["dragon_scimitar_special"][2], "6")

    def test_rotation_continues_through_ezk_and_stops_on_unmapped_spec_ack(self):
        self.opening()
        self.step(self.frame(dormant=False))
        record = self.frame(dormant=False, selected=True)
        record["inventory"]["slots"][1]["quantity"] = 9
        self.cooldown(record, 14678)
        self.step(record)
        self.assertEqual(self.attempt.sent[-1], "meteor_strike")
        for ability_id, expected in (
            (14688, "assault"),
            (14704, "overpower"),
            (14686, "equip_ezk"),
        ):
            record = self.frame(dormant=False, selected=True)
            self.cooldown(record, ability_id)
            self.step(record)
            self.assertEqual(self.attempt.sent[-1], expected)
        record = self.frame(dormant=False, selected=True)
        record["equipment"]["slots"][0]["item_id"] = 52543
        for ability in record["abilities"]["entries"]:
            if ability["struct_id"] == 28430:
                ability["cooldown"]["reason"] = "timer_mapping_pending"
        self.step(record)
        self.assertEqual(self.attempt.sent[-1], "ezk_special")
        self.assertNotIn("ezk_special", self.attempt.confirmed)
        # Neither input acceptance nor a generic GCD/adrenaline transition
        # invents the missing special-specific acknowledgement channel.
        record = self.frame(dormant=False, selected=True, time_ms=self.now / MS + 2600)
        record["equipment"]["slots"][0]["item_id"] = 52543
        record["gcd"] = dict(remaining_ms=1800, reason=None)
        self.step(record)
        self.assertEqual(self.attempt.reason, "acknowledgement_timeout")
        self.assertNotIn("equip_red_eof", self.attempt.sent)

    def test_start_waits_for_user_to_release_the_chord(self):
        import ctypes
        from rs3_reader.bot.supervisor import GlobalKillSwitch

        class Message(ctypes.Structure):
            _fields_ = [("wParam", ctypes.c_size_t)]

        switch = GlobalKillSwitch.__new__(GlobalKillSwitch)
        switch.message = Message()
        switch.identifier, switch.start_identifier = 1, 2
        switch.start_registered = True
        switch.kill_pending, switch.start_pending = False, True
        held = {0x11}
        switch.user = SimpleNamespace(
            PeekMessageW=lambda *args: False,
            GetAsyncKeyState=lambda key: 0x8000 if key in held else 0,
        )
        self.assertFalse(switch.start_requested())

        self.assertTrue(switch.start_pending)
        held.clear()
        self.assertTrue(switch.start_requested())
        self.assertFalse(switch.start_requested())

    def test_restored_two_cycle_controller_uses_c_frames_and_shared_prayer_writer(self):
        from rs3_reader.bot.supervisor import _load_bounded_prayer_trial
        from rs3_reader.bot.rotation import OrderedP1Rotation

        base_reader = self.attempt.read_label

        def label(bar, slot):
            if bar != 2:
                return base_reader(bar, slot)
            return SimpleNamespace(
                flags=15,
                name=b"Deflect Melee" if slot == 1 else b"Soul Split",
                item_id=-1,
                pid=1,
                process_creation_time=2,
                sample_sequence=self.current.sample_sequence,
                observed_ns=self.now,
                virtual_key=0x73 if slot == 1 else 0x72,
                modifiers=1,
            )

        prayers = []
        self.device.dispatch = lambda action, binding, current: prayers.append(
            (action.prayer, binding.virtual_key, binding.modifiers)
        )
        self.writer.opening_trial_enabled = True
        self.attempt.read_label = label
        self.attempt.prayer_locations = {"melee": (2, 1), "soul_split": (2, 2)}
        self.attempt.prayer_trial = _load_bounded_prayer_trial(self.attempt.send_opening_prayer)
        self.attempt.engine = OrderedP1Rotation()

        def tick(at, prayer="melee", *, dormant=False, cue=None, hit=False):
            record = self.frame(time_ms=at, dormant=dormant)
            record["combat"]["active_prayer"] = prayer
            record["gcd"]["clock_raw"] = at // 20
            if not dormant:
                self.cooldown(record, 25028)
            record["encounter"]["stage_raw"] = {
                "value": 0,
                "age_ms": 0,
                "reason": None,
                "source": "native_encounter",
            }
            identity = dict(pid=1, process_creation_time=2, scene_epoch=4, observed_ns=at * MS)
            if cue:
                record["npc_action_events"] = [
                    dict(identity, sequence=cue, instance_id=4, action_sequence=28929)
                ]
            if hit:
                record["player_hit_splats"]["newly_observed"] = [
                    dict(identity, amount=1, type_id=133)
                ]
            self.current = WorldState.from_telemetry(record)
            return self.attempt._step_opening_prayer(self.current)

        tick(10000, dormant=True)
        tick(10100)
        tick(10200, cue=1)
        tick(10750, hit=True)
        self.assertEqual(prayers, [("soul_split", 0x72, 1)])
        tick(11300, "soul_split")
        tick(12499, "soul_split")
        self.assertEqual(len(prayers), 1)
        tick(12500, "soul_split")
        tick(12580, "soul_split", cue=2)
        tick(13100)
        tick(13130, hit=True)
        tick(13700, "soul_split")
        tick(14880, "soul_split")
        tick(14960, "soul_split", cue=3)
        tick(15510, hit=True)
        self.assertEqual(prayers, [("soul_split", 0x72, 1), ("melee", 0x73, 1)] * 2)
        self.assertTrue(self.attempt.prayer_trial.finished)
        self.assertEqual(self.attempt.prayer_trial.completed_cycles, 2)

    def test_outside_dormant_telos_never_arms_even_with_start_key(self):
        record = self.frame()
        record["position"] = dict(x=3814, y=7053, plane=0)
        record["npcs"]["entities"][0].update(
            tile=dict(x=3795, y=7059, plane=0), health=dict(current=1, max=1)
        )
        record["encounter"]["raw_candidates"]["6359"]["value"] = 1498611712
        self.step(record)
        self.assertIsNone(self.attempt.engine)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.attempt.last_log["events"][0]["event"], "start_refused")

    def test_confirmed_instance_still_needs_explicit_start(self):
        self.start = False
        self.step(self.frame())
        self.assertIsNone(self.attempt.engine)
        self.assertEqual(self.calls, [])
        self.start = True
        self.step(self.frame())
        self.assertEqual(self.attempt.sent, ["devotion"])

    def test_current_1000_percent_instance_can_start_the_same_p1_opening(self):
        record = self.frame()
        record["encounter"]["raw_candidates"]["6359"]["value"] = (1 << 29) | 1000
        self.step(record)
        self.assertEqual(self.attempt.sent, ["devotion"])
        self.assertEqual(len(self.calls), 1)

    def test_start_poll_cannot_consume_or_drop_stop_key(self):
        import ctypes
        from rs3_reader.bot.supervisor import GlobalKillSwitch

        class Message(ctypes.Structure):
            _fields_ = [("wParam", ctypes.c_size_t)]

        switch = GlobalKillSwitch.__new__(GlobalKillSwitch)
        switch.message = Message()
        switch.identifier, switch.start_identifier = 1, 2
        switch.start_registered = True
        switch.kill_pending = switch.start_pending = False
        queue = [2, 1]

        def peek(pointer, *args):
            if not queue:
                return False
            pointer._obj.wParam = queue.pop(0)
            return True

        switch.user = SimpleNamespace(PeekMessageW=peek)
        self.assertFalse(switch.start_requested())
        self.assertTrue(switch())

    def test_stop_focus_health_scene_and_event_loss_latch(self):
        cases = ["kill", "focus", "health", "scene", *range(4)]
        for case in cases:
            with self.subTest(case=case):
                self.setUp()
                self.step(self.frame())
                record = self.frame()
                if case == "kill":
                    self.kill = True
                elif case == "focus":
                    self.focus = False
                elif case == "health":
                    record["health"]["current"] = 4999
                elif case == "scene":
                    record["combat"]["scene_epoch"] = 5
                elif case == 0:
                    record["npc_action_events_lost"] = 1
                else:
                    record[("hit_splats", "player_hit_splats", "inventory_changes")[case - 1]][
                        "events_lost"
                    ] = 1
                self.step(record)
                self.assertTrue(self.attempt.stopped)
                self.assertFalse(self.writer.enabled)
                self.step(self.frame())
                self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
