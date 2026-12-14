"""Classify the selected client's established game connection, independently of account type."""

from __future__ import annotations

import ctypes
import re
import socket
import struct
from dataclasses import dataclass

from .rotation_keys import bind, windows_library

# December 14 client world list. Only positive members entries permit P2P destinations.
# New, ambiguous and unrecognised worlds keep the F2P limit.
# fmt: off
MEMBERS = frozenset({
    1, 2, 4, 5, 6, 9, 10, 12, 14, 15, 16, 18, 21, 22, 23, 24, 25, 26, 27, 28, 30, 31, 32, 35,
    36, 37, 39, 40, 42, 44, 45, 46, 48, 49, 50, 51, 52, 53, 54, 56, 58, 59, 60, 62, 63, 64, 65,
    66, 67, 68, 69, 70, 71, 72, 73, 74, 76, 77, 78, 79, 82, 83, 84, 85, 86, 87, 88, 89, 91, 92,
    96, 97, 98, 99, 100, 103, 104, 105, 106, 114, 115, 116, 117, 119, 123, 124, 134, 137, 138,
    139, 140, 176, 177, 178, 179, 252, 257, 258, 259,
})
FREE = frozenset({
    3, 7, 8, 11, 17, 19, 20, 29, 33, 34, 38, 41, 43, 57, 61, 80, 81, 108, 120, 135, 136, 141,
    180, 181, 210, 215, 225, 236, 239, 245, 249, 250, 255, 256,
})
# fmt: on
TCP_TABLE_OWNER_PID_CONNECTIONS = 4
ESTABLISHED = 5
INSUFFICIENT_BUFFER = 122
TCP_ROW = struct.Struct("<III4sII")
COUNT = struct.Struct("<I")
WORLD_HOST = re.compile(r"world([1-9]\d{0,2})[a-z]?\.runescape\.com")


def connections(pid):
    """Return only established IPv4 peers and local ports belonging to this game PID."""
    table = bind(
        windows_library("iphlpapi"),
        "GetExtendedTcpTable",
        ctypes.c_uint32,
        [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_int,
            ctypes.c_uint32,
            ctypes.c_int,
            ctypes.c_uint32,
        ],
    )
    size = ctypes.c_uint32()
    data = None
    for _ in range(3):
        result = table(
            data, ctypes.byref(size), False, socket.AF_INET, TCP_TABLE_OWNER_PID_CONNECTIONS, 0
        )
        if result == INSUFFICIENT_BUFFER:
            data = ctypes.create_string_buffer(size.value)
            continue
        if result:
            raise ctypes.WinError(result)
        count = COUNT.unpack_from(data)[0]
        rows = TCP_ROW.iter_unpack(data[COUNT.size : COUNT.size + count * TCP_ROW.size])
        return frozenset(
            (socket.inet_ntoa(ip), port)
            for state, _, port, ip, _, owner in rows
            if owner == pid and state == ESTABLISHED
        )
    raise OSError("Unstable connection table")


def world_number(ip):
    """Require the world hostname to resolve back to the same address."""
    hostname = socket.gethostbyaddr(ip)[0].lower().rstrip(".")
    match = WORLD_HOST.fullmatch(hostname)
    if match and ip in socket.gethostbyname_ex(hostname)[2]:
        return int(match[1])
    return None


@dataclass(frozen=True)
class World:
    """Track the confirmed game socket independently of other client connections."""

    number: int | None = None
    peers: frozenset = frozenset()

    @property
    def members(self):
        return self.number in MEMBERS

    @property
    def label(self):
        if self.number in FREE or self.members:
            return f"W{self.number}  ·  {'P2P' if self.members else 'F2P'}"
        return "World ?  ·  F2P only"

    def check(self, pid):
        """Stop on a world hop before issuing any further input."""
        if self.peers and not self.peers.issubset(connections(pid)):
            raise RuntimeError("Game connection changed. Refresh the world before restarting.")


def detect_world(pid):
    """Fail closed on DNS or connection errors without assuming account membership."""
    try:
        worlds = {}
        unresolved = False
        for peer in connections(pid):
            try:
                number = world_number(peer[0])
            except OSError:
                unresolved = True
                continue
            if number is not None:
                worlds[peer] = number
        numbers = set(worlds.values())
        if len(numbers) == 1:
            number = numbers.pop()
            if unresolved and number in MEMBERS:
                return World()
            world = World(number, frozenset(worlds))
            if world.peers.issubset(connections(pid)):
                return world
    except OSError:
        pass
    return World()
