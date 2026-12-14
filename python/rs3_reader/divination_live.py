"""Divination travel, banking, harvesting and conversion."""

from __future__ import annotations

import time
from typing import NamedTuple

from . import native
from .divination_home import find_button, preset_four
from .divination_path import route
from .gathering import (
    POLL,
    WALK,
    BlockedError,
    ForegroundGame,
    as_tile,
    backpack_counts,
    bank_open,
    distance,
    local_npcs,
)

CHEST, RIFT, BUTTON = 3, 2, 57
MAX_LOOKAHEAD = 24
MAX_REPLANS = 5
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


def candidates(reader, site):
    """Rank valid local targets, with every enriched source ahead of ordinary ones."""
    found = []
    for index, name, squared in local_npcs(reader, site.names):
        if distance(as_tile(reader.npc_spatial[index].tile), site.rift) > 16:
            continue
        priority = (not name.startswith("enriched "), name.endswith("spring"))
        found.append(HarvestTarget(priority, squared, reader.npcs[index].instance_id, index))
    return sorted(found)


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

    def _object(self, tiles, heights, action, *, retry_if=None):
        self.refresh()
        self._free()
        observed = set()
        if self._try_object(tiles, heights, action, observed):
            return
        if retry_if and self.adjust_camera(retry_if):
            if self._try_object(tiles, heights, action, observed):
                return
        raise BlockedError(f"No confirmed action {action} over {tiles[0]}, observed {observed}")

    def _try_object(self, tiles, heights, action, observed):
        seen = set()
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
                    return True
        return False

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

        def needs_rift():
            if distance(as_tile(self.reader.position), site.rift) > RIFT_INTERACTION_RADIUS:
                return False
            _, counts = backpack_counts(self.reader)
            return bool(counts[site.memory] or counts[site.enriched])

        x, y = site.rift
        tiles = [(x + dx, y + dy) for dx in range(2) for dy in range(2)]
        if distance(self.refresh(), site.rift) > RIFT_INTERACTION_RADIUS:
            self.walk(site.rift, 4)
        height = site.height or self.reader.spatial.player.fine_height
        self._object(tiles, [height, height + 80, height - 80], RIFT, retry_if=needs_rift)

    def harvest(self, site, *, enriched_only=False):
        """Return the clicked target. A mid-harvest upgrade must never click an ordinary NPC."""

        def targets():
            return [t for t in candidates(self.reader, site) if not enriched_only or t.enriched]

        def needs_harvest():
            used, _ = backpack_counts(self.reader)
            return used < native.BACKPACK_SLOT_COUNT and bool(targets())

        self.refresh()
        self._free()
        initial = targets()
        if not initial:
            return None
        clicked = self._try_harvest(site, initial)
        if clicked is None and self.adjust_camera(needs_harvest):
            return self._try_harvest(site, targets())
        return clicked

    def _try_harvest(self, site, targets):
        for target in targets:
            for offset in (380, 240, 520, 100):
                current = next(
                    (t for t in candidates(self.reader, site) if t.instance == target.instance),
                    None,
                )
                if current is None or (target.enriched and not current.enriched):
                    break
                index = current.index
                point = self._hover_npc(index, offset)
                if point is None:
                    continue
                if not any(
                    t.instance == current.instance
                    and t.index == index
                    and t.enriched == current.enriched
                    for t in candidates(self.reader, site)
                ):
                    break
                if self._click_npc(point, index, offset, target.instance):
                    print(
                        "Harvesting",
                        native.decode_text(self.reader.npcs[index].name),
                        as_tile(self.reader.npc_spatial[index].tile),
                        flush=True,
                    )
                    return current
        return None
