"""Windows mouse observation restricted to the foreground client area of one window."""

from __future__ import annotations

import ctypes
import os
import queue
import threading
import time
from ctypes import wintypes as win
from pathlib import Path
from typing import NamedTuple

from ..rotation_keys import bind, windows_library
from .clicks import Event
from .windows import DPI_PER_MONITOR_V2, MOUSE_BUTTONS

CLIENT_EXE = "rs2client.exe"
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MAX_IMAGE_PATH = 32768
WH_MOUSE_LL = 14
GA_ROOT = 2
INJECTED = 0x01 | 0x02
WM_TIMER, WM_HOTKEY = 0x0113, 0x0312
MOD_CTRL_SHIFT_NOREPEAT = 0x4006
PAUSE, STOP = 1, 2
SHORTCUTS = {PAUSE: 0x77, STOP: 0x78}  # F8 and F9
CHECK_MS = 50
MAX_PENDING = 32768
MESSAGES = {
    0x0200: ("move", ""),
    0x0201: ("down", "left"),
    0x0202: ("up", "left"),
    0x0204: ("down", "right"),
    0x0205: ("up", "right"),
    0x0207: ("down", "middle"),
    0x0208: ("up", "middle"),
    0x020A: ("wheel", ""),
    0x020B: ("down", "extra"),
    0x020C: ("up", "extra"),
    0x020E: ("horizontal_wheel", ""),
}


class Target(NamedTuple):
    """Pin one top-level window and owning process for the session."""

    window: int
    pid: int
    application: str


class _Mouse(ctypes.Structure):
    _fields_ = [
        ("point", win.POINT),
        ("data", win.DWORD),
        ("flags", win.DWORD),
        ("timestamp", win.DWORD),
        ("extra", ctypes.c_size_t),
    ]


class Desktop:
    """Identify a foreground executable without reading titles or process memory."""

    def __init__(self):
        user = self.user = windows_library("user32")
        kernel = windows_library("kernel32")
        self.dpi = bind(user, "SetThreadDpiAwarenessContext", ctypes.c_void_p, [ctypes.c_void_p])
        self.foreground = bind(user, "GetForegroundWindow", win.HWND, [])
        self.owner = bind(
            user, "GetWindowThreadProcessId", win.DWORD, [win.HWND, ctypes.POINTER(win.DWORD)]
        )
        self.open = bind(kernel, "OpenProcess", win.HANDLE, [win.DWORD, win.BOOL, win.DWORD])
        self.image = bind(
            kernel,
            "QueryFullProcessImageNameW",
            win.BOOL,
            [win.HANDLE, win.DWORD, win.LPWSTR, ctypes.POINTER(win.DWORD)],
        )
        self.close = bind(kernel, "CloseHandle", win.BOOL, [win.HANDLE])
        self.window_at = bind(user, "WindowFromPoint", win.HWND, [win.POINT])
        self.ancestor = bind(user, "GetAncestor", win.HWND, [win.HWND, win.UINT])
        self.rect = bind(user, "GetClientRect", win.BOOL, [win.HWND, ctypes.POINTER(win.RECT)])
        self.origin = bind(user, "ClientToScreen", win.BOOL, [win.HWND, ctypes.POINTER(win.POINT)])
        self.cursor = bind(user, "GetCursorPos", win.BOOL, [ctypes.POINTER(win.POINT)])
        self.pressed = bind(user, "GetAsyncKeyState", ctypes.c_short, [ctypes.c_int])
        if not self.dpi(DPI_PER_MONITOR_V2):
            raise ctypes.WinError(ctypes.get_last_error())

    def pid(self, window):
        """Return zero when the window is gone."""
        pid = win.DWORD()
        if window:
            self.owner(window, ctypes.byref(pid))
        return pid.value

    def current(self):
        """Resolve the current window to an executable basename and process ID."""
        window = self.foreground()
        pid = self.pid(window)
        if not pid or pid == os.getpid():
            return None
        process = self.open(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not process:
            return None
        try:
            name = ctypes.create_unicode_buffer(MAX_IMAGE_PATH)
            size = win.DWORD(len(name))
            if self.image(process, 0, name, ctypes.byref(size)):
                return Target(window, pid, Path(name.value).name)
        finally:
            self.close(process)
        return None

    def bounds_at(self, target, point):
        """Reject background windows, title bars, overlays, and points outside the client."""
        window = target.window
        if self.foreground() != window or self.pid(window) != target.pid:
            return None
        child = self.window_at(point)
        if not child or self.ancestor(child, GA_ROOT) != window:
            return None
        rect, origin = win.RECT(), win.POINT()
        if not self.rect(window, ctypes.byref(rect)) or not self.origin(
            window, ctypes.byref(origin)
        ):
            return None
        if 0 <= point.x - origin.x < rect.right and 0 <= point.y - origin.y < rect.bottom:
            return origin.x, origin.y, rect.right, rect.bottom
        return None


class Capture(threading.Thread):
    """Pump mouse callbacks off the Tk thread. Never write files inside a hook."""

    def __init__(self, target, zero):
        super().__init__(name="Window mouse capture")
        self.target = target
        self.zero = zero
        self.pending = queue.Queue(maxsize=MAX_PENDING)
        self.stop_requested = threading.Event()
        self.toggle_requested = threading.Event()
        self.paused = False
        self.error = None
        self.status = "Starting"
        self.shortcuts = set()
        self.inside = False
        self.hook = None
        self.checked_window = None

    def _boundary(self):
        if self.inside:
            self.inside = False
            self.pending.put_nowait(None)

    def _sample(self, message, mouse, timestamp):
        if self.paused or self.stop_requested.is_set():
            return
        if mouse.flags & INJECTED or message not in MESSAGES:
            self._boundary()
            return
        point = mouse.point
        bounds = self.desktop.bounds_at(self.target, point)
        if not bounds:
            self._boundary()
            return
        if not self.inside and any(self.desktop.pressed(key) < 0 for key in MOUSE_BUTTONS):
            return  # A press may have begun in another window.
        event, button = MESSAGES[message]
        high = ctypes.c_short(mouse.data >> 16).value
        if button == "extra":
            button = f"x{high}"
        wheel = high if event in ("wheel", "horizontal_wheel") else 0
        sample = Event(timestamp, mouse.timestamp, event, button, point.x, point.y, wheel)
        self.pending.put_nowait((bounds, sample))
        self.inside = True

    def _callback(self, code, message, pointer):
        if code == 0:
            try:
                timestamp = time.perf_counter_ns() - self.zero
                self._sample(
                    message, ctypes.cast(pointer, ctypes.POINTER(_Mouse)).contents, timestamp
                )
            except Exception as error:
                self.error = str(error) or type(error).__name__
                self.stop_requested.set()
        return self.forward(None, code, message, pointer)

    def _poll(self):
        desktop = self.desktop
        if self.toggle_requested.is_set():
            self.toggle_requested.clear()
            self.paused = not self.paused
        if self.target and desktop.pid(self.target.window) != self.target.pid:
            self.status = "Target closed"
            self.stop_requested.set()
            return
        window = desktop.foreground()
        if not self.target and not self.paused and self.checked_window != window:
            self.checked_window = window
            current = desktop.current()
            if current and current.application.lower() == CLIENT_EXE:
                self.target = current
        focused = self.target and window == self.target.window
        if self.paused or not focused:
            self._boundary()
            if self.hook:
                if not self.unhook(self.hook):
                    raise ctypes.WinError(ctypes.get_last_error())
                self.hook = None
            self.status = "Paused" if self.paused else "Waiting for focus"
            return
        if not self.hook:
            self.hook = self.install(WH_MOUSE_LL, self.callback, self.module, 0)
            if not self.hook:
                raise ctypes.WinError(ctypes.get_last_error())
        point = win.POINT()
        if desktop.cursor(ctypes.byref(point)) and desktop.bounds_at(self.target, point):
            self.status = "Recording"
        else:
            self.status = "Outside window"
            self._boundary()

    def run(self):
        """Run until stopped or the pinned target exits. Surface errors to the UI."""
        try:
            self.desktop = Desktop()
            self._pump()
        except Exception as error:
            self.error = str(error) or type(error).__name__

    def _pump(self):
        user = self.desktop.user
        kernel = windows_library("kernel32")
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, win.WPARAM, win.LPARAM)
        self.callback = callback_type(self._callback)
        self.module = bind(kernel, "GetModuleHandleW", win.HMODULE, [win.LPCWSTR])(None)
        self.install = bind(
            user,
            "SetWindowsHookExW",
            win.HHOOK,
            [ctypes.c_int, callback_type, win.HINSTANCE, win.DWORD],
        )
        self.forward = bind(
            user,
            "CallNextHookEx",
            ctypes.c_ssize_t,
            [win.HHOOK, ctypes.c_int, win.WPARAM, win.LPARAM],
        )
        self.unhook = bind(user, "UnhookWindowsHookEx", win.BOOL, [win.HHOOK])
        register = bind(
            user, "RegisterHotKey", win.BOOL, [win.HWND, ctypes.c_int, win.UINT, win.UINT]
        )
        unregister = bind(user, "UnregisterHotKey", win.BOOL, [win.HWND, ctypes.c_int])
        get_message = bind(
            user,
            "GetMessageW",
            ctypes.c_int,
            [ctypes.POINTER(win.MSG), win.HWND, win.UINT, win.UINT],
        )
        set_timer = bind(
            user,
            "SetTimer",
            ctypes.c_size_t,
            [win.HWND, ctypes.c_size_t, win.UINT, ctypes.c_void_p],
        )
        kill_timer = bind(user, "KillTimer", win.BOOL, [win.HWND, ctypes.c_size_t])
        timer = set_timer(None, 0, CHECK_MS, None)
        if not timer:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            for action, key in SHORTCUTS.items():
                if register(None, action, MOD_CTRL_SHIFT_NOREPEAT, key):
                    self.shortcuts.add(action)
            msg = win.MSG()
            while not self.stop_requested.is_set():
                result = get_message(ctypes.byref(msg), None, 0, 0)
                if result <= 0:
                    raise OSError("Mouse capture message loop ended unexpectedly")
                if msg.message == WM_HOTKEY:
                    if msg.wParam == STOP:
                        self.stop_requested.set()
                        break
                    if msg.wParam == PAUSE:
                        self.toggle_requested.set()
                if msg.message in (WM_TIMER, WM_HOTKEY):
                    self._poll()
        finally:
            if self.hook:
                self.unhook(self.hook)
            for action in self.shortcuts:
                unregister(None, action)
            kill_timer(None, timer)
