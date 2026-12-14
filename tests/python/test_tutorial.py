"""Simulated Tutorial Island control and network transitions. Never send live input."""

import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rs3_reader import native
from rs3_reader.gathering import REQUIRED_POSE, BlockedError, StopRequestedError
from rs3_reader.lodestone_world import World
from rs3_reader.lodestones import DEFAULTS, Flag, eligible
from rs3_reader.native import TutorialDialog
from rs3_reader.tutorial import (
    ACTION_BAR,
    EXCHANGE_COUNTERS,
    EXCHANGE_ENTRANCE,
    EXCHANGE_RADIUS,
    GUIDE,
    LUMBRIDGE,
    MAP_TIPS,
    OPEN_MENU,
    REWARD,
    SETTINGS,
    SKIP,
    YES,
    TutorialGame,
    at_lumbridge,
    at_start,
    clerk_counter,
    main,
    revolution_point,
)

FREE = Flag(sum(stone.flag for stone in eligible(DEFAULTS, False, Flag(0))))
CAMERA = SimpleNamespace(
    viewport_width=1280,
    viewport_height=1364,
    physical_viewport_size=(1920, 2046),
    client_screen_x=-3840,
    client_screen_y=44,
)


@patch("rs3_reader.tutorial.GUIDE_SETTLE_SECONDS", 0)
class TutorialTests(unittest.TestCase):
    def setUp(self):
        self.game = game = TutorialGame.__new__(TutorialGame)
        game.identity = (123, 456)
        game.world = World(81)
        game.reader = self.reader = SimpleNamespace(
            info=SimpleNamespace(npc_count=1, pid=123, process_creation_time=456, sequence=8),
            npcs=[SimpleNamespace(name=GUIDE.encode())],
            position=native.Position(1, 6709, 126, 0),
            lodestone_unlocks=None,
            lodestone_open=False,
            interface_info=SimpleNamespace(interface_count=1),
            interfaces=[native.InterfaceObservation(4, 0, 517, 0)],
            tutorial_dialog=TutorialDialog.NONE,
            revolution=True,
            revolution_menu=False,
            pointer_component=None,
            sample=Mock(),
        )
        game.refresh = Mock(side_effect=lambda: (self.reader.position.x, self.reader.position.y))
        game.pause = Mock()
        game._camera = Mock(return_value=CAMERA)
        game._hover = Mock()
        game._click = Mock()
        game.prepare_camera = Mock()
        game.clear_map_tips = Mock()
        game.teleport = Mock()
        game.report = Mock()
        game.unlock = Mock()
        game.exchange = Mock(return_value=True)
        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def land(self):
        self.reader.position = native.Position(1, *LUMBRIDGE.landing, 0)
        self.reader.lodestone_unlocks = Flag.LUMBRIDGE
        self.reader.tutorial_dialog = TutorialDialog.REWARD

    def test_scaled_desktop_and_centered_dialog(self):
        self.assertEqual(SETTINGS.point(CAMERA), (-2019, 2058))
        self.assertEqual(YES.point(CAMERA), (-2780, 1163))
        self.assertEqual(REWARD.point(CAMERA), (-2880, 1295))

    def test_guide_dialogue_can_return_after_walking_off_the_lodestone(self):
        self.land()
        self.reader.tutorial_dialog = TutorialDialog.GUIDE
        self.game._press = Mock()
        frames = iter(
            [
                (LUMBRIDGE.landing, TutorialDialog.GUIDE),
                ((3235, 3222), TutorialDialog.NONE),
                ((3237, 3223), TutorialDialog.GUIDE),
                ((3237, 3223), TutorialDialog.NONE),
                ((3237, 3223), TutorialDialog.NONE),
            ]
        )

        def refresh():
            here, self.reader.tutorial_dialog = next(frames)
            self.reader.position = native.Position(1, *here, 0)
            return here

        self.game.refresh.side_effect = refresh
        self.game.clear_greeting()
        self.assertEqual([call.args[0] for call in self.game._press.call_args_list], ["Esc", "Esc"])
        self.game._click.assert_not_called()

    def test_guide_dismissal_requires_lumbridge_and_a_verified_speaker(self):
        self.game._press = Mock()
        for tile, dialog, flags in (
            (LUMBRIDGE.landing, None, Flag.LUMBRIDGE),
            (LUMBRIDGE.landing, TutorialDialog.GUIDE, Flag(0)),
            ((3166, 3484), TutorialDialog.GUIDE, Flag.LUMBRIDGE),
        ):
            with self.subTest(tile=tile, dialog=dialog, flags=flags):
                self.reader.position = native.Position(1, *tile, 0)
                self.reader.tutorial_dialog = dialog
                self.reader.lodestone_unlocks = flags
                with self.assertRaises(BlockedError):
                    self.game.clear_greeting()
        self.game._press.assert_not_called()

    def test_revolution_requires_both_menu_borders_at_the_expected_scale(self):
        x, y = ACTION_BAR.point(CAMERA)
        width, height = CAMERA.physical_viewport_size
        left, top = CAMERA.client_screen_x, CAMERA.client_screen_y
        pixels = bytearray(width * height * 4)
        capture = pixels, width, height, (left, top)
        for offset in (0, 293):
            with self.assertRaises(BlockedError):
                revolution_point(capture, CAMERA, (x, y))
            line = (y - top + offset) * width * 4
            pixels[line : line + width * 4] = b"\xcc\xcc\xcc\x00" * width
        self.assertEqual(revolution_point(capture, CAMERA, (x, y)), (x, y + 208))

    def test_revolution_opens_verified_gear_and_waits_for_the_mode(self):
        self.land()
        self.reader.tutorial_dialog = TutorialDialog.NONE
        self.reader.revolution = False
        self.reader.snapshot = object()
        self.reader.check_result = Mock()
        self.reader.pointer_component = ACTION_BAR.component
        self.game.window = 1
        self.game._check = Mock()
        self.game._hover.side_effect = [ACTION_BAR.action, None]
        self.game.click = Mock(
            side_effect=lambda *args: setattr(self.reader, "revolution_menu", True)
        )

        def select(point):
            self.reader.revolution_menu = False
            self.reader.revolution = True

        self.game._click.side_effect = select
        with (
            patch("rs3_reader.tutorial.capture_client"),
            patch("rs3_reader.tutorial.revolution_point", return_value=(100, 200)),
        ):
            self.game.set_revolution()
            self.game.set_revolution()
        self.game.click.assert_called_once_with(
            self.reader.snapshot, 0, OPEN_MENU, *ACTION_BAR.point(CAMERA)
        )
        self.game._click.assert_called_once_with((100, 200))

    def test_wrong_gear_or_unrelated_open_menu_stops_before_click(self):
        self.land()
        self.reader.tutorial_dialog = TutorialDialog.NONE
        self.reader.revolution = False
        self.game.click = Mock()
        self.game._hover.return_value = ACTION_BAR.action
        self.reader.pointer_component = SETTINGS.component
        for menu in (False, None):
            self.reader.revolution_menu = menu
            with self.assertRaises(BlockedError):
                self.game.run()
        self.game.click.assert_not_called()
        self.game._click.assert_not_called()
        self.game.unlock.assert_not_called()

    def place_clerk(self, tile=(3166, 3486)):
        """Publish a matching NPC identity and pose in the current sample."""
        self.reader.npcs = [
            SimpleNamespace(name=b"Grand Exchange clerk", instance_id=7, runtime_id=4)
        ]
        pose = SimpleNamespace(
            instance_id=7,
            runtime_id=4,
            tile=native.Position(1, *tile, 0),
            valid_mask=REQUIRED_POSE,
            fine_x=0,
            fine_z=0,
        )
        self.reader.spatial = SimpleNamespace(player=pose, sample_sequence=8, npc_count=1)
        self.reader.npc_spatial = [pose]

    def test_exchange_uses_live_clerk_and_rejects_bankers_and_stale_poses(self):
        for clerk, target in EXCHANGE_COUNTERS.items():
            self.place_clerk(clerk)
            self.assertEqual(clerk_counter(self.reader), target)
        self.reader.npcs[0].name = b"Banker"
        self.assertIsNone(clerk_counter(self.reader))
        self.place_clerk()
        self.reader.spatial.sample_sequence -= 1
        self.assertIsNone(clerk_counter(self.reader))
        self.place_clerk((3140, 3490))
        self.assertIsNone(clerk_counter(self.reader))

    def test_fully_unlocked_account_goes_to_counter_and_repeat_does_not_move(self):
        self.land()
        self.reader.tutorial_dialog = TutorialDialog.NONE
        self.reader.lodestone_unlocks = FREE
        self.place_clerk()
        self.reader.info.npc_count = 0
        del self.game.exchange
        self.game.progress = Mock()
        self.game._approach = Mock(
            side_effect=lambda *args, **kwargs: setattr(self.reader.info, "npc_count", 1)
        )
        self.game._map = Mock()
        self.game.walk = Mock(
            side_effect=lambda tile, radius: setattr(
                self.reader, "position", native.Position(1, *tile, 0)
            )
        )
        self.assertTrue(self.game.run())
        self.assertTrue(self.game.run())
        self.game._approach.assert_called_once_with(
            EXCHANGE_ENTRANCE, EXCHANGE_RADIUS, via_flags={Flag.VARROCK}
        )
        self.game.walk.assert_called_once_with((3166, 3484), 0)
        self.game.unlock.assert_not_called()
        self.game._click.assert_not_called()

    def test_wilderness_exit_uses_varrock_for_completed_network(self):
        self.reader.position = native.Position(1, 3142, 3635, 0)
        self.reader.lodestone_unlocks = FREE
        self.place_clerk()
        self.reader.info.npc_count = 0
        self.game.progress = Mock()
        del self.game.exchange

        def land_in_varrock(key, landing):
            self.reader.position = native.Position(1, *landing, 0)

        def arrive(*args, **kwargs):
            self.reader.position = native.Position(1, 3166, 3484, 0)
            self.reader.info.npc_count = 1

        self.game.teleport.side_effect = land_in_varrock
        self.game._approach = Mock(side_effect=arrive)
        self.assertTrue(self.game.run())
        self.game.teleport.assert_called_once_with("V", (3214, 3376))
        self.game._approach.assert_called_once()

    def test_complete_order_and_shared_defaults(self):
        controls = [SETTINGS, SKIP, YES, REWARD]
        clicks = []

        def hover(point, *, interface):
            control = controls[len(clicks)]
            self.assertTrue(interface)
            self.assertEqual(point, control.point(CAMERA))
            self.reader.pointer_component = control.component
            return control.action

        def click(point):
            control = controls[len(clicks)]
            clicks.append(control)
            if control == SKIP:
                self.reader.tutorial_dialog = TutorialDialog.CONFIRM
            elif control == YES:
                self.reader.position.valid = 0
            elif control == REWARD:
                self.reader.tutorial_dialog = TutorialDialog.NONE

        def finish(selected):
            self.game.exchange.assert_not_called()
            self.assertEqual(selected, DEFAULTS)
            self.assertTrue(self.game.travelling)
            self.game.prepare_camera.assert_called_once()
            self.reader.lodestone_unlocks = FREE
            return {}

        self.game._hover.side_effect = hover
        self.game._click.side_effect = click

        def transition():
            if self.reader.sample.call_count == 2:
                self.land()

        self.reader.sample.side_effect = transition
        self.game.unlock.side_effect = finish
        self.assertTrue(self.game.run())
        self.assertEqual(clicks, controls)
        self.assertEqual(self.reader.sample.call_count, 2)
        self.game.exchange.assert_called_once()

    def test_reginald_does_not_restart_the_tutorial_on_the_mainland(self):
        self.assertTrue(at_start(self.reader))
        self.land()
        self.assertFalse(at_start(self.reader))
        self.assertTrue(at_lumbridge(self.reader))
        self.reader.tutorial_dialog = TutorialDialog.NONE
        self.reader.lodestone_unlocks = FREE
        self.assertTrue(self.game.run())
        self.game._hover.assert_not_called()
        self.game.prepare_camera.assert_not_called()

    def test_reject_other_widget_action_or_changed_prompt(self):
        for action, component, dialog in [
            (YES.action, (847, 13, -1), TutorialDialog.CONFIRM),
            (SETTINGS.action, YES.component, TutorialDialog.CONFIRM),
            (YES.action, YES.component, None),
        ]:
            with self.subTest(action=action, component=component, dialog=dialog):
                self.reader.tutorial_dialog = TutorialDialog.CONFIRM

                def hover(point, *, interface, state=dialog, result=action):
                    self.reader.tutorial_dialog = state
                    return result

                self.game._hover.side_effect = hover
                self.reader.pointer_component = component
                with self.assertRaises(BlockedError):
                    self.game.click_control(YES)
                self.game._click.assert_not_called()

    def test_no_reward_click_until_lumbridge_is_active(self):
        self.land()
        self.reader.lodestone_unlocks = None
        with self.assertRaises(BlockedError):
            self.game.click_control(REWARD)
        self.game._click.assert_not_called()

    def test_map_tip_requires_exact_continue_component_before_teleport(self):
        self.land()
        self.reader.tutorial_dialog = TutorialDialog.NONE

        def hover(point, *, interface):
            self.assertTrue(interface)
            self.reader.pointer_component = (
                MAP_TIPS[1].component if point == MAP_TIPS[1].point(CAMERA) else (955, 20, -1)
            )
            return MAP_TIPS[0].action

        self.game._hover.side_effect = hover
        del self.game.clear_map_tips
        with patch("rs3_reader.tutorial.UnlockGame.teleport") as teleport:
            TutorialGame.teleport(self.game, LUMBRIDGE.key, LUMBRIDGE.landing)
        self.game._click.assert_called_once_with(MAP_TIPS[1].point(CAMERA))
        teleport.assert_called_once_with(LUMBRIDGE.key, LUMBRIDGE.landing)
        self.assertTrue(self.game.map_tips_done)
        self.assertEqual(self.game._hover.call_count, len(MAP_TIPS))

    def test_map_tip_check_runs_after_landing_and_before_activation(self):
        order = []
        self.game.clear_map_tips.side_effect = lambda: order.append("tips")
        with (
            patch(
                "rs3_reader.tutorial.UnlockGame.teleport",
                side_effect=lambda *args: order.append("teleport"),
            ),
            patch(
                "rs3_reader.tutorial.UnlockGame._interact",
                side_effect=lambda *args: order.append("activate"),
            ),
        ):
            TutorialGame.teleport(self.game, LUMBRIDGE.key, LUMBRIDGE.landing)
            self.game._interact(Mock(), lambda: False, "Activate")
        self.assertEqual(order, ["tips", "teleport", "tips", "tips", "activate"])

    def test_camera_does_not_scroll_over_an_unverified_target(self):
        self.land()
        self.reader.tutorial_dialog = TutorialDialog.NONE
        self.game._view = Mock(return_value=SimpleNamespace(pitch=75))
        self.game.send_input = Mock()
        self.game._hover.return_value = None
        with self.assertRaisesRegex(BlockedError, "clear ground"):
            TutorialGame.prepare_camera(self.game)
        self.game.send_input.assert_not_called()

    def test_no_click_on_other_dialog(self):
        self.reader.tutorial_dialog = None
        with self.assertRaises(BlockedError):
            self.game.run()
        self.game._click.assert_not_called()
        self.game.unlock.assert_not_called()

    def test_exit_does_not_accept_a_changed_process_or_a_stop_request(self):
        self.reader.tutorial_dialog = TutorialDialog.CONFIRM
        self.game.click_control = Mock()
        self.reader.info.process_creation_time += 1
        with self.assertRaisesRegex(RuntimeError, "identity changed"):
            self.game.run()
        self.game.pause.side_effect = StopRequestedError("F12")
        with self.assertRaises(StopRequestedError):
            self.game.run()
        self.game.unlock.assert_not_called()

    def test_failed_flags_and_return_from_wilderness(self):
        self.land()
        self.reader.tutorial_dialog = TutorialDialog.NONE
        self.reader.lodestone_unlocks = FREE & ~Flag.WILDERNESS_CRATER

        def reach_crater(selected):
            self.reader.position = native.Position(1, 3142, 3635, 0)
            return {}

        self.game.unlock.side_effect = reach_crater
        self.assertFalse(self.game.run())
        self.game.teleport.assert_called_once_with(LUMBRIDGE.key, LUMBRIDGE.landing)
        self.game.report.assert_called_once()
        self.game.exchange.assert_not_called()

    def test_check_does_not_acquire_focus(self):
        with (
            patch("rs3_reader.tutorial.native.Reader") as reader,
            patch("rs3_reader.tutorial.detect_world", return_value=self.game.world),
            patch("rs3_reader.tutorial.TutorialGame") as game,
        ):
            reader.return_value.__enter__.return_value = self.reader
            self.assertEqual(main(["--check"]), 0)
            game.assert_not_called()
