"""Locate the minimap Home button using its H strokes, violet face and blue rim."""

from __future__ import annotations

import ctypes
import re
import struct
from ctypes import wintypes

from .rotation_keys import bind, windows_library

# The crossbar is a continuous run of light pixels. The alpha byte is unused by GDI.
CROSSBAR = re.compile(rb"(?:[\xc8-\xff][\xbf-\xff][\xb4-\xff].){6,40}", re.DOTALL)
SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0
BITMAP_HEADER_BYTES = 40
PIXEL_BYTES = 4


class ButtonUnavailableError(RuntimeError):
    """The visible controls cannot be located unambiguously."""


def home_button(pixels, width, height):
    """Return one unambiguous client-relative centre from a top-down BGRX image."""
    if len(pixels) != width * height * PIXEL_BYTES:
        raise ValueError("Invalid client image size")

    def color(x, y):
        index = (round(y) * width + round(x)) * PIXEL_BYTES
        return pixels[index : index + 3]

    def violet(x, y):
        blue, green, red = color(x, y)
        return 55 <= blue <= 190 and blue > red + 18 and blue > green + 25 and red < 145

    def light(x, y):
        blue, green, red = color(x, y)
        return blue >= 170 and green >= 155 and red >= 135

    def rim(x, y):
        blue, green, red = color(x, y)
        return blue > 155 and green > 118 and blue > red + 24 and blue > green + 5

    # GDI may return 0xff filler. Zero it so a bright run cannot start mid-pixel.
    matches = []
    aligned = bytearray(pixels)
    aligned[3::PIXEL_BYTES] = bytes(width * height)
    for match in CROSSBAR.finditer(aligned):
        length = (match.end() - match.start()) // PIXEL_BYTES
        y, left = divmod(match.start() // PIXEL_BYTES, width)
        x = left + length // 2
        if min(x, width - x, y, height - y) < 2 * length:
            continue
        if not all(violet(x, y + sign * length * 0.36) for sign in (-1, 1)):
            continue
        # Both uprights must extend above and below the crossbar.
        if not all(
            any(light(edge + dx, y + dy * length * 0.36) for dx in (-1, 0, 1))
            for edge in (left, left + length - 1)
            for dy in (-1, 1)
        ):
            continue
        if not all(violet(x + sign * length * 0.72, y) for sign in (-1, 1)):
            continue
        if not all(
            any(
                rim(x + dx * radius, y + dy * radius)
                for radius in range(length, round(1.85 * length))
            )
            for dx, dy in ((0, -1), (1, 0), (-1, 0))
        ):
            continue
        matches.append((x, y))
    if not matches:
        return None
    x, y = matches[0]
    if any(abs(cx - x) > 3 or abs(cy - y) > 5 for cx, cy in matches):
        return None
    return matches[len(matches) // 2]


PRESET_BORDER = re.compile(rb"(?:[\x32-\x64][\x50-\x87][\x60-\x98]\0){12,80}")


def preset_four(pixels, width, height):
    """Locate preset 4 on a full grid or a grid with disabled lower presets."""
    aligned = bytearray(pixels)
    aligned[3::PIXEL_BYTES] = bytes(width * height)
    rows = {}
    for match in PRESET_BORDER.finditer(aligned):
        middle = (match.start() + match.end()) // (2 * PIXEL_BYTES)
        y, x = divmod(middle, width)
        rows.setdefault(y, []).append(x)
    found = set()
    for y, centers in rows.items():
        for index in range(len(centers) - 4):
            row = centers[index : index + 5]
            pitch = (row[-1] - row[0]) / 4
            if not 19 <= pitch <= 95 or any(
                abs(x - row[0] - column * pitch) > 2 for column, x in enumerate(row)
            ):
                continue
            sixth = round(row[0] + 5 * pitch)
            radius = round(pitch / 6)
            cy = y + round(0.44 * pitch)
            if row[0] < radius or sixth + radius >= width:
                continue
            for gap in range(round(0.94 * pitch), round(1.12 * pitch) + 1):
                second = rows.get(y + gap, [])
                if cy + gap + radius >= height or not second:
                    continue
                borders = [any(abs(x - other) <= 2 for other in second) for x in (*row, sixth)]
                if not all(borders[i] for i in (0, 1, 4, 5)):
                    continue
                # Locked 8/9 and the familiar icon can have dark borders. Require
                # the gold play and settings icons to anchor this alternate layout.
                controls = all(
                    _gold_control(aligned, width, x, cy + gap, radius) for x in (row[4], sixth)
                )
                full = all(borders) and any(abs(x - sixth) <= 2 for x in centers)
                if not controls and not full:
                    continue
                if all(
                    any(
                        min(aligned[pos : pos + 3]) >= 155
                        for offset_y in range(-radius, radius + 1)
                        for offset_x in range(-radius, radius + 1)
                        for pos in [((ty + offset_y) * width + x + offset_x) * PIXEL_BYTES]
                    )
                    for ty, keys in ((cy, row), (cy + gap, row[:2] if controls else row[:4]))
                    for x in keys
                ):
                    found.add((row[3], cy))
    if not found:
        return None
    x, y = min(found)
    return (x, y) if all(abs(a - x) <= 2 and abs(b - y) <= 2 for a, b in found) else None


def _gold_control(pixels, width, x, y, radius):
    """Require a substantial gold area within the button interior."""
    count = 0
    for row in range(y - radius, y + radius + 1):
        for column in range(x - radius, x + radius + 1):
            start = (row * width + column) * PIXEL_BYTES
            blue, green, red = pixels[start : start + 3]
            if red > 150 and green > 100 and red > blue + 45:
                count += 1
    return count >= radius * radius


def capture_client(window):
    """Return transient BGRX pixels, dimensions and physical origin of the game client."""
    user = windows_library("user32")
    gdi = windows_library("gdi32")
    handle, integer = wintypes.HANDLE, ctypes.c_int
    rect = wintypes.RECT()
    origin = wintypes.POINT()
    get_rect = bind(user, "GetClientRect", integer, [handle, ctypes.POINTER(wintypes.RECT)])
    to_screen = bind(user, "ClientToScreen", integer, [handle, ctypes.POINTER(wintypes.POINT)])
    get_dc = bind(user, "GetDC", handle, [handle])
    release = bind(user, "ReleaseDC", integer, [handle, handle])
    create = bind(gdi, "CreateCompatibleDC", handle, [handle])
    bitmap = bind(gdi, "CreateCompatibleBitmap", handle, [handle, integer, integer])
    select = bind(gdi, "SelectObject", handle, [handle, handle])
    blit = bind(
        gdi, "BitBlt", integer, [handle, *([integer] * 4), handle, integer, integer, wintypes.DWORD]
    )
    bits = bind(
        gdi, "GetDIBits", integer, [handle, handle, integer, integer, handle, handle, integer]
    )
    delete = bind(gdi, "DeleteObject", integer, [handle])
    close = bind(gdi, "DeleteDC", integer, [handle])
    if not get_rect(window, ctypes.byref(rect)) or not to_screen(window, ctypes.byref(origin)):
        raise ctypes.WinError()
    width, height = rect.right, rect.bottom
    if not 0 < width * height <= 40_000_000:
        raise RuntimeError("Unavailable or oversized client")
    source = get_dc(window)
    target = image = None
    try:
        if not source:
            raise ctypes.WinError()
        target, image = create(source), bitmap(source, width, height)
        if not target or not image:
            raise ctypes.WinError()
        previous = select(target, image)
        if not previous:
            raise ctypes.WinError()
        try:
            if not blit(target, 0, 0, width, height, source, 0, 0, SRCCOPY):
                raise ctypes.WinError()
        finally:
            select(target, previous)
        header = ctypes.create_string_buffer(BITMAP_HEADER_BYTES)
        struct.pack_into("<IiiHH", header, 0, BITMAP_HEADER_BYTES, width, -height, 1, 32)
        pixels = ctypes.create_string_buffer(width * height * PIXEL_BYTES)
        if bits(target, image, 0, height, pixels, header, DIB_RGB_COLORS) != height:
            raise ctypes.WinError()
    finally:
        if image:
            delete(image)
        if target:
            close(target)
        if source:
            release(window, source)
    return pixels.raw, width, height, (origin.x, origin.y)


def find_button(window, locate=home_button):
    """Locate a unique control on the current client and return its desktop coordinates."""
    pixels, width, height, (left, top) = capture_client(window)
    point = locate(pixels, width, height)
    if point is None:
        raise ButtonUnavailableError(
            f"Cannot uniquely locate {locate.__name__}. Keep it unobscured."
        )
    return left + point[0], top + point[1]
