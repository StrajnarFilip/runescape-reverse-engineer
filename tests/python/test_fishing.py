"""Replay fishing snapshots without a client, cache files or desktop input."""

import unittest
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rs3_reader import native
from rs3_reader.action_bar_keys import BAR_ITEM_KNOWN, BAR_KEY_KNOWN
from rs3_reader.fishing import (
    ANCHOVIES,
    AREA_RADIUS,
    BANK_RADIUS,
    COAST,
    FEATHER,
    FISHING_BAIT,
    PIKE,
    RIVER,
    SALMON,
    SHRIMPS,
    SPOT_RADIUS,
    SWAMP,
    TROUT,
    VILLAGE,
    FishingGame,
    NoSpotsError,
    area_at,
    drop_binding,
    fishing_plan,
    fishing_site,
    nearby,
    primary_method,
    travel_plan,
)
from rs3_reader.fishing_bar import SetupUnavailableError
from rs3_reader.gathering import (
    NPC_PRIMARY,
    RECOVERY_SECONDS,
    REQUIRED_POSE,
    WALK,
    BlockedError,
    FocusLostError,
    StopRequestedError,
    as_tile,
)
from rs3_reader.gathering_travel import LODESTONES
from rs3_reader.rotation_keys import KEYS, KeyboardBackend


class ArchiveFixture:
    """Minimal synthetic definitions, including a secondary option."""

    def read_file(self, config, shift):
        return {
            1: b"\x0c\x01\x1eLure\0\x20Bait\0",
            2: b"\x5d\x1eBait\0",
            3: b"\x7f\0\0\x1eNet\0",
            4: b"\x1eHarpoon\0\x20Net\0",
            5: b"\x1eNet",
            6: b"\xff\x1eLure\0",
        }[config]


def fixture(origin=(3107, 3433)):
    reader = SimpleNamespace(
        position=native.Position(1, *origin, 0),
        fishing_level=54,
        fishing_full_message=False,
        info=native.Info(),
        spatial=native.SpatialInfo(),
        npcs=(native.NPC * 4)(),
        npc_spatial=(native.ActorSpatial * 4)(),
        inventory_info=native.InventoryInfo(),
        items=(native.Item * native.BACKPACK_SLOT_COUNT)(),
        interface_info=native.InterfaceInfo(),
        action_bar=(native.ActionBarSlot * 4)(),
        interfaces=[native.InterfaceObservation(4, 0, 517, 0)],
        lodestone_open=False,
        lodestone_unlocks=native.Lodestone.LUMBRIDGE | native.Lodestone.EDGEVILLE,
    )
    player = reader.spatial.player
    player.valid_mask = REQUIRED_POSE | native.SpatialFlags.TARGET
    player.target_runtime_id = -1
    reader.info.npc_count = reader.spatial.npc_count = 2
    for index, (config, offset) in enumerate(((1, 5), (2, 1), (3, 2), (4, 1))):
        npc, pose = reader.npcs[index], reader.npc_spatial[index]
        npc.name, npc.config_id = b"Fishing spot", config
        npc.flags = native.NPCFlags.NAME | native.NPCFlags.CONFIG
        npc.instance_id = pose.instance_id = index + 10
        npc.runtime_id = pose.runtime_id = index + 100
        pose.valid_mask = REQUIRED_POSE
        pose.tile = native.Position(1, origin[0] + offset, origin[1], 0)
    reader.interface_info.interface_count = 1
    reader.interface_info.action_bar_count = 3
    for index, fish in enumerate((PIKE, TROUT, SHRIMPS)):
        slot = reader.action_bar[index]
        slot.flags = BAR_KEY_KNOWN | BAR_ITEM_KNOWN
        slot.display_bar, slot.preset_bar, slot.slot = 3, 6, 9 + index
        slot.item_id, slot.key_code = fish.item, 18 + index
    reader.inventory_info.flags = native.InventoryFlags.BACKPACK_READ
    reader.inventory_info.backpack_count = len(reader.items)
    for index, item in enumerate(reader.items):
        item.container_id, item.slot, item.item_id = native.Container.BACKPACK, index, -1
        item.quantity = 1
    reader.items[0].item_id, reader.items[1].item_id = FISHING_BAIT, FEATHER
    return reader


class FishingTests(unittest.TestCase):
    def setUp(self):
        self.reader = fixture()
        self.archive = ArchiveFixture()
        self.counts = Counter({FEATHER: 50, FISHING_BAIT: 30})
        game = self.game = FishingGame.__new__(FishingGame)
        game.reader, game.archive = self.reader, self.archive
        game.keep, game.requested, game.previous = False, "auto", None
        game.refresh = Mock()
        game._project = Mock(return_value=(250, 400))
        game._hover = Mock(return_value=NPC_PRIMARY)
        game._click = Mock()
        game.pause = Mock(side_effect=StopRequestedError)

    def test_only_primary_option_and_known_header(self):
        self.assertEqual(
            [primary_method(self.archive, value) for value in range(1, 8)],
            ["lure", "bait", "net", None, None, None, None],
        )

    def enable_travel(self):
        """Simulate landing and walking while the normal fishing loop chooses actions."""
        game = self.game
        game.surface = object()
        game.refresh = Mock(side_effect=lambda **kwargs: as_tile(game.reader.position))

        def teleport(key, landing):
            game.reader.position = native.Position(1, *landing, 0)

        def walk(bank, radius):
            reader = game.reader
            reader.position = native.Position(1, *bank, 0)
            for index, pose in enumerate(reader.npc_spatial):
                pose.tile = native.Position(1, bank[0] + (5, 1, 2, 1)[index], bank[1], 0)
            reader.info.npc_count = reader.spatial.npc_count = 3
            reader.spatial.player.target_kind = native.SpatialTargetKind.NONE

        game.teleport = Mock(side_effect=teleport)
        game.walk = Mock(side_effect=walk)

    def test_training_banks_and_lodestone_bits(self):
        for level in (1, 15, 20, 24):
            self.assertEqual(fishing_site(level), SWAMP)
        for level in (25, 30, 99):
            self.assertEqual(fishing_site(level), VILLAGE)
        self.assertEqual(LODESTONES[SWAMP.key], 1 << 7)
        self.assertEqual(LODESTONES[VILLAGE.key], 1 << 5)
        for level in (None, 0, -1):
            with self.assertRaisesRegex(RuntimeError, "level unavailable"):
                fishing_site(level)

    def test_no_initial_spots_teleports_and_uses_bait_when_unlocked(self):
        self.enable_travel()
        self.reader.fishing_level = 24
        self.reader.info.npc_count = 0
        with self.assertRaises(StopRequestedError):
            self.game.train()
        self.game.teleport.assert_called_once_with("L", (3233, 3221))
        self.game.walk.assert_called_once_with(SWAMP.bank, BANK_RADIUS)
        self.game._click.assert_called_once_with((250, 400), 11)

    def test_coastal_auto_prefers_nearest_supplied_bait_with_net_fallback(self):
        reader = fixture(SWAMP.bank)
        reader.info.npc_count = reader.spatial.npc_count = 4
        reader.npcs[3].config_id = 2
        reader.npc_spatial[1].tile.x = SWAMP.bank[0] + 8
        reader.npc_spatial[3].tile.x = SWAMP.bank[0] + 4
        spots = nearby(reader, self.archive)
        net, closer, farther = spots
        self.assertEqual([s.method for s in spots], ["net", "bait", "bait"])
        for site in (SWAMP, None):
            for level in (5, 10, 15, 24):
                plan, _ = fishing_plan(spots, self.counts, "auto", level, site)
                self.assertEqual(plan, [closer, farther, net])
            self.assertEqual(fishing_plan(spots, self.counts, "auto", 4, site)[0], [net])
            self.assertEqual(fishing_plan(spots, Counter(), "auto", 10, site)[0], [net])
            self.assertEqual(fishing_plan([net], self.counts, "auto", 10, site)[0], [net])
        self.assertEqual(fishing_plan(spots, self.counts, "net", 10)[0], [net])
        with self.assertRaises(NoSpotsError):
            fishing_plan([closer], self.counts, "auto", 4, SWAMP)
        with self.assertRaises(NoSpotsError):
            fishing_plan([closer], Counter(), "auto", 10, SWAMP)

    def test_reaching_level_five_switches_from_active_net_once(self):
        self.enable_travel()
        game = self.game
        reader = game.reader = fixture(SWAMP.bank)
        reader.info.npc_count = reader.spatial.npc_count = 3
        reader.fishing_level = 4
        player = reader.spatial.player
        player.target_kind, player.target_runtime_id = native.SpatialTargetKind.NPC, 102

        def advance(seconds):
            if reader.fishing_level == 4:
                game._click.assert_not_called()
                reader.fishing_level = 5
            else:
                raise StopRequestedError()

        game.pause.side_effect = advance
        game._click.side_effect = lambda point, instance: setattr(player, "target_runtime_id", 101)
        with self.assertRaises(StopRequestedError):
            game.train()
        game._click.assert_called_once_with((250, 400), 11)
        game.teleport.assert_not_called()
        game.walk.assert_not_called()

    def test_obstructed_bait_does_not_reclick_a_productive_net(self):
        game = self.game
        reader = game.reader = fixture(SWAMP.bank)
        reader.info.npc_count = reader.spatial.npc_count = 3
        reader.fishing_level = 10
        reader.spatial.player.target_kind = native.SpatialTargetKind.NPC
        reader.spatial.player.target_runtime_id = 102
        game.cast = Mock(return_value=None)
        with self.assertRaises(StopRequestedError):
            game.train()
        game.cast.assert_called_once()
        self.assertEqual([spot.method for spot in game.cast.call_args.args[0]], ["bait"])
        game._click.assert_not_called()

    def test_25_switches_during_active_catch_after_final_shore_drop(self):
        self.enable_travel()
        game = self.game
        reader = game.reader = fixture(SWAMP.bank)
        reader.info.npc_count = reader.spatial.npc_count = 3
        reader.fishing_level = 24
        # No Bait spot in range before the level-up. Walking refreshes all NPC tiles.
        reader.npc_spatial[1].tile.x += SPOT_RADIUS
        reader.spatial.player.target_kind = native.SpatialTargetKind.NPC
        reader.spatial.player.target_runtime_id = 102
        events = []

        def advance(seconds):
            if events:
                raise StopRequestedError()
            reader.fishing_level = 25
            reader.items[2].item_id = SHRIMPS.item
            events.append("25")

        def drop(fish, before):
            self.assertEqual(fish, SHRIMPS)
            game.teleport.assert_not_called()
            reader.items[2].item_id = -1
            events.append("drop")

        game.pause.side_effect = advance
        game.drop = drop
        with self.assertRaises(StopRequestedError):
            game.train()
        self.assertEqual(events, ["25", "drop"])
        game.teleport.assert_called_once_with("E", (3067, 3505))
        game.walk.assert_called_once_with(VILLAGE.bank, BANK_RADIUS)
        game._click.assert_called_once_with((250, 400), 11)

    def test_25_during_net_hover_does_not_click_the_old_spot(self):
        game = self.game
        game.reader = fixture(SWAMP.bank)
        game.reader.info.npc_count = game.reader.spatial.npc_count = 3
        game.site = SWAMP
        game.reader.fishing_level = 24
        game.reader.items[0].item_id = -1
        spots, _, _ = game.observe()

        def level_up(point):
            game.reader.fishing_level = 25
            return NPC_PRIMARY

        game._hover.side_effect = level_up
        self.assertIsNone(game.cast(spots))
        game._click.assert_not_called()

    def test_locked_or_unknown_lodestone_walks_from_actual_tile(self):
        self.enable_travel()
        for unlocks in (native.Lodestone.LUMBRIDGE, None):
            self.reader.position = native.Position(1, *SWAMP.bank, 0)
            self.reader.lodestone_unlocks = unlocks
            self.game.reach_site()
            self.game.teleport.assert_not_called()
            self.game.walk.assert_called_once_with(VILLAGE.bank, BANK_RADIUS)
            self.game.walk.reset_mock()
        self.reader.position.plane = 1
        with self.assertRaisesRegex(RuntimeError, "surface"):
            self.game.reach_site()
        self.game.walk.assert_not_called()

    def test_stay_at_current_bank_walk_from_landing_or_opposite_bank(self):
        spots = nearby(self.reader, self.archive)
        self.assertEqual(travel_plan(self.reader, VILLAGE, spots, self.counts), "stay")
        for tile in (VILLAGE.landing, (3115, 3435), (3095, 3442)):
            self.reader.position = native.Position(1, *tile, 0)
            spots = nearby(self.reader, self.archive)
            self.assertEqual(travel_plan(self.reader, VILLAGE, spots, self.counts), "walk")

    def test_failed_arrival_or_missing_spots_never_cast(self):
        self.enable_travel()
        self.reader.info.npc_count = 0
        self.reader.position = native.Position(1, *VILLAGE.landing, 0)
        self.game.walk.side_effect = None
        with self.assertRaisesRegex(BlockedError, "Did not reach"):
            self.game._fish()
        self.reader.position = native.Position(1, *VILLAGE.bank, 0)
        with self.assertRaisesRegex(RuntimeError, "No supported"):
            self.game._fish()
        self.game._hover.assert_not_called()
        self.game._click.assert_not_called()

    def test_river_skips_unsupplied_method_even_if_it_is_closer(self):
        self.enable_travel()
        for absent, expected in ((FISHING_BAIT, 10), (FEATHER, 11)):
            self.game.reader = fixture()
            self.game.reader.items[0 if absent == FISHING_BAIT else 1].item_id = -1
            if absent == FEATHER:
                self.game.reader.npc_spatial[0].tile.x = self.game.reader.position.x
            with self.assertRaises(StopRequestedError):
                self.game.train()
            self.game._click.assert_called_once_with((250, 400), expected)
            self.game._click.reset_mock()
        self.game.walk.assert_not_called()
        self.game.teleport.assert_not_called()

    def test_supply_lost_during_hover_rejects_that_click(self):
        for method, index in (("lure", 1), ("bait", 0)):
            self.game.reader = fixture()
            self.game.requested = method
            spots, _, _ = self.game.observe()

            def use_last(point, index=index):
                self.game.reader.items[index].item_id = -1
                return NPC_PRIMARY

            self.game._hover.side_effect = use_last
            self.assertIsNone(self.game.cast(spots))
        self.game._click.assert_not_called()

    def test_no_supplies_stops_before_river_travel_but_level_one_can_net(self):
        self.enable_travel()
        self.reader.items[0].item_id = self.reader.items[1].item_id = -1
        self.reader.position = native.Position(1, *SWAMP.bank, 0)
        with self.assertRaisesRegex(RuntimeError, "Missing supplies"):
            self.game.train()
        self.game.teleport.assert_not_called()
        self.game.walk.assert_not_called()
        self.game._hover.assert_not_called()
        self.reader.fishing_level = 1
        self.reader.position = native.Position(1, *VILLAGE.bank, 0)
        with self.assertRaises(StopRequestedError):
            self.game.train()
        self.game._click.assert_called_once_with((250, 400), 12)

    def test_nearest_tile_across_methods_and_explicit_filter(self):
        spots = nearby(self.reader, self.archive)
        self.assertEqual([s.method for s in spots], ["bait", "lure"])
        self.assertEqual(fishing_plan(spots, self.counts, "auto", 25), (spots, RIVER))
        self.assertEqual(fishing_plan(spots, self.counts, "lure", 25), (spots[1:], RIVER))
        self.counts[FISHING_BAIT] = 0
        self.assertEqual(fishing_plan(spots, self.counts, "auto", 25), (spots[1:], RIVER))
        with self.assertRaisesRegex(RuntimeError, "supplies"):
            fishing_plan(spots, self.counts, "bait", 25)
        with self.assertRaisesRegex(RuntimeError, "No net"):
            fishing_plan(spots, self.counts, "net", 25)

    def test_requirements_by_water_and_fallback_to_unlocked_spot(self):
        river = nearby(self.reader, self.archive)
        coast_reader = fixture((3239, 3146))
        coast_reader.info.npc_count = coast_reader.spatial.npc_count = 3
        coast = nearby(coast_reader, self.archive)
        self.assertEqual([s.minimum for s in river], [25, 20])
        self.assertEqual(river[0].catches(24), ())
        self.assertEqual(river[0].catches(25), (PIKE,))
        self.assertEqual(river[1].catches(19), ())
        self.assertEqual(river[1].catches(20), (TROUT,))
        self.assertEqual(river[1].catches(29), (TROUT,))
        self.assertEqual(river[1].catches(30), (TROUT, SALMON))
        self.assertEqual([s.minimum for s in coast], [5, 1])
        for spots, threshold, fish in ((river, 25, RIVER), (coast, 5, COAST)):
            self.assertEqual(
                fishing_plan(spots, self.counts, "auto", threshold - 1), (spots[1:], fish)
            )
            self.assertEqual(fishing_plan(spots, self.counts, "auto", threshold), (spots, fish))
            with self.assertRaisesRegex(RuntimeError, "too low"):
                fishing_plan(spots, self.counts, "bait", threshold - 1)
            self.assertEqual(
                fishing_plan(spots, self.counts, "auto", spots[1].minimum), (spots[1:], fish)
            )

    def test_unknown_level_and_underlevel_never_act(self):
        for level in (None, 0, 19):
            self.reader.fishing_level = level
            with self.assertRaisesRegex(RuntimeError, "Fishing"):
                self.game.train()
        self.game._hover.assert_not_called()
        self.game._click.assert_not_called()

    def test_area_uses_spot_with_inclusive_radius_and_rejects_ambiguity(self):
        self.assertEqual(area_at((3108 + AREA_RADIUS, 3433)), RIVER)
        self.assertIsNone(area_at((3108 + AREA_RADIUS, 3434)))
        self.assertIsNone(area_at((100, 100)))
        areas = (((10, 10), RIVER), ((20, 20), COAST))
        with patch("rs3_reader.fishing.FISHING_AREAS", areas):
            self.assertIsNone(area_at((15, 15)))

    def test_recheck_level_after_hover(self):
        spots, _, _ = self.game.observe()

        def drain(point):
            self.reader.fishing_level = 19
            return NPC_PRIMARY

        self.game._hover.side_effect = drain
        self.assertIsNone(self.game.cast(spots))
        self.game._click.assert_not_called()

    def test_net_with_no_supplies_does_not_drop_river_fish(self):
        reader = self.game.reader = fixture((3239, 3146))
        reader.info.npc_count = reader.spatial.npc_count = 4
        reader.items[0].item_id, reader.items[1].item_id = PIKE.item, -1
        self.game.drop = Mock()
        with self.assertRaises(StopRequestedError):
            self.game.train()
        self.assertEqual(self.game.drops, COAST)
        self.game.drop.assert_not_called()
        self.game._click.assert_called_once_with((250, 400), 12)

    def test_net_drops_by_live_keys_while_target_stays_active(self):
        self.game.requested = "net"
        reader = self.game.reader = fixture((3239, 3146))
        reader.info.npc_count = reader.spatial.npc_count = 3
        reader.spatial.player.target_runtime_id = 102
        reader.spatial.player.target_kind = native.SpatialTargetKind.NPC
        reader.interface_info.action_bar_count = 4
        for index, fish in enumerate((SHRIMPS, ANCHOVIES)):
            slot = reader.action_bar[2 + index]
            slot.item_id = fish.item
            slot.key_code = 17 - index
            slot.flags = BAR_KEY_KNOWN | BAR_ITEM_KNOWN
            slot.display_bar, slot.preset_bar, slot.slot = 1, 1, 2 - index
            reader.items[2 + index].item_id = fish.item
        reader.items[4].item_id = PIKE.item
        presses = []

        def drop(key, seconds, hold):
            presses.append(key)
            reader.items[{"2": 2, "1": 3}[key]].item_id = -1
            hold(seconds)

        self.game._press = drop
        self.game.pause.side_effect = [None, None, StopRequestedError]
        with self.assertRaises(StopRequestedError):
            self.game.train()
        self.assertEqual(presses, ["2", "1"])
        self.game._click.assert_not_called()
        self.assertEqual(reader.items[4].item_id, PIKE.item)

    def test_refuse_before_input_even_with_fish_present(self):
        reader = self.reader
        reader.items[2].item_id = TROUT.item
        reader.npcs[0].name = b"Fishing spot guide"
        reader.npc_spatial[1].tile.x = reader.position.x + SPOT_RADIUS + 1
        self.game.drop = Mock()
        with self.assertRaisesRegex(RuntimeError, "No supported"):
            self.game.train()
        self.game._hover.assert_not_called()
        self.game._click.assert_not_called()
        self.game.drop.assert_not_called()

    def test_stale_mismatched_and_wrong_plane_spots(self):
        reader = self.reader
        reader.npc_spatial[0].instance_id += 1
        reader.npc_spatial[1].tile.plane = 1
        self.assertFalse(nearby(reader, self.archive))
        reader.npc_spatial[1].tile.plane = 0
        reader.spatial.sample_sequence += 1
        self.assertFalse(nearby(reader, self.archive))

    def test_refuse_walk_hover_moved_spot_and_camera_drift(self):
        game = self.game
        game.requested = "bait"
        spots, _, _ = game.observe()
        game._hover.return_value = WALK
        self.assertIsNone(game.cast(spots))
        game._hover.return_value = NPC_PRIMARY
        game._project.side_effect = [(250, 400), (300, 400)] * 3
        self.assertIsNone(game.cast(spots))
        game._project.side_effect = None

        def move(point):
            self.reader.npc_spatial[1].tile.y += 1
            return NPC_PRIMARY

        game._hover.side_effect = move
        self.assertIsNone(game.cast(spots))
        game._click.assert_not_called()

    def test_partial_start_clicks_before_drop_and_does_not_wait(self):
        for item in self.reader.items[2:-1]:
            item.item_id = PIKE.item
        events = []
        self.game._click.side_effect = lambda point, instance: events.append(instance)

        def drop(fish, count):
            events.append((fish, count))
            raise StopRequestedError

        self.game.drop = drop
        with self.assertRaises(StopRequestedError):
            self.game.train()
        self.assertEqual(events, [11, (PIKE, 25)])
        self.game.pause.assert_not_called()

    def test_full_start_dismisses_only_a_confirmed_warning_then_frees_one_slot(self):
        reader, game = self.reader, self.game
        events = []
        for warning in (True, False):
            with self.subTest(warning=warning):
                game.previous = None
                events.clear()
                reader.fishing_full_message = warning
                for item in reader.items[2:]:
                    item.item_id = PIKE.item

                def press(key, seconds, wait):
                    self.assertTrue(reader.fishing_full_message)
                    events.append(key)

                def settle(seconds):
                    reader.fishing_full_message = False

                def drop(fish, count, *, single=False):
                    self.assertFalse(reader.fishing_full_message)
                    events.append((fish, count, single))
                    if single:
                        reader.items[2].item_id = -1
                    else:
                        raise StopRequestedError

                game._press = press
                game.pause.side_effect = settle
                game._click.side_effect = lambda point, instance: events.append(instance)
                game.drop = drop
                with self.assertRaises(StopRequestedError):
                    game.train()
                expected = ["Esc"] if warning else []
                self.assertEqual(events, [*expected, (PIKE, 26, True), 11, (PIKE, 25, False)])

    def test_unknown_message_or_stuck_warning_prevents_fishing_and_drops(self):
        game = self.game
        self.reader.items[2].item_id = TROUT.item
        self.reader.fishing_full_message = None
        game._press = Mock()
        game.drop = Mock()
        with self.assertRaisesRegex(RuntimeError, "Unknown dialog"):
            game._fish()
        game._press.assert_not_called()
        self.reader.fishing_full_message = True
        with patch("rs3_reader.fishing.MESSAGE_CLOSE_SECONDS", 0):
            with self.assertRaisesRegex(RuntimeError, "stayed open"):
                game._fish()
            with self.assertRaisesRegex(RuntimeError, "stayed open"):
                game._fish()
        game._press.assert_called_once()
        self.assertEqual(game._press.call_args.args[0], "Esc")
        game._click.assert_not_called()
        game.drop.assert_not_called()

    def test_warning_during_hover_prevents_click(self):
        spots, _, _ = self.game.observe()

        def warn(point):
            self.reader.fishing_full_message = True
            return NPC_PRIMARY

        self.game._hover.side_effect = warn
        self.assertIsNone(self.game.cast(spots))
        self.game._click.assert_not_called()

    def test_warning_during_hold_releases_fish_key_before_esc(self):
        reader, game = self.reader, self.game
        reader.items[2].item_id = reader.items[3].item_id = TROUT.item
        reader.spatial.player.target_runtime_id = 101
        reader.spatial.player.target_kind = native.SpatialTargetKind.NPC
        events = []

        def press(key, seconds, wait):
            events.append(key)
            if key == "Esc":
                raise StopRequestedError
            reader.fishing_full_message = True
            wait(seconds)
            events.append("released")

        game._press = press
        game.pause.side_effect = None
        game._click = Mock(side_effect=AssertionError)
        with self.assertRaises(StopRequestedError):
            game.train()
        self.assertEqual(events, ["4", "released", "Esc"])

    def test_keep_full_includes_unrelated_items_and_stacks(self):
        self.game.keep = True
        self.reader.fishing_full_message = True
        self.game._press = Mock()
        self.reader.items[0].quantity = 500
        for item in self.reader.items[2:]:
            item.item_id = 100
        self.game.train()
        self.game._click.assert_not_called()
        self.game._press.assert_not_called()

    def test_active_target_avoids_reclick_then_reselects_when_gone(self):
        self.game.adjust_camera = Mock()
        player = self.reader.spatial.player
        player.target_runtime_id, player.target_kind = 101, native.SpatialTargetKind.NPC
        with self.assertRaises(StopRequestedError):
            self.game.train()
        self.game._click.assert_not_called()
        self.reader.info.npc_count = 1
        with self.assertRaises(StopRequestedError):
            self.game.train()
        self.game._click.assert_called_once_with((250, 400), 10)
        self.game.adjust_camera.assert_not_called()

    def test_failed_cast_reselects_nearest_after_turn(self):
        game = self.game

        def turn(needed):
            self.assertTrue(needed())
            # The old closest spot vanished. Reselect from the next observation.
            self.reader.info.npc_count = 1
            return needed()

        game.adjust_camera = Mock(side_effect=turn)
        game._project.side_effect = lambda *args: (125, 160) if game.adjust_camera.called else None
        with self.assertRaises(StopRequestedError):
            game.train()
        game.adjust_camera.assert_called_once()
        game._hover.assert_called_once_with((125, 160))
        game._click.assert_called_once_with((125, 160), 10)

    def test_camera_refuses_when_target_becomes_active_or_old_spots_move(self):
        game = self.game
        spots, _, _ = game.observe()
        player = self.reader.spatial.player
        player.target_kind, player.target_runtime_id = native.SpatialTargetKind.NPC, 101
        self.assertFalse(game._cast_needed(spots))
        player.target_kind = native.SpatialTargetKind.NONE
        for pose in self.reader.npc_spatial:
            pose.tile.x += 1
        self.assertFalse(game._cast_needed(spots))

    def test_no_blind_click_or_endless_turns_after_failed_hovers(self):
        game = self.game
        game.adjust_camera = Mock(return_value=True)
        game._hover.return_value = WALK
        with self.assertRaisesRegex(RuntimeError, "No fishing hover"):
            game._fish()
        self.assertEqual(game.adjust_camera.call_count, 2)
        game._click.assert_not_called()

    def test_temporary_loss_of_all_spots_retries_without_early_click(self):
        self.enable_travel()
        game = self.game
        self.reader.position = native.Position(1, *VILLAGE.bank, 0)
        self.reader.info.npc_count = 0

        def reappear(seconds):
            if self.reader.info.npc_count:
                raise StopRequestedError()
            game._click.assert_not_called()
            self.reader.info.npc_count = 2

        game.pause.side_effect = reappear
        with self.assertRaises(StopRequestedError):
            game.train()
        game._click.assert_called_once_with((250, 400), 11)
        game.teleport.assert_not_called()

    def test_stalled_target_recasts_then_uses_verified_lodestone(self):
        self.enable_travel()
        game = self.game
        self.reader.position = native.Position(1, *VILLAGE.bank, 0)
        player = self.reader.spatial.player
        player.target_kind, player.target_runtime_id = native.SpatialTargetKind.NPC, 101
        clock = SimpleNamespace(monotonic=lambda: self.now)
        self.now = 0
        game._focused, game._check_stop = lambda: True, Mock()
        casts = []

        def advance(seconds):
            self.now += seconds
            if self.now > 2 * RECOVERY_SECONDS + 1:
                raise StopRequestedError()
            game._check()

        game.pause.side_effect = advance
        game._click.side_effect = lambda *args: casts.append(self.now)
        with patch("rs3_reader.gathering.time", clock), patch("rs3_reader.fishing.time", clock):
            with self.assertRaises(StopRequestedError):
                game.train()
        self.assertEqual(len(casts), 2)
        self.assertAlmostEqual(casts[0], RECOVERY_SECONDS, delta=0.25)
        self.assertAlmostEqual(casts[1], 2 * RECOVERY_SECONDS, delta=0.5)
        game.teleport.assert_called_once_with("E", VILLAGE.landing)
        game.walk.assert_called_once_with(VILLAGE.bank, BANK_RADIUS)

    def test_fish_gain_clears_escalation_and_unknown_dialog_waits_without_travel(self):
        self.enable_travel()
        game = self.game
        game.keep = True
        self.reader.position = native.Position(1, *VILLAGE.bank, 0)
        game.observe()
        game.site = VILLAGE
        game.stalls, game.recast = 2, True
        self.reader.fishing_full_message = None

        def clear_dialog(seconds):
            if self.reader.fishing_full_message is False:
                raise StopRequestedError()
            game._click.assert_not_called()
            self.reader.fishing_full_message = False
            self.reader.items[2].item_id = PIKE.item

        game.pause.side_effect = clear_dialog
        with self.assertRaises(StopRequestedError):
            game.train()
        self.assertEqual(game.stalls, 0)
        self.assertFalse(game.recast)
        game.teleport.assert_not_called()

    def test_focus_loss_rechecks_location_and_supplies(self):
        self.enable_travel()
        game = self.game
        game._hover.side_effect = [FocusLostError(), NPC_PRIMARY]

        def resume():
            game._click.assert_not_called()
            self.reader.items[0].item_id = -1

        game.wait_for_focus = Mock(side_effect=resume)
        with self.assertRaises(StopRequestedError):
            game.train()
        game.wait_for_focus.assert_called_once()
        game._click.assert_called_once_with((250, 400), 10)

    def test_new_catch_gets_verified_key_before_first_drop(self):
        game = self.game
        self.reader.interface_info.action_bar_count = 0
        self.reader.spatial.player.target_kind = native.SpatialTargetKind.NPC
        self.reader.spatial.player.target_runtime_id = 101
        caught = self.reader.items[2]
        events = []

        def catch(seconds):
            if events:
                raise StopRequestedError()
            caught.item_id = PIKE.item
            events.append("caught")

        def assign(current, fish):
            self.assertIs(current, game)
            self.assertEqual(fish, PIKE)
            self.reader.interface_info.action_bar_count = 1
            events.append("assigned")

        def press(name, seconds, wait):
            events.append(name)
            caught.item_id = -1

        game.pause.side_effect = catch
        game._press = press
        with patch("rs3_reader.fishing.setup_drop_key", side_effect=assign):
            with self.assertRaises(StopRequestedError):
                game.train()
        self.assertEqual(events, ["caught", "assigned", "3"])
        game._click.assert_not_called()

    def test_unconfirmed_key_is_not_spammed_while_waiting_for_a_late_decrease(self):
        game = self.game
        self.reader.items[2].item_id = PIKE.item
        game._press = Mock()
        game.observe()
        with patch("rs3_reader.fishing.DROP_SETTLE_SECONDS", 0):
            with self.assertRaisesRegex(SetupUnavailableError, "No pike decrease"):
                game.drop(PIKE, 1)
        with self.assertRaisesRegex(SetupUnavailableError, "Waiting"):
            game._ensure_drop_key(PIKE)
        game._press.assert_called_once()
        self.reader.items[2].item_id = -1
        game.observe()
        self.assertIsNone(game.unconfirmed_drop)

    def test_blocked_setup_waits_across_two_minutes_without_travelling_or_pressing(self):
        self.enable_travel()
        game = self.game
        game._press = Mock()
        self.reader.items[2].item_id = PIKE.item
        game._check_stop, game._focused = Mock(), lambda: True
        self.now = 0
        clock = SimpleNamespace(monotonic=lambda: self.now)

        def advance(seconds):
            self.now += seconds
            if self.now > 2 * RECOVERY_SECONDS + 4:
                raise StopRequestedError()
            game._check()

        game.pause.side_effect = advance
        with patch("rs3_reader.gathering.time", clock), patch("rs3_reader.fishing.time", clock):
            with patch.object(
                game, "_ensure_drop_key", side_effect=SetupUnavailableError("locked")
            ):
                with self.assertRaises(StopRequestedError):
                    game.train()
        game.teleport.assert_not_called()
        game.walk.assert_not_called()
        game._press.assert_not_called()
        game._click.assert_not_called()
        self.assertEqual(game.stalls, 0)

    def test_key_release_on_remap_or_lost_spots(self):
        game = self.game
        game.window, game.pressed, game._check = 1, lambda key: 0, Mock()
        game.keyboard = KeyboardBackend()
        game.keyboard.event = Mock()
        self.reader.items[2].item_id = TROUT.item
        with patch(
            "rs3_reader.gathering.window_keyboard_layout",
            return_value=(0, lambda key: KEYS["4"].scan_code),
        ):
            for change in ("remap", "lost"):
                self.reader.action_bar[1].key_code = 19
                game.observe()

                def interrupt(seconds, change=change):
                    if change == "remap":
                        self.reader.action_bar[1].key_code = 32
                    else:
                        self.reader.info.npc_count = 0

                game.pause.side_effect = interrupt
                with self.assertRaisesRegex(RuntimeError, "Binding changed|No supported"):
                    game.drop(TROUT, 1)
                self.assertFalse(game.keyboard.held)
                self.assertEqual(game.keyboard.event.call_args.args[:2], (KEYS["4"], False))

    def test_stop_key_is_never_used_for_drops(self):
        self.reader.action_bar[1].key_code = 14
        with self.assertRaisesRegex(RuntimeError, "F12"):
            drop_binding(self.reader, TROUT)


if __name__ == "__main__":
    unittest.main()
