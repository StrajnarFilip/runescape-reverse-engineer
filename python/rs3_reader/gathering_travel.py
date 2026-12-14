"""Lodestone and surface navigation shared by Fishing and Divination."""

from __future__ import annotations

import time

from . import native
from .gathering import (
    POLL,
    WALK,
    BlockedError,
    ForegroundGame,
    as_tile,
    bank_open,
    distance,
)
from .gathering_home import find_button
from .gathering_path import route

BUTTON = 57
MAX_LOOKAHEAD = 24
MAX_REPLANS = 5
ARRIVAL_TOLERANCE = 1
LANDING_RADIUS = 3
LODESTONES = {
    "A": native.Lodestone.AL_KHARID,
    "B": native.Lodestone.BURTHORPE,
    "C": native.Lodestone.CATHERBY,
    "D": native.Lodestone.DRAYNOR,
    "E": native.Lodestone.EDGEVILLE,
    "F": native.Lodestone.FALADOR,
    "L": native.Lodestone.LUMBRIDGE,
    "P": native.Lodestone.PORT_SARIM,
    "S": native.Lodestone.SEERS_VILLAGE,
    "T": native.Lodestone.TAVERLEY,
    "V": native.Lodestone.VARROCK,
    "Y": native.Lodestone.YANILLE,
    "Alt+A": native.Lodestone.ARDOUGNE,
    "Alt+C": native.Lodestone.CANIFIS,
    "Alt+E": native.Lodestone.EAGLES_PEAK,
    "Alt+F": native.Lodestone.FREMENNIK,
    "K": native.Lodestone.KARAMJA,
    "O": native.Lodestone.OO_GLOG,
}


def require_lodestone(reader, key):
    """Reject an unverified destination before opening the network or sending a shortcut."""
    if reader.lodestone_unlocks is None:
        raise RuntimeError("Lodestone activations unavailable")
    if not reader.lodestone_unlocks & LODESTONES[key]:
        raise RuntimeError(f"Lodestone {key} is locked")


def teleport_is_closer(position, goal, landing, plane):
    """Compare eight-way distances to the goal, preferring walking on ties."""
    return bool(plane or distance(position, goal) > distance(landing, goal))


class TravelGame(ForegroundGame):
    """Verify network shortcuts, walkable ground and observed arrival tiles."""

    surface = None

    def __init__(self, reader, surface, deadline):
        super().__init__(reader, deadline)
        self.surface = surface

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
        """Dismiss a verified open map before resuming on foot."""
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
                and ground.plane == self.reader.position.plane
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
