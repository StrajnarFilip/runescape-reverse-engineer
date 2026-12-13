"""Offline Divination checks. No process access, client files or user input."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rs3_reader import native
from rs3_reader.divination import (
    Pack,
    backpack,
    needs_teleport,
    select_site,
    train,
    train_phase,
    travel,
)
from rs3_reader.divination_home import home_button, preset_four
from rs3_reader.divination_live import REQUIRED_POSE, bank_open, candidates
from rs3_reader.divination_path import GRID, SurfaceMap, _locations, _surface, route

SITE = select_site(99)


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
    )
    reader.interface_info.interface_count = 1
    reader.spatial.player.valid_mask = REQUIRED_POSE
    reader.interfaces[0] = native.InterfaceObservation(4, 0, 517, 0)
    reader.inventory_info.backpack_count = len(reader.items)
    reader.inventory_info.flags = native.InventoryFlags.BACKPACK_READ
    for index, item in enumerate(reader.items):
        item.container_id, item.slot, item.item_id = native.Container.BACKPACK, index, -1
    return reader


class DivinationTests(unittest.TestCase):
    def test_tier_boundaries(self):
        for level, name in [
            (1, "pale"),
            (49, "sparkling"),
            (50, "gleaming"),
            (94, "luminous"),
            (95, "incandescent"),
            (99, "incandescent"),
        ]:
            self.assertEqual(select_site(level).name, name)
        for level in [None, 0, 100]:
            with self.assertRaises(RuntimeError):
                select_site(level)
        with self.assertRaises(RuntimeError):
            select_site(94, "incandescent")

    def test_nearest_wisp_before_spring(self):
        reader = reader_fixture()
        reader.info.npc_count = reader.spatial.npc_count = 6
        for index, (name, offset) in enumerate(
            (
                ("Incandescent spring", 1),
                ("Incandescent wisp", 5),
                ("Enriched incandescent wisp", 2),
                ("Gleaming wisp", 1),
                ("Incandescent wisp", 1),
                ("Incandescent wisp", 1),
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
        self.assertEqual([entry[-1] for entry in candidates(reader, SITE)], [2, 1, 0])
        reader.npc_spatial[2].tile.plane = 1
        self.assertEqual([entry[-1] for entry in candidates(reader, SITE)], [1, 0])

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

    def test_unmapped_route_stops_before_banking(self):
        game = Mock(reader=reader_fixture())
        game.reader.divination_level = 90
        with self.assertRaises(RuntimeError):
            train(game, None, False, 1, False)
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
