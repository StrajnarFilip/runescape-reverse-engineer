"""Inspect a fishing route. Use --run for foreground travel, fishing and fish drops."""

from __future__ import annotations

import argparse
import math
import sqlite3
import time
from contextlib import closing, nullcontext
from dataclasses import dataclass
from functools import partial

from . import native
from .action_bar_keys import empty_main_slots, plain_item_binding
from .cache_definitions import Archive, ByteReader, DecodeError
from .fishing_bar import SetupUnavailableError, setup_drop_key
from .gathering import (
    BlockedError,
    FocusLostError,
    NoProgressError,
    PointerMovedError,
    SessionLimitError,
    StopRequestedError,
    Tile,
    as_tile,
    backpack_counts,
    bank_open,
    distance,
    local_npcs,
)
from .gathering_home import ButtonUnavailableError
from .gathering_path import RouteUnavailableError, SurfaceMap
from .gathering_travel import LODESTONES, TravelGame, teleport_is_closer

NPC_ARCHIVE = 18
NPC_GROUP_SHIFT = 7
SPOT_RADIUS = 12
AREA_RADIUS = 50
BANK_RADIUS = 1
RIVER_LEVEL = 25
WATER_OFFSETS = (0, 64, 128)
POLL_SECONDS = 0.12
TARGET_SETTLE_SECONDS = 2.4
BAIT_RETRY_SECONDS = 5.0
MAX_HOVER_ATTEMPTS = 3
MAX_HOLD_SECONDS = 3.0
DROP_SETTLE_SECONDS = 1.0
ESC_HOLD_SECONDS = 0.07
MESSAGE_CLOSE_SECONDS = 2.0
RECHECK_SECONDS = 2.0
RETURN_AFTER_STALLS = 2
FEATHER, FISHING_BAIT = 314, 313
SUPPLIES = {"lure": FEATHER, "net": None, "bait": FISHING_BAIT}


class NoSpotsError(BlockedError):
    """No eligible local spot is currently visible for the requested method."""


@dataclass(frozen=True)
class Fish:
    """A raw fish eligible for dropping. No preset, slot or shortcut is assumed."""

    item: int
    name: str
    method: str
    level: int


SHRIMPS = Fish(317, "shrimps", "net", 1)
ANCHOVIES = Fish(321, "anchovies", "net", 15)
SARDINE = Fish(327, "sardine", "bait", 5)
HERRING = Fish(345, "herring", "bait", 10)
TROUT = Fish(335, "trout", "lure", 20)
PIKE = Fish(349, "pike", "bait", RIVER_LEVEL)
SALMON = Fish(331, "salmon", "lure", 30)
COAST = (SHRIMPS, ANCHOVIES, SARDINE, HERRING)
RIVER = (TROUT, PIKE, SALMON)


@dataclass(frozen=True)
class FishingSite:
    """Keep the walking goal on dry land and the spot anchor in the water."""

    name: str
    water: Tile
    bank: Tile
    key: str
    landing: Tile

    def matches(self, spot):
        """Limit automatic fishing to the selected stretch of water."""
        return distance(spot.tile, self.water) <= SPOT_RADIUS


SWAMP = FishingSite("Lumbridge Swamp", (3240, 3146), (3239, 3146), "L", (3233, 3221))
VILLAGE = FishingSite("Barbarian Village", (3108, 3433), (3107, 3435), "E", (3067, 3505))


def fishing_site(level):
    """Use the shrimp shore until the base level unlocks river Bait."""
    if not level or level < 1:
        raise RuntimeError("Fishing base level unavailable")
    return VILLAGE if level >= RIVER_LEVEL else SWAMP


# The region classifies the water. It does not extend the player's click range.
FISHING_AREAS = (
    (VILLAGE.water, RIVER),
    ((3240, 3250), RIVER),  # Lumbridge river
    (SWAMP.water, COAST),
    ((3087, 3228), COAST),  # Draynor Village
)


def area_at(tile):
    """Resolve the spot's water type only inside one unambiguous training area."""
    matches = {fish for anchor, fish in FISHING_AREAS if math.dist(tile, anchor) <= AREA_RADIUS}
    return matches.pop() if len(matches) == 1 else None


@dataclass(frozen=True)
class Spot:
    """Copy identity and position since the reader reuses its buffers."""

    instance: int
    runtime: int
    config: int
    tile: Tile
    method: str
    index: int
    fish: tuple[Fish, ...]

    @property
    def minimum(self):
        """Level for the first fish obtainable with this option in this water."""
        return min(f.level for f in self.fish if f.method == self.method)

    def catches(self, level):
        """Return the fish unlocked at this spot with the ordinary supplies."""
        return tuple(f for f in self.fish if f.method == self.method and f.level <= (level or 0))

    @property
    def identity(self):
        """Track a fishing spot across snapshot reordering, but not relocation."""
        return self.instance, self.runtime, self.config, self.tile


# Only the fixed-width fields seen before the first action on simple spots.
NPC_HEADER_WIDTHS = {12: 1, 26: 2, 27: 2, 93: 0, 95: 2, 127: 2}
NPC_PRIMARY_OPTION = 30


def primary_method(archive, config):
    """Read only the first NPC option. Unknown layouts and secondary actions fail closed."""
    try:
        data = ByteReader(archive.read_file(config, NPC_GROUP_SHIFT))
        opcode = data.read_unsigned()
        while opcode in NPC_HEADER_WIDTHS:
            data.read_bytes(NPC_HEADER_WIDTHS[opcode])
            opcode = data.read_unsigned()
        if opcode == NPC_PRIMARY_OPTION:
            method = data.read_string().casefold()
            if method in SUPPLIES:
                return method
    except (DecodeError, KeyError):
        pass
    return None


def nearby(reader, archive):
    """Rank surface spots by eight-way tile steps, then straight-line tile distance."""
    if not reader.position.valid or reader.position.plane:
        return []
    origin = as_tile(reader.position)
    found = []
    for index, _, _ in local_npcs(reader, {"fishing spot"}):
        npc = reader.npcs[index]
        tile = as_tile(reader.npc_spatial[index].tile)
        steps = distance(origin, tile)
        if steps > SPOT_RADIUS or not npc.flags & native.NPCFlags.CONFIG:
            continue
        fish = area_at(tile)
        if fish is None:
            continue
        method = primary_method(archive, npc.config_id)
        if any(f.method == method for f in fish):
            spot = Spot(npc.instance_id, npc.runtime_id, npc.config_id, tile, method, index, fish)
            found.append(((steps, math.dist(origin, tile)), spot))
    return [spot for _, spot in sorted(found, key=lambda pair: pair[0])]


def supplied(method, counts):
    """Require the ordinary backpack supply for this method, if any."""
    item = SUPPLIES[method]
    return item is None or counts[item] > 0


def travel_plan(reader, site, spots, counts):
    """Choose one approach from a fresh snapshot, before any movement or input."""
    if site == VILLAGE and not any(supplied(method, counts) for method in ("bait", "lure")):
        raise RuntimeError("Missing supplies. Bring fishing bait or feathers for Barbarian Village")
    current = as_tile(reader.position)
    plane = reader.position.plane
    # Both approaches end on the west bank. An NPC across the river can also
    # be within click range, even when reaching it would require a bridge.
    if not plane and (site == SWAMP or current[0] <= site.water[0]):
        if distance(current, site.bank) <= BANK_RADIUS or (
            distance(current, site.bank) <= SPOT_RADIUS
            and any(
                site.matches(s) and s.catches(reader.fishing_level) and supplied(s.method, counts)
                for s in spots
            )
        ):
            return "stay"
    if teleport_is_closer(current, site.bank, site.landing, plane):
        if reader.lodestone_unlocks and reader.lodestone_unlocks & LODESTONES[site.key]:
            return "teleport"
        if plane:
            raise RuntimeError("No verified lodestone and walking requires surface plane 0")
    return "walk"


def fishing_plan(spots, counts, requested, level, site=None):
    """Prefer usable coastal Bait over Net while preserving distance within each choice."""
    if not level:
        raise RuntimeError("Fishing base level unavailable")
    matching = [
        spot
        for spot in spots
        if (site is None or site.matches(spot)) and requested in ("auto", spot.method)
    ]
    if not matching:
        label = "supported" if requested == "auto" else requested
        raise NoSpotsError(f"No {label} fishing spots within {SPOT_RADIUS} tiles")
    unlocked = [spot for spot in matching if spot.catches(level)]
    eligible = [spot for spot in unlocked if supplied(spot.method, counts)]
    if not eligible and site == SWAMP and requested == "auto":
        # A moving Net spot may leave only locked or unsupplied Bait in range.
        raise NoSpotsError("No usable coastal spot. Waiting for Net or eligible Bait")
    if not unlocked:
        required = min(spot.minimum for spot in matching)
        raise RuntimeError(f"Fishing level {level} is too low. Nearby spots require {required}+")
    if not eligible:
        raise RuntimeError("Missing supplies. Lure needs feathers and Bait needs fishing bait")
    if requested == "auto":
        # Stable sort retains the nearest-first order of river Bait and Lure.
        eligible.sort(key=lambda spot: spot.method == "net")
    return eligible, eligible[0].fish


def drop_binding(reader, fish):
    """Resolve the current bar each time. Reserve F12 for stopping."""
    try:
        binding = plain_item_binding(reader, fish.item)
    except ValueError as error:
        raise RuntimeError(f"Raw {fish.name}: {error}") from error
    if binding.key_label == "F12":
        raise RuntimeError(f"Raw {fish.name}: F12 is reserved for stopping")
    return binding


def describe_bar(reader, counts):
    """Report item presence separately from the rendered icon highlight."""
    print("Plain fish keys (availability inferred from backpack)")
    available = None
    for fish in COAST + RIVER:
        try:
            binding = drop_binding(reader, fish)
        except RuntimeError as error:
            choices = empty_main_slots(reader, fish.item)
            if choices:
                available = choices
            hint = "needs setup" if choices else str(error)
            print(f"  Raw {fish.name}: {counts[fish.item]}  {hint}")
            continue
        print(
            f"  Raw {fish.name}: {counts[fish.item]}  bar {binding.display_bar} "
            f"preset {binding.preset_bar} slot {binding.slot} -> {binding.key_label}"
        )
    if available:
        labels = ", ".join(choice.key_label for choice in available)
        print(f"Candidate main bar keys (visual check required before assignment): {labels}")


class FishingGame(TravelGame):
    """Travel between training banks and recheck each fishing interaction locally."""

    site = None
    auto_setup = True
    stalls = 0
    recast = False
    observed_spots = False
    waiting_for_ui = False
    escape_sent = False
    unconfirmed_drop = None

    def __init__(self, reader, deadline, archive, requested, keep, *, surface=None):
        super().__init__(reader, surface, deadline)
        self.archive = archive
        self.requested = requested
        self.keep = keep
        self.previous = None
        self.attempted_assignments = set()

    def reach_site(self):
        """Approach once per tier. A fresh local observation must still confirm a spot."""
        self.refresh(need_unlocks=True)
        site = fishing_site(self.reader.fishing_level)
        used, counts = backpack_counts(self.reader)
        approach = travel_plan(self.reader, site, nearby(self.reader, self.archive), counts)
        if self.recast and used < native.BACKPACK_SLOT_COUNT:
            if (
                self.stalls >= RETURN_AFTER_STALLS
                and self.reader.lodestone_unlocks
                and self.reader.lodestone_unlocks & LODESTONES[site.key]
            ):
                approach = "teleport"
            elif (
                approach == "stay"
                and distance(as_tile(self.reader.position), site.bank) > BANK_RADIUS
            ):
                approach = "walk"
        print(f"Fishing level {self.reader.fishing_level}: {site.name} ({approach})", flush=True)
        if approach != "stay":
            if used == native.BACKPACK_SLOT_COUNT:
                raise SetupUnavailableError("Backpack full before travel. Free a slot first")
            if self.reader.fishing_full_message is not False or bank_open(self.reader) is not False:
                raise SetupUnavailableError("Close the bank or dialog before travelling")
        if approach == "teleport":
            self.teleport(site.key, site.landing)
        elif self.reader.lodestone_open:
            self.close_network()
        if approach != "stay":
            self.walk(site.bank, BANK_RADIUS)
            if distance(self.refresh(), site.bank) > BANK_RADIUS or self.reader.position.plane:
                raise BlockedError(f"Did not reach the bank at {site.bank}")
        self.site = site
        self.previous = None

    def _changing_site(self):
        return self.site is not None and fishing_site(self.reader.fishing_level) != self.site

    def observe(self):
        """Do not click or drop without a nearby spot of the selected type."""
        self.refresh()
        self._free()
        if self.reader.fishing_full_message is None:
            raise SetupUnavailableError("Unknown dialog state. Clear any open message")
        if self.reader.fishing_full_message is False:
            self.escape_sent = False
        used, counts = backpack_counts(self.reader)
        nearby_spots = nearby(self.reader, self.archive)
        if self.unconfirmed_drop:
            fish, _, before = self.unconfirmed_drop
            if counts[fish.item] < before:
                self.unconfirmed_drop = None
        if self._changing_site() and not any(
            self.site.matches(s) and supplied(s.method, counts) for s in nearby_spots
        ):
            # A disappearing shrimp spot must not prevent travel or authorize a drop.
            self.drops = ()
            return [], used, counts
        spots, local_fish = fishing_plan(
            nearby_spots, counts, self.requested, self.reader.fishing_level, self.site
        )
        self.drops = () if self.keep else local_fish
        self.observed_spots = True
        if self.previous is not None:
            for fish in COAST + RIVER:
                if counts[fish.item] > self.previous[fish.item]:
                    print(f"Caught {fish.name}", flush=True)
                    self.stalls = 0
                    self.recast = False
                    self.progress()
        self.previous = counts
        return spots, used, counts

    def dismiss_full_message(self):
        """Send Esc once for the exact attached warning and wait for detachment."""
        if self.reader.fishing_full_message is not True:
            return
        if self.escape_sent:
            raise SetupUnavailableError("Fishing message stayed open after Esc")
        self.escape_sent = True
        self._press("Esc", ESC_HOLD_SECONDS, self.pause)
        end = time.monotonic() + MESSAGE_CLOSE_SECONDS
        while time.monotonic() < end:
            self.pause(POLL_SECONDS)
            self.observe()
            if self.reader.fishing_full_message is False:
                print("Closed the full-backpack fishing message", flush=True)
                return
        raise SetupUnavailableError("Fishing message stayed open after Esc")

    def _ensure_drop_key(self, fish):
        """Return True after setup so fishing resumes from a completely new observation."""
        try:
            binding = drop_binding(self.reader, fish)
        except RuntimeError:
            if not self.auto_setup:
                raise
            setup_drop_key(self, fish)
            return True
        if self.unconfirmed_drop and self.unconfirmed_drop[:2] == (fish, binding):
            raise SetupUnavailableError(f"Waiting for {fish.name} count or binding to change")
        return False

    def drop(self, fish, before, *, single=False):
        """Hold only while this item remains, checking for a real decrease and bar changes."""
        binding = drop_binding(self.reader, fish)
        key = binding.key_label

        def hold(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                self.pause(POLL_SECONDS)
                _, _, counts = self.observe()
                if self.reader.fishing_full_message:
                    return
                if drop_binding(self.reader, fish) != binding:
                    raise RuntimeError(f"Binding changed while dropping {fish.name}")
                if fish not in self.drops or not counts[fish.item]:
                    return

        self._press(key, POLL_SECONDS if single or before == 1 else MAX_HOLD_SECONDS, hold)
        _, _, counts = self.observe()
        end = time.monotonic() + DROP_SETTLE_SECONDS
        while time.monotonic() < end and counts[fish.item] >= before:
            if self.reader.fishing_full_message:
                # The last catch can open the warning during a hold. The keyboard
                # backend has released the fish key, so train can safely send Esc.
                return
            self.pause(POLL_SECONDS)
            _, _, counts = self.observe()
        if counts[fish.item] >= before:
            self.unconfirmed_drop = fish, binding, before
            raise SetupUnavailableError(f"No {fish.name} decrease after {key}. Check bindings")
        print(f"Key {key}: {fish.name} {before} -> {counts[fish.item]}", flush=True)

    def cast(self, spots):
        """Probe near water level and revalidate the projected NPC after the hover."""
        for spot in spots:
            for offset in WATER_OFFSETS:
                if self.reader.fishing_full_message is not False or self._changing_site():
                    return None
                if spot not in nearby(self.reader, self.archive):
                    break
                if (self.reader.fishing_level or 0) < spot.minimum:
                    break
                if not supplied(spot.method, backpack_counts(self.reader)[1]):
                    break
                point = self._hover_npc(spot.index, offset)
                if point is None:
                    continue
                if self.reader.fishing_full_message is not False or self._changing_site():
                    return None
                if (self.reader.fishing_level or 0) < spot.minimum:
                    return None
                if spot not in nearby(self.reader, self.archive):
                    break
                used, counts = backpack_counts(self.reader)
                if used == native.BACKPACK_SLOT_COUNT:
                    return None
                if not supplied(spot.method, counts):
                    break
                if self._click_npc(point, spot.index, offset, spot.instance):
                    print(f"{spot.method.title()} at {spot.tile} (NPC {spot.runtime})", flush=True)
                    return spot
        return None

    def _cast_needed(self, missed):
        """Only change the view if an eligible missed spot remains and fishing is idle."""
        player = self.reader.spatial.player
        if (
            not player.valid_mask & native.SpatialFlags.TARGET
            or player.target_kind == native.SpatialTargetKind.NPC
            or self._changing_site()
        ):
            return False
        used, counts = backpack_counts(self.reader)
        if used == native.BACKPACK_SLOT_COUNT:
            return False
        spots, _ = fishing_plan(
            nearby(self.reader, self.archive),
            counts,
            self.requested,
            self.reader.fishing_level,
            self.site,
        )
        return any(s.identity == old.identity for s in spots for old in missed)

    def train(self):
        """Retry transient stalls without bypassing foreground, slot or inventory checks."""
        self.progress()
        delay = 0
        waiting = None
        while True:
            try:
                if delay:
                    self.pause(delay)
                    delay = 0
                return self._fish()
            except FocusLostError:
                print("Paused. Refocus RuneScape to resume.", flush=True)
                self.wait_for_focus()
                self.previous = self.site = None
                delay = 0
            except PointerMovedError:
                delay = 1
            except NoProgressError:
                self.progress()
                delay = 0
                # A blocked interface or missing binding needs fresh evidence.
                # Travel cannot fix it, so do not open the lodestone network.
                if self.waiting_for_ui:
                    if waiting:
                        print(f"Still waiting. {waiting}", flush=True)
                    continue
                self.stalls += 1
                self.recast = True
                self.site = None
                waiting = None
                print(f"No fishing progress. Rechecking location (retry {self.stalls})", flush=True)
            except (BlockedError, ButtonUnavailableError, RouteUnavailableError) as error:
                if (
                    isinstance(error, NoSpotsError)
                    and self.surface is None
                    and not self.observed_spots
                ):
                    raise
                self.waiting_for_ui = isinstance(error, SetupUnavailableError)
                if str(error) != waiting:
                    waiting = str(error)
                    print(f"Fishing paused. {waiting}", flush=True)
                delay = RECHECK_SECONDS
                if self.surface is not None and self.site is None and not self.waiting_for_ui:
                    # Do not keep opening Home after a failed trip.
                    delay = max(delay, self.recover_at - time.monotonic() + POLL_SECONDS)

    def _fish(self):
        """Discard stale click state on each recovery and reattach to a productive catch."""
        pending = active = None
        settle_until = 0.0
        bait_retry_at = 0.0
        misses = 0
        while True:
            if self.surface is not None and self.site is None:
                self.reach_site()
                pending = active = None
                misses = 0
            spots, used, counts = self.observe()
            drop = next((fish for fish in self.drops if counts[fish.item]), None)
            if used == native.BACKPACK_SLOT_COUNT and not drop:
                print("Backpack full. No eligible drops.", flush=True)
                return
            if self.reader.fishing_full_message:
                if not drop:
                    return
                self.dismiss_full_message()
                pending = active = None
                continue
            if drop and self._ensure_drop_key(drop):
                pending = active = None
                continue
            self.waiting_for_ui = False
            if used == native.BACKPACK_SLOT_COUNT:
                # A cast with no space can immediately reopen the same warning.
                self.drop(drop, counts[drop.item], single=True)
                continue
            if self._changing_site():
                # Release the last shore drop key before opening the network.
                if drop:
                    self.drop(drop, counts[drop.item])
                else:
                    self.site = None
                continue
            player = self.reader.spatial.player
            if not player.valid_mask & native.SpatialFlags.TARGET:
                raise BlockedError("Player target unavailable")
            target = (
                player.target_runtime_id
                if player.target_kind == native.SpatialTargetKind.NPC
                else None
            )
            current = next((s for s in spots if s.runtime == target), None)
            if self.recast:
                # The target can remain set even though no catches are arriving.
                current = None
            if pending and current and current.identity == pending.identity:
                print(f"Confirmed fishing target {target}", flush=True)
                active = current
                pending = None
            if pending and time.monotonic() >= settle_until:
                if target is not None and target != pending.runtime:
                    raise BlockedError("Client targeted a different NPC")
                pending = None
            if current and active is None and not pending:
                # Attach to an ongoing catch when starting or resuming.
                active = current
            if (
                not pending
                and current
                and current.method == "net"
                and spots[0].method == "bait"
                and time.monotonic() >= bait_retry_at
            ):
                # Level 5, restocking or a moving Bait spot can unlock a better
                # choice mid-catch. A missed hover must not reclick the active Net.
                pending = self.cast([spot for spot in spots if spot.method == "bait"])
                bait_retry_at = time.monotonic() + BAIT_RETRY_SECONDS
                if pending:
                    settle_until = time.monotonic() + TARGET_SETTLE_SECONDS
                continue
            if not pending and (not current or current.identity != active.identity):
                pending = self.cast(spots)
                if pending is None:
                    if self._changing_site():
                        continue
                    misses += 1
                    if misses >= MAX_HOVER_ATTEMPTS:
                        raise BlockedError("No fishing hover. Zoom out and clear overlays")
                    if not self.adjust_camera(partial(self._cast_needed, spots)):
                        self.pause(POLL_SECONDS)
                    continue
                self.recast = False
                misses = 0
                settle_until = time.monotonic() + TARGET_SETTLE_SECONDS
                if pending.method == "net" and spots[0].method == "bait":
                    bait_retry_at = time.monotonic() + BAIT_RETRY_SECONDS
                # The hover took a new sample. Begin dropping immediately after the
                # click, while the game can already be routing to the fishing spot.
                _, counts = backpack_counts(self.reader)
            if drop and counts[drop.item]:
                self.drop(drop, counts[drop.item])
            else:
                self.pause(POLL_SECONDS)


def main(argv=None, *, run=False, description=__doc__):
    """Inspect one snapshot first, before enabling any foreground input."""
    parser = argparse.ArgumentParser(description=description)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", dest="run", action="store_true", help="enable foreground input")
    mode.add_argument("--check", dest="run", action="store_false", help="inspect without input")
    parser.set_defaults(run=run)
    parser.add_argument("--local", action="store_true", help="fish nearby without travelling")
    parser.add_argument(
        "--method",
        choices=("auto", *SUPPLIES),
        default="auto",
        help="auto follows the level route, a specific method fishes locally",
    )
    parser.add_argument("--keep", action="store_true", help="disable dropping and stop when full")
    parser.add_argument("--no-setup", action="store_true", help="only use existing fish bindings")
    parser.add_argument("--no-camera", action="store_true", help="leave the camera angle alone")
    parser.add_argument("--pid", type=int)
    parser.add_argument("--duration", type=int, default=0, help="wall time limit in seconds")
    args = parser.parse_args(argv)
    if args.duration < 0:
        parser.error("--duration must be nonnegative")
    try:
        with native.Reader(args.pid, worker_hz=0) as reader, closing(Archive(NPC_ARCHIVE)) as db:
            reader.sample()
            if not reader.position.valid:
                raise RuntimeError(native.decode_text(reader.info.message) or "No player tile")
            spots = nearby(reader, db)
            used, counts = backpack_counts(reader)
            print(f"Full-backpack fishing message: {reader.fishing_full_message}")
            print(
                f"Fishing level {reader.fishing_level} at {as_tile(reader.position)}, "
                f"{used}/{native.BACKPACK_SLOT_COUNT} slots used"
            )
            print(f"Fishing bait: {counts[FISHING_BAIT]}. Feathers: {counts[FEATHER]}")
            for spot in spots:
                steps = distance(as_tile(reader.position), spot.tile)
                available = ", ".join(f.name for f in spot.catches(reader.fishing_level))
                if available and not supplied(spot.method, counts):
                    available = "missing bait" if spot.method == "bait" else "missing feathers"
                print(
                    f"  {spot.method.title()} {spot.tile}, distance {steps}, "
                    f"level {spot.minimum}+ ({available or 'locked'})"
                )
            describe_bar(reader, counts)
            site = None
            approach = "stay"
            if not args.local and args.method == "auto":
                site = fishing_site(reader.fishing_level)
                approach = travel_plan(reader, site, spots, counts)
                via = LODESTONES[site.key].name.title()
                print(f"Training bank: {site.name} {site.bank}. Approach: {approach}")
                if approach == "teleport":
                    print(f"Use {via} lodestone ({site.key}), then walk")
                elif approach == "walk":
                    print(f"Walk from here. {via} is unavailable or no closer")
            if approach == "stay":
                try:
                    eligible, fish = fishing_plan(
                        spots, counts, args.method, reader.fishing_level, site
                    )
                except NoSpotsError:
                    if not site or not args.run:
                        raise
                else:
                    drops = () if args.keep else fish
                    first = eligible[0]
                    names = [f.name for f in drops]
                    print(f"Selected: {first.method} at {first.tile}. Drops: {names}")
            if args.run:
                deadline = time.monotonic() + args.duration if args.duration else float("inf")
                with closing(SurfaceMap()) if site else nullcontext() as surface:
                    with FishingGame(
                        reader, deadline, db, args.method, args.keep, surface=surface
                    ) as game:
                        game.auto_camera = not args.no_camera
                        game.auto_setup = not args.no_setup
                        game.train()
    except SessionLimitError as error:
        print(error, flush=True)
    except (StopRequestedError, KeyboardInterrupt):
        print("Fishing stopped.", flush=True)
    except (RuntimeError, ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"Stopped: {error}\n")


if __name__ == "__main__":
    main()
