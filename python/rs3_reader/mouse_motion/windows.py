"""Explicit, move-only Windows SendInput playback of a sampled cursor trajectory."""

import ctypes
import time
from ctypes import wintypes
from threading import Lock

from ..rotation_keys import Input, InputData, MouseInput, bind, windows_library

DPI_PER_MONITOR_V2 = -4
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79
INPUT_MOUSE = 0
MOVE, VIRTUAL_DESKTOP, ABSOLUTE = 0x0001, 0x4000, 0x8000
ABSOLUTE_RANGE = 1 << 16
ESCAPE = 0x1B
MOUSE_BUTTONS = (0x01, 0x02, 0x04, 0x05, 0x06)
MONITOR_DEFAULT_TO_NULL = 0
MS_PER_SECOND = 1_000
DELIVERY_TIMEOUT_SECONDS = 0.05
_PLAYBACK = Lock()


class MovementCancelledError(RuntimeError):
    """A user action, cursor constraint or concurrent move interrupted playback."""


def _absolute(pixel, origin, extent):
    # Aim for the center of the pixel's bin in the 16-bit virtual desktop.
    return ((pixel - origin) * ABSOLUTE_RANGE + ABSOLUTE_RANGE // 2) // extent


class _Desktop:
    def __init__(self):
        user = windows_library("user32")
        self.dpi = bind(user, "SetThreadDpiAwarenessContext", ctypes.c_void_p, [ctypes.c_void_p])
        self.metrics = bind(user, "GetSystemMetrics", ctypes.c_int, [ctypes.c_int])
        self.monitor = bind(
            user, "MonitorFromPoint", wintypes.HMONITOR, [wintypes.POINT, wintypes.DWORD]
        )
        self.get_cursor = bind(
            user, "GetCursorPos", wintypes.BOOL, [ctypes.POINTER(wintypes.POINT)]
        )
        self.key = bind(user, "GetAsyncKeyState", ctypes.c_short, [ctypes.c_int])
        self.send = bind(
            user, "SendInput", wintypes.UINT, [wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int]
        )

    def position(self):
        """Read the current physical pixel in the active DPI context."""
        point = wintypes.POINT()
        if not self.get_cursor(ctypes.byref(point)):
            raise ctypes.WinError(ctypes.get_last_error())
        return point.x, point.y

    def check(self, expected):
        """Yield to manual input instead of pulling the pointer back."""
        if self.key(ESCAPE) < 0 or any(self.key(key) < 0 for key in MOUSE_BUTTONS):
            raise MovementCancelledError("Escape or a mouse button is down")
        if self.position() != expected:
            raise MovementCancelledError("Pointer moved independently")

    def emit(self, point, bounds):
        """Submit one absolute software move and confirm Windows applied it."""
        left, top, width, height = bounds
        mouse = MouseInput(
            _absolute(point[0], left, width),
            _absolute(point[1], top, height),
            0,
            MOVE | VIRTUAL_DESKTOP | ABSOLUTE,
            0,
            0,
        )
        event = Input(INPUT_MOUSE, InputData(mouse=mouse))
        if self.send(1, ctypes.byref(event), ctypes.sizeof(event)) != 1:
            raise OSError("Windows rejected the cursor move")
        deadline = time.perf_counter() + DELIVERY_TIMEOUT_SECONDS
        while self.position() != point:
            if time.perf_counter() >= deadline:
                raise MovementCancelledError("Pointer did not reach the requested pixel")
            time.sleep(0.001)

    def follow(self, model, target):
        """Check the target against real monitors and follow absolute deadlines."""
        left = self.metrics(SM_XVIRTUALSCREEN)
        top = self.metrics(SM_YVIRTUALSCREEN)
        width = self.metrics(SM_CXVIRTUALSCREEN)
        height = self.metrics(SM_CYVIRTUALSCREEN)
        if not (0 < width <= ABSOLUTE_RANGE and 0 < height <= ABSOLUTE_RANGE):
            raise OSError("Unsupported virtual desktop size")

        def clamp(x, y):
            return min(max(x, left), left + width - 1), min(max(y, top), top + height - 1)

        def visible(point):
            return self.monitor(wintypes.POINT(*point), MONITOR_DEFAULT_TO_NULL)

        if target != clamp(*target) or not visible(target):
            raise ValueError("Target pixel is outside the desktop monitors")
        previous = self.position()
        path = model.plan(previous, target)
        start = time.perf_counter()
        for sample in path[1:]:
            point = clamp(sample.x, sample.y)
            if not visible(point):
                continue  # An intermediate point may fall in a gap between monitors.
            remaining = start + sample.ms / MS_PER_SECOND - time.perf_counter()
            if remaining > 0:
                time.sleep(remaining)
            self.check(previous)
            if previous != point:
                self.emit(point, (left, top, width, height))
                previous = point
        if self.position() != target:
            raise MovementCancelledError("Target pixel was not reached")


def play(model, target):
    """Run one synchronous move and restore the caller's thread DPI context."""
    if not _PLAYBACK.acquire(blocking=False):
        raise MovementCancelledError("Another cursor movement is active")
    try:
        desktop = _Desktop()
        previous_dpi = desktop.dpi(DPI_PER_MONITOR_V2)
        if not previous_dpi:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            desktop.follow(model, target)
        finally:
            desktop.dpi(previous_dpi)
    finally:
        _PLAYBACK.release()
