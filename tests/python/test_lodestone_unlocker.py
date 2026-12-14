"""Offline selection, world, targeting, routing and headless tests. Never send input."""

import io
import struct
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rs3_reader import native
from rs3_reader.gathering import REQUIRED_POSE, BlockedError, PointerMovedError, StopRequestedError
from rs3_reader.gathering_path import GRID, _surface
from rs3_reader.lodestone_travel import PRIMARY_OBJECT, WALL, Target, UnlockGame, options
from rs3_reader.lodestone_unlocker import Account, execute, main
from rs3_reader.lodestone_world import FREE, MEMBERS, World, detect_world, world_number
from rs3_reader.lodestones import BY_FLAG, DEFAULTS, STONES, Flag, eligible, select

ALL = Flag(sum(Flag))
DRAYNOR = BY_FLAG[Flag.DRAYNOR]
VARROCK = BY_FLAG[Flag.VARROCK]
WORLD = "rs3_reader.lodestone_world."
CLI = "rs3_reader.lodestone_unlocker."


class SelectionTests(unittest.TestCase):
    def test_catalogue_and_quest_defaults(self):
        self.assertEqual(len(STONES), 29)
        self.assertEqual(set(BY_FLAG), set(Flag))
        self.assertEqual(len({s.object_id for s in STONES}), len(STONES))
        for stone in STONES:
            self.assertEqual(select([stone.slug]), {stone})
            self.assertEqual(select([stone.name]), {stone})
        self.assertEqual(select(None), {s for s in STONES if not s.quest})
        self.assertIn(BY_FLAG[Flag.CANIFIS], DEFAULTS)
        self.assertIn(BY_FLAG[Flag.ANACHRONIA], DEFAULTS)
        self.assertNotIn(BY_FLAG[Flag.CITY_OF_UM], DEFAULTS)
        self.assertEqual(len(eligible(DEFAULTS, False, Flag(0))), 10)
        self.assertEqual(len(eligible(DEFAULTS, True, Flag(0))), 20)

    def test_explicit_choices_still_obey_world_and_active_flags(self):
        selection = select(["Varrock,draynor", "Varrock", "Seers' Village", "city-of-um"])
        self.assertEqual(len(selection), 4)
        self.assertEqual(
            eligible(selection, False, Flag.VARROCK), (DRAYNOR, BY_FLAG[Flag.CITY_OF_UM])
        )
        self.assertEqual(eligible(selection, True, ALL), ())
        with self.assertRaises(ValueError):
            select(["unknown"])

    def test_shortcuts_do_not_use_locked_or_members_destinations(self):
        choices = options((2900, 3400), 0, (2811, 3450), Flag.CATHERBY | Flag.VARROCK, False)
        self.assertEqual([via for _, via, _ in choices], [None, VARROCK])
        choices = options((2900, 3400), 1, (2811, 3450), Flag.CATHERBY | Flag.VARROCK, True)
        self.assertEqual(choices[0][1].flag, Flag.CATHERBY)
        self.assertEqual(options((10, 10), 1, DRAYNOR.center, Flag(0), True), [])

    def test_upper_plane_is_separate_and_relative(self):
        data = b"jagx\x01" + b"".join(
            bytes([i]) + bytes([1, 0, h, 0, 0]) * GRID**2 for i, h in enumerate((7, 9, 4))
        )
        upper, bridge = _surface(data, 2)
        self.assertEqual(upper[0], (1, 18))
        self.assertIsNone(bridge)
        self.assertEqual(_surface(data, 3), (None, None))


class WorldTests(unittest.TestCase):
    def test_world_lookup_requires_a_confirmed_hostname(self):
        with (
            patch(WORLD + "socket.gethostbyaddr") as reverse,
            patch(WORLD + "socket.gethostbyname_ex", return_value=("", [], ["192.0.2.1"])),
        ):
            reverse.return_value = ("world84a.runescape.com.", [], [])
            self.assertEqual(world_number("192.0.2.1"), 84)
            self.assertIsNone(world_number("192.0.2.2"))
            reverse.return_value = ("world84.runescape.com.example.org", [], [])
            self.assertIsNone(world_number("192.0.2.3"))

    def test_f2p_and_unknown_world_fallback(self):
        self.assertFalse(FREE & MEMBERS)
        self.assertFalse(World(19).members)
        self.assertFalse(World(999).members)
        with patch(WORLD + "connections", side_effect=OSError):
            self.assertFalse(detect_world(1).members)
        with (
            patch(WORLD + "connections", return_value={("a", 1), ("b", 2)}),
            patch(WORLD + "world_number", side_effect=[84, 19]),
        ):
            self.assertFalse(detect_world(1).members)

    def test_world_change_stops_input(self):
        with (
            patch(WORLD + "connections", return_value=frozenset({("a", 1)})) as peers,
            patch(WORLD + "world_number", return_value=84),
        ):
            world = detect_world(1)
            self.assertTrue(world.members)
            world.check(1)
            peers.return_value = frozenset({("b", 2)})
            with self.assertRaisesRegex(RuntimeError, "connection changed"):
                world.check(1)


class UnlockTests(unittest.TestCase):
    def setUp(self):
        self.game = game = UnlockGame.__new__(UnlockGame)
        game.world = World(19)
        game.stop = threading.Event()
        game.recover_at = 60.0
        game.reader = self.reader = SimpleNamespace(
            position=native.Position(1, *DRAYNOR.landing, 0),
            lodestone_unlocks=Flag(0),
            lodestone_known=ALL,
            lodestone_open=False,
            pointer_object_tile=native.Position(1, *DRAYNOR.anchor, 0),
            pointer_object_id=DRAYNOR.object_id,
            spatial=SimpleNamespace(
                player=SimpleNamespace(valid_mask=REQUIRED_POSE, fine_height=500)
            ),
            interface_info=SimpleNamespace(interface_count=1),
            interfaces=[native.InterfaceObservation(4, 0, 517, 0)],
        )
        game.surface = SimpleNamespace(plane=0)
        game.refresh = Mock(return_value=DRAYNOR.landing)
        game._approach = Mock()
        game._project = Mock(return_value=(400, 200))
        game._hover = Mock(return_value=PRIMARY_OBJECT)
        game._click = Mock()
        game.adjust_camera = Mock(return_value=False)
        game.pause = Mock()
        game.progress = Mock()
        game.report = Mock()

    def test_activation_waits_for_observed_flag(self):
        def observe(_):
            self.reader.lodestone_unlocks |= DRAYNOR.flag

        self.game.pause.side_effect = observe
        self.game.activate(DRAYNOR)
        self.game._click.assert_called_once_with((400, 200))
        self.game.progress.assert_called_once()
        self.game.activate(DRAYNOR)
        self.game._click.assert_called_once()

    def test_early_unlock_still_waits_for_cutscene_before_refresh(self):
        events = []

        def click(point):
            events.append("click")
            self.reader.lodestone_unlocks |= DRAYNOR.flag

        def refresh():
            if events:
                events.append("refresh")
            return DRAYNOR.landing

        self.game._click.side_effect = click
        self.game.refresh.side_effect = refresh
        self.game.pause.side_effect = events.append
        self.game.activate(DRAYNOR)
        self.assertEqual(events[:2], ["click", 10.0])
        self.assertIn("refresh", events[2:])
        self.assertEqual(self.game.recover_at, 70.0)

    def test_stop_during_cutscene_cancels_the_next_trip(self):
        self.game.pause.side_effect = StopRequestedError
        with self.assertRaises(StopRequestedError):
            self.game.unlock({DRAYNOR, VARROCK})
        self.game.pause.assert_called_once_with(10.0)
        self.game._approach.assert_called_once()

    def test_wall_click_has_no_cutscene_delay(self):
        self.game.refresh.return_value = WALL.center
        self.reader.position = native.Position(1, *WALL.center, 0)
        self.reader.pointer_object_tile = native.Position(1, *WALL.anchor, 0)
        self.reader.pointer_object_id = WALL.ids[0]
        self.assertTrue(self.game._try_target(WALL, lambda: True))
        self.game._click.assert_called_once()
        self.game.pause.assert_not_called()

    def test_wrong_target_never_clicked(self):
        for key, value in (
            ("pointer_object_id", VARROCK.object_id),
            ("pointer_object_tile", native.Position(1, *VARROCK.center, 0)),
            ("pointer_object_tile", native.Position(1, *DRAYNOR.center, 1)),
            ("pointer_object_tile", native.Position(0, *DRAYNOR.center, 0)),
        ):
            with self.subTest(key=key), patch.object(self.reader, key, value):
                with self.assertRaisesRegex(BlockedError, "hover"):
                    self.game.activate(DRAYNOR)
        self.game._hover.return_value = 23
        with self.assertRaisesRegex(BlockedError, "hover"):
            self.game.activate(DRAYNOR)
        self.game._click.assert_not_called()

    def test_click_without_flag_does_not_count(self):
        with patch("rs3_reader.lodestone_travel.ACTION_TIMEOUT", 0):
            with self.assertRaisesRegex(BlockedError, "not confirmed"):
                self.game.activate(DRAYNOR)
        self.game._click.assert_called_once()
        self.game.progress.assert_not_called()

    def test_no_activation_for_unknown_or_ineligible(self):
        self.reader.lodestone_known = Flag(0)
        for flag in (Flag.DRAYNOR, Flag.ARDOUGNE, Flag.WENDLEWICK):
            with self.assertRaises(BlockedError):
                self.game.activate(BY_FLAG[flag])
        self.game._approach.assert_not_called()
        self.game._click.assert_not_called()

    def test_replan_after_failure_and_keep_wilderness_last(self):
        attempted = []

        def activate(stone):
            attempted.append(stone.flag)
            if stone == DRAYNOR:
                raise BlockedError("blocked")
            self.reader.lodestone_unlocks |= stone.flag

        self.game.activate = activate
        failed = self.game.unlock(select(["draynor,varrock,ardougne,wilderness-crater"]))
        self.assertEqual(attempted, [Flag.DRAYNOR, Flag.VARROCK, Flag.WILDERNESS_CRATER])
        self.assertEqual(failed, {DRAYNOR: "blocked"})

    def test_stop_and_pointer_takeover_abort_the_queue(self):
        self.game.stop.set()
        with self.assertRaises(StopRequestedError):
            self.game._check_stop()
        self.game.activate = Mock(side_effect=PointerMovedError)
        with self.assertRaises(PointerMovedError):
            self.game.unlock(DEFAULTS)
        self.game.activate.assert_called_once()

    def test_return_without_activation_cannot_loop_or_report_success(self):
        self.game.activate = Mock()
        self.assertIn(DRAYNOR, self.game.unlock({DRAYNOR}))
        self.game.activate.assert_called_once()

    def test_stop_during_startup_does_not_request_focus(self):
        self.game.stop.set()
        self.game._focused = Mock()
        with self.assertRaises(StopRequestedError):
            self.game.wait_for_focus()
        self.game._focused.assert_not_called()

    def test_unknown_world_also_excludes_members_travel(self):
        self.game.world = World()
        self.game.activate = Mock()
        self.assertFalse(self.game.unlock(select(["ardougne"])))
        self.game.activate.assert_not_called()

    def test_object_dimensions_do_not_overlap_a_neighbor(self):
        target = Target(DRAYNOR.anchor, (DRAYNOR.inactive_id,))
        self.reader.pointer_object_id = DRAYNOR.inactive_id
        self.assertTrue(target.matches(self.reader))
        self.assertFalse(WALL.matches(self.reader))
        self.reader.pointer_object_tile.x += target.width
        self.assertFalse(target.matches(self.reader))


class CommandTests(unittest.TestCase):
    def test_list_and_invalid_name_are_offline(self):
        with patch(CLI + "native.Reader") as reader, redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["--list"]), 0)
            self.assertIn("wilderness-crater", out.getvalue())
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                main(["--only", "bogus"])
            reader.assert_not_called()

    def test_check_and_empty_plan_do_not_wait_for_focus(self):
        account = Account(1, 2, World(19), Flag.LUMBRIDGE, ALL)
        with (
            patch(CLI + "inspect", return_value=account),
            patch(CLI + "native.Reader"),
            patch(CLI + "UnlockGame") as game,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(main(["--check"]), 0)
            self.assertEqual(main(["--cli", "--check", "--all"]), 0)
            self.assertEqual(main(["--cli", "--only", "lumbridge", "ardougne"]), 0)
            self.assertEqual(main(["--cli", "--only", "wendlewick"]), 1)
            game.assert_not_called()

    def test_headless_stop_status(self):
        with patch(CLI + "execute", side_effect=StopRequestedError), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--cli"]), 130)

    def test_repeat_world_filter_after_preview(self):
        account = Account(1, 2, World(19), Flag.LUMBRIDGE, ALL)
        preview = Account(1, 2, World(84), Flag(0), ALL)
        with (
            patch(CLI + "inspect", return_value=account),
            patch(CLI + "native.Reader"),
            patch(CLI + "UnlockGame") as game,
            redirect_stdout(io.StringIO()),
        ):
            live = game.return_value.__enter__.return_value
            live.unlock.return_value = {}
            execute(
                1,
                select(["draynor,ardougne,lumbridge"]),
                0,
                threading.Event(),
                Mock(),
                expected=preview,
            )
            live.unlock.assert_called_once_with({DRAYNOR})


class IconTests(unittest.TestCase):
    def test_thumbnail_bounds_and_cache(self):
        from rs3_reader.lodestone_picker import icon_bytes, valid_icon

        header = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"
        sample = header + struct.pack(">II", 32, 40) + b"IEND\0\0\0\0"
        self.assertFalse(valid_icon(b"Not an image"))
        self.assertFalse(valid_icon(header + struct.pack(">II", 32, 900) + sample[-8:]))
        self.assertFalse(valid_icon(sample[:-1]))
        stone = BY_FLAG[Flag.EAGLES_PEAK]
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("rs3_reader.lodestone_picker.urlopen") as fetch,
        ):
            fetch.return_value.__enter__.return_value.read.return_value = sample
            self.assertEqual(icon_bytes(stone, Path(directory)), sample)
            self.assertIn("Eagles%27_Peak_lodestone_icon.png", fetch.call_args[0][0].full_url)
            self.assertEqual(icon_bytes(stone, Path(directory)), sample)
            fetch.assert_called_once()
