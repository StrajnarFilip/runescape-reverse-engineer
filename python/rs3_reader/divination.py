"""Train at a Divination colony. The default mode only inspects one native snapshot."""

from __future__ import annotations

import argparse
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from functools import partial

from . import native
from .divination_live import (
    BANK_LANDING,
    RIFT_INTERACTION_RADIUS,
    Game,
    candidates,
)
from .gathering import (
    BlockedError,
    FocusLostError,
    NoProgressError,
    PointerMovedError,
    StopRequestedError,
    Tile,
    as_tile,
    backpack_counts,
    bank_open,
    distance,
)
from .gathering_home import ButtonUnavailableError
from .gathering_path import RouteUnavailableError, SurfaceMap
from .gathering_travel import LANDING_RADIUS, LODESTONES, require_lodestone, teleport_is_closer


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


# Only sites with a configured route participate in automatic progression.
SITES = (
    Site(1, "pale", (3120, 3215), 29313, 29384, None, "D", (3105, 3298), 910),
    Site(10, "flickering", (3006, 3401), 29314, 29385, 29396, "F", (2967, 3403), 1055),
    Site(20, "bright", (3302, 3395), 29315, 29386, 29397, "V", (3214, 3376), 951),
    Site(30, "glowing", (2734, 3412), 29316, 29387, 29398, "S", (2689, 3482), 837),
    Site(40, "sparkling", (2768, 3598), 29317, 29388, 29399, "Alt+F", (2712, 3677), 951),
    Site(50, "gleaming", (2889, 3046), 29318, 29389, 29400, "K", (2761, 3147), 1271),
    Site(60, "vibrant", (2421, 2863), 29319, 29390, 29401, "O", (2532, 2871), 919),
    Site(70, "lustrous", (3467, 3538), 29320, 29391, 29402, "Alt+C", (3517, 3515), 357),
    Site(80, "brilliant", (3404, 3293), 29321, 29392, 29403, "A", (3297, 3184), 727),
    # Dragontooth Island and Sophanem are inaccessible on the training route.
    # Keep the item and rift data for explicitly requested local observations.
    Site(85, "radiant", (3804, 3551), 29322, 29393, 29404),
    Site(90, "luminous", (3314, 2657), 29323, 29394, 29405),
    Site(95, "incandescent", (2281, 3047), 29324, 29395, 29406, "Y", (2529, 3094), 567),
)
RETRY_SECONDS = 12
ENRICHED_RETRY_SECONDS = 2
POINTER_RETRY_SECONDS = 1
POLL_SECONDS = 0.25
COLONY_RADIUS = 20
SITE_RADIUS = 4


def select_site(level, name=None):
    """Find a nominal tier before applying the current account's lodestone flags."""
    if not level or not 1 <= level <= 99:
        raise RuntimeError("Divination base level unavailable")
    for site in reversed(SITES):
        if site.level > level:
            continue
        if name == site.name or (name is None and site.key and site.landing):
            return site
    raise RuntimeError(f"Colony {name} is unavailable at level {level}")


def training_site(reader, name=None):
    """Choose the highest activated route up to the preferred or level-selected tier."""
    preferred = select_site(reader.divination_level, name)
    if not preferred.key:
        # Explicit local-only sites have no travel or recovery shortcut.
        return preferred
    unlocks = reader.lodestone_unlocks
    if unlocks is None:
        raise RuntimeError("Lodestone activations unavailable")
    for site in reversed(SITES):
        if site.level <= preferred.level and site.landing and unlocks & LODESTONES[site.key]:
            return site
    raise RuntimeError(f"No unlocked Divination lodestone through {preferred.name}")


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
    used, counts = backpack_counts(reader)
    return Pack(used, counts[site.memory] + counts[site.enriched], counts[site.energy])


def needs_teleport(position, site, plane=0):
    """Skip the lodestone if already as close or closer on the destination plane."""
    if not site.landing:
        if not plane and distance(position, site.rift) <= SITE_RADIUS:
            return False
        raise RuntimeError(f"Travel to {site.name} is not calibrated")
    return teleport_is_closer(position, site.rift, site.landing, plane)


def approach_colony(game, site):
    """Accept an in-range colony when a harvest target covers the final walking tile."""

    def in_range(position):
        return (
            not game.reader.position.plane
            and distance(position, site.rift) <= RIFT_INTERACTION_RADIUS
            and candidates(game.reader, site)
        )

    current = game.refresh()
    if in_range(current):
        return current
    try:
        return game.walk(site.rift, SITE_RADIUS)
    except PointerMovedError:
        raise
    except (BlockedError, RouteUnavailableError):
        current = game.refresh()
        if not in_range(current):
            raise
        print(f"Colony in range at {current}. Leaving the final tile occupied.", flush=True)
        return current


def travel(game, site):
    """Select travel once. A detour on foot never triggers another teleport."""
    current = game.refresh()
    if needs_teleport(current, site, game.reader.position.plane):
        game.teleport(site.key, site.landing)
    elif game.reader.lodestone_open:
        game.close_network()
    approach_colony(game, site)


def run_step(game, site, operation, *, banking=False, from_lodestone=False):
    """Recheck the current tile and try local recovery before a distant lodestone."""
    game.progress()
    step = "teleport" if from_lodestone else "active"
    pointer_moved = False
    while True:
        try:
            if pointer_moved:
                game.pause(POINTER_RETRY_SECONDS)
                pointer_moved = False
            if step == "blocked":
                # The foreground clock still runs. Keep checking F12 and session validity.
                game.pause(POLL_SECONDS)
                game.refresh()
                continue
            if step == "recover":
                current = game.refresh()
                if needs_teleport(current, site, game.reader.position.plane):
                    step = "teleport"
                else:
                    print(f"Recovering locally from {current}", flush=True)
                    step = "walk_back"
            if step == "walk_back":
                current = game.refresh()
                if game.reader.lodestone_open:
                    game.close_network()
                if distance(current, site.rift) > SITE_RADIUS:
                    approach_colony(game, site)
                # One more stalled minute without a gain warrants a full teleport.
                game.progress(local_retry=True)
                step = "active"
            if step == "teleport":
                if banking:
                    game.teleport("B", BANK_LANDING)
                    step = "active"
                else:
                    game.teleport(site.key, site.landing)
                    step = "return"
            if step == "return":
                approach_colony(game, site)
                step = "active"
                game.progress()
            return operation()
        except FocusLostError:
            # Discard any old projected pixel. Re-enter the step from a fresh observation.
            print("Paused while unfocused. F12 stops the trainer.", flush=True)
            game.wait_for_focus()
            print("Focus restored, rechecking state", flush=True)
        except PointerMovedError:
            # Never reuse a projected pixel after the user takes the mouse.
            pointer_moved = True
        except (BlockedError, ButtonUnavailableError, RouteUnavailableError) as error:
            if step == "walk_back":
                print(f"Walk back failed ({error}). Using {site.key}.", flush=True)
                step = "teleport"
                continue
            print(f"Waiting for recovery after {error}", flush=True)
            step = "blocked"
        except NoProgressError as error:
            if site is None:
                raise
            if not banking and (not site.key or not site.landing):
                raise RuntimeError(f"No recovery lodestone for {site.name}") from error
            print(f"{error}. Rechecking recovery route.", flush=True)
            if banking or game.local_retry or step in ("walk_back", "teleport"):
                step = "teleport"
            else:
                step = "recover"
            game.progress()


def check_route(game, name):
    """Make one trip from the selected lodestone, stopping before any colony action."""
    position = run_step(game, None, game.refresh)
    site = select_site(game.reader.divination_level, name) if name else training_site(game.reader)
    if not site.key or not site.landing:
        raise RuntimeError(f"No recorded lodestone for {site.name}")
    require_lodestone(game.reader, site.key)
    if game.reader.position.plane or distance(position, site.landing) > LANDING_RADIUS:
        arrival = run_step(game, site, game.refresh, from_lodestone=True)
    else:
        arrival = run_step(game, site, partial(approach_colony, game, site))
    remaining = distance(arrival, site.rift)
    if game.reader.position.plane or remaining > RIFT_INTERACTION_RADIUS:
        raise RuntimeError(f"Arrival at {site.name} could not be confirmed")
    print(
        f"Arrived at {arrival}, {remaining} tiles from {site.name} rift, "
        f"{len(candidates(game.reader, site))} targets. Route test complete.",
        flush=True,
    )


def train_phase(game, site, *, converting, first_gain=False, auto_advance=False):
    """Retry local interactions while only confirmed inventory changes reset recovery."""

    def still_stalled(instance, previous):
        return backpack(game.reader, site) == previous and any(
            t.instance == instance for t in candidates(game.reader, site)
        )

    before = None
    retry_at = 0.0
    enriched_retry_at = 0.0
    active_enriched = None
    awaiting_gain = None
    interruption = None
    while True:
        current = game.refresh()
        plane = game.reader.position.plane
        bank = bank_open(game.reader)
        network = game.reader.lodestone_open
        outside = bool(plane or distance(current, site.rift) > COLONY_RADIUS)
        if outside or bank or network:
            reason = (outside, plane, bank, network)
            if reason != interruption:
                print(
                    f"Waiting at {current} plane={plane} outside={outside} "
                    f"bank={bank} network={network}",
                    flush=True,
                )
                interruption = reason
            game.pause(POLL_SECONDS)
            continue

        pack = backpack(game.reader, site)
        if not converting and auto_advance and training_site(game.reader) != site:
            print(f"New colony unlocked with {pack.memories} memories left", flush=True)
            return
        if converting and not pack.memories:
            if pack.full:
                raise RuntimeError("Full backpack without convertible memories")
            print("All memories converted", flush=True)
            return
        if not converting and pack.full:
            print(f"Harvest confirmed {pack}", flush=True)
            return
        if interruption:
            print("Colony available again", flush=True)
            retry_at = 0.0
            awaiting_gain = None
            interruption = None
        if before is not None:
            if converting:
                progress = pack.memories < before.memories
            else:
                progress = pack.memories > before.memories or pack.energy > before.energy
            if progress:
                game.progress()
                awaiting_gain = None
                retry_at = time.monotonic() + RETRY_SECONDS
                if first_gain and not converting:
                    print(f"Harvest confirmed {pack}", flush=True)
                    return
        before = pack
        now = time.monotonic()
        try:
            if now >= retry_at:
                if converting:
                    print(f"Converting {pack.memories} memories", flush=True)
                    game.convert(site)
                    retry_at = time.monotonic() + RETRY_SECONDS
                else:
                    # Two overlapping NPCs can expose the same primary action. If the
                    # clicked source is still there after a full retry period without
                    # a gain, try a different view before repeating the same click.
                    if awaiting_gain is not None:
                        instance, awaiting_gain = awaiting_gain, None
                        game.adjust_camera(partial(still_stalled, instance, pack))
                        continue
                    target = game.harvest(site)
                    awaiting_gain = target.instance if target else None
                    active_enriched = target.instance if target and target.enriched else None
                    retry_at = time.monotonic() + (RETRY_SECONDS if target else 1)
                    enriched_retry_at = time.monotonic() + ENRICHED_RETRY_SECONDS
            elif not converting and now >= enriched_retry_at:
                # Upgrade a productive ordinary harvest without waiting for it to stall.
                enriched = {t.instance for t in candidates(game.reader, site) if t.enriched}
                if enriched and active_enriched not in enriched:
                    target = game.harvest(site, enriched_only=True)
                    enriched_retry_at = time.monotonic() + ENRICHED_RETRY_SECONDS
                    if target:
                        active_enriched = target.instance
                        awaiting_gain = target.instance
                        retry_at = time.monotonic() + RETRY_SECONDS
                elif active_enriched is not None and not enriched:
                    active_enriched = None
                    awaiting_gain = None
                    retry_at = now
        except (BlockedError, RouteUnavailableError) as error:
            # Continue reading the pack even when a click was blocked. A previous action
            # may still be gathering or converting while the user moves the pointer.
            print(f"Rechecking inventory after {error}", flush=True)
            if isinstance(error, PointerMovedError):
                retry_at = time.monotonic() + POINTER_RETRY_SECONDS
            else:
                retry_at = time.monotonic() + RETRY_SECONDS
            enriched_retry_at = retry_at
        game.pause(POLL_SECONDS)


def begin_trip(game, site, *, resume=False):
    """Load the preset before travelling to a new colony, including after a tier change."""
    if not resume:
        if not site.landing or not site.key:
            raise RuntimeError(f"No recorded lodestone for {site.name}. Stopping before banking.")
        require_lodestone(game.reader, site.key)
        run_step(game, site, game.prepare, banking=True)
    run_step(game, site, partial(travel, game, site))


def train(game, name, resume, cycles, test_trip):
    """Gather and convert, starting a fresh trip whenever the selected tier changes."""
    run_step(game, None, game.refresh)
    site = training_site(game.reader, name)
    preferred = select_site(game.reader.divination_level, name)
    if site != preferred:
        print(f"Lodestone {preferred.key} locked. Using {site.name} ({site.key}).", flush=True)
    position = as_tile(game.reader.position)
    pack = backpack(game.reader, site)
    # A live wisp or spring at the selected rift also identifies a fresh, empty-pack start.
    # Existing supplies still cover an interrupted walk or a gap between spawns.
    if (
        not test_trip
        and not resume
        and not game.reader.position.plane
        and not bank_open(game.reader)
        and (pack.memories or pack.energy or candidates(game.reader, site))
        and distance(position, site.rift)
        <= (distance(site.landing, site.rift) if site.landing else SITE_RADIUS)
    ):
        print(f"Already near {site.name}. Skipping the bank.", flush=True)
        resume = True
    if test_trip:
        if distance(as_tile(game.reader.position), site.rift) > SITE_RADIUS:
            raise RuntimeError("Test trip must start at the selected rift")
        if not backpack(game.reader, site).full:
            run_step(game, site, partial(train_phase, game, site, converting=False))
        run_step(game, site, partial(train_phase, game, site, converting=True))
    begin_trip(game, site, resume=resume)
    completed = 0
    while not cycles or completed < cycles:
        gather = partial(
            train_phase,
            game,
            site,
            converting=False,
            first_gain=test_trip,
            auto_advance=name is None and not test_trip,
        )
        run_step(game, site, gather)
        if test_trip:
            return
        next_site = training_site(game.reader, name)
        if next_site == site or backpack(game.reader, site).memories:
            run_step(game, site, partial(train_phase, game, site, converting=True))
            completed += 1
            if cycles and completed >= cycles:
                return
            # Conversion itself can award the XP that unlocks the next tier.
            next_site = training_site(game.reader, name)
        if next_site != site:
            print(f"Banking before moving from {site.name} to {next_site.name}", flush=True)
            site = next_site
            begin_trip(game, site)


def main(argv=None, *, description=__doc__):
    """Observe by default. Only an explicit --run starts foreground input."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--pid", type=int)
    parser.add_argument(
        "--site",
        choices=[site.name for site in SITES],
        help="prefer this tier or a lower unlocked route",
    )
    parser.add_argument("--run", action="store_true", help="enable foreground input, F12 stops")
    parser.add_argument("--no-camera", action="store_true", help="leave the camera angle alone")
    parser.add_argument("--resume", action="store_true", help="preset already loaded, skip bank")
    parser.add_argument(
        "--cycles", type=int, default=0, help="stop after N conversions (0 unlimited)"
    )
    parser.add_argument("--duration", type=int, default=0, help="time limit in seconds")
    parser.add_argument(
        "--test-route",
        action="store_true",
        help="start from the selected lodestone and stop at the rift, skipping the bank",
    )
    parser.add_argument(
        "--test-trip",
        action="store_true",
        help="fill and convert at site, bank, return and stop at first gain",
    )
    args = parser.parse_args(argv)
    if args.test_route and (args.test_trip or args.resume or args.cycles):
        parser.error("--test-route cannot be combined with --test-trip, --resume or --cycles")
    if args.duration < 0 or args.cycles < 0 or args.test_trip and args.resume:
        parser.error("Use nonnegative limits and choose either --resume or --test-trip")
    try:
        with native.Reader(pid=args.pid, worker_hz=0) as reader:
            reader.sample()
            if not reader.position.valid:
                raise RuntimeError(native.decode_text(reader.info.message) or "No player tile")
            site = (
                select_site(reader.divination_level, args.site)
                if args.test_route and args.site
                else training_site(reader, args.site)
            )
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
                    game.auto_camera = not args.no_camera
                    if args.test_route:
                        check_route(game, args.site)
                    else:
                        train(game, args.site, args.resume, args.cycles, args.test_trip)
    except StopRequestedError as stop:
        print(stop, flush=True)
    except (RuntimeError, ValueError, OSError, KeyError, sqlite3.Error) as error:
        parser.exit(1, f"Stopped: {error}\n")


if __name__ == "__main__":
    main()
