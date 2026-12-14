"""Replay camera motion without sampling a game client or sending desktop input."""

import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rs3_reader import native
from rs3_reader.gathering import (
    CAMERA_RESET_SECONDS,
    CAMERA_STILL_SAMPLES,
    MAX_AGE_NS,
    MAX_CAMERA_MOVES,
    REQUIRED_CAMERA,
    BlockedError,
    FocusLostError,
    ForegroundGame,
    StopRequestedError,
)
from rs3_reader.rotation_keys import (
    KEYEVENTF_EXTENDEDKEY,
    KEYEVENTF_KEYUP,
    KEYEVENTF_SCANCODE,
    KEYS,
    KeyboardBackend,
    SendInputBackend,
)


class CameraTests(unittest.TestCase):
    def setUp(self):
        self.now = 1.0
        clock = SimpleNamespace(monotonic=lambda: self.now)
        change = patch("rs3_reader.gathering.time", clock)
        change.start()
        self.addCleanup(change.stop)
        game = self.game = ForegroundGame.__new__(ForegroundGame)
        reader = game.reader = SimpleNamespace(
            info=native.Info(),
            position=native.Position(1, 200, 300, 0),
            spatial=native.SpatialInfo(),
            combat=SimpleNamespace(scene_epoch=15),
            monotonic_ns=lambda: int(self.now * 1e9),
            interface_info=SimpleNamespace(interface_count=1),
            interfaces=[native.InterfaceObservation(4, 0, 517, 0)],
            lodestone_open=False,
            fishing_full_message=False,
        )
        self.camera = camera = reader.spatial.camera
        camera.pid, camera.process_creation_time = game.identity = (123, 456)
        camera.scene_epoch = reader.combat.scene_epoch
        camera.valid_mask = REQUIRED_CAMERA
        camera.viewport_width, camera.viewport_height = 800, 600
        self.set_view(35, 175)
        game.pause = self.advance
        game.refresh = Mock(side_effect=self.refresh)
        game.pressed = lambda key: 0
        game._press = Mock(side_effect=self.turn)
        game.progress()
        self.needed = Mock(return_value=True)

    def set_view(self, pitch, yaw):
        camera = self.camera
        camera.observed_ns = self.game.reader.monotonic_ns()
        matrix = camera.world_to_clip
        pitch, yaw = math.radians(pitch), math.radians(yaw)
        matrix[0], matrix[8] = math.cos(yaw), math.sin(yaw)
        matrix[3], matrix[11] = -math.sin(yaw) * math.cos(pitch), math.cos(yaw) * math.cos(pitch)
        matrix[7] = -math.sin(pitch)

    def advance(self, seconds):
        self.now += seconds

    def refresh(self):
        self.camera.observed_ns = self.game.reader.monotonic_ns()
        return 200, 300

    def turn(self, key, seconds, wait):
        wait(seconds)
        if key == "UP":
            self.set_view(53, 175)
        else:
            self.set_view(76, -166)

    def test_raise_then_turn_with_budget_independent_of_progress_timer(self):
        game = self.game
        deadline = game.recover_at
        self.assertTrue(game.adjust_camera(self.needed))
        self.assertEqual(game.refresh.call_count, 2 + CAMERA_STILL_SAMPLES)
        self.assertEqual(self.needed.call_count, 2)
        self.assertTrue(game.adjust_camera(self.needed))
        self.assertFalse(game.adjust_camera(self.needed))
        self.assertEqual([call.args[0] for call in game._press.call_args_list], ["UP", "RIGHT"])
        self.assertEqual(game.recover_at, deadline)
        game.progress()
        self.assertEqual(game.camera_moves, MAX_CAMERA_MOVES)
        self.advance(CAMERA_RESET_SECONDS)
        self.assertEqual(game.camera_moves, MAX_CAMERA_MOVES)
        game.progress()
        self.assertEqual(game.camera_moves, 0)

    def test_steep_pitch_turns_and_wraps_yaw(self):
        self.set_view(76, 175)
        before = self.game._view()
        self.assertTrue(self.game.adjust_camera(self.needed))
        self.assertEqual(self.game._press.call_args.args[0], "RIGHT")
        self.assertAlmostEqual(before.difference(self.game._view()), 19, places=4)

    def test_no_adjustment_for_manual_movement_or_obsolete_target(self):
        game = self.game
        game.auto_camera = False
        self.assertFalse(game.adjust_camera(self.needed))
        game.auto_camera = True
        game.pressed = lambda key: -1 if key == KEYS["LEFT"].virtual_key else 0
        self.assertFalse(game.adjust_camera(self.needed))
        game.pressed = lambda key: 0
        self.assertFalse(game.adjust_camera(lambda: False))
        game.refresh.side_effect = lambda: self.set_view(50, 175) or (200, 300)
        self.assertFalse(game.adjust_camera(self.needed))
        game.refresh.side_effect = lambda: self.refresh() and (201, 300)
        self.assertFalse(game.adjust_camera(self.needed))
        game._press.assert_not_called()

    def test_reject_incomplete_stale_or_invalid_camera_and_dialog(self):
        game = self.game
        camera = self.camera
        for field, invalid in (
            ("valid_mask", native.CameraFlags.PHYSICAL_ORIGIN),
            ("scene_epoch", 5),
            ("pid", 9),
            ("observed_ns", camera.observed_ns - MAX_AGE_NS - 1),
            ("plane", 1),
        ):
            with self.subTest(field=field):
                old = getattr(camera, field)
                setattr(camera, field, invalid)
                self.assertFalse(game.adjust_camera(self.needed))
                setattr(camera, field, old)
        for state in (True, None):
            game.reader.fishing_full_message = state
            self.assertFalse(game.adjust_camera(self.needed))
        game.reader.fishing_full_message = False
        camera.world_to_clip[7] = float("nan")
        self.assertFalse(game.adjust_camera(self.needed))
        game._press.assert_not_called()

    def test_no_success_on_ignored_key_or_lost_target(self):
        game = self.game
        game._press.side_effect = None
        self.assertFalse(game.adjust_camera(self.needed))
        game._press.side_effect = self.turn
        self.needed.side_effect = [True, False]
        self.assertFalse(game.adjust_camera(self.needed))

    def test_reject_scene_change_and_camera_that_does_not_settle(self):
        game = self.game

        def move():
            if game._press.called:
                self.set_view(65, self.now * 50)
            return self.refresh()

        game.refresh.side_effect = move
        with self.assertRaisesRegex(BlockedError, "still moving"):
            game.adjust_camera(self.needed)

        def change_scene(*args):
            self.camera.scene_epoch = game.reader.combat.scene_epoch = 16

        game.refresh.side_effect = self.refresh
        game._press.side_effect = change_scene
        self.assertFalse(game.adjust_camera(self.needed))

    def test_camera_key_released_if_focus_lost_or_stopped_during_hold(self):
        game = self.game
        del game._press
        game.keyboard = KeyboardBackend()
        game.keyboard.event = Mock()
        game.window, game._check = 1, Mock()
        up = KEYS["UP"]
        for error in (FocusLostError, StopRequestedError):
            game.camera_moves = 0

            def interrupt(seconds, error=error):
                if game.keyboard.held:
                    raise error()
                self.advance(seconds)

            game.pause = interrupt
            with self.assertRaises(error):
                game.adjust_camera(self.needed)
            self.assertFalse(game.keyboard.held)
            self.assertEqual(game.keyboard.event.call_args.args[:2], (up, False))

    def test_arrow_keys_keep_extended_flag_on_layouts_reporting_numpad_codes(self):
        game = self.game
        del game._press
        packets = []

        def capture(count, packet, size):
            key = packet._obj.data.keyboard
            packets.append((key.scan_code, key.flags))
            return count

        game.keyboard = SendInputBackend(sender=capture)
        game.window, game._check = 1, Mock()
        down = KEYEVENTF_EXTENDEDKEY | KEYEVENTF_SCANCODE
        for name in ("UP", "RIGHT"):
            arrow = KEYS[name]
            with patch(
                "rs3_reader.gathering.window_keyboard_layout",
                return_value=(0, lambda key, arrow=arrow: arrow.scan_code),
            ):
                game._press(name, 0.1, self.advance)
            self.assertEqual(
                packets[-2:], [(arrow.scan_code, down), (arrow.scan_code, down | KEYEVENTF_KEYUP)]
            )
