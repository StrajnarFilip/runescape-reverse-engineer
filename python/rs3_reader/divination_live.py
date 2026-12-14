"""Divination travel, banking, harvesting and conversion."""

from __future__ import annotations

import time
from typing import NamedTuple

from . import native
from .gathering import (
    POLL,
    BlockedError,
    as_tile,
    backpack_counts,
    bank_open,
    distance,
    local_npcs,
)
from .gathering_home import find_button, preset_four
from .gathering_travel import BUTTON, TravelGame

CHEST, RIFT = 3, 2
BANK_HEIGHT = 741
CHEST_TILE = (2886, 3535)
BANK_LANDING = (2899, 3544)
BANK_RADIUS = 4
PRESET_KEY_TIMEOUT = 3.0
RIFT_INTERACTION_RADIUS = 5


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


class Game(TravelGame):
    """Divination travel, banking, harvesting and conversion."""

    def refresh(self):
        """Also require the Divination skill read and retry missing unlocks."""
        tile = super().refresh(need_unlocks=True)
        if not self.reader.divination_level:
            raise RuntimeError("Divination base level unavailable")
        return tile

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
