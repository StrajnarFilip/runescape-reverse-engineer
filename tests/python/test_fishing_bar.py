"""Verify automatic fish assignment using synthetic pixels and input recorders."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rs3_reader import native
from rs3_reader.action_bar_keys import (
    BAR_ITEM_KNOWN,
    BAR_KEY_KNOWN,
    BAR_MODIFIER_KNOWN,
    BAR_PACKED_KNOWN,
    BAR_PRESET_KNOWN,
    UI_NOT_SET,
    empty_main_slots,
)
from rs3_reader.fishing import COAST, SARDINE, FishingGame
from rs3_reader.fishing_bar import (
    ITEM_ACTION,
    InterfaceImage,
    SetupUnavailableError,
    setup_drop_key,
)
from rs3_reader.gathering import (
    LEFT_DOWN,
    LEFT_UP,
    BlockedError,
    FocusLostError,
    ForegroundGame,
    StopRequestedError,
)


def synthetic_frame(
    scale=1, *, locked=False, covered=False, occupied=False, divider_color=(10, 60, 110)
):
    """Draw only the geometry and colour cues used by the detector."""
    width, height = round(850 * scale), round(430 * scale)
    pixels = bytearray(b"\x40\x32\x20\xff" * (width * height))

    def dot(x, y, color):
        i = 4 * (y * width + x)
        pixels[i : i + 3] = bytes(color[::-1])

    left, top = round(12 * scale), round(325 * scale)
    right, bottom = left + round(333 * scale) - 1, top + round(36 * scale) - 1
    gold = (180, 150, 102)
    for x in range(left, right + 1):
        dot(x, top, gold)
        dot(x, bottom, gold)
    for y in range(top, bottom + 1):
        dot(left, y, gold)
        dot(right, y, gold)
    dot(left + round(16 * scale), top - round(20 * scale), (220, 55, 24))
    for dx, dy in ((-3, 0), (0, 0), (3, 0), (-2.5, -6), (0, -9)):
        dot(
            left + round(533 * scale) + round(dx * scale),
            top - round(8 * scale) + round(dy * scale),
            gold,
        )
    if locked:
        dot(left + round(533 * scale) + round(2 * scale), top - round(14 * scale), gold)
    x0, y0 = round(627 * scale), round(48 * scale)
    for dx in range(0, 73, 3):
        for dy in (0, 8):
            dot(x0 + round(dx * scale), y0 + round(dy * scale), (237, 188, 120))
    first_x = x0 - round(10 * scale)
    first_y = y0 + round(54 * scale) - round(18 * scale)
    for row in range(3 if covered else 6):
        y = y0 + round(54 * scale) + round(36 * scale * row)
        for col in range(4):
            for dx in (-8, 8):
                dot(first_x + round((col * 45 + dx) * scale), y, divider_color)
    source = first_x + round(45 * scale), first_y + round(36 * scale)
    target = left + round(3.5 * 37 * scale), top + round(18 * scale)
    for x, y in (source, target) if occupied else (source,):
        for dx in range(-4, 5):
            for dy in range(-4, 5):
                dot(x + dx, y + dy, (0, 0, 0))
    return bytes(pixels), width, height, (-2000, 10)


def bar_fixture():
    slots = (native.ActionBarSlot * 14)()
    for number, slot in enumerate(slots, 1):
        slot.display_bar, slot.preset_bar, slot.slot = 1, 10, number
        slot.flags = BAR_PRESET_KNOWN | BAR_KEY_KNOWN | BAR_MODIFIER_KNOWN
        slot.reason = UI_NOT_SET
        slot.item_id = slot.content_id = -1
        slot.key_code = 15 + number if number <= 10 else 255
        if number <= 3:
            slot.flags |= BAR_PACKED_KNOWN | BAR_ITEM_KNOWN
            slot.raw_packed, slot.item_id = 1310730, 300 + number
    return slots


class AssignmentTests(unittest.TestCase):
    def setUp(self):
        slots = self.slots = bar_fixture()
        reader = self.reader = SimpleNamespace(
            action_bar=slots,
            interface_info=SimpleNamespace(action_bar_count=len(slots)),
            fishing_full_message=False,
            items=(native.Item * native.BACKPACK_SLOT_COUNT)(),
        )
        reader.items[5].slot, reader.items[5].item_id = 5, SARDINE.item
        game = self.game = FishingGame.__new__(FishingGame)
        game.keep, game.drops, game.window, game.reader = False, COAST, 1, reader
        game.attempted_assignments = set()
        game._hover = Mock(return_value=ITEM_ACTION)
        game._press = Mock()
        game._drag = Mock()
        game.pause, game.observe = Mock(), Mock()
        capture = patch("rs3_reader.fishing_bar.capture_client", return_value=synthetic_frame())
        self.capture = capture.start()
        self.addCleanup(capture.stop)

    def test_scaled_layout_and_occupied_cell(self):
        for scale in (1, 1.5, 2):
            image = InterfaceImage(*synthetic_frame(scale, occupied=True)[:3])
            layout = image.layout()
            self.assertIsNotNone(layout)
            self.assertTrue(image.has_icon(layout.backpack(5), layout.scale))
            self.assertTrue(image.has_icon(layout.bar(4), layout.scale))
            self.assertFalse(image.has_icon(layout.bar(5), layout.scale))
        for options in ({"locked": True}, {"covered": True}):
            self.assertIsNone(InterfaceImage(*synthetic_frame(**options)[:3]).layout())

    def test_translucent_grid_over_land_keeps_same_slot_coordinates(self):
        # Relative to the fill (32, 50, 64), the river bank adds about
        # 35 red, 46 green and just 13 blue at the top of each bevel.
        original = InterfaceImage(*synthetic_frame(1.5)[:3]).layout()
        for color in ((67, 96, 77), (32, 96, 77), (67, 50, 77)):
            image = InterfaceImage(*synthetic_frame(1.5, divider_color=color)[:3])
            self.assertEqual(image.layout(), original)
        for color in ((55, 73, 87), (32, 50, 64)):
            image = InterfaceImage(*synthetic_frame(1.5, divider_color=color)[:3])
            self.assertIsNone(image.layout())

    def test_unverified_grid_reports_the_fish_and_does_not_drag(self):
        self.capture.return_value = synthetic_frame(covered=True)
        with self.assertRaisesRegex(SetupUnavailableError, "Backpack grid to bind sardine"):
            setup_drop_key(self.game, SARDINE)
        self.game._hover.assert_not_called()
        self.game._drag.assert_not_called()

    def test_only_unique_unmodified_verified_vacancies(self):
        slots = self.slots
        slots[3].reason = 3  # read failure
        slots[4].flags &= ~BAR_MODIFIER_KNOWN
        slots[5].modifier_code = 2
        slots[6].key_code = 14  # F12
        slots[7].key_code = slots[0].key_code
        slots[8].flags |= BAR_PACKED_KNOWN
        slots[8].content_type = 3  # an ability, even without a decoded name
        self.assertEqual([s.slot for s in empty_main_slots(self.reader, SARDINE.item)], [10])
        slots[1].item_id = SARDINE.item
        self.assertFalse(empty_main_slots(self.reader, SARDINE.item))
        slots[1].key_code = 255
        self.assertEqual([s.slot for s in empty_main_slots(self.reader, SARDINE.item)], [10])
        slots[1].flags &= ~BAR_KEY_KNOWN
        self.assertFalse(empty_main_slots(self.reader, SARDINE.item))

    def test_verified_drag_then_reuse_existing_key(self):
        def place(source, target, verify):
            verify()
            slot = self.slots[3]
            slot.item_id = SARDINE.item
            slot.flags |= BAR_ITEM_KNOWN | BAR_PACKED_KNOWN

        self.game._drag.side_effect = place
        self.assertTrue(self.game._ensure_drop_key(SARDINE))
        self.assertFalse(self.game._ensure_drop_key(SARDINE))
        self.game._drag.assert_called_once()
        self.assertEqual(self.game._drag.call_args.args[:2], ((-1338, 130), (-1858, 353)))
        self.game._press.assert_not_called()
        self.assertEqual([s.item_id for s in self.slots[:3]], [301, 302, 303])

    def test_skip_icon_despite_unset_variable_and_block_repeated_drag(self):
        self.capture.return_value = synthetic_frame(occupied=True)
        with patch("rs3_reader.fishing_bar.ASSIGN_SECONDS", 0):
            with self.assertRaisesRegex(SetupUnavailableError, "slot 5"):
                setup_drop_key(self.game, SARDINE)
        with self.assertRaisesRegex(SetupUnavailableError, "after one drag"):
            setup_drop_key(self.game, SARDINE)
        self.game._drag.assert_called_once()
        self.game._press.assert_not_called()

    def test_wrong_hover_or_changed_item_cannot_start_a_drag(self):
        self.game._hover.return_value = 23
        with self.assertRaisesRegex(SetupUnavailableError, "hover"):
            setup_drop_key(self.game, SARDINE)
        self.game._hover.return_value = ITEM_ACTION
        self.game.observe.side_effect = lambda: setattr(self.reader.items[5], "item_id", 314)
        with self.assertRaisesRegex(SetupUnavailableError, "changed"):
            setup_drop_key(self.game, SARDINE)
        self.game._drag.assert_not_called()

    def test_keep_manual_and_conflicts_do_not_touch_bar(self):
        self.game.keep = True
        with self.assertRaises(SetupUnavailableError):
            setup_drop_key(self.game, SARDINE)
        self.game.keep, self.game.auto_setup = False, False
        with self.assertRaisesRegex(RuntimeError, "Expected one"):
            self.game._ensure_drop_key(SARDINE)
        self.game.auto_setup = True
        self.slots[0].item_id = SARDINE.item
        self.slots[0].modifier_code = 2
        with self.assertRaises(SetupUnavailableError):
            self.game._ensure_drop_key(SARDINE)
        self.game._drag.assert_not_called()
        self.capture.assert_not_called()

    def test_assignment_to_unexpected_slot_is_not_used(self):
        def wrong_slot(*args):
            self.slots[4].flags |= BAR_ITEM_KNOWN
            self.slots[4].item_id = SARDINE.item

        self.game._drag.side_effect = wrong_slot
        with self.assertRaisesRegex(RuntimeError, "Unexpected binding"):
            self.game._ensure_drop_key(SARDINE)
        self.game._press.assert_not_called()


class DragTests(unittest.TestCase):
    def test_release_on_stop_focus_loss_or_destination_change(self):
        for error in (FocusLostError, StopRequestedError, BlockedError):
            game = ForegroundGame.__new__(ForegroundGame)
            game._require_cursor, game._check, game._left_button = Mock(), Mock(), Mock()
            game._focused = Mock(return_value=error is not FocusLostError)
            game.pressed, game.move = Mock(return_value=0), Mock(return_value=True)
            game.pause = Mock(side_effect=None if error is BlockedError else error)
            with self.assertRaises(error):
                game._drag((20, 20), (140, 50), Mock(side_effect=error))
            events = [call.args[0] for call in game._left_button.call_args_list]
            self.assertEqual(events, [LEFT_DOWN, LEFT_UP])
            if error is FocusLostError:
                game.move.assert_not_called()
            else:
                self.assertEqual(game.move.call_args.args, (20, 20))
