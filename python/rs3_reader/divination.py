"""Train at a Divination colony. The default mode only inspects one native snapshot."""

from __future__ import annotations

import argparse
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass

from . import native
from .divination_live import Game, as_tile, bank_open, candidates
from .divination_path import SurfaceMap, Tile, distance


@dataclass(frozen=True)
class Site:
    """A fixed rift anchor, optional destination shortcut and local item identities."""

    level: int
    name: str
    rift: Tile
    energy: int
    memory: int
    enriched: int | None
    key: str = ""
    landing: Tile | None = None
    height: int | None = None

    @property
    def names(self):
        """Exact NPC names for the current tier including enriched variants."""
        return {
            f"{prefix}{self.name} {kind}"
            for prefix in ("", "enriched ")
            for kind in ("wisp", "spring")
        }


# Standard colonies. A missing shortcut leaves travel pending user calibration.
SITES = (
    Site(1, "pale", (3120, 3215), 29313, 29384, None, "D", (3105, 3298), 910),
    Site(10, "flickering", (3006, 3401), 29314, 29385, 29396),
    Site(20, "bright", (3302, 3395), 29315, 29386, 29397),
    Site(30, "glowing", (2734, 3412), 29316, 29387, 29398),
    Site(40, "sparkling", (2768, 3598), 29317, 29388, 29399),
    Site(50, "gleaming", (2889, 3046), 29318, 29389, 29400, height=1271),
    Site(60, "vibrant", (2421, 2863), 29319, 29390, 29401),
    Site(70, "lustrous", (3467, 3538), 29320, 29391, 29402),
    Site(80, "brilliant", (3404, 3293), 29321, 29392, 29403),
    Site(85, "radiant", (3804, 3551), 29322, 29393, 29404),
    Site(90, "luminous", (3314, 2657), 29323, 29394, 29405),
    Site(95, "incandescent", (2281, 3047), 29324, 29395, 29406, "Y", (2529, 3094), 567),
)
STALL_SECONDS = 12
MAX_ATTEMPTS = 3
SITE_RADIUS = 4


def select_site(level, name=None):
    """Select the highest standard tier or an explicitly requested unlocked colony."""
    if not level or not 1 <= level <= 99:
        raise RuntimeError("Divination base level unavailable")
    for site in reversed(SITES):
        if site.level <= level and (not name or name == site.name):
            return site
    raise RuntimeError(f"Colony {name} is unavailable at level {level}")


@dataclass(frozen=True)
class Pack:
    """Inventory totals, keeping stack quantities separate from occupied slots."""

    used: int
    memories: int
    energy: int

    @property
    def full(self):
        """True only when every backpack slot is occupied."""
        return self.used == native.BACKPACK_SLOT_COUNT


def backpack(reader, site):
    """Validate all 28 physical slots and count both memory variants by item ID."""
    info = reader.inventory_info
    if not info.flags & native.InventoryFlags.BACKPACK_READ or (
        info.backpack_count != native.BACKPACK_SLOT_COUNT
    ):
        raise RuntimeError("Backpack unavailable")
    used = memories = energy = 0
    for index, item in enumerate(reader.items[: info.backpack_count]):
        if item.container_id != native.Container.BACKPACK or item.slot != index:
            raise RuntimeError("Invalid backpack slot order")
        if item.item_id < 0:
            continue
        if not item.quantity:
            raise RuntimeError("Occupied slot with unknown quantity")
        used += 1
        if item.item_id in (site.memory, site.enriched):
            memories += item.quantity
        elif item.item_id == site.energy:
            energy += item.quantity
    return Pack(used, memories, energy)


def needs_teleport(position, site, plane=0):
    """Skip the lodestone if already as close or closer on the destination plane."""
    if not site.landing:
        if not plane and distance(position, site.rift) <= SITE_RADIUS:
            return False
        raise RuntimeError(f"Travel to {site.name} is not calibrated")
    return bool(plane or distance(position, site.rift) > distance(site.landing, site.rift))


def travel(game, site):
    """Select travel once. A detour on foot never triggers another teleport."""
    current = game.refresh()
    if needs_teleport(current, site, game.reader.position.plane):
        game.teleport(site.key, site.landing)
    game.walk(site.rift, SITE_RADIUS)


def train_phase(game, site, *, converting, first_gain=False):
    """Let one interaction continue while the expected inventory totals change."""
    failures = 0
    while failures < MAX_ATTEMPTS:
        game.refresh()
        before = backpack(game.reader, site)
        starting_count = before.memories
        if converting:
            if not before.memories:
                if before.full:
                    raise RuntimeError("Full backpack without convertible memories")
                return
            print(f"Converting {before.memories} memories", flush=True)
            game.convert(site)
        else:
            if before.full:
                return
            if not game.harvest(site):
                failures += 1
                game.pause(1.0)
                continue
        changed = time.monotonic()
        while time.monotonic() - changed < STALL_SECONDS:
            game.pause(0.25)
            current = game.refresh()
            if (
                bank_open(game.reader)
                or game.reader.lodestone_open
                or distance(current, site.rift) > 20
                or game.reader.position.plane
            ):
                raise RuntimeError("Unexpected interface or departure from the colony")
            after = backpack(game.reader, site)
            if converting:
                progress = after.memories < before.memories
                if after.memories == 0:
                    print("All memories converted", flush=True)
                    return
            else:
                progress = after.memories > before.memories or after.energy > before.energy
                if after.full or (first_gain and progress):
                    print(f"Harvest confirmed {after}", flush=True)
                    return
            if progress:
                changed = time.monotonic()
            before = after
        # A spring can expire mid-pack. Count consecutive unsuccessful clicks only.
        failures = failures + 1 if starting_count == before.memories else 0
        print(f"Progress stalled with {before.memories} memories, retrying", flush=True)
    raise RuntimeError("Could not confirm conversion" if converting else "No confirmed harvest")


def train(game, name, resume, cycles, test_trip):
    """Bank once for a fresh run, then gather and convert until stopped."""
    game.refresh()
    site = select_site(game.reader.divination_level, name)
    position = as_tile(game.reader.position)
    pack = backpack(game.reader, site)
    # Existing training supplies near the rift indicate an interrupted session.
    # Let that trip finish instead of taking unconverted memories back to the bank.
    if (
        not test_trip
        and not resume
        and not game.reader.position.plane
        and not bank_open(game.reader)
        and not game.reader.lodestone_open
        and (pack.memories or pack.energy)
        and distance(position, site.rift)
        <= (distance(site.landing, site.rift) if site.landing else SITE_RADIUS)
    ):
        print("Resuming the nearby colony with existing supplies", flush=True)
        resume = True
    if test_trip:
        if distance(as_tile(game.reader.position), site.rift) > SITE_RADIUS:
            raise RuntimeError("Test trip must start at the selected rift")
        if not backpack(game.reader, site).full:
            train_phase(game, site, converting=False)
        train_phase(game, site, converting=True)
    if not resume:
        if not site.landing:
            raise RuntimeError(f"No recorded lodestone for {site.name}. Stopping before banking.")
        game.prepare()
        if backpack(game.reader, site).used:
            raise RuntimeError("Preset 4 did not produce the expected empty backpack")
    travel(game, site)
    completed = 0
    while not cycles or completed < cycles:
        train_phase(game, site, converting=False, first_gain=test_trip)
        if test_trip:
            return
        train_phase(game, site, converting=True)
        completed += 1
        if cycles and completed >= cycles:
            return
        next_site = select_site(game.reader.divination_level, name)
        if next_site != site:
            site = next_site
            travel(game, site)


def main(argv=None):
    """Observe by default. Only an explicit --run starts foreground input."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int)
    parser.add_argument("--site", choices=[site.name for site in SITES])
    parser.add_argument("--run", action="store_true", help="enable foreground input, F12 stops")
    parser.add_argument("--resume", action="store_true", help="preset already loaded, skip bank")
    parser.add_argument(
        "--cycles", type=int, default=0, help="stop after N conversions (0 unlimited)"
    )
    parser.add_argument("--duration", type=int, default=0, help="time limit in seconds")
    parser.add_argument(
        "--test-trip",
        action="store_true",
        help="fill and convert at site, bank, return and stop at first gain",
    )
    args = parser.parse_args(argv)
    if args.duration < 0 or args.cycles < 0 or args.test_trip and args.resume:
        parser.error("Use nonnegative limits and choose either --resume or --test-trip")
    try:
        with native.Reader(pid=args.pid, worker_hz=0) as reader:
            reader.sample()
            if not reader.position.valid:
                raise RuntimeError(native.decode_text(reader.info.message) or "No player tile")
            site = select_site(reader.divination_level, args.site)
            print(
                reader.client_version(),
                "level",
                reader.divination_level,
                "at",
                as_tile(reader.position),
                "target",
                site.name,
                site.rift,
                backpack(reader, site),
                "targets",
                len(candidates(reader, site)),
                "bank",
                bank_open(reader),
                "network",
                reader.lodestone_open,
                flush=True,
            )
            if args.run:
                deadline = time.monotonic() + args.duration if args.duration else float("inf")
                with closing(SurfaceMap()) as surface, Game(reader, surface, deadline) as game:
                    train(game, args.site, args.resume, args.cycles, args.test_trip)
    except (RuntimeError, ValueError, OSError, KeyError, sqlite3.Error) as error:
        parser.exit(1, f"Stopped: {error}\n")


if __name__ == "__main__":
    main()
