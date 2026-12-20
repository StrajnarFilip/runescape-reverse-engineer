"""Move to pause shrine batches. Press F8 over the obelisk to start or resume, F9 to quit."""

import argparse
import ctypes
import time
from collections import Counter
from contextlib import closing
from copy import copy
from ctypes import wintypes
from dataclasses import dataclass

from .native import Container, InventoryFlags, Reader, Status
from .rotation_keys import ArduinoBackend

CHARM, SHARDS, EMPTY, CHIN, POUCH, SCROLL = 12163, 12183, 12155, 10033, 12800, 12834
SLOTS = 28
SHARD_COST = 84
SCROLL_YIELD = 10
CLICK, SPACE = "CLICK L", "TAP 2C"
F8, F9 = 0x77, 0x78
POLL, SETTLE, MENU_DELAY, STALL = 0.1, 0.9, 1.2, 10.0


@dataclass(frozen=True)
class Bag:
    """Counts relevant to one batch."""

    pouches: int
    scrolls: int
    free: int
    supplies: int


def sample(reader):
    """Read a fresh, complete backpack from the selected client."""
    previous = reader.info.sequence
    start = time.monotonic()
    reader.sample()
    info = reader.inventory_info
    if (
        reader.info.sequence <= previous
        or time.monotonic() - start > 0.5
        or reader.info.status != Status.AVAILABLE
        or info.status != Status.AVAILABLE
        or not info.flags & InventoryFlags.BACKPACK_READ
        or info.backpack_count != SLOTS
    ):
        raise RuntimeError("Missing or stale backpack")
    counts = Counter()
    free = 0
    for slot, item in enumerate(reader.items[:SLOTS]):
        if item.container_id != Container.BACKPACK or item.slot != slot:
            raise RuntimeError("Invalid backpack layout")
        if item.item_id == -1:
            free += 1
        else:
            counts[item.item_id] += item.quantity
    supplies = min(counts[CHARM], counts[SHARDS] // SHARD_COST, counts[EMPTY], counts[CHIN])
    return Bag(counts[POUCH], counts[SCROLL], free, supplies)


class Loop:
    """Emit one command at each confirmed transition. Never retry a missed input."""

    def __init__(self, target):
        self.target = target
        self.converted = 0
        self.phase = "ready"
        self.last = None
        self.changed = 0.0

    def step(self, bag, now):
        """Return the next command, or None while waiting for evidence."""
        if self.last != bag:
            if self.phase == "menu":
                raise RuntimeError("Inventory changed before Space")
            if self.phase == "making" and (
                bag.pouches <= self.last.pouches or bag.scrolls != self.last.scrolls
            ):
                raise RuntimeError("Unexpected change during infusion")
            self.last, self.changed = bag, now
        elapsed = now - self.changed
        if self.phase == "ready":
            if elapsed < SETTLE:
                return None
            if self.converted >= self.target or not (bag.supplies or bag.pouches):
                self.phase = "done"
                return None
            if not bag.pouches and not bag.free:
                raise RuntimeError("No free slots")
            self.phase = "making"
            self.changed = now
            if not bag.pouches:
                return CLICK
        elif self.phase == "making":
            if bag.pouches and (not bag.free or not bag.supplies) and elapsed >= SETTLE:
                self.batch = bag
                self.phase, self.changed = "menu", now
                return CLICK
        elif self.phase == "menu" and elapsed >= MENU_DELAY:
            self.phase, self.changed = "converting", now
            return SPACE
        elif self.phase == "converting":
            expected = self.batch.scrolls + self.batch.pouches * SCROLL_YIELD
            if not bag.pouches and bag.scrolls == expected:
                self.converted += self.batch.pouches
                self.phase, self.changed = "ready", now
                return None
        if elapsed > STALL:
            raise RuntimeError(f"No progress while {self.phase}")


class _PausedBeforeWrite(Exception):
    pass


def advance(loop, bag, now, board, active):
    """Commit a transition only after its command is acknowledged, even if movement follows."""
    candidate = copy(loop)
    command = candidate.step(bag, now)
    if command:
        dispatched = False

        def check():
            nonlocal dispatched
            if not active() and not dispatched:
                raise _PausedBeforeWrite
            dispatched = True

        # The board checks again while reading its reply. Finish that exchange
        # with movement latched so an acknowledged click cannot be repeated.
        try:
            board.command(command, check)
        except _PausedBeforeWrite:
            return loop
        print(candidate.converted, candidate.phase, bag, flush=True)
    return candidate


def main():
    """Arm only on a fresh F8 press in the selected RuneScape client."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--port", default="COM8")
    parser.add_argument("--target", type=int, default=1400, help="Pouches, rounded up by batch")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.target <= 0:
        parser.error("Target must be positive")
    ui = ctypes.WinDLL("user32", use_last_error=True)
    ui.GetForegroundWindow.restype = ui.WindowFromPoint.restype = wintypes.HWND
    ui.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    ui.WindowFromPoint.argtypes = [wintypes.POINT]

    def position():
        point = wintypes.POINT()
        if not ui.GetCursorPos(ctypes.byref(point)):
            raise RuntimeError("Cannot read cursor")
        return point.x, point.y

    def pressed(key):
        return bool(ui.GetAsyncKeyState(key) & 0x8000)

    def active():
        nonlocal paused
        if pressed(F9):
            raise SystemExit
        if paused or position() != anchor:
            paused = True
            return False
        pid = wintypes.DWORD()
        ui.GetWindowThreadProcessId(ui.WindowFromPoint(wintypes.POINT(*anchor)), ctypes.byref(pid))
        if (
            window != ui.GetForegroundWindow()
            or pid.value != args.pid or any(pressed(key) for key in (16, 17, 18, 91, 92))
        ):
            raise RuntimeError("Stopped by modifier or focus change")
        return True

    with Reader(args.pid, worker_hz=0) as reader:
        print(sample(reader), flush=True)
        if args.check:
            return
        loop = Loop(args.target)
        paused = True
        while loop.phase != "done":
            print(
                f"Paused ({loop.phase}). Hover over the obelisk and press F8. F9 quits.",
                flush=True,
            )
            held = pressed(F8)
            while paused:
                if pressed(F9):
                    return
                down = pressed(F8)
                if down and not held:
                    anchor, window = position(), ui.GetForegroundWindow()
                    pid = wintypes.DWORD()
                    ui.GetWindowThreadProcessId(window, ctypes.byref(pid))
                    paused = pid.value != args.pid
                held = down
                time.sleep(0.03)
            loop.changed = time.monotonic()
            with closing(ArduinoBackend(args.port)) as board:
                while loop.phase != "done" and active():
                    bag = sample(reader)
                    if active():
                        loop = advance(loop, bag, time.monotonic(), board, active)
                    time.sleep(POLL)
        print(f"Converted {loop.converted} pouches. Target {args.target}.", flush=True)


if __name__ == "__main__":
    main()
