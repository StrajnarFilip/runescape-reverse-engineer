"""Simulated Tutorial Island control and network transitions. Never send live input."""

import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rs3_reader import native
from rs3_reader.gathering import BlockedError, StopRequestedError
from rs3_reader.lodestone_world import World
from rs3_reader.lodestones import DEFAULTS, Flag, eligible
from rs3_reader.native import TutorialDialog
from rs3_reader.tutorial import (
    GUIDE,
    LUMBRIDGE,
    MAP_TIPS,
    REWARD,
    SETTINGS,
    SKIP,
    YES,
    TutorialGame,
    at_lumbridge,
    at_start,
    main,
)

FREE = Flag(sum(stone.flag for stone in eligible(DEFAULTS, False, Flag(0))))
CAMERA = SimpleNamespace(
    viewport_width=1280,
    viewport_height=1364,
    physical_viewport_size=(1920, 2046),
    client_screen_x=-3840,
    client_screen_y=44,
)


class TutorialTests(unittest.TestCase):
    def setUp(self):
        self.game = game = TutorialGame.__new__(TutorialGame)
        game.identity = (123, 456)
        game.world = World(81)
        game.reader = self.reader = SimpleNamespace(
            info=SimpleNamespace(npc_count=1, pid=123, process_creation_time=456),
            npcs=[SimpleNamespace(name=GUIDE.encode())],
            position=native.Position(1, 6709, 126, 0),
            lodestone_unlocks=None,
            lodestone_open=False,
            interface_info=SimpleNamespace(interface_count=1),
            interfaces=[native.InterfaceObservation(4, 0, 517, 0)],
            tutorial_dialog=TutorialDialog.NONE,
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

    def test_check_does_not_acquire_focus(self):
        with (
            patch("rs3_reader.tutorial.native.Reader") as reader,
            patch("rs3_reader.tutorial.detect_world", return_value=self.game.world),
            patch("rs3_reader.tutorial.TutorialGame") as game,
        ):
            reader.return_value.__enter__.return_value = self.reader
            self.assertEqual(main(["--check"]), 0)
            game.assert_not_called()
