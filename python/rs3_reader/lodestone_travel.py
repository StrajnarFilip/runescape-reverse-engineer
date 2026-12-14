"""Foreground lodestone travel and activation, shared by the picker and CLI."""

from __future__ import annotations

import ctypes
import math
import time
from contextlib import ExitStack, closing
from ctypes import wintypes
from dataclasses import dataclass

from .gathering import (
    HOVER_DELAY,
    MAX_DRIFT_PIXELS,
    POLL,
    REQUIRED_POSE,
    BlockedError,
    NoProgressError,
    PointerMovedError,
    SessionLimitError,
    StopRequestedError,
    Tile,
    as_tile,
    bank_open,
    distance,
)
from .gathering_home import ButtonUnavailableError
from .gathering_path import RouteUnavailableError, SurfaceMap, route
from .gathering_travel import LANDING_RADIUS, LODESTONES, TravelGame
from .lodestones import BY_FLAG, STONES, Flag, eligible
from .rotation_keys import bind, windows_library

# The December Al Kharid menu reported Activate as action 2 on object 69829.
PRIMARY_OBJECT = 2
MENU_CANCEL = 1006
APPROACH_RADIUS = 4
LODESTONE_RADIUS = 6
AL_KHARID_NORTH_RADIUS = 3
HOVER_OFFSETS = (240, 450, 90, 660, 840)
ACTION_TIMEOUT = 12.0
ACTIVATION_CUTSCENE_SECONDS = 10.0
CAMERA_SETTLE_SECONDS = 2.0
LANDING_RELEASE_SECONDS = 7.0
TELEPORT_COST = 32
FOCUS_TIMEOUT = 8.0
LOCAL_RADIUS = 150
LOCAL_ACCESS = {
    Flag.KARAMJA,
    Flag.CANIFIS,
    Flag.LUNAR_ISLE,
    Flag.TIRANNWN,
    Flag.MENAPHOS,
    Flag.ASHDALE,
    Flag.CITY_OF_UM,
    Flag.PRIFDDINAS,
}
WESTERN = {
    Flag.CATHERBY,
    Flag.SEERS_VILLAGE,
    Flag.ARDOUGNE,
    Flag.EAGLES_PEAK,
    Flag.FREMENNIK,
    Flag.YANILLE,
    Flag.OO_GLOG,
}
WILDERNESS = Flag.WILDERNESS_CRATER
WALL_NORTH = 3523
WILDERNESS_X = range(3000, 3401)
WILDERNESS_Y = range(WALL_NORTH, 3971)
WALL_APPROACH = (3073, 3519)
TAVERLEY_GATE_EAST = (2945, 3439)
# The arch can hide the first west-side tiles once the player has opened the gate.
TAVERLEY_GATE_WEST = (2934, 3439)
GATE_OPEN_SECONDS = 2.4
FALADOR_WALL_EAST = 2936
TAVERLEY_REGION = Flag.TAVERLEY | Flag.BURTHORPE
SUMMIT_RADIUS = 45
EXIT_RADIUS = 12
MOUNTAIN_EXIT = (2826, 3480)


@dataclass(frozen=True)
class Target:
    """An expected cache placement and the only object IDs allowed at that placement."""

    anchor: Tile
    ids: tuple[int, ...]
    width: int = 3
    length: int = 3
    post_click_seconds: float = 0.0
    radius: int = APPROACH_RADIUS

    @property
    def center(self):
        x, y = self.anchor
        return x + self.width // 2, y + self.length // 2

    def matches(self, reader):
        """Check the closed-menu object, tile and local plane after hovering."""
        tile = reader.pointer_object_tile
        x, y = self.anchor
        return (
            tile.valid
            and tile.plane == reader.position.plane
            and 0 <= tile.x - x < self.width
            and 0 <= tile.y - y < self.length
            and reader.pointer_object_id in self.ids
        )


# The eastern path goes up to the summit. The southern summit cave leads to Catherby.
EAST_CAVE = Target((2850, 3502), (104423,), 2, 8)
SUMMIT_CAVE = Target((2825, 3496), (104423,), 2, 8)
WALL = Target((3072, 3521), (65084,), 3, 2)
TAVERLEY_GATE = Target((2943, 3439), (28690, 28691), 1, 2)


def options(position, plane, goal, active, members):
    """Rank the current tile and unlocked surface shortcuts by estimated walking time."""
    choices = [(distance(position, goal), None, position)] if plane == 0 else []
    for stone in STONES:
        if stone.key and active & stone.flag and (members or not stone.members):
            choices.append((distance(stone.landing, goal) + TELEPORT_COST, stone, stone.landing))
    return sorted(choices, key=lambda item: item[0])


def next_stone(pending, reader, members):
    """Replan after each stone. Visit local islands before leaving and the Wilderness last."""
    here, plane = as_tile(reader.position), reader.position.plane

    def cost(stone):
        choices = options(here, plane, stone.center, reader.lodestone_unlocks, members)
        steps = choices[0][0] if choices else math.inf
        if plane == stone.plane:
            steps = min(steps, distance(here, stone.center))
        # Spending a teleport first can strand an island or upper-floor destination.
        local = stone.flag in LOCAL_ACCESS and distance(here, stone.center) <= LOCAL_RADIUS
        return stone.flag == WILDERNESS, not local, steps

    return min(pending, key=cost)


class UnlockGame(TravelGame):
    """Stop on user intervention, stale observations or a changed game connection."""

    def __init__(self, reader, world, deadline, stop, report):
        super().__init__(reader, None, deadline)
        self.world = world
        self.stop = stop
        self.report = report
        self.maps = {}
        self.resources = ExitStack()
        self.mountain_failed = False

    def wait_for_focus(self):
        """Request the unique visible game window once. Never reclaim lost focus."""
        self._check_stop()
        if not self._focused():
            user = windows_library("user32")
            visible = bind(user, "IsWindowVisible", wintypes.BOOL, [wintypes.HWND])
            focus = bind(user, "SetForegroundWindow", wintypes.BOOL, [wintypes.HWND])
            callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            windows = bind(user, "EnumWindows", wintypes.BOOL, [callback, wintypes.LPARAM])
            matches = []

            @callback
            def collect(window, _):
                owner = wintypes.DWORD()
                if visible(window) and self.owner(window, ctypes.byref(owner)):
                    if owner.value == self.identity[0]:
                        matches.append(window)
                return True

            if not windows(collect, 0) or len(matches) != 1:
                raise RuntimeError("Expected one visible RuneScape window")
            self.window = matches[0]
            focus(self.window)
        deadline = self.deadline
        self.deadline = min(deadline, time.monotonic() + FOCUS_TIMEOUT)
        try:
            super().wait_for_focus()
        except SessionLimitError as error:
            if time.monotonic() < deadline:
                raise RuntimeError("RuneScape did not gain foreground focus") from error
            raise
        finally:
            self.deadline = deadline

    def __exit__(self, *exc):
        try:
            self.resources.close()
        finally:
            super().__exit__(*exc)

    def _check_stop(self):
        if self.stop.is_set():
            raise StopRequestedError("Stopped")
        super()._check_stop()

    def _click(self, point, instance=0):
        self.world.check(self.identity[0])
        super()._click(point, instance)

    def _press(self, name, seconds, wait):
        self.world.check(self.identity[0])
        super()._press(name, seconds, wait)

    def _hover(self, point, *, interface=False):
        """A menu rebuild can briefly leave only Cancel under a stationary cursor."""
        action = super()._hover(point, interface=interface)
        if action != MENU_CANCEL:
            return action
        scene = self.reader.combat.scene_epoch
        cycle = self.reader.pointer_walk.menu_cycle
        self.pause(POLL)
        self.refresh()
        if not interface:
            self._free()
        self._require_cursor(point)
        pointer = self.reader.pointer_walk
        if (
            not pointer.valid
            or pointer.menu_cycle == cycle
            or self.reader.combat.scene_epoch != scene
        ):
            return None
        return pointer.action

    def refresh(self):
        """Keep unknown flags distinct from a stable, empty network."""
        tile = super().refresh(need_unlocks=True)
        if self.reader.lodestone_unlocks is None:
            raise RuntimeError("Lodestone state unavailable")
        return tile

    def _map(self, plane):
        if plane not in self.maps:
            self.maps[plane] = self.resources.enter_context(closing(SurfaceMap(plane)))
        return self.maps[plane]

    def _free(self):
        if bank_open(self.reader) is not False or self.reader.lodestone_open is not False:
            raise BlockedError("Close the bank and Lodestone Network")
        if self.surface is None or self.reader.position.plane != self.surface.plane:
            raise BlockedError("Player changed map plane")

    def teleport(self, key, landing):
        """Wait for the player to step off the stone before looking for walking targets."""
        super().teleport(key, landing)
        center = BY_FLAG[LODESTONES[key]].center
        deadline = time.monotonic() + LANDING_RELEASE_SECONDS
        while time.monotonic() < deadline:
            here = self.refresh()
            if self.reader.position.plane or distance(here, landing) > LANDING_RADIUS:
                raise BlockedError("Player left the expected landing area")
            if here != center and self._camera() is not None:
                return
            self.pause(POLL)
        raise BlockedError("Teleport landing did not settle")

    def walk(self, goal, radius):
        """Let the camera finish following the player before moving the cursor onto scenery."""
        arrival = super().walk(goal, radius)
        height = self.reader.spatial.player.fine_height
        previous = self._project(arrival, height)
        deadline = time.monotonic() + CAMERA_SETTLE_SECONDS
        while time.monotonic() < deadline:
            self.pause(HOVER_DELAY)
            current = self.refresh()
            self._free()
            point = self._project(arrival, height)
            if (
                previous is not None
                and point is not None
                and math.dist(previous, point) <= MAX_DRIFT_PIXELS
                and distance(current, goal) <= radius
            ):
                return current
            previous = point
        raise BlockedError("Camera or player still moving after arrival")

    def _approach(self, goal, radius, plane=0, *, via_flags=None):
        here = self.refresh()
        current_plane = self.reader.position.plane
        self.surface = self._map(plane)
        if plane:
            if current_plane != plane:
                raise RouteUnavailableError(f"Start in the destination area on plane {plane}")
            self.walk(goal, radius)
            return
        choices = options(
            here, current_plane, goal, self.reader.lodestone_unlocks, self.world.members
        )
        fallback = None
        for _, via, start in choices:
            if via and via_flags is not None and via.flag not in via_flags:
                continue
            self._check()
            try:
                path = route(self.surface, start, goal, radius)
            except RouteUnavailableError:
                continue
            # A* penalises gates but can still route through a closed one. Prefer a
            # clear approach from another unlocked stone before trying such a path.
            if any(edge in self.surface.walls for edge in zip([start, *path], path)):
                if fallback is None:
                    fallback = (via, start)
                continue
            break
        else:
            if fallback is None:
                raise RouteUnavailableError(f"No reachable surface path to {goal}")
            via, _ = fallback
        if via:
            self.teleport(via.key, via.landing)
        self.walk(goal, radius)

    def _try_target(self, target, needed):
        reader = self.reader
        here = self.refresh()
        self._free()
        if distance(here, target.center) > target.radius + 1:
            raise BlockedError("Too far from the object")
        player = reader.spatial.player
        if player.valid_mask & REQUIRED_POSE != REQUIRED_POSE:
            raise BlockedError("Player height unavailable")
        floor = player.fine_height
        x, y = target.center
        for tile in ((x, y), (x, y - 1), (x - 1, y), (x + 1, y), (x, y + 1)):
            for offset in HOVER_OFFSETS:
                point = self._project(tile, floor + offset)
                if point is None or self._hover(point) != PRIMARY_OBJECT:
                    continue
                if not needed():
                    return True
                if here != as_tile(reader.position) or not target.matches(reader):
                    continue
                latest = self._project(tile, floor + offset)
                if latest is not None and math.dist(point, latest) <= MAX_DRIFT_PIXELS:
                    self._click(point)
                    if target.post_click_seconds:
                        # The unlock flag can change before the cutscene releases control.
                        self.recover_at += target.post_click_seconds
                        self.pause(target.post_click_seconds)
                    return True
        return False

    def _interact(self, target, completed, label):
        def needed():
            return not completed()

        self.refresh()
        if completed():
            return
        if not self._try_target(target, needed):
            if not self.adjust_camera(needed) or not self._try_target(target, needed):
                raise BlockedError(f"No matching {label} hover")
        end = time.monotonic() + ACTION_TIMEOUT
        while time.monotonic() < end:
            self.pause(POLL)
            self.refresh()
            if completed():
                self.progress()
                return
        raise BlockedError(f"{label} not confirmed")

    def _mountain(self):
        """Verify both transitions and the summit route independently."""
        if self.mountain_failed:
            raise RouteUnavailableError("White Wolf Mountain crossing already failed")
        self.mountain_failed = True
        if (
            self.reader.position.plane != 1
            or distance(as_tile(self.reader.position), SUMMIT_CAVE.center) > SUMMIT_RADIUS
        ):
            self._approach(EAST_CAVE.center, APPROACH_RADIUS)
            self._interact(EAST_CAVE, lambda: self.reader.position.plane == 1, "summit entrance")
        self._approach(SUMMIT_CAVE.center, APPROACH_RADIUS, 1)
        self._interact(
            SUMMIT_CAVE,
            lambda: not self.reader.position.plane
            and distance(as_tile(self.reader.position), MOUNTAIN_EXIT) <= EXIT_RADIUS,
            "Catherby exit",
        )
        self.mountain_failed = False

    def _taverley_gate(self):
        """Cross the north gate without relying on the crumbling wall near southern Falador."""
        self._approach(TAVERLEY_GATE_EAST, 1, via_flags={Flag.FALADOR})
        # If another player already opened the gate, only a ground click is needed.
        if self._try_target(TAVERLEY_GATE, lambda: True):
            print("Opening the Taverley gate", flush=True)
            self.pause(GATE_OPEN_SECONDS)
        self.walk(TAVERLEY_GATE_WEST, 1)

    def _wilderness(self):
        here = self.refresh()
        beyond_wall = here[0] in WILDERNESS_X and here[1] in WILDERNESS_Y
        if self.reader.position.plane or not beyond_wall:
            self._approach(WALL_APPROACH, 1)
            self._interact(
                WALL, lambda: self.reader.position.y >= WALL_NORTH, "Wilderness crossing"
            )
        # Never route back through a southern shortcut after crossing the wall.
        self.surface = self._map(0)
        self.walk(BY_FLAG[WILDERNESS].center, LODESTONE_RADIUS)

    def activate(self, stone):
        """Approach an inactive placement and demand a live activation flag after the click."""
        self.refresh()
        if stone.members and not self.world.members:
            raise BlockedError("Members world required")
        if self.reader.lodestone_unlocks & stone.flag:
            return
        if stone.inactive_id is None:
            raise BlockedError(stone.note)
        if not self.reader.lodestone_known & stone.flag:
            raise BlockedError("Activation state unknown")
        if bank_open(self.reader):
            raise BlockedError("Close the bank before starting")
        if self.reader.lodestone_open:
            self.close_network()
        if stone.flag == WILDERNESS:
            self._wilderness()
        elif (
            stone.flag & TAVERLEY_REGION
            and not self.reader.lodestone_unlocks & TAVERLEY_REGION
            and self.reader.lodestone_unlocks & Flag.FALADOR
            and self.reader.position.x >= FALADOR_WALL_EAST
        ):
            self._taverley_gate()
            self.walk(stone.center, LODESTONE_RADIUS)
        else:
            plane = stone.plane
            if plane == 1:
                ground = self._map(0)
                ground.height(stone.center)
                if stone.center in ground.bridges:
                    plane = 0
            via_flags = None
            if stone.flag in WESTERN:
                via_flags = WESTERN
            elif stone.flag in LOCAL_ACCESS:
                via_flags = set()
            try:
                self._approach(stone.center, LODESTONE_RADIUS, plane, via_flags=via_flags)
            except RouteUnavailableError as error:
                if stone.flag in LOCAL_ACCESS:
                    raise RouteUnavailableError(
                        stone.note or f"Start in {stone.name} after {stone.quest}"
                    ) from error
                if stone.flag not in WESTERN:
                    raise
                self._mountain()
                self._approach(stone.center, LODESTONE_RADIUS)
            # The route from Lumbridge can stop behind a shop roof north of Al Kharid.
            if (
                stone.flag == Flag.AL_KHARID
                and self.reader.position.y > stone.center[1] + AL_KHARID_NORTH_RADIUS
            ):
                self.walk(stone.center, AL_KHARID_NORTH_RADIUS)

        def active():
            if not self.reader.lodestone_known & stone.flag:
                raise BlockedError("Lost activation state")
            return bool(self.reader.lodestone_unlocks & stone.flag)

        target = Target(
            stone.anchor,
            (stone.object_id, stone.inactive_id),
            post_click_seconds=ACTIVATION_CUTSCENE_SECONDS,
            radius=LODESTONE_RADIUS,
        )
        self._interact(target, active, "Activate")

    def unlock(self, selected):
        """Attempt each eligible target once. Keep individual failures visible and resumable."""
        failed = {}
        attempted = set()
        while True:
            self.progress()
            self.refresh()
            pending = eligible(
                selected - attempted, self.world.members, self.reader.lodestone_unlocks
            )
            if not pending:
                return failed
            stone = next_stone(pending, self.reader, self.world.members)
            attempted.add(stone)
            self.report(stone, "Travelling")
            try:
                self.activate(stone)
                if not self.reader.lodestone_unlocks & stone.flag:
                    raise BlockedError("Activation not confirmed")
            except PointerMovedError:
                raise
            except (
                BlockedError,
                RouteUnavailableError,
                NoProgressError,
                ButtonUnavailableError,
            ) as error:
                failed[stone] = str(error)
                self.report(stone, str(error))
            else:
                self.report(stone, "Unlocked")
