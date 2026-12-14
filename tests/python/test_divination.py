"""Offline Divination checks. No process access, client files or user input."""

import unittest
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rs3_reader import native
from rs3_reader.divination import (
    RETRY_SECONDS,
    Pack,
    backpack,
    check_route,
    needs_teleport,
    run_step,
    select_site,
    train,
    train_phase,
    training_site,
    travel,
)
from rs3_reader.divination_live import (
    BANK_LANDING,
    RIFT,
    Game,
    HarvestTarget,
    candidates,
)
from rs3_reader.gathering import (
    NPC_PRIMARY,
    REQUIRED_POSE,
    STOP_KEY,
    WALK,
    BlockedError,
    PointerMovedError,
    StopRequestedError,
    bank_open,
)
from rs3_reader.gathering_home import home_button, preset_four
from rs3_reader.gathering_path import (
    GRID,
    RouteUnavailableError,
    SurfaceMap,
    _locations,
    _surface,
    route,
)

SITE = select_site(99)
ORDINARY = HarvestTarget((True, False), 1, 1, 0)
ENRICHED = HarvestTarget((False, True), 4, 2, 1)


def reader_fixture():
    reader = SimpleNamespace(
        info=native.Info(),
        npc_spatial=(native.ActorSpatial * 8)(),
        npcs=(native.NPC * 8)(),
        spatial=native.SpatialInfo(),
        position=native.Position(1, *SITE.rift, 0),
        divination_level=99,
        inventory_info=native.InventoryInfo(),
        items=(native.Item * native.BACKPACK_SLOT_COUNT)(),
        interface_info=native.InterfaceInfo(),
        interfaces=(native.InterfaceObservation * 1)(),
        lodestone_open=False,
        lodestone_unlocks=native.Lodestone(sum(native.Lodestone)),
    )
    reader.interface_info.interface_count = 1
    reader.spatial.player.valid_mask = REQUIRED_POSE
    reader.interfaces[0] = native.InterfaceObservation(4, 0, 517, 0)
    reader.inventory_info.backpack_count = len(reader.items)
    reader.inventory_info.flags = native.InventoryFlags.BACKPACK_READ
    for index, item in enumerate(reader.items):
        item.container_id, item.slot, item.item_id = native.Container.BACKPACK, index, -1
    return reader


class RecoveryTests(unittest.TestCase):
    """Run the real foreground checks and timer against a simulated monotonic clock."""

    def setUp(self):
        self.now = 0.0
        clock = SimpleNamespace(monotonic=lambda: self.now, sleep=self.advance)
        for module in ("divination", "divination_live", "gathering", "gathering_travel"):
            replace = patch(f"rs3_reader.{module}.time", clock)
            replace.start()
            self.addCleanup(replace.stop)
        self.game = Game.__new__(Game)
        self.game.reader = reader_fixture()
        self.game.deadline = 500.0
        self.game.recover_at = float("inf")
        self.game._focused = lambda: True
        self.game.pressed = lambda key: 0
        self.game.refresh = self.refresh
        self.game.teleport = Mock(side_effect=self.teleport)
        self.game.walk = Mock(side_effect=self.walk)
        self.game.harvest = Mock(return_value=False)
        self.game.convert = Mock()
        self.current = SITE.rift
        self.arrivals = []

    def advance(self, seconds):
        self.now += seconds

    def refresh(self):
        self.game._check()
        return self.current

    def teleport(self, key, landing):
        self.game._check()
        self.arrivals.append((self.now, key))
        self.current = landing
        self.game.progress()

    def walk(self, goal, radius):
        self.current = goal
        return goal

    def test_nearby_departure_walks_back_and_finishes_partial_conversion(self):
        game = self.game
        slot = game.reader.items[0]
        slot.item_id, slot.quantity = SITE.enriched, 1
        # Closer than Yanille, so ordinary travel would have skipped teleport.
        self.current = (SITE.rift[0] + 21, SITE.rift[1])
        game.convert.side_effect = lambda site: setattr(slot, "item_id", -1)
        run_step(game, SITE, partial(train_phase, game, SITE, converting=True))
        self.assertAlmostEqual(self.now, 60.25)
        game.teleport.assert_not_called()
        game.walk.assert_called_once_with(SITE.rift, 4)
        game.convert.assert_called_once_with(SITE)
        game.harvest.assert_not_called()

    def test_preset_f4_only_falls_back_while_bank_remains_open(self):
        game = self.game
        game.window = 1
        bank = game.reader.interfaces[0]
        game._hover = Mock(return_value=57)
        game._click = Mock(side_effect=lambda point: setattr(bank, "open", 0))
        with patch("rs3_reader.divination_live.find_button", return_value=(15, 20)) as find:
            bank.open = 1
            game._interface_key = Mock(side_effect=lambda *a, **k: setattr(bank, "open", 0))
            game.prepare()
            game._interface_key.assert_called_once_with("F4", bank=True)
            find.assert_not_called()
            bank.open = 1
            game._interface_key = Mock()
            game.prepare()
            game._interface_key.assert_called_once_with("F4", bank=True)
            game._click.assert_called_once_with((15, 20))

    def test_preset_key_refused_outside_bank(self):
        with self.assertRaises(BlockedError):
            self.game._interface_key("F4", bank=True)

    def test_failed_local_walk_falls_back_to_the_lodestone(self):
        game = self.game
        self.current = (SITE.rift[0] + 30, SITE.rift[1])
        game.harvest.side_effect = self.gain

        def walk(goal, radius):
            if not self.arrivals:
                raise RouteUnavailableError("No accessible route")
            return self.walk(goal, radius)

        game.walk.side_effect = walk
        run_step(game, SITE, partial(train_phase, game, SITE, converting=False, first_gain=True))
        self.assertEqual(self.arrivals, [(60, "Y")])
        self.assertEqual(game.walk.call_count, 2)

    def test_pointer_interruption_during_travel_replans_without_teleport(self):
        game = self.game
        self.current = (SITE.rift[0] + 30, SITE.rift[1])
        game.walk.side_effect = [PointerMovedError("Pointer moved"), SITE.rift]
        run_step(game, SITE, partial(travel, game, SITE))
        game.teleport.assert_not_called()
        self.assertEqual(game.walk.call_count, 2)
        self.assertEqual(self.now, 1)

    def test_spring_on_last_walking_tile_does_not_force_recovery(self):
        game = self.game
        self.current = (2323, 3069)

        def walk(goal, radius):
            self.current = (2286, 3052)
            raise BlockedError("Final tile covered by a spring")

        game.walk.side_effect = walk
        with patch("rs3_reader.divination.candidates", return_value=[ENRICHED]):
            run_step(game, SITE, partial(travel, game, SITE))
        game.walk.assert_called_once_with(SITE.rift, 4)
        game.teleport.assert_not_called()
        self.assertEqual(self.now, 0)

    def test_interrupted_harvest_still_detects_a_full_backpack(self):
        game = self.game
        game.harvest.side_effect = PointerMovedError("Pointer moved")

        def update():
            if self.now >= 0.5:
                for item in game.reader.items:
                    item.item_id, item.quantity = SITE.enriched, 1
            return self.refresh()

        game.refresh = update
        run_step(game, SITE, partial(train_phase, game, SITE, converting=False))
        self.assertEqual(self.now, 0.5)
        game.teleport.assert_not_called()
        game.harvest.assert_called_once()

    def test_pointer_interruption_keeps_checking_conversion_progress(self):
        game = self.game
        slot = game.reader.items[0]
        slot.item_id, slot.quantity = SITE.enriched, 26

        def update():
            slot.quantity = max(0, 26 - int(self.now / 3))
            if not slot.quantity:
                slot.item_id = -1
            return self.refresh()

        game.refresh = update
        game.convert.side_effect = [PointerMovedError("Pointer moved"), None]
        run_step(game, SITE, partial(train_phase, game, SITE, converting=True))
        self.assertEqual(self.now, 78)
        game.teleport.assert_not_called()
        game.walk.assert_not_called()

    def test_enriched_spawn_interrupts_ordinary_harvest_only_once(self):
        game = self.game
        clicks = []

        def harvest(site, *, enriched_only=False):
            clicks.append((self.now, enriched_only))
            return ENRICHED if enriched_only else ORDINARY

        def update():
            energy = game.reader.items[0]
            energy.item_id, energy.quantity = SITE.energy, 1 + int(self.now)
            if self.now >= 10:
                for item in game.reader.items[1:]:
                    item.item_id, item.quantity = SITE.memory, 1
            return self.refresh()

        def targets(reader, site):
            return [ENRICHED, ORDINARY] if 3 <= self.now < 7 else [ORDINARY]

        game.harvest.side_effect = harvest
        game.refresh = update
        with patch("rs3_reader.divination.candidates", side_effect=targets):
            run_step(game, SITE, partial(train_phase, game, SITE, converting=False))
        self.assertEqual(clicks, [(0, False), (3, True), (7.25, False)])
        game.teleport.assert_not_called()

    def test_enriched_only_probe_never_clicks_ordinary_fallback(self):
        game = self.game
        game._project = Mock(side_effect=lambda tile, height, index: (10 + index, 10))
        game._hover = Mock(side_effect=lambda point: NPC_PRIMARY if point[0] == 10 else 23)
        game._click = Mock()
        with patch("rs3_reader.divination_live.candidates", return_value=[ENRICHED, ORDINARY]):
            self.assertIsNone(Game.harvest(game, SITE, enriched_only=True))
            game._click.assert_not_called()
            self.assertEqual(Game.harvest(game, SITE), ORDINARY)
        game._click.assert_called_once_with((10, 10), ORDINARY.instance)

    def test_occluded_enriched_target_reacquired_at_new_index_after_turn(self):
        game = self.game
        moved = ENRICHED._replace(index=3)
        targets = [ENRICHED, ORDINARY]

        def turn(needed):
            self.assertTrue(needed())
            targets[0] = moved
            return needed()

        game.adjust_camera = Mock(side_effect=turn)
        game._project = Mock(side_effect=lambda tile, height, index: (10 + index, 10))
        game._hover = Mock(side_effect=lambda point: WALK if point == (11, 10) else NPC_PRIMARY)
        game._click = Mock()
        with patch("rs3_reader.divination_live.candidates", return_value=targets):
            self.assertEqual(Game.harvest(game, SITE, enriched_only=True), moved)
            self.assertEqual(Game.harvest(game, SITE, enriched_only=True), moved)
            targets.pop(0)
            self.assertIsNone(Game.harvest(game, SITE, enriched_only=True))
        game.adjust_camera.assert_called_once()
        self.assertEqual(game._click.call_count, 2)
        self.assertTrue(
            all(c.args == ((13, 10), moved.instance) for c in game._click.call_args_list)
        )

    def test_occluded_rift_gets_new_screen_points(self):
        game = self.game
        item = game.reader.items[0]
        item.item_id, item.quantity = SITE.enriched, 1
        game.adjust_camera = Mock(side_effect=lambda needed: needed())
        game._project = Mock(
            side_effect=lambda *args: (34, 50) if game.adjust_camera.called else (10, 10)
        )
        game._hover = Mock(side_effect=lambda point: RIFT if point == (34, 50) else WALK)
        game._click = Mock()
        Game.convert(game, SITE)
        game._click.assert_called_once_with((34, 50))
        game.adjust_camera.assert_called_once()

    def test_stalled_primary_action_can_turn_only_after_a_full_retry_period(self):
        game = self.game
        attempts = []

        def turn(needed):
            self.assertTrue(needed())
            attempts.append(self.now)
            return True

        def harvest(site):
            return self.gain(site) if attempts else ORDINARY

        game.adjust_camera = turn
        game.harvest.side_effect = harvest
        with patch("rs3_reader.divination.candidates", return_value=[ORDINARY]):
            run_step(
                game, SITE, partial(train_phase, game, SITE, converting=False, first_gain=True)
            )
        self.assertEqual(attempts, [RETRY_SECONDS])

    def test_brilliant_route_check_only_teleports_and_walks(self):
        site = select_site(80)
        game = self.game
        game.prepare = Mock()
        self.current = site.rift
        check_route(game, site.name)
        game.teleport.assert_called_once_with("A", site.landing)
        game.walk.assert_called_once_with(site.rift, 4)
        game.harvest.assert_not_called()
        game.convert.assert_not_called()
        game.prepare.assert_not_called()

    def test_route_check_reuses_landing_with_small_offset(self):
        site = select_site(80)
        self.current = site.landing[0], site.landing[1] - 1
        check_route(self.game, site.name)
        self.game.teleport.assert_not_called()
        self.game.walk.assert_called_once_with(site.rift, 4)

    def test_brief_departure_cancels_recovery_when_harvest_resumes(self):
        game = self.game
        self.current = (SITE.rift[0] + 25, SITE.rift[1])

        def update():
            if self.now >= 50:
                self.current = SITE.rift
            return self.refresh()

        game.refresh = update
        game.harvest.side_effect = self.gain
        run_step(game, SITE, partial(train_phase, game, SITE, converting=False, first_gain=True))
        self.assertEqual(self.now, 50.25)
        game.teleport.assert_not_called()

    def gain(self, site):
        item = self.game.reader.items[0]
        item.item_id, item.quantity = site.energy, 5
        return ORDINARY

    def test_confirmed_gain_restarts_timer_but_clicks_do_not(self):
        site = select_site(20)
        game = self.game
        self.current = site.rift

        def harvest(target):
            if self.arrivals:
                for item in game.reader.items:
                    item.item_id, item.quantity = target.memory, 1
            elif self.now >= 24:
                self.gain(target)
            return ORDINARY

        game.harvest.side_effect = harvest
        run_step(game, site, partial(train_phase, game, site, converting=False))
        self.assertEqual(self.arrivals, [(144.25, "V")])

    def test_timeout_preserves_elapsed_time_across_focus_loss(self):
        game = self.game
        game._focused = lambda: not (20 <= self.now < 140)
        self.current = BANK_LANDING
        game.harvest.side_effect = self.gain
        run_step(game, SITE, partial(train_phase, game, SITE, converting=False, first_gain=True))
        self.assertEqual(len(self.arrivals), 1)
        self.assertAlmostEqual(self.arrivals[0][0], 180.7, delta=0.15)
        game.harvest.assert_called_once()

    def test_f12_interrupts_unfocused_wait(self):
        game = self.game
        game._focused = lambda: False
        game.pressed = lambda key: -1 if key == STOP_KEY and self.now >= 5 else 0
        with self.assertRaisesRegex(StopRequestedError, "F12"):
            run_step(game, SITE, game.refresh)
        self.assertLess(self.now, 6)
        game.teleport.assert_not_called()

    def test_f12_interrupts_active_recovery(self):
        game = self.game
        self.current = BANK_LANDING
        game.pressed = lambda key: -1 if key == STOP_KEY and self.now >= 61 else 0
        game.teleport.side_effect = lambda key, landing: game.pause(10)
        with self.assertRaises(StopRequestedError):
            run_step(game, SITE, partial(train_phase, game, SITE, converting=False))
        game.teleport.assert_called_once_with("Y", SITE.landing)
        game.walk.assert_not_called()
        self.assertLess(self.now, 61.1)

    def test_failed_recovery_is_rate_limited(self):
        game = self.game
        attempts = []

        def attempt(key, landing):
            attempts.append(self.now)
            if len(attempts) == 1:
                raise BlockedError("Missing minimap button")
            self.teleport(key, landing)

        game.teleport.side_effect = attempt
        operation = Mock(side_effect=[BlockedError("No visible walk target"), None])
        run_step(game, SITE, operation, banking=True)
        self.assertEqual(attempts, [60, 120])
        game.teleport.assert_called_with("B", BANK_LANDING)
        self.assertEqual(operation.call_count, 2)

    def test_hard_errors_cannot_trigger_teleport(self):
        game = self.game
        with self.assertRaisesRegex(RuntimeError, "Invalid live frame"):
            run_step(game, SITE, Mock(side_effect=RuntimeError("Invalid live frame")))
        game.teleport.assert_not_called()

    def test_long_walk_continues_while_approaching_goal(self):
        game = self.game
        game.surface = Mock()
        self.current = (0, 0)
        game._walk_click = lambda path: path[-1]

        def moving():
            self.current = (min(80, int(self.now)), 0)
            return self.refresh()

        game.refresh = moving
        with patch("rs3_reader.gathering_travel.route", return_value=[(80, 0)]):
            run_step(game, SITE, partial(Game.walk, game, (80, 0), 0))
        self.assertGreater(self.now, 80)
        game.teleport.assert_not_called()

    def test_focus_loss_discards_old_target(self):
        game = self.game
        game._focused = lambda: not (0.05 <= self.now < 3)
        clicks = []

        def target():
            position = self.current if self.now < 3 else (2287, 3050)
            game.pause(0.18)
            clicks.append(position)

        run_step(game, SITE, target)
        self.assertEqual(clicks, [(2287, 3050)])
        game.teleport.assert_not_called()

    def test_focus_changes_during_native_click(self):
        game = self.game
        game.reader.snapshot = object()
        game.reader.check_result = Mock()
        game._focused = lambda: not (1 <= self.now < 2)

        def click(*args):
            if self.now == 0:
                self.now = 1
                return native.Result.TARGET
            return native.Result.OK

        game.click = Mock(side_effect=click)
        run_step(game, SITE, lambda: game._click((int(self.now), 5)))
        self.assertEqual([call.args[-2] for call in game.click.call_args_list], [0, 2])
        game.reader.check_result.assert_not_called()
        game.teleport.assert_not_called()

    def _run_level_change(self, level, new_level, unlock, name=None):
        game = self.game
        game.reader.divination_level = level
        self.current = select_site(level).rift
        actions = []

        def harvest(site):
            actions.append(("harvest", site.name))
            if unlock != "conversion":
                game.reader.divination_level = new_level
            if len(actions) == 1 and unlock in ("harvest", "without memories"):
                if unlock == "harvest":
                    slot = game.reader.items[0]
                    slot.item_id, slot.quantity = site.enriched, 1
            else:
                for item in game.reader.items:
                    item.item_id, item.quantity = site.memory, 1
            return ORDINARY

        def convert(site):
            actions.append(("convert", site.name))
            for item in game.reader.items:
                item.item_id = -1
            game.reader.divination_level = new_level

        def prepare():
            self.assertFalse(backpack(game.reader, select_site(level)).memories)
            actions.append("preset 4")
            self.current = BANK_LANDING

        def teleport(key, landing):
            actions.append(key)
            self.teleport(key, landing)

        game.harvest.side_effect = harvest
        game.convert.side_effect = convert
        game.prepare = Mock(side_effect=prepare)
        game.teleport.side_effect = teleport
        train(game, name, True, 1 if unlock == "without memories" else 2, False)
        return actions

    def test_tier_change_converts_then_banks_and_travels_even_after_resume(self):
        for unlock in ("harvest", "conversion", "without memories"):
            with self.subTest(unlock=unlock):
                actions = self._run_level_change(49, 50, unlock)
                expected = [("harvest", "sparkling")]
                if unlock != "without memories":
                    expected.append(("convert", "sparkling"))
                expected.extend(["preset 4", "K", ("harvest", "gleaming"), ("convert", "gleaming")])
                self.assertEqual(actions, expected)
                self.assertEqual(self.current, select_site(50).rift)

    def test_same_tier_and_pinned_colony_finish_pack_without_rebanking(self):
        for name, new_level in ((None, 48), ("sparkling", 50)):
            with self.subTest(name=name):
                actions = self._run_level_change(47, new_level, "harvest", name)
                self.assertEqual(
                    actions,
                    [("harvest", "sparkling")]
                    + [("harvest", "sparkling"), ("convert", "sparkling")] * 2,
                )

    def test_brilliant_skips_inaccessible_tiers_and_banks_at_95(self):
        for level in (85, 90):
            with self.subTest(level=level):
                actions = self._run_level_change(level - 1, level, "conversion")
                self.assertEqual(actions, [("harvest", "brilliant"), ("convert", "brilliant")] * 2)
        actions = self._run_level_change(94, 95, "harvest")
        self.assertEqual(
            actions,
            [
                ("harvest", "brilliant"),
                ("convert", "brilliant"),
                "preset 4",
                "Y",
                ("harvest", "incandescent"),
                ("convert", "incandescent"),
            ],
        )

    def test_locked_yanille_does_not_interrupt_brilliant_at_level_95(self):
        self.game.reader.lodestone_unlocks &= ~native.Lodestone.YANILLE
        actions = self._run_level_change(94, 95, "harvest")
        self.assertEqual(
            actions,
            [("harvest", "brilliant")] + [("harvest", "brilliant"), ("convert", "brilliant")] * 2,
        )

    def test_recovery_uses_the_unlocked_fallback(self):
        game = self.game
        game.reader.lodestone_unlocks = native.Lodestone.CANIFIS
        site = training_site(game.reader)
        game.harvest.side_effect = self.gain
        run_step(game, site, partial(train_phase, game, site, converting=False, first_gain=True))
        self.assertEqual(self.arrivals, [(60, "Alt+C")])
        game.harvest.assert_called_once_with(select_site(70))

    def test_locked_teleport_is_rejected_before_opening_network(self):
        game = self.game
        game.reader.lodestone_unlocks = native.Lodestone.AL_KHARID
        with patch("rs3_reader.gathering_travel.find_button") as find:
            with self.assertRaisesRegex(RuntimeError, "Y is locked"):
                run_step(game, SITE, partial(Game.teleport, game, "Y", SITE.landing))
        find.assert_not_called()
        game.teleport.assert_not_called()

    def test_shortcut_rechecks_activation_after_opening_network(self):
        game = self.game
        game.reader.lodestone_open = True
        game.reader.lodestone_unlocks = native.Lodestone.AL_KHARID
        game.keyboard = Mock()
        with self.assertRaisesRegex(RuntimeError, "Y is locked"):
            game._interface_key("Y")
        game.keyboard.tap.assert_not_called()

    def test_unrelated_log_does_not_confirm_harvest_or_reset_timeout(self):
        game = self.game
        self.current = select_site(40).rift

        def harvest(site):
            if self.arrivals:
                return self.gain(site)
            if self.now >= 12:
                log = game.reader.items[1]
                log.item_id, log.quantity = 1511, 1
            return ORDINARY

        game.harvest.side_effect = harvest
        site = select_site(40)
        run_step(game, site, partial(train_phase, game, site, converting=False, first_gain=True))
        self.assertEqual(self.arrivals, [(120, "Alt+F")])
        self.assertEqual(backpack(game.reader, site), Pack(2, 0, 5))


class DivinationTests(unittest.TestCase):
    def test_fallback_descends_through_all_eligible_routes(self):
        reader = reader_fixture()
        # Ashdale and Burthorpe have flags but neither is a training destination.
        reader.lodestone_unlocks = native.Lodestone.BURTHORPE | native.Lodestone.ASHDALE
        for flag, level in (
            (native.Lodestone.DRAYNOR, 1),
            (native.Lodestone.FALADOR, 10),
            (native.Lodestone.VARROCK, 20),
            (native.Lodestone.SEERS_VILLAGE, 30),
            (native.Lodestone.FREMENNIK, 40),
            (native.Lodestone.KARAMJA, 50),
            (native.Lodestone.OO_GLOG, 60),
            (native.Lodestone.CANIFIS, 70),
            (native.Lodestone.AL_KHARID, 80),
            (native.Lodestone.YANILLE, 95),
        ):
            reader.lodestone_unlocks |= flag
            self.assertEqual(training_site(reader).level, level)
        reader.lodestone_unlocks = native.Lodestone.YANILLE | native.Lodestone.FALADOR
        reader.divination_level = 94
        self.assertEqual(training_site(reader).name, "flickering")
        reader.divination_level = 99
        self.assertEqual(training_site(reader, "glowing").name, "flickering")

    def test_unknown_or_no_eligible_unlocks_stop_before_banking(self):
        for flags, error in (
            (None, "activations unavailable"),
            (native.Lodestone(0), "No unlocked"),
            (native.Lodestone.BURTHORPE | native.Lodestone.ASHDALE, "No unlocked"),
        ):
            game = Mock(reader=reader_fixture())
            game.reader.lodestone_unlocks = flags
            with self.assertRaisesRegex(RuntimeError, error):
                train(game, None, False, 1, False)
            game.prepare.assert_not_called()
            game.teleport.assert_not_called()

    def test_empty_backpack_at_selected_colony_skips_bank(self):
        for kind, network in (("wisp", False), ("spring", False), ("wisp", True)):
            with self.subTest(kind=kind, network=network):
                reader = reader_fixture()
                reader.lodestone_unlocks = native.Lodestone.AL_KHARID
                reader.lodestone_open = network
                site = select_site(80)
                reader.position = native.Position(1, *site.rift, 0)
                reader.info.npc_count = reader.spatial.npc_count = 1
                npc, pose = reader.npcs[0], reader.npc_spatial[0]
                npc.name = f"Brilliant {kind}".encode()
                npc.instance_id = pose.instance_id = 1
                pose.valid_mask = REQUIRED_POSE
                pose.tile = reader.position
                game = Mock(reader=reader)
                game.refresh.return_value = site.rift
                with patch("rs3_reader.divination.train_phase") as phase:
                    train(game, None, False, 1, False)
                game.prepare.assert_not_called()
                game.teleport.assert_not_called()
                self.assertEqual(game.close_network.call_count, int(network))
                self.assertEqual(phase.call_args_list[0].args, (game, site))
                self.assertFalse(phase.call_args_list[0].kwargs["converting"])

    def test_fresh_run_banks_once_and_uses_highest_activated_destination(self):
        game = Mock(reader=reader_fixture())
        game.reader.lodestone_unlocks = (
            native.Lodestone.BURTHORPE | native.Lodestone.KARAMJA | native.Lodestone.FALADOR
        )
        game.refresh.return_value = BANK_LANDING
        with patch("rs3_reader.divination.train_phase"):
            train(game, None, False, 2, False)
        game.prepare.assert_called_once()
        game.teleport.assert_called_once_with("K", select_site(50).landing)

    def test_unrelated_wisp_does_not_skip_preset(self):
        reader = reader_fixture()
        reader.info.npc_count = reader.spatial.npc_count = 1
        npc, pose = reader.npcs[0], reader.npc_spatial[0]
        npc.name = b"Will o' the wisp"
        npc.instance_id = pose.instance_id = 1
        pose.valid_mask = REQUIRED_POSE
        pose.tile = reader.position
        game = Mock(reader=reader)
        game.refresh.return_value = SITE.rift
        with patch("rs3_reader.divination.train_phase"):
            train(game, None, False, 1, False)
        game.prepare.assert_called_once()

    def test_observed_colony_shortcuts_and_memories(self):
        for level, key, landing, memory, enriched in (
            (10, "F", (2967, 3403), 29385, 29396),
            (20, "V", (3214, 3376), 29386, 29397),
            (30, "S", (2689, 3482), 29387, 29398),
            (40, "Alt+F", (2712, 3677), 29388, 29399),
            (50, "K", (2761, 3147), 29389, 29400),
            (60, "O", (2532, 2871), 29390, 29401),
            (70, "Alt+C", (3517, 3515), 29391, 29402),
            (80, "A", (3297, 3184), 29392, 29403),
        ):
            site = select_site(level)
            game = Mock(reader=reader_fixture())
            game.refresh.return_value = (2887, 3535)
            travel(game, site)
            game.teleport.assert_called_once_with(key, landing)
            for slot, item_id in enumerate((memory, enriched, SITE.memory)):
                game.reader.items[slot].item_id = item_id
                game.reader.items[slot].quantity = 1
            self.assertEqual(backpack(game.reader, site), Pack(3, 2, 0))

    def test_tier_boundaries(self):
        for level, name in [
            (1, "pale"),
            (49, "sparkling"),
            (50, "gleaming"),
            (79, "lustrous"),
            (80, "brilliant"),
            (85, "brilliant"),
            (90, "brilliant"),
            (94, "brilliant"),
            (95, "incandescent"),
            (99, "incandescent"),
        ]:
            self.assertEqual(select_site(level).name, name)
        for level in [None, 0, 100]:
            with self.assertRaises(RuntimeError):
                select_site(level)
        with self.assertRaises(RuntimeError):
            select_site(94, "incandescent")

    def test_enrichment_then_wisp_then_distance_within_each_group(self):
        reader = reader_fixture()
        reader.info.npc_count = reader.spatial.npc_count = 8
        for index, (name, offset) in enumerate(
            (
                ("Incandescent spring", 1),
                ("Incandescent wisp", 5),
                ("Enriched incandescent wisp", 2),
                ("Enriched incandescent spring", 6),
                ("Incandescent wisp", 1),
                ("Incandescent wisp", 1),
                ("Will o' the wisp", 1),
                ("Enriched incandescent spring", 1),
            )
        ):
            npc, pose = reader.npcs[index], reader.npc_spatial[index]
            npc.name = name.encode()
            npc.instance_id = pose.instance_id = index + 1
            pose.valid_mask = REQUIRED_POSE
            pose.tile = native.Position(1, SITE.rift[0] + offset, SITE.rift[1], 0)
            pose.fine_x = offset * 512
        reader.npc_spatial[4].valid_mask = native.SpatialFlags.TILE
        reader.npc_spatial[5].instance_id = 50
        self.assertEqual([entry.index for entry in candidates(reader, SITE)], [2, 7, 3, 1, 0])
        reader.npc_spatial[2].tile.plane = 1
        self.assertEqual([entry.index for entry in candidates(reader, SITE)], [7, 3, 1, 0])

    def test_full_with_urn_and_stacked_energy(self):
        reader = reader_fixture()
        for item, identifier, quantity in zip(reader.items, [40801, 29324], [1, 1500]):
            item.item_id, item.quantity = identifier, quantity
        self.assertFalse(backpack(reader, SITE).full)
        for index, item in enumerate(reader.items[2:]):
            item.item_id, item.quantity = (29406 if index < 7 else 29395), 1
        self.assertEqual(backpack(reader, SITE), Pack(28, 26, 1500))
        self.assertTrue(backpack(reader, SITE).full)
        reader.inventory_info.flags = 0
        with self.assertRaises(RuntimeError):
            backpack(reader, SITE)

    def test_lodestone_comparison_and_route_from_current_tile(self):
        self.assertTrue(needs_teleport((2887, 3535), SITE))
        self.assertFalse(needs_teleport((2455, 3070), SITE))
        self.assertFalse(needs_teleport(SITE.landing, SITE))
        self.assertTrue(needs_teleport(SITE.rift, SITE, 1))
        game = Mock(reader=reader_fixture())
        game.refresh.return_value = (2382, 3056)
        travel(game, SITE)
        game.teleport.assert_not_called()
        game.walk.assert_called_once_with(SITE.rift, 4)

    def test_explicit_unmapped_route_stops_before_banking(self):
        game = Mock(reader=reader_fixture())
        game.reader.divination_level = 90
        with self.assertRaises(RuntimeError):
            train(game, "luminous", False, 1, False)
        game.prepare.assert_not_called()

    def test_interrupted_trip_keeps_memories_and_avoids_teleports(self):
        game = Mock(reader=reader_fixture())
        game.reader.items[0].item_id, game.reader.items[0].quantity = SITE.memory, 1
        game.refresh.return_value = SITE.rift
        with patch("rs3_reader.divination.train_phase"):
            train(game, None, False, 1, False)
        game.prepare.assert_not_called()
        game.teleport.assert_not_called()

    def test_conversion_waits_through_partially_empty_backpack(self):
        game = Mock(reader=reader_fixture())
        game.refresh.return_value = SITE.rift
        packs = [Pack(28, 26, 78), Pack(27, 25, 68), Pack(10, 8, 3), Pack(2, 0, 3)]
        with patch("rs3_reader.divination.backpack", side_effect=packs):
            train_phase(game, SITE, converting=True)
        game.convert.assert_called_once_with(SITE)
        game.harvest.assert_not_called()

    def test_closed_unknown_and_bank(self):
        reader = reader_fixture()
        self.assertFalse(bank_open(reader))
        reader.interfaces[0].open = 1
        self.assertTrue(bank_open(reader))
        reader.interfaces[0].reason = 1
        self.assertIsNone(bank_open(reader))

    def test_startup_order_and_one_cycle(self):
        game = Mock(reader=reader_fixture())
        game.refresh.return_value = (2887, 3535)
        record = []
        game.prepare.side_effect = lambda: record.append("4")
        game.teleport.side_effect = lambda key, tile: record.append(key)
        game.walk.side_effect = lambda tile, radius: record.append("walk")
        with patch(
            "rs3_reader.divination.train_phase",
            side_effect=lambda *args, **kw: record.append(kw["converting"]),
        ):
            train(game, None, False, 1, False)
        self.assertEqual(record, ["4", "Y", "walk", False, True])

    def test_route_finds_bridge_and_replans(self):
        surface = SurfaceMap.__new__(SurfaceMap)
        surface._load = Mock()
        surface.heights = {(x, y): 50 for x in range(7) for y in range(7) if x != 3 or y in (1, 6)}
        surface.walls, surface.obstacles = set(), set()
        path = route(surface, (0, 2), (6, 2), 0)
        self.assertIn((3, 1), path)
        path = route(surface, (1, 2), (6, 2), 0, {(3, 1)})
        self.assertIn((3, 6), path)
        self.assertEqual(path[-1], (6, 2))
        with self.assertRaises(RuntimeError):
            route(surface, (1, 2), (6, 2), 0, {(3, 1), (3, 6)})

    def test_map_formats(self):
        grid, bridge = _surface(b"jagx\x01\0" + b"\x01\0\x12\0\0" * (GRID * GRID))
        self.assertEqual(grid[-1], (1, 18))
        self.assertIsNone(bridge)
        self.assertEqual(list(_locations(b"\x06\x42\x29\0\0")), [(5, 1, 1, 0, 10, 1)])
        with self.assertRaises(ValueError):
            _surface(b"unknown")

    def test_button_scaling_and_negative_cases(self):
        width, height = 800, 500
        image = bytearray(width * height * 4)

        def paint(x, y, color):
            start = (y * width + x) * 4
            image[start : start + 4] = bytes((*color, 255))

        self.assertIsNone(home_button(image, width, height))
        self.assertIsNone(preset_four(image, width, height))
        for length in (10, 16, 24):
            image[:] = bytes(len(image))
            x, y = 116 + 2 * length, 54 + length
            for sign in (-1, 1):
                for dx, dy in [(0, sign), (sign, 0)]:
                    for offset, color in [
                        (0.36, (112, 63, 70)),
                        (0.72, (112, 63, 70)),
                        (1.3, (208, 160, 130)),
                    ]:
                        paint(
                            round(x + dx * offset * length), round(y + dy * offset * length), color
                        )
            for column in range(x - length // 2, x + length // 2):
                paint(column, y, (245, 245, 245))
                if column in (x - length // 2, x + length // 2 - 1):
                    for sign in (-1, 1):
                        paint(column, round(y + sign * length * 0.36), (240, 240, 240))
            self.assertEqual(home_button(image, width, height), (x, y))
        for pitch in (30, 50, 70):
            image[:] = bytes(len(image))
            for top in (70, 70 + pitch):
                for index in range(6):
                    center = 130 + index * pitch
                    for column in range(center - pitch // 3, center + pitch // 3):
                        paint(column, top, (76, 108, 126))
                    paint(center, top + round(pitch * 0.44), (205, 210, 220))
            self.assertEqual(
                preset_four(image, width, height), (130 + pitch * 3, 70 + round(pitch * 0.44))
            )
            # The familiar and locked presets 8/9 have no bright top border.
            for top, index in ((70, 5), (70 + pitch, 2), (70 + pitch, 3)):
                center = 130 + index * pitch
                for column in range(center - pitch // 3, center + pitch // 3):
                    paint(column, top, (0, 0, 0))
            self.assertIsNone(preset_four(image, width, height))
            for index in (4, 5):
                center = 130 + index * pitch
                cy = 70 + pitch + round(pitch * 0.44)
                for x in range(center - pitch // 8, center + pitch // 8):
                    for y in range(cy - pitch // 8, cy + pitch // 8):
                        paint(x, y, (70, 160, 205))
            self.assertEqual(
                preset_four(image, width, height), (130 + pitch * 3, 70 + round(pitch * 0.44))
            )
