"""Combined P1 ordering, priority and scope checks with the existing native-shape fixture."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import test_bot_supervisor as fixtures
from rs3_reader.bot.p1_rotation import IntegratedP1Rotation
from rs3_reader.bot.world_state import WorldState
from rs3_reader.rotation_keys import (
    BatchInputError,
    SendInputBackend,
    SharedKeyBatchDevice,
    native_chord,
    parse_chord,
)


class IntegratedP1Tests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.P1AttemptTests()
        self.fixture.setUp()
        self.opening = IntegratedP1Rotation(
            self.fixture.writer, self.fixture.label, lambda: self.fixture.now
        )
        self.opening.discover_bindings()
        self.fixture.attempt = self.opening

    def world(self, **kwargs):
        record = self.fixture.frame(**kwargs)
        return record, self.use(record)

    def use(self, record):
        self.fixture.current = WorldState.from_telemetry(record)
        return self.fixture.current

    def special_frame(self, kind, *, endpoint=0, remaining_ms=0):
        record, _ = self.world(dormant=False, selected=True)
        record["equipment"]["slots"][0]["item_id"] = 52543
        record["equipment"]["slots"].append(
            dict(slot=2, item_id=51065, quantity=1, identity_ambiguous=False)
        )
        wanted = "igneous_showdown_cooldown" if kind == "weapon_special" else "dragon_scimitar"
        row = next(row for row in record["player"]["effects"]["entries"] if row["id"] == wanted)
        row["remaining_ms"] = remaining_ms
        row["candidate"]["raw_expiry"] = endpoint
        action = next(
            a
            for s in self.opening.template.document["steps"]
            for a in s["actions"]
            if a["kind"] == kind
        )
        return action, record, row

    def test_special_casts_require_a_fresh_matching_validated_effect_transition(self):
        for kind in ("weapon_special", "eof_special"):
            with self.subTest(kind=kind):
                action, old, _ = self.special_frame(kind)
                before = self.use(old)
                _, current, row = self.special_frame(kind, endpoint=3500, remaining_ms=59800)
                self.assertTrue(self.opening._acknowledged(action, before, self.use(current)))
                row["candidate"]["expiry_validated"] = False
                self.assertFalse(self.opening._acknowledged(action, before, self.use(current)))
                row["candidate"]["expiry_validated"] = True
                row["candidate"]["expiry_var"] = 999
                self.assertFalse(self.opening._acknowledged(action, before, self.use(current)))
                row["candidate"]["expiry_var"] = 8301 if kind == "weapon_special" else 7092
                current["process_creation_time"] = 999
                self.assertFalse(self.opening._acknowledged(action, before, self.use(current)))

    def test_cached_endpoints_and_generic_timer_changes_do_not_confirm_specials(self):
        for kind in ("weapon_special", "eof_special"):
            with self.subTest(kind=kind):
                action, old, _ = self.special_frame(kind, endpoint=1000)
                before = self.use(old)
                _, after, _ = self.special_frame(kind, endpoint=1000, remaining_ms=60000)
                self.fixture.cooldown(after, action["ability_id"])
                self.assertFalse(self.opening._acknowledged(action, before, self.use(after)))

    def test_first_use_can_be_observed_after_not_set_without_inventing_a_zero_timer(self):
        _, world = self.world()
        self.opening.observe(world)
        self.opening.engine.index = 7
        action, record, row = self.special_frame("weapon_special")
        row.update(reason="not_set", remaining_ms=None)
        row["candidate"].update(raw_expiry=None, expiry_validated=False)
        before = self.use(record)
        self.assertIsNone(self.opening._special_timer(action, before))
        self.assertTrue(self.opening._ready(action, before))
        _, current, _ = self.special_frame("weapon_special", endpoint=3500, remaining_ms=60000)
        self.assertTrue(self.opening._acknowledged(action, before, self.use(current)))
        row["reason"] = "read_failed"
        self.assertFalse(self.opening._ready(action, self.use(record)))
        self.assertFalse(self.opening._acknowledged(action, self.use(record), self.use(current)))

    def test_late_cached_effect_arrival_is_not_a_fresh_cast(self):
        action, old, _ = self.special_frame("eof_special")
        before = self.use(old)
        _, after, _ = self.special_frame("eof_special", endpoint=3500, remaining_ms=30000)
        self.assertFalse(self.opening._acknowledged(action, before, self.use(after)))

    def test_eof_effect_can_refresh_while_weapon_cooldown_blocks_another_physical_press(self):
        _, world = self.world()
        self.opening.observe(world)
        self.opening.engine.index = 9
        action, old, _ = self.special_frame("eof_special", endpoint=1000, remaining_ms=10000)
        before = self.use(old)
        self.assertTrue(self.opening._ready(action, before))
        _, after, _ = self.special_frame("eof_special", endpoint=3500, remaining_ms=60000)
        self.assertTrue(self.opening._acknowledged(action, before, self.use(after)))
        physical, record, _ = self.special_frame(
            "weapon_special", endpoint=3500, remaining_ms=60000
        )
        self.assertFalse(self.opening._ready(physical, self.use(record)))

    def test_ordered_damage_can_precast_in_last_six_hundred_ms_without_repeating_pending_input(
        self,
    ):
        self.first_two_batches()
        record, _ = self.world(dormant=False, selected=True)
        self.opening.engine.index = 3
        record["gcd"] = dict(remaining_ms=600, reason=None)
        world = self.use(record)
        self.opening.observe(world)
        self.opening.dispatch(world)
        self.assertEqual(len(self.fixture.calls), 3)
        self.assertEqual(self.fixture.calls[-1][0].ability_id, 14688)
        self.opening.dispatch(world)
        self.assertEqual(len(self.fixture.calls), 3)

    def first_two_batches(self):
        _, world = self.world()
        self.opening.observe(world)
        self.opening.dispatch(world)
        record, _ = self.world()
        self.fixture.cooldown(record, 25028)
        world = self.use(record)
        self.opening.observe(world)
        self.opening.dispatch(world)
        self.assertEqual([len(batch) for batch in self.fixture.calls], [1, 2])
        # Berserk precedes the renewal, even when adrenaline has remained at 120.
        self.assertEqual(self.fixture.calls[-1][0].ability_id, 14707)
        self.assertEqual(self.fixture.calls[-1][1].expected_item_id, 49079)
        record, _ = self.world()
        self.fixture.cooldown(record, 14707)
        self.opening.observe(self.use(record))
        self.assertEqual(self.opening.engine.index, 2)

    def test_complete_synthetic_opening_needs_both_action_specific_special_edges(self):
        """Check integration through the last step; this does not validate live combat."""
        self.first_two_batches()
        main_hand, neck = 52061, None
        confirmations = []
        for step_index in range(2, 10):
            with self.subTest(step=step_index):
                record, _ = self.world(
                    dormant=False,
                    selected=step_index > 2,
                    time_ms=self.fixture.now // fixtures.MS + (50 if step_index == 2 else 1800),
                )
                record["game_tick"]["value"]["index"] += 3 * step_index
                record["encounter"]["telos_activation"]["game_tick"] = record["game_tick"]["value"][
                    "index"
                ]
                record["equipment"]["slots"][0]["item_id"] = main_hand
                if neck is not None:
                    record["equipment"]["slots"].append(
                        dict(slot=2, item_id=neck, quantity=1, identity_ambiguous=False)
                    )
                current = self.use(record)
                self.opening.observe(current)
                self.assertEqual(self.opening.engine.index, step_index)
                step = self.opening.engine.current_step
                self.opening.dispatch(current)
                self.assertEqual(len(self.fixture.calls), step_index + 1, self.opening.reason)
                # Pending accepted input never dispatches twice.
                self.opening.dispatch(current)
                self.assertEqual(len(self.fixture.calls), step_index + 1)
                after, _ = self.world(
                    dormant=False, selected=True, time_ms=self.fixture.now // fixtures.MS + 50
                )
                after["game_tick"]["value"]["index"] += 3 * step_index
                for action in step["actions"]:
                    if action["kind"] == "ability":
                        self.fixture.cooldown(after, action["ability_id"])
                    elif action["id"] == "vulnerability":
                        after["inventory"]["slots"][1]["quantity"] -= 1
                    elif action["id"] == "equip_ezk":
                        main_hand = 52543
                    elif action["id"] == "equip_red_eof":
                        neck = 51065
                    elif action["kind"] in ("weapon_special", "eof_special"):
                        name = (
                            "igneous_showdown_cooldown"
                            if action["kind"] == "weapon_special"
                            else "dragon_scimitar"
                        )
                        effect = next(
                            row
                            for row in after["player"]["effects"]["entries"]
                            if row["id"] == name
                        )
                        effect["remaining_ms"] = 59900
                        effect["candidate"]["raw_expiry"] = 3500
                after["equipment"]["slots"][0]["item_id"] = main_hand
                if neck is not None:
                    after["equipment"]["slots"].append(
                        dict(slot=2, item_id=neck, quantity=1, identity_ambiguous=False)
                    )
                confirmations.extend(self.opening.observe(self.use(after)))
                self.assertEqual(
                    self.opening.engine.index, step_index + 1, (self.opening.reason, confirmations)
                )
        self.assertTrue(self.opening.engine.complete)
        self.assertEqual(self.opening.reason, "ordered_sequence_confirmed")
        self.assertEqual(
            [event["native_effect"] for event in confirmations if event.get("native_effect")],
            ["igneous_showdown_cooldown", "dragon_scimitar"],
        )

    def test_dormant_npc_outside_instance_does_not_arm_or_send(self):
        record, _ = self.world()
        record["encounter"]["raw_candidates"]["6359"]["value"] = 1000
        world = self.use(record)
        self.opening.observe(world)
        self.opening.dispatch(world)
        self.assertIsNone(self.opening.engine)
        self.assertEqual(self.fixture.calls, [])

    def test_required_diagonal_step_blocks_all_opening_input_until_position_matches(self):
        record, _ = self.world()
        record["player"]["tile"]["value"].update(x=1013, y=994)
        world = self.use(record)
        self.opening.observe(world)
        self.opening.dispatch(world)
        self.assertIsNone(self.opening.engine)
        self.assertIn("required_diagonal_start_not_reached", self.opening.reason)
        self.assertEqual(self.fixture.calls, [])
        record, world = self.world()
        events = self.opening.observe(world)
        self.assertTrue(any(row["event"] == "p1_start_position_confirmed" for row in events))
        self.opening.dispatch(world)
        self.assertEqual(len(self.fixture.calls), 1)

    def test_preflight_separates_profile_from_freshness_and_keeps_all_guards(self):
        record, world = self.world()
        self.assertEqual(self.opening.preflight(world)["missing"], [])
        self.assertIsNone(self.opening.engine)
        record["executable_sha256"] = "b" * 64
        record["player"]["tile"]["value"].update(x=1013, y=994)
        world = self.use(record)
        report = self.opening.preflight(world)
        self.assertEqual(report["guard"], "p1_input_profile_not_calibrated")
        self.assertEqual(report["missing"], ["starting_tile"])
        self.assertFalse(report["input_enabled"])
        self.opening.observe(world)
        self.opening.dispatch(world)
        self.assertIsNone(self.opening.engine)
        self.assertFalse(self.fixture.calls)
        self.fixture.now += 151_000_000
        stale = self.opening.preflight(world)
        self.assertEqual(stale["guard"], "snapshot_unavailable_or_stale")
        self.assertNotIn("checks", stale)

    def test_start_check_uses_current_anchor_not_recorded_absolute_instance_tiles(self):
        record, _ = self.world()
        record["npcs"]["entities"][0]["tile"]["value"].update(x=5000, y=6000, plane=2)
        record["player"]["tile"]["value"].update(x=5012, y=5995, plane=2)
        self.opening.observe(self.use(record))
        self.assertIsNotNone(self.opening.engine)

    def test_missing_stale_rotated_or_wrong_plane_start_pose_never_arms(self):
        for failure in ("missing", "stale", "rotated", "plane"):
            record, _ = self.world()
            if failure == "missing":
                record["player"].pop("tile")
            elif failure == "stale":
                record["npcs"]["entities"][0]["tile"]["age_ms"] = 151
            elif failure == "rotated":
                record["npcs"]["entities"][0]["facing"]["value"]["angle"] = 90
            else:
                record["player"]["tile"]["value"]["plane"] = 1
            self.opening.observe(self.use(record))
            self.assertIsNone(self.opening.engine, failure)
        self.assertEqual(self.fixture.calls, [])

    def test_position_is_rechecked_if_character_moves_between_arm_and_first_dispatch(self):
        _, world = self.world()
        self.opening.observe(world)
        self.assertIsNotNone(self.opening.engine)
        record, _ = self.world()
        record["player"]["tile"]["value"]["x"] += 1
        self.opening.dispatch(self.use(record))
        self.assertEqual(self.fixture.calls, [])

    def test_berserk_cooldown_blocks_preparation_before_devotion_is_spent(self):
        record, _ = self.world()
        self.fixture.cooldown(record, 14707)
        world = self.use(record)
        self.opening.observe(world)
        self.opening.dispatch(world)
        self.assertIsNone(self.opening.engine)
        self.assertEqual(self.fixture.calls, [])

    def test_scoped_world_retains_all_p1_evidence_and_owns_its_copy(self):
        record, full = self.world()
        record["abilities"]["entries"].append({"struct_id": 999999, "name": "unrelated"})
        record["npcs"]["entities"].append({"config_id": 123, "instance_id": 99})
        record["ui"] = {"reason": None, "complete": True, "widgets": [1, 2, 3]}
        world = self.opening.world(record, now_ns=self.fixture.now)
        self.assertEqual(world.session, full.session)
        self.assertEqual(world.player.adrenaline_percent, full.player.adrenaline_percent)
        self.assertEqual(world.events, full.events)
        self.assertEqual(len(world.npcs.value), 1)
        self.assertNotIn(999999, [row["struct_id"] for row in world.abilities.value])
        self.assertNotIn("ui", world.raw)
        record["inventory"]["slots"][0]["quantity"] = 0
        self.assertEqual(world.inventory.value[0]["quantity"], 1)

    def test_observation_does_not_send_and_urgent_mechanic_defers_rotation(self):
        _, world = self.world()
        self.opening.observe(world)
        self.assertEqual(self.fixture.calls, [])
        self.opening.dispatch(world, deferred=True)
        self.assertEqual(self.fixture.calls, [])
        self.assertEqual(self.opening.engine.index, 0)
        self.opening.dispatch(world)
        self.assertEqual(len(self.fixture.calls), 1)
        # Accepted input without a newer cooldown does not advance or repeat it.
        _, world = self.world()
        self.opening.observe(world)
        self.opening.dispatch(world)
        self.assertEqual(len(self.fixture.calls), 1)
        self.assertEqual(self.opening.engine.index, 0)

    def test_eof_uses_gcd_without_a_personal_cooldown_and_needs_its_cast_signal(self):
        _, world = self.world()
        self.opening.observe(world)
        self.opening.engine.index = 9
        action = self.opening.engine.current_step["actions"][0]
        record, _ = self.world(dormant=False, selected=True)
        record["equipment"]["slots"].append(
            dict(slot=2, item_id=51065, quantity=1, identity_ambiguous=False)
        )
        for ability in record["abilities"]["entries"]:
            if ability["struct_id"] == 11748:
                # A generic button timer is not an EoF-specific delay or acknowledgement.
                ability["cooldown"] = dict(remaining_ms=60000, reason=None, start_tick=900)
        current = self.use(record)
        self.assertTrue(self.opening._ready(action, current))
        self.assertFalse(self.opening._acknowledged(action, current, current))
        record["gcd"] = dict(remaining_ms=1000, reason=None)
        self.assertFalse(self.opening._ready(action, self.use(record)))

    def test_retained_adrenaline_then_asg_confirm_individually(self):
        self.first_two_batches()
        _, world = self.world(dormant=False)
        self.opening.observe(world)
        events = self.opening.dispatch(world)
        sent = next(event for event in events if event["event"] == "p1_batch_sent")
        self.assertEqual(sent["actions"], ["target_cycle", "vulnerability", "greater_barge"])
        self.assertFalse(sent["server_same_tick_confirmed"])
        self.assertEqual(
            [action.virtual_key for action in self.fixture.calls[-1]],
            [ord("A"), ord("S"), ord("G")],
        )
        record, _ = self.world(dormant=False, selected=True)
        self.fixture.cooldown(record, 14678)
        record["inventory"]["slots"][1]["quantity"] = 9
        events = self.opening.observe(self.use(record))
        self.assertEqual(self.opening.engine.index, 3)
        self.assertEqual(
            [event["action"] for event in events if event["event"] == "p1_action_confirmed"],
            ["target_cycle", "vulnerability", "greater_barge"],
        )

    def test_skipped_wake_frame_uses_the_original_budget_for_all_three_actions(self):
        self.first_two_batches()
        self.fixture.sample += 1
        record, _ = self.world(dormant=False, time_ms=10280)
        edge = record["encounter"]["telos_activation"]
        edge["sample_sequence"] -= 1
        edge["observed_ns"] -= 97 * fixtures.MS
        world = self.use(record)
        self.opening.observe(world)
        events = self.opening.dispatch(world)
        sent = next(event for event in events if event["event"] == "p1_batch_sent")
        self.assertEqual(sent["actions"], ["target_cycle", "vulnerability", "greater_barge"])
        self.assertEqual(sent["activation_frame"], edge["sample_sequence"])
        self.assertEqual(sent["activation_tick"], 20)
        self.assertEqual(sent["activation_age_at_send_ns"], 97 * fixtures.MS)
        self.assertEqual(sent["deadline_margin_ns"], 53 * fixtures.MS)

    def test_no_asg_when_first_python_frame_is_late_or_missing_native_evidence(self):
        for change in (
            {"sample_sequence": 4, "observed_ns": 10199 * fixtures.MS},
            {"sample_sequence": 3, "observed_ns": 10150 * fixtures.MS},
            {"valid": False},
            {"game_tick": 19},
            {"instance_id": 5},
            {"runtime_id": 8},
            {"player_instance_id": 0},
            {"sample_sequence": 6},
            {"observed_ns": 10351 * fixtures.MS},
            None,
        ):
            with self.subTest(change=change):
                self.setUp()
                self.first_two_batches()
                self.fixture.sample += 1
                record, _ = self.world(dormant=False, time_ms=10350)
                if change is None:
                    del record["encounter"]["telos_activation"]
                else:
                    record["encounter"]["telos_activation"].update(change)
                world = self.use(record)
                self.opening.observe(world)
                self.opening.dispatch(world)
                self.assertTrue(self.opening.stopped)
                self.assertEqual(len(self.fixture.calls), 2)

    def test_writer_refuses_when_wake_expires_while_preparing_asg(self):
        self.first_two_batches()
        self.fixture.sample += 1
        record, _ = self.world(dormant=False, time_ms=10350)
        edge = record["encounter"]["telos_activation"]
        edge["sample_sequence"] -= 1
        edge["observed_ns"] -= 140 * fixtures.MS
        world = self.use(record)
        self.opening.observe(world)
        self.fixture.now += 11 * fixtures.MS
        self.opening.dispatch(world)
        self.assertTrue(self.opening.stopped)
        self.assertIn("p1_batch_identity_or_age_changed", self.opening.reason)
        self.assertEqual(len(self.fixture.calls), 2)

    def test_priority_deferral_preserves_first_wake_and_rejects_a_late_asg(self):
        self.first_two_batches()
        _, world = self.world(dormant=False)
        self.opening.observe(world)
        self.opening.dispatch(world, deferred=True)
        self.assertEqual(len(self.fixture.calls), 2)
        _, world = self.world(dormant=False, time_ms=self.fixture.now / fixtures.MS + 200)
        events = self.opening.observe(world)
        self.assertTrue(self.opening.stopped)
        self.assertEqual(self.opening.reason, "wake_window_missed")
        self.assertEqual(len(self.fixture.calls), 2)
        self.assertTrue(events)

    def test_queue_loss_and_session_changes_end_only_the_rotation(self):
        _, world = self.world()
        self.opening.observe(world)
        record, _ = self.world()
        record["npc_action_events_lost"] = 1
        self.opening.observe(self.use(record))
        self.assertTrue(self.opening.stopped)
        self.assertIn("event_queue_loss", self.opening.reason)
        self.assertFalse(self.fixture.writer.enabled)
        self.assertEqual(self.fixture.calls, [])
        self.assertEqual(self.fixture.releases, [True])

    def test_phase_two_does_not_invent_sequence_completion_or_close_shared_backend(self):
        backend = Mock()
        self.fixture.writer.device = SharedKeyBatchDevice(
            backend, lambda: None, lambda _: True, lambda: self.fixture.now
        )
        _, world = self.world()
        self.opening.observe(world)
        _, world = self.world(dormant=False, telos={"phase": 2})
        self.opening.observe(world)
        self.assertEqual(self.opening.reason, "phase_one_ended")
        self.assertFalse(self.opening.engine.complete)
        backend.close.assert_not_called()
        backend.release_all.assert_called_once()

    def test_prayer_defensive_and_ordered_rotation_use_one_balanced_win32_transport(self):
        sender = Mock(side_effect=lambda count, *_: count)
        backend = SendInputBackend(sender=sender)
        reports = []
        self.fixture.writer.device = SharedKeyBatchDevice(
            backend,
            lambda: None,
            lambda _: True,
            lambda: self.fixture.now,
            wait=lambda _: None,
            on_input=lambda index, action, accepted, start, end: reports.append(
                (action.virtual_key, accepted)
            ),
        )
        _, world = self.world()
        self.opening.observe(world)
        backend.tap(parse_chord("Ctrl+F4"), 0.05, lambda: None, lambda _: None)
        self.opening.dispatch(world)
        self.assertEqual(reports, [(ord("G"), True)])  # Devotion's Alt+G.
        record, _ = self.world()
        self.fixture.cooldown(record, 25028)
        world = self.use(record)
        self.opening.observe(world)
        backend.tap(parse_chord("Alt+Q"), 0.05, lambda: None, lambda _: None)
        self.opening.dispatch(world, deferred=True)
        self.assertEqual(self.opening.engine.index, 1)
        self.assertEqual(len(reports), 1)
        _, world = self.world()
        self.opening.observe(world)
        self.opening.dispatch(world)
        self.assertEqual(reports, [(ord("G"), True), (ord("F"), True), (0x22, True)])
        self.assertEqual(backend.held, [])
        self.assertEqual(backend.possible_keys, [])
        self.assertFalse(backend.closed)
        self.assertGreater(sender.call_count, 0)
        self.assertEqual(
            [call.args[0] for call in sender.call_args_list if call.args[0] > 1], [4, 4]
        )  # Alt+G, then F followed by Page Down, each one call.


class SharedBatchTests(unittest.TestCase):
    def test_actual_page_scan_shape_preflights_and_sends_on_the_combined_path(self):
        sender = Mock(side_effect=lambda count, *_: count)
        backend = SendInputBackend(sender=sender)
        scans = {ord("F"): 0x21, 0x22: 0x51, 0x21: 0x49, 0x2D: 0x52}
        device = SharedKeyBatchDevice(
            backend, lambda: None, lambda _: True, lambda: 100, scan_for_key=scans.get
        )
        actions = [
            SimpleNamespace(virtual_key=key, modifiers=0) for key in (ord("F"), 0x22, 0x21, 0x2D)
        ]
        chords = device.preflight_bindings(actions)
        self.assertEqual(
            [chord[-1].name for chord in chords], ["F", "PAGEDOWN", "PAGEUP", "INSERT"]
        )
        self.assertTrue(all(chord[-1].extended for chord in chords[1:]))
        sender.assert_not_called()
        device.dispatch_key_batch(actions[:2], object())
        sender.assert_called_once()
        self.assertEqual(sender.call_args.args[0], 4)
        scans[0x22] = 0x7777
        with self.assertRaises(ValueError):
            device.preflight_bindings(actions)
        sender.assert_called_once()

    def test_win32_partial_batch_reports_only_the_inserted_prefix_and_releases_it(self):
        sender = Mock(side_effect=[3, 1])  # A down/up, S down; release S succeeds.
        backend = SendInputBackend(sender=sender)
        reports = []
        device = SharedKeyBatchDevice(
            backend,
            lambda: None,
            lambda _: True,
            lambda: 100,
            on_input=lambda index, action, accepted, start, end: reports.append((index, accepted)),
        )
        actions = [SimpleNamespace(virtual_key=ord(key), modifiers=0) for key in "ASG"]
        with self.assertRaises(BatchInputError) as caught:
            device.dispatch_key_batch(actions, object())
        self.assertEqual(caught.exception.chord_outcomes, [True, False, None])
        self.assertEqual(reports, [(0, True), (1, False)])
        self.assertEqual(sender.call_args_list[0].args[0], 6)
        self.assertEqual(sender.call_args_list[1].args[0], 1)
        self.assertEqual(backend.possible_keys, [])
        self.assertTrue(backend.failed)
        with self.assertRaises(RuntimeError):
            backend.tap_batch([parse_chord("G")], lambda: None)

    def test_win32_batch_does_not_wait_and_guard_refusal_inserts_nothing(self):
        sender = Mock(side_effect=lambda count, *_: count)
        backend = SendInputBackend(sender=sender)
        wait = Mock(side_effect=AssertionError("Batch must not sleep per key"))
        device = SharedKeyBatchDevice(backend, lambda: None, lambda _: True, lambda: 100, wait=wait)
        actions = [SimpleNamespace(virtual_key=ord(key), modifiers=0) for key in "ASG"]
        device.dispatch_key_batch(actions, object())
        sender.assert_called_once()
        self.assertEqual(sender.call_args.args[0], 6)
        wait.assert_not_called()
        device.snapshot_guard = lambda _: False
        with self.assertRaisesRegex(RuntimeError, "snapshot"):
            device.dispatch_key_batch(actions, object())
        sender.assert_called_once()

    def test_native_key_translation_supports_current_letter_page_and_modifier_bindings(self):
        self.assertEqual(native_chord(ord("G"), 4), parse_chord("Alt+G"))
        self.assertEqual(native_chord(0x21, 0), parse_chord("PageUp"))
        self.assertEqual(native_chord(0xBB, 0), parse_chord("Equals"))
        self.assertEqual(native_chord(0x73, 1), parse_chord("Ctrl+F4"))
        self.assertEqual(native_chord(ord("Z"), 0, lambda _: 0x15), parse_chord("Y"))
        for virtual, modifier in ((0xFF, 0), (ord("A"), 8), (0x11, 0)):
            with self.subTest(virtual=virtual, modifier=modifier), self.assertRaises(ValueError):
                native_chord(virtual, modifier)

    def test_shared_backend_checks_each_key_and_logs_partial_submission(self):
        reports, checks = [], []
        backend = Mock()

        def tap(chord, hold, check, wait):
            check()
            checks.append(chord[-1].name)
            if chord[-1].name == "S":
                raise RuntimeError("focus changed")

        backend.tap.side_effect = tap
        device = SharedKeyBatchDevice(
            backend,
            lambda: None,
            lambda _: True,
            lambda: 100,
            on_input=lambda index, action, accepted, start, end: reports.append(
                (index, accepted, start, end)
            ),
        )
        actions = [SimpleNamespace(virtual_key=ord(key), modifiers=0) for key in "ASG"]
        with self.assertRaisesRegex(RuntimeError, "focus changed"):
            device.dispatch_key_batch(actions, object())
        self.assertEqual(checks, ["A", "S"])
        self.assertEqual(reports, [(0, True, 100, 100), (1, False, 100, 100)])
        self.assertEqual(backend.tap.call_count, 2)

    def test_invalid_later_key_is_rejected_before_any_input(self):
        backend = Mock()
        device = SharedKeyBatchDevice(backend, lambda: None, lambda _: True, lambda: 100)
        with self.assertRaises(ValueError):
            device.dispatch_key_batch(
                [
                    SimpleNamespace(virtual_key=ord("A"), modifiers=0),
                    SimpleNamespace(virtual_key=255, modifiers=0),
                ],
                object(),
            )
        backend.tap.assert_not_called()


if __name__ == "__main__":
    unittest.main()
