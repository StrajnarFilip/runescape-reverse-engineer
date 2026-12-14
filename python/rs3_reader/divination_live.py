"""Shared foreground gathering controls and Divination interactions."""

from __future__ import annotations

import ctypes
import math
import time
from collections import Counter
from ctypes import wintypes
from typing import NamedTuple

from . import native
from .divination_home import find_button, preset_four
from .divination_path import distance, route
from .rotation_keys import (
    KEYS,
    USER_MODIFIERS,
    SendInputBackend,
    bind,
    resolve_layout_chord,
    window_keyboard_layout,
    windows_library,
)

POLL = 0.08
STOP_POLL = 0.025
RECOVERY_SECONDS = 60.0
FOCUS_SETTLE_SECONDS = 0.65
MAX_AGE_NS = 300_000_000
STOP_KEY = KEYS["F12"].virtual_key
BANK_ROOT = 517
BANK_KIND = 4
REQUIRED_POSE = (
    native.SpatialFlags.TILE | native.SpatialFlags.FINE_POSITION | native.SpatialFlags.SAME_WORLD
)
DEFAULT_CLICK = 1
# Observed top menu actions on the December client. These are action classes,
# not target identities. Also check fresh geometry, region and subsequent progress.
WALK, NPC_PRIMARY, CHEST, RIFT, BUTTON = 23, 9, 3, 2, 57
HARVEST = NPC_PRIMARY
MAX_DRIFT_PIXELS = 10
MAX_LOOKAHEAD = 24
MAX_REPLANS = 5
HOVER_DELAY = 0.18
ARRIVAL_TOLERANCE = 1
LANDING_RADIUS = 3
BANK_HEIGHT = 741
CHEST_TILE = (2886, 3535)
BANK_LANDING = (2899, 3544)
BANK_RADIUS = 4
PRESET_KEY_TIMEOUT = 3.0
RIFT_INTERACTION_RADIUS = 5
LODESTONES = {
    "A": native.Lodestone.AL_KHARID,
    "B": native.Lodestone.BURTHORPE,
    "D": native.Lodestone.DRAYNOR,
    "F": native.Lodestone.FALADOR,
    "S": native.Lodestone.SEERS_VILLAGE,
    "V": native.Lodestone.VARROCK,
    "Y": native.Lodestone.YANILLE,
    "Alt+C": native.Lodestone.CANIFIS,
    "Alt+F": native.Lodestone.FREMENNIK,
    "K": native.Lodestone.KARAMJA,
    "O": native.Lodestone.OO_GLOG,
}
MOUSE_BUTTONS = (1, 2, 4)
DPI_PER_MONITOR_V2 = -4


class StopRequestedError(RuntimeError):
    """The user stopped the trainer with F12."""


class SessionLimitError(RuntimeError):
    """The configured wall time has elapsed."""


class FocusLostError(RuntimeError):
    """Unwind the current interaction before waiting for the game window."""


class NoProgressError(RuntimeError):
    """The active step has exhausted its foreground time without progress."""


class BlockedError(RuntimeError):
    """A valid observation cannot advance the current step."""


class PointerMovedError(BlockedError):
    """The user moved the pointer before a scene or interface click."""


def as_tile(position):
    """Return a two-dimensional tile after plane and validity checks by the caller."""
    return position.x, position.y


def backpack_counts(reader):
    """Validate all physical slots and copy quantities before the next sample."""
    info = reader.inventory_info
    if not info.flags & native.InventoryFlags.BACKPACK_READ or (
        info.backpack_count != native.BACKPACK_SLOT_COUNT
    ):
        raise RuntimeError("Backpack unavailable")
    used = 0
    counts = Counter()
    for index, item in enumerate(reader.items[: info.backpack_count]):
        if item.container_id != native.Container.BACKPACK or item.slot != index:
            raise RuntimeError("Invalid backpack slot order")
        if item.item_id < 0:
            continue
        if not item.quantity:
            raise RuntimeError("Occupied slot with unknown quantity")
        used += 1
        counts[item.item_id] += item.quantity
    return used, counts


def bank_open(reader):
    """Resolve the bank attachment with a separate unknown state."""
    for entry in reader.interfaces[: reader.interface_info.interface_count]:
        if entry.kind == BANK_KIND and entry.interface_id == BANK_ROOT and entry.reason == 0:
            return bool(entry.open) if entry.open in (0, 1) else None
    return None


def require_lodestone(reader, key):
    """Reject an unverified destination before opening the network or sending a shortcut."""
    if reader.lodestone_unlocks is None:
        raise RuntimeError("Lodestone activations unavailable")
    if not reader.lodestone_unlocks & LODESTONES[key]:
        raise RuntimeError(f"Lodestone {key} is locked")


class HarvestTarget(NamedTuple):
    """Sort by enrichment, then wisp before spring, then fine-position distance."""

    priority: tuple[bool, bool]
    distance_squared: float
    instance: int
    index: int

    @property
    def enriched(self):
        """True for both the wisp and spring forms of an enriched source."""
        return not self.priority[0]


def local_npcs(reader, names):
    """Yield matching NPCs with aligned poses on the player's plane in this sample."""
    spatial = reader.spatial
    if (
        spatial.sample_sequence != reader.info.sequence
        or spatial.player.valid_mask & REQUIRED_POSE != REQUIRED_POSE
    ):
        return
    count = min(reader.info.npc_count, spatial.npc_count)
    for index in range(count):
        npc, pose = reader.npcs[index], reader.npc_spatial[index]
        name = native.decode_text(npc.name).casefold()
        if (
            name not in names
            or not npc.instance_id
            or pose.instance_id != npc.instance_id
            or pose.runtime_id != npc.runtime_id
            or pose.valid_mask & REQUIRED_POSE != REQUIRED_POSE
            or not pose.tile.valid
            or pose.tile.plane != reader.position.plane
        ):
            continue
        dx = pose.fine_x - spatial.player.fine_x
        dy = pose.fine_z - spatial.player.fine_z
        yield index, name, dx * dx + dy * dy


def candidates(reader, site):
    """Rank valid local targets, with every enriched source ahead of ordinary ones."""
    found = []
    for index, name, squared in local_npcs(reader, site.names):
        if distance(as_tile(reader.npc_spatial[index].tile), site.rift) > 16:
            continue
        priority = (not name.startswith("enriched "), name.endswith("spring"))
        found.append(HarvestTarget(priority, squared, reader.npcs[index].instance_id, index))
    return sorted(found)


class ForegroundGame:
    """Pause on focus loss and stop on F12, stale state or session changes."""

    def __init__(self, reader, deadline):
        self.reader = reader
        self.deadline = deadline
        self.recover_at = float("inf")
        self.identity = reader.info.pid, reader.info.process_creation_time
        self.window = None
        self.keyboard = SendInputBackend()
        user = windows_library("user32")
        self.foreground = bind(user, "GetForegroundWindow", wintypes.HWND, [])
        self.owner = bind(
            user,
            "GetWindowThreadProcessId",
            wintypes.DWORD,
            [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)],
        )
        self.pressed = bind(user, "GetAsyncKeyState", ctypes.c_short, [ctypes.c_int])
        self.move = bind(user, "SetCursorPos", wintypes.BOOL, [ctypes.c_int, ctypes.c_int])
        self.cursor = bind(user, "GetCursorPos", wintypes.BOOL, [ctypes.POINTER(wintypes.POINT)])
        self.dpi = bind(user, "SetThreadDpiAwarenessContext", ctypes.c_void_p, [ctypes.c_void_p])
        self.click = bind(
            reader.library,
            "rs3_interact",
            ctypes.c_int32,
            [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32],
        )

    def __enter__(self):
        print("Focus RuneScape to run. F12 stops even while paused.", flush=True)
        self.wait_for_focus()
        self.old_dpi = self.dpi(DPI_PER_MONITOR_V2)
        if not self.old_dpi:
            raise ctypes.WinError()
        return self

    def __exit__(self, *exc):
        try:
            self.keyboard.close()
        finally:
            self.dpi(self.old_dpi)

    def progress(self, *, local_retry=False):
        """Start a new minute after a confirmed change or a recovery attempt."""
        self.recover_at = time.monotonic() + RECOVERY_SECONDS
        self.local_retry = local_retry

    def _check_stop(self):
        if self.pressed(STOP_KEY) < 0:
            raise StopRequestedError("F12 stop requested")
        if time.monotonic() >= self.deadline:
            raise SessionLimitError("Session time limit reached")

    def _focused(self):
        window = self.foreground()
        owner = wintypes.DWORD()
        self.owner(window, ctypes.byref(owner))
        if not self.window and window and owner.value == self.identity[0]:
            self.window = window
        return bool(self.window and window == self.window and owner.value == self.identity[0])

    def wait_for_focus(self):
        """Freeze the progress timer until the pinned window is stably focused."""
        started = time.monotonic()
        focused_since = None
        while True:
            self._check_stop()
            now = time.monotonic()
            if not self._focused():
                focused_since = None
            elif focused_since is None:
                focused_since = now
            elif now - focused_since >= FOCUS_SETTLE_SECONDS:
                self.recover_at += now - started
                return
            time.sleep(STOP_POLL)

    def _check(self):
        self._check_stop()
        if not self._focused():
            raise FocusLostError("RuneScape lost foreground focus")
        if time.monotonic() >= self.recover_at:
            raise NoProgressError(f"No progress for {RECOVERY_SECONDS:g} seconds")

    def pause(self, seconds):
        """Wait cooperatively, including during key presses."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._check()
            time.sleep(min(STOP_POLL, max(0, end - time.monotonic())))

    def refresh(self, *, need_unlocks=False):
        """Pin sample ownership and reject incomplete data before every decision."""
        self._check()
        reader = self.reader
        reader.sample()
        # A UI or variable table update can invalidate one frame. Retry without input.
        for _ in range(5):
            if (
                bank_open(reader) is not None
                and reader.lodestone_open is not None
                and (not need_unlocks or reader.lodestone_unlocks is not None)
            ):
                break
            self.pause(0.04)
            reader.sample()
        self._check()
        info = reader.info
        if (
            (info.pid, info.process_creation_time) != self.identity
            or not all(self.identity)
            or info.status not in (native.Status.AVAILABLE, native.Status.PARTIAL)
            or not 0 <= reader.monotonic_ns() - info.monotonic_ns <= MAX_AGE_NS
            or reader.player.clock_stalled_ns > MAX_AGE_NS
            or (reader.player.variable(native.Variable.HEALTH) or 0) <= 0
            or not reader.position.valid
            or bank_open(reader) is None
            or reader.lodestone_open is None
        ):
            raise RuntimeError(
                "Invalid live frame or interface state: " + native.decode_text(info.message)
            )
        return as_tile(reader.position)

    def _free(self):
        if bank_open(self.reader) is not False or self.reader.lodestone_open is not False:
            raise BlockedError("Bank or lodestone network open during a scene action")
        if self.reader.position.plane:
            raise BlockedError("Walking and gathering require surface plane 0")

    def _press(self, name, seconds, wait):
        """Send a checked chord and release it even when the wait is interrupted."""
        _, translate = window_keyboard_layout(self.window)
        chord = resolve_layout_chord(name, translate)
        if any(
            self.pressed(key) < 0
            for key in (*USER_MODIFIERS, *MOUSE_BUTTONS, *(k.virtual_key for k in chord))
        ):
            raise BlockedError("Release held keys and mouse buttons")
        self.keyboard.tap(chord, seconds, self._check, wait)

    def _project(self, tile, height, index=None):
        reader = self.reader
        spatial = reader.spatial
        camera = spatial.camera
        if (
            spatial.sample_sequence != reader.info.sequence
            or camera.scene_epoch != reader.combat.scene_epoch
            or not camera.scene_epoch
            or (camera.pid, camera.process_creation_time) != self.identity
            or not 0 <= reader.monotonic_ns() - camera.observed_ns <= MAX_AGE_NS
            or camera.physical_viewport_size is None
        ):
            return None
        point = native.ScreenPoint()
        if index is None:
            result = reader.library.rs3_project_tile(
                camera, native.Position(1, *tile, 0), height, point, ctypes.sizeof(point)
            )
        else:
            result = reader.library.rs3_project_actor(
                camera, reader.npc_spatial[index], height, point, ctypes.sizeof(point)
            )
        reader.check_result(result)
        if not point.valid:
            return None
        return point.x, point.y

    def _hover(self, point, *, interface=False):
        self._check()
        if any(self.pressed(key) < 0 for key in (*USER_MODIFIERS, *MOUSE_BUTTONS)):
            raise BlockedError("Release held keys and mouse buttons")
        previous = self.reader.pointer_walk.menu_cycle
        scene = self.reader.combat.scene_epoch
        if not self.move(*point):
            raise ctypes.WinError()
        self.pause(HOVER_DELAY)
        self.refresh()
        if not interface:
            self._free()
        cursor = wintypes.POINT()
        if not self.cursor(ctypes.byref(cursor)) or (cursor.x, cursor.y) != point:
            raise PointerMovedError("Pointer moved during targeting")
        pointer = self.reader.pointer_walk
        if (
            not pointer.valid
            or pointer.menu_cycle == previous
            or self.reader.combat.scene_epoch != scene
        ):
            return None
        return pointer.action

    def _click(self, point, instance=0):
        self._check()
        result = self.click(self.reader.snapshot, instance, DEFAULT_CLICK, *point)
        if result != native.Result.OK:
            # The DLL checks foreground ownership again just before sending input.
            self._check()
            if result == native.Result.TARGET:
                raise BlockedError("Projected target no longer available")
            self.reader.check_result(result)


class Game(ForegroundGame):
    """Divination travel, banking, harvesting and conversion."""

    def __init__(self, reader, surface, deadline):
        super().__init__(reader, deadline)
        self.surface = surface

    def refresh(self):
        """Also require the Divination skill read and retry missing unlocks."""
        tile = super().refresh(need_unlocks=True)
        if not self.reader.divination_level:
            raise RuntimeError("Divination base level unavailable")
        return tile

    def _interface_key(self, name, *, bank=False):
        self.refresh()
        if bank_open(self.reader) != bank or self.reader.lodestone_open != (not bank):
            raise BlockedError("Unexpected interface before " + name)
        if bank and name not in ("Esc", "F4"):
            raise BlockedError("Unexpected bank shortcut")
        if not bank and name != "Esc":
            require_lodestone(self.reader, name)
        self._press(name, 0.07, self.pause)

    def close_network(self):
        """Dismiss a verified open map before resuming on foot at a colony."""
        self._interface_key("Esc")
        self._wait_ui(lambda: self.reader.lodestone_open is False, "lodestone network closure")

    def teleport(self, key, landing):
        """Only send a destination shortcut with the Lodestone Network attached."""
        self.refresh()
        require_lodestone(self.reader, key)
        if bank_open(self.reader):
            self._interface_key("Esc", bank=True)
            self._wait_ui(lambda: bank_open(self.reader) is False, "bank closure")
        if not self.reader.lodestone_open:
            point = find_button(self.window)
            self.refresh()
            if self.reader.lodestone_open or bank_open(self.reader):
                raise BlockedError("Interface changed during Home detection")
            action = self._hover(point, interface=True)
            if action != BUTTON or self.reader.lodestone_open or bank_open(self.reader):
                raise BlockedError(f"Home button hover not confirmed (action {action})")
            self._click(point)
            self._wait_ui(lambda: self.reader.lodestone_open, "lodestone network")
        print(f"Teleporting with {key} to {landing}", flush=True)
        self._interface_key(key)
        end = time.monotonic() + 30
        while time.monotonic() < end:
            self.pause(0.2)
            self.reader.sample()
            info = self.reader.info
            if (info.pid, info.process_creation_time) != self.identity:
                raise RuntimeError("Client identity changed during teleport")
            pos = self.reader.position
            if (
                pos.valid
                and pos.plane == 0
                and distance(as_tile(pos), landing) <= LANDING_RADIUS
                and self.reader.lodestone_open is False
            ):
                self.pause(1.3)
                if distance(self.refresh(), landing) <= LANDING_RADIUS:
                    self.progress()
                    return
        raise BlockedError(f"Did not arrive at {landing}")

    def _wait_ui(self, condition, name):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            self.pause(POLL)
            self.refresh()
            if condition():
                self.pause(0.25)
                return
        raise BlockedError("Timed out waiting for " + name)

    def _walk_click(self, path):
        # Take the farthest visible path point whose actual hover resolves to the route.
        for index in range(min(len(path), MAX_LOOKAHEAD) - 1, -1, -1):
            tile = path[index]
            if tile in self.surface.obstacles:
                continue
            point = self._project(tile, self.surface.height(tile))
            if point is None or self._hover(point) != WALK:
                continue
            ground = self.reader.pointer_walk.tile
            if (
                ground.valid
                and not ground.plane
                and as_tile(ground) != as_tile(self.reader.position)
                and distance(as_tile(ground), tile) <= ARRIVAL_TOLERANCE
                and self.surface.height(as_tile(ground)) is not None
                and as_tile(ground) not in self.surface.obstacles
            ):
                self._click(point)
                return as_tile(ground)
        return None

    def walk(self, goal, radius):
        """Replan after each observed stop and return the actual arrival tile."""
        avoid = set()
        previous_path = None
        failures = 0
        closest = distance(self.refresh(), goal)
        while True:
            current = self.refresh()
            self._free()
            if distance(current, goal) <= radius:
                return current
            path = route(self.surface, current, goal, radius, avoid)
            if previous_path is not None and len(path) >= previous_path:
                failures += 1
            else:
                failures = 0
            if failures >= MAX_REPLANS:
                raise BlockedError(f"No walking progress at {current} toward {goal}")
            previous_path = len(path)
            if self.refresh() != current:
                continue
            target = None
            for _ in range(3):
                if self.refresh() != current:
                    break
                target = self._walk_click(path)
                if target is not None:
                    break
                self.pause(0.5)
            if target is None:
                if self.refresh() != current:
                    continue
                raise BlockedError(
                    f"No visible walk target at {current}. Zoom out and clear overlays."
                )
            print(f"Walking {current} -> {target} ({len(path)} steps remaining)", flush=True)
            last = current
            changed = time.monotonic()
            while True:
                self.pause(0.12)
                current = self.refresh()
                self._free()
                if current != last:
                    last, changed = current, time.monotonic()
                    remaining = distance(current, goal)
                    if remaining < closest:
                        closest = remaining
                        self.progress()
                if current == target:
                    self.pause(0.15)
                    break
                if time.monotonic() - changed > 2.4:
                    avoid.add(target)
                    break

    def _object(self, tiles, heights, action):
        self.refresh()
        self._free()
        seen = set()
        observed = set()
        for height in heights:
            points = [self._project(tile, height) for tile in tiles]
            points = [p for p in points if p is not None]
            if len(points) > 1:
                points.insert(0, tuple(round(sum(axis) / len(points)) for axis in zip(*points)))
            for point in points:
                if point in seen:
                    continue
                seen.add(point)
                hovered = self._hover(point)
                observed.add(hovered)
                if hovered == action:
                    self._click(point)
                    return
        raise BlockedError(f"No confirmed action {action} over {tiles[0]}, observed {observed}")

    def prepare(self):
        """Visit Burthorpe and request preset 4 once, after bank-root confirmation."""
        current = self.refresh()
        if not bank_open(self.reader):
            if (
                self.reader.position.plane
                or self.reader.lodestone_open
                or distance(current, CHEST_TILE) > distance(BANK_LANDING, CHEST_TILE)
            ):
                self.teleport("B", BANK_LANDING)
            self.walk(CHEST_TILE, BANK_RADIUS)
            self._object(
                [CHEST_TILE], [BANK_HEIGHT + offset for offset in (250, 150, 350, 50)], CHEST
            )
            self._wait_ui(lambda: bank_open(self.reader), "Burthorpe bank")
            self.progress()
        print("Bank open. Loading preset 4 with F4.", flush=True)
        self._interface_key("F4", bank=True)
        deadline = time.monotonic() + PRESET_KEY_TIMEOUT
        while time.monotonic() < deadline:
            self.pause(POLL)
            self.refresh()
            if bank_open(self.reader) is False:
                break
        else:
            print("Bank still open. Checking preset 4 button.", flush=True)
            self._click_preset_four()
        self.pause(0.55)
        self.refresh()

    def _click_preset_four(self):
        """Click the numbered control only if the bank remains open after F4."""
        self.refresh()
        if bank_open(self.reader) is False:
            return
        point = find_button(self.window, preset_four)
        self.refresh()
        if bank_open(self.reader) is False:
            return
        if bank_open(self.reader) is not True:
            raise BlockedError("Bank closed before preset selection")
        action = self._hover(point, interface=True)
        if action != BUTTON or bank_open(self.reader) is not True:
            raise BlockedError(f"Preset button hover not confirmed (action {action})")
        self._click(point)
        self._wait_ui(lambda: bank_open(self.reader) is False, "preset bank closure")

    def convert(self, site):
        """Try the centre of the static two-by-two rift, then its component tiles."""
        x, y = site.rift
        tiles = [(x + dx, y + dy) for dx in range(2) for dy in range(2)]
        if distance(self.refresh(), site.rift) > RIFT_INTERACTION_RADIUS:
            self.walk(site.rift, 4)
        height = site.height or self.reader.spatial.player.fine_height
        self._object(tiles, [height, height + 80, height - 80], RIFT)

    def harvest(self, site, *, enriched_only=False):
        """Return the clicked target. A mid-harvest upgrade must never click an ordinary NPC."""
        self.refresh()
        self._free()
        for target in candidates(self.reader, site):
            if enriched_only and not target.enriched:
                break
            for offset in (380, 240, 520, 100):
                current = next(
                    (t for t in candidates(self.reader, site) if t.instance == target.instance),
                    None,
                )
                if current is None or (target.enriched and not current.enriched):
                    break
                index = current.index
                point = self._project(None, offset, index)
                if point is None or self._hover(point) != HARVEST:
                    continue
                if not any(
                    t.instance == current.instance
                    and t.index == index
                    and t.enriched == current.enriched
                    for t in candidates(self.reader, site)
                ):
                    break
                new = self._project(None, offset, index)
                if new and math.dist(point, new) <= MAX_DRIFT_PIXELS:
                    print(
                        "Harvesting",
                        native.decode_text(self.reader.npcs[index].name),
                        as_tile(self.reader.npc_spatial[index].tile),
                        flush=True,
                    )
                    self._click(point, target.instance)
                    return current
        return None
