"""Foreground input, camera projection and local observations for gathering skills."""

from __future__ import annotations

import ctypes
import math
import time
from collections import Counter
from ctypes import wintypes
from typing import NamedTuple

from . import native
from .rotation_keys import (
    KEYS,
    USER_MODIFIERS,
    Input,
    InputData,
    MouseInput,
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
WALK, NPC_PRIMARY = 23, 9
MAX_DRIFT_PIXELS = 10
HOVER_DELAY = 0.18
MOUSE_BUTTONS = (1, 2, 4)
INPUT_MOUSE = 0
LEFT_DOWN, LEFT_UP = 0x0002, 0x0004
DRAG_START_SECONDS = 0.16
DRAG_ENTER_SECONDS = 0.12
DRAG_OFFSET_PIXELS = 8
DPI_PER_MONITOR_V2 = -4
REQUIRED_CAMERA = (
    native.CameraFlags.MATRIX | native.CameraFlags.VIEWPORT | native.CameraFlags.PHYSICAL_ORIGIN
)
CAMERA_KEYS = ("UP", "DOWN", "LEFT", "RIGHT")
CAMERA_PITCH_GOAL = 60.0
CAMERA_TILT_SECONDS = 0.35
CAMERA_TURN_SECONDS = 0.25
CAMERA_TIMEOUT = 1.5
CAMERA_STILL_DEGREES = 0.2
CAMERA_MIN_CHANGE = 1.0
CAMERA_STILL_SAMPLES = 2
MAX_CAMERA_MOVES = 2
CAMERA_RESET_SECONDS = 15.0
Tile = tuple[int, int]


class CameraView(NamedTuple):
    """Copy the view angles before the next native sample overwrites the matrix."""

    scene: int
    observed_ns: int
    pitch: float
    yaw: float

    def difference(self, other):
        """Largest angle change in degrees, including turns across the yaw boundary."""
        return max(abs(self.pitch - other.pitch), abs(math.remainder(self.yaw - other.yaw, 360)))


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


def distance(start: Tile, end: Tile):
    """Minimum number of eight-direction steps on an open map."""
    return max(abs(start[0] - end[0]), abs(start[1] - end[1]))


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


class ForegroundGame:
    """Pause on focus loss and stop on F12, stale state or session changes."""

    auto_camera = True
    camera_moves = 0
    camera_reset_at = 0.0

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
        self.send_input = bind(
            user, "SendInput", wintypes.UINT, [wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int]
        )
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
        now = time.monotonic()
        self.recover_at = now + RECOVERY_SECONDS
        self.local_retry = local_retry
        if now >= self.camera_reset_at:
            self.camera_moves = 0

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
        if name in CAMERA_KEYS:
            # Physical arrows need the extended flag even on layouts that report
            # just the base scan code shared with the number pad.
            chord = (KEYS[name],)
        else:
            _, translate = window_keyboard_layout(self.window)
            chord = resolve_layout_chord(name, translate)
        if any(
            self.pressed(key) < 0
            for key in (*USER_MODIFIERS, *MOUSE_BUTTONS, *(k.virtual_key for k in chord))
        ):
            raise BlockedError("Release held keys and mouse buttons")
        self.keyboard.tap(chord, seconds, self._check, wait)

    def _camera(self):
        reader = self.reader
        spatial = reader.spatial
        camera = spatial.camera
        if (
            camera.valid_mask & REQUIRED_CAMERA != REQUIRED_CAMERA
            or spatial.sample_sequence != reader.info.sequence
            or camera.scene_epoch != reader.combat.scene_epoch
            or not camera.scene_epoch
            or camera.plane != reader.position.plane
            or (camera.pid, camera.process_creation_time) != self.identity
            or not 0 <= reader.monotonic_ns() - camera.observed_ns <= MAX_AGE_NS
            or min(camera.physical_viewport_size) <= 0
        ):
            return None
        return camera

    def _view(self):
        camera = self._camera()
        if camera is None or self.reader.fishing_full_message is not False:
            return None
        # The clip-W row points forward. The horizontal screen axis gives yaw
        # even when looking straight down, where forward has almost no X/Z.
        matrix = camera.world_to_clip
        if not all(map(math.isfinite, matrix)) or not math.hypot(matrix[0], matrix[8]):
            return None
        horizontal = math.hypot(matrix[3], matrix[11])
        if not horizontal and not matrix[7]:
            return None
        pitch = math.degrees(math.atan2(-matrix[7], horizontal))
        yaw = math.degrees(math.atan2(matrix[8], matrix[0]))
        return CameraView(camera.scene_epoch, camera.observed_ns, pitch, yaw)

    def adjust_camera(self, still_needed):
        """After a missed hover, try one arrow and verify a new stable view before retrying."""
        if not self.auto_camera or self.camera_moves >= MAX_CAMERA_MOVES:
            return False
        before = self._view()
        if before is None:
            return False
        origin = as_tile(self.reader.position)

        def next_view(previous):
            self.pause(POLL)
            tile = self.refresh()
            self._free()
            view = self._view()
            if (
                tile == origin
                and view is not None
                and view.scene == before.scene
                and view.observed_ns > previous.observed_ns
            ):
                return view
            return None

        start = next_view(before)
        if (
            start is None
            or start.difference(before) > CAMERA_STILL_DEGREES
            or any(self.pressed(KEYS[key].virtual_key) < 0 for key in CAMERA_KEYS)
            or not still_needed()
        ):
            return False
        if start.pitch < CAMERA_PITCH_GOAL and not self.camera_moves:
            key, seconds = "UP", CAMERA_TILT_SECONDS
        else:
            key, seconds = "RIGHT", CAMERA_TURN_SECONDS
        self.camera_moves += 1
        self.camera_reset_at = time.monotonic() + CAMERA_RESET_SECONDS
        self._press(key, seconds, self.pause)
        end = time.monotonic() + CAMERA_TIMEOUT
        previous = start
        steady = 0
        while time.monotonic() < end:
            view = next_view(previous)
            if view is None:
                return False
            steady = steady + 1 if view.difference(previous) <= CAMERA_STILL_DEGREES else 0
            if steady >= CAMERA_STILL_SAMPLES and view.difference(start) >= CAMERA_MIN_CHANGE:
                print(
                    f"Camera {key}: pitch {start.pitch:.0f} -> {view.pitch:.0f}, "
                    f"yaw {start.yaw:.0f} -> {view.yaw:.0f}",
                    flush=True,
                )
                return bool(still_needed())
            previous = view
        if steady < CAMERA_STILL_SAMPLES:
            raise BlockedError("Camera still moving after adjustment")
        return False

    def _project(self, tile, height, index=None):
        camera = self._camera()
        if camera is None:
            return None
        reader = self.reader
        point = native.ScreenPoint()
        if index is None:
            result = reader.library.rs3_project_tile(
                camera, native.Position(1, *tile, camera.plane), height, point, ctypes.sizeof(point)
            )
        else:
            result = reader.library.rs3_project_actor(
                camera, reader.npc_spatial[index], height, point, ctypes.sizeof(point)
            )
        reader.check_result(result)
        if not point.valid:
            return None
        return point.x, point.y

    def _hover_npc(self, index, height):
        point = self._project(None, height, index)
        if point is not None and self._hover(point) == NPC_PRIMARY:
            return point
        return None

    def _click_npc(self, point, index, height, instance):
        """Reproject after the skill has confirmed the hovered NPC is still eligible."""
        new = self._project(None, height, index)
        if new is None or math.dist(point, new) > MAX_DRIFT_PIXELS:
            return False
        self._click(point, instance)
        return True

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
        self._require_cursor(point)
        pointer = self.reader.pointer_walk
        if (
            not pointer.valid
            or pointer.menu_cycle == previous
            or self.reader.combat.scene_epoch != scene
        ):
            return None
        return pointer.action

    def _require_cursor(self, point):
        cursor = wintypes.POINT()
        if not self.cursor(ctypes.byref(cursor)) or (cursor.x, cursor.y) != point:
            raise PointerMovedError("Pointer moved during targeting")

    def _left_button(self, flag):
        event = Input(INPUT_MOUSE, InputData(mouse=MouseInput(flags=flag)))
        if self.send_input(1, ctypes.byref(event), ctypes.sizeof(event)) != 1:
            raise OSError("Mouse button event rejected")

    def _drag(self, source, destination, validate):
        """Start inside a verified item and release only after checking the destination again."""
        self._check()
        self._require_cursor(source)
        if any(self.pressed(key) < 0 for key in (*MOUSE_BUTTONS, *USER_MODIFIERS)):
            raise BlockedError("Release held keys and mouse buttons")
        try:
            self._left_button(LEFT_DOWN)
            self.pause(DRAG_START_SECONDS)
            previous = source
            # Start the drag within the source cell. Jump directly to the target
            # so a stop never deliberately releases over the game world en route.
            for point in ((source[0] + DRAG_OFFSET_PIXELS, source[1]), destination):
                self._check()
                self._require_cursor(previous)
                if not self.move(*point):
                    raise ctypes.WinError()
                previous = point
                self.pause(DRAG_ENTER_SECONDS)
            validate()
            self._check()
            self._require_cursor(destination)
        except Exception:
            if self._focused():
                self.move(*source)
            raise
        finally:
            self._left_button(LEFT_UP)

    def _click(self, point, instance=0):
        self._check()
        result = self.click(self.reader.snapshot, instance, DEFAULT_CLICK, *point)
        if result != native.Result.OK:
            # The DLL checks foreground ownership again just before sending input.
            self._check()
            if result == native.Result.TARGET:
                raise BlockedError("Projected target no longer available")
            self.reader.check_result(result)
