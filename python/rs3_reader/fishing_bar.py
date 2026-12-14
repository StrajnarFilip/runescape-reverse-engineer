"""Find a visible backpack item and an unused shortcut on the horizontal main bar."""

from __future__ import annotations

import re
import time
from typing import NamedTuple

from .action_bar_keys import MAIN_BAR_SIZE, empty_main_slots, plain_item_binding
from .gathering import BlockedError
from .gathering_home import capture_client

# The gold Revolution frame encloses a whole number of 37-unit slots.
BAR_FRAME = re.compile(rb"\x66\x96\xb4.(?:\x66\x96\xb4.){29,}", re.DOTALL)
TITLE_INK = b"\x78\xbc\xed"
MAX_TITLE_SEEDS = 256
SLOT_PITCH = 37
FRAME_HEIGHT = 36
MIN_SCALE, MAX_SCALE = 0.9, 2.5
PACK_COLUMNS, PACK_ROWS = 4, 7
COLUMN_PITCH, ROW_PITCH = 45, 36
# Observed "Use Raw sardine". The action class alone does not identify an item.
ITEM_ACTION = 25
MIN_VISIBLE_DIVIDERS = 4
MIN_DIVIDER_CONTRAST = 24
ASSIGN_SECONDS = 2.5
ASSIGN_POLL = 0.1


class SetupUnavailableError(BlockedError):
    """Wait for a usable action bar without changing items or teleporting."""


class Layout(NamedTuple):
    """Client coordinates measured from one frame, never reused across attempts."""

    left: int
    top: int
    scale: float
    first_x: int
    first_y: int

    def backpack(self, index):
        """Return the centre for a zero-based backpack slot."""
        row, column = divmod(index, PACK_COLUMNS)
        if not 0 <= row < PACK_ROWS:
            raise ValueError("Invalid backpack slot")
        return (
            round(self.first_x + column * COLUMN_PITCH * self.scale),
            round(self.first_y + row * ROW_PITCH * self.scale),
        )

    def bar(self, slot):
        """Return the centre for a one-based main bar slot."""
        if not 1 <= slot <= MAIN_BAR_SIZE:
            raise ValueError("Invalid action bar slot")
        return (
            round(self.left + (slot - 0.5) * SLOT_PITCH * self.scale),
            round(self.top + FRAME_HEIGHT * self.scale / 2),
        )


class InterfaceImage:
    """Inspect one transient client capture without matching game artwork."""

    def __init__(self, pixels, width, height):
        if width <= 0 or height <= 0 or len(pixels) != 4 * width * height:
            raise ValueError("Invalid game capture")
        self.pixels, self.width, self.height = pixels, width, height

    def _rgb(self, x, y):
        if not (0 <= x < self.width and 0 <= y < self.height):
            return 0, 0, 0
        start = (y * self.width + x) * 4
        return tuple(self.pixels[start : start + 3][::-1])

    def _gold(self, x, y):
        red, green, blue = self._rgb(x, y)
        return red >= 135 and red > green + 13 and green > blue + 18

    def _bar_open(self, left, top, scale):
        # Heart at the left, open padlock above the preset number at the right.
        red, green, blue = self._rgb(left + round(16 * scale), top - round(20 * scale))
        if red < 145 or red < green + 55 or red < blue + 65:
            return False
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                x = left + round(533 * scale) + dx
                y = top - round(8 * scale) + dy
                if all(
                    self._gold(x + round(a * scale), y + round(b * scale))
                    for a, b in ((-3, 0), (0, 0), (3, 0), (-2.5, -6), (0, -9))
                ) and not any(
                    self._gold(x + round(a * scale), y - round(6 * scale)) for a in (1, 2, 3)
                ):
                    return True
        return False

    def _bars(self):
        rows = {}
        for run in BAR_FRAME.finditer(self.pixels):
            if run.start() % 4:
                continue
            y, x = divmod(run.start() // 4, self.width)
            length = (run.end() - run.start()) // 4
            rows.setdefault((x, length), []).append(y)
        for (x, length), lines in rows.items():
            top, bottom = min(lines), max(lines)
            scale = (bottom - top + 1) / FRAME_HEIGHT
            if not MIN_SCALE <= scale <= MAX_SCALE:
                continue
            slots = round(length / (scale * SLOT_PITCH))
            if not 1 <= slots <= MAIN_BAR_SIZE:
                continue
            # A half-pixel at the frame's far edge must not shift later slots.
            scale = round(length / (slots * SLOT_PITCH), 2)
            if abs(bottom - top + 1 - FRAME_HEIGHT * scale) > 1.5:
                continue
            if not all(
                self._rgb(edge, y) == (180, 150, 102)
                for y in range(top, bottom + 1)
                for edge in (x, x + length - 1)
            ):
                continue
            if self._bar_open(x, top, scale):
                yield x, top, scale

    def _titles(self, scale):
        # Find a compact gold heading of the width of BACKPACK. The grid
        # immediately beneath it must independently verify all four columns.
        found = set()
        if self.pixels.count(TITLE_INK) > MAX_TITLE_SEEDS:
            return
        start = 0
        while True:
            offset = self.pixels.find(TITLE_INK, start)
            if offset < 0:
                return
            start = offset + len(TITLE_INK)
            y, x = divmod(offset // 4, self.width)
            if offset % 4 or any(
                abs(x - a) < 75 * scale and abs(y - b) < 10 * scale for a, b in found
            ):
                continue
            ink = [
                (i, j)
                for i in range(x - round(76 * scale), x + round(76 * scale) + 1)
                for j in range(y - round(9 * scale), y + round(9 * scale) + 1)
                if self._gold(i, j)
            ]
            columns = sorted({i for i, _ in ink})
            if x not in columns:
                continue
            left = right = x
            for i in reversed(columns[: columns.index(x)]):
                if left - i > 5 * scale:
                    break
                left = i
            for i in columns[columns.index(x) + 1 :]:
                if i - right > 5 * scale:
                    break
                right = i
            if not 68 * scale <= right - left <= 77 * scale:
                continue
            rows = [j for i, j in ink if left <= i <= right]
            if 6 * scale <= max(rows) - min(rows) <= 11 * scale:
                found.add((left, min(rows)))
                yield left, min(rows)

    def _grid(self, left, top, scale):
        first_x = left - round(10 * scale)
        if first_x < 17 * scale or first_x + (3 * COLUMN_PITCH + 17) * scale >= self.width:
            return None

        def divider(x, y):
            # Scenery shows through the backpack. The bevel darkens most in
            # blue over water, but in green over the Barbarian Village bank.
            upper = self._rgb(x, y)
            lower = self._rgb(x, y + round(2 * scale))
            return max(a - b for a, b in zip(upper, lower)) >= MIN_DIVIDER_CONTRAST

        # A hover tooltip can cover two of the six horizontal dividers.
        for delta in sorted(range(-round(7 * scale), round(7 * scale) + 1), key=abs):
            seam = top + round(54 * scale) + delta
            first_y = seam - round(ROW_PITCH * scale / 2)
            if first_y + (6 * ROW_PITCH + 12) * scale >= self.height:
                continue
            visible = 0
            for row in range(PACK_ROWS - 1):
                y = seam + round(row * ROW_PITCH * scale)
                if any(
                    all(
                        divider(first_x + round((col * COLUMN_PITCH + offset) * scale), j)
                        for col in range(PACK_COLUMNS)
                        for offset in (-8, 8)
                    )
                    and not any(
                        divider(first_x + round((col + 0.5) * COLUMN_PITCH * scale), j)
                        for col in range(PACK_COLUMNS - 1)
                    )
                    for j in (y - 1, y, y + 1)
                ):
                    visible += 1
            if visible >= MIN_VISIBLE_DIVIDERS:
                return first_x, first_y
        return None

    def layout(self):
        """Require one open horizontal bar and one visible four-by-seven backpack."""
        bars = list(self._bars())
        if len(bars) != 1:
            return None
        left, top, scale = bars[0]
        grids = [self._grid(x, y, scale) for x, y in self._titles(scale)]
        valid = [grid for grid in grids if grid is not None]
        if len(valid) == 1:
            return Layout(left, top, scale, *valid[0])
        return None

    def has_icon(self, point, scale):
        """Require a dark item outline or detailed foreground inside a slot, away from keys."""
        x, y = point
        radius = round(11 * scale)
        dark = edges = 0
        for j in range(y - radius, y + round(5 * scale)):
            previous = self._rgb(x - radius, j)
            for i in range(x - radius + 1, x + radius):
                color = self._rgb(i, j)
                dark += max(color) < 12
                edges += max(abs(a - b) for a, b in zip(color, previous)) > 22
                previous = color
        return dark >= 4 * scale or edges >= 10 * scale


def _placement(game, fish):
    choices = empty_main_slots(game.reader, fish.item)
    if not choices:
        raise SetupUnavailableError("No unused, unique plain key on the main action bar")
    pixels, width, height, (x, y) = capture_client(game.window)
    image = InterfaceImage(pixels, width, height)
    layout = image.layout()
    if layout is None:
        if len(list(image._bars())) == 1:
            raise SetupUnavailableError(f"Cannot verify the 4x7 Backpack grid to bind {fish.name}")
        raise SetupUnavailableError(
            f"Show the unlocked horizontal Revolution bar to bind {fish.name}"
        )
    index = next(
        (i.slot for i in game.reader.items[: PACK_COLUMNS * PACK_ROWS] if i.item_id == fish.item),
        None,
    )
    if index is None or not image.has_icon(layout.backpack(index), layout.scale):
        raise SetupUnavailableError(f"Cannot confirm the backpack icon for {fish.name}")
    for choice in choices:
        slot = layout.bar(choice.slot)
        if not image.has_icon(slot, layout.scale):
            source = layout.backpack(index)
            return index, choice, (source[0] + x, source[1] + y), (slot[0] + x, slot[1] + y)
    raise SetupUnavailableError("No visibly empty main bar slot with a plain key")


def setup_drop_key(game, fish):
    """Assign one caught fish to an unused existing key and verify the resulting item binding."""
    if game.keep or fish not in game.drops or game.reader.fishing_full_message is not False:
        raise SetupUnavailableError("Cannot set up a drop key in the current fishing state")
    if fish.item in game.attempted_assignments:
        raise SetupUnavailableError(f"Waiting for a verified {fish.name} binding after one drag")
    index, choice, source, destination = _placement(game, fish)

    def validate():
        game.observe()
        if (
            game.reader.fishing_full_message is not False
            or fish not in game.drops
            or game.reader.items[index].item_id != fish.item
            or choice not in empty_main_slots(game.reader, fish.item)
        ):
            raise SetupUnavailableError("Backpack or action bar changed during setup")

    action = game._hover(source, interface=True)
    if action != ITEM_ACTION:
        raise SetupUnavailableError(f"Backpack item hover not confirmed (action {action})")
    validate()
    if _placement(game, fish) != (index, choice, source, destination):
        raise SetupUnavailableError("Fishing slot positions changed during setup")
    game.attempted_assignments.add(fish.item)
    game._drag(source, destination, validate)
    end = time.monotonic() + ASSIGN_SECONDS
    while time.monotonic() < end:
        game.pause(ASSIGN_POLL)
        game.observe()
        try:
            binding = plain_item_binding(game.reader, fish.item)
        except ValueError:
            continue
        if (
            binding.display_bar != choice.display_bar
            or binding.preset_bar != choice.preset_bar
            or binding.slot != choice.slot
            or binding.key_code != choice.key_code
        ):
            raise RuntimeError(f"Unexpected binding after assigning {fish.name}")
        print(
            f"Assigned {fish.name} to main slot {choice.slot}, key {binding.key_label}", flush=True
        )
        return binding
    raise SetupUnavailableError(
        f"Could not verify {fish.name} after dragging to slot {choice.slot}"
    )
