"""Choose RS3 lodestones in the picker or run without prompts with --cli."""

from __future__ import annotations

import argparse
import sqlite3
import sys
import threading
import time
from dataclasses import dataclass

from . import native
from .gathering import StopRequestedError, as_tile
from .lodestone_travel import UnlockGame
from .lodestone_world import World, detect_world
from .lodestones import DEFAULTS, STONES, Flag, eligible, select

ERRORS = (RuntimeError, ValueError, OSError, sqlite3.Error, KeyError)


@dataclass(frozen=True)
class Account:
    """Immutable picker and CLI state, independent of the reusable native snapshot."""

    pid: int
    created: int
    world: World
    active: Flag
    known: Flag

    def state(self, stone):
        """Return the current network observation for one stone."""
        if self.active & stone.flag:
            return "Unlocked"
        if not self.known & stone.flag:
            return "Unknown"
        return "Locked"


def inspect(reader):
    """Classify the selected client, then re-sample after potentially slow DNS lookups."""
    reader.sample()
    if not reader.position.valid:
        raise RuntimeError(native.decode_text(reader.info.message) or "No player tile")
    owner = reader.info.pid, reader.info.process_creation_time
    world = detect_world(owner[0])
    reader.sample()
    if (
        owner != (reader.info.pid, reader.info.process_creation_time)
        or not reader.position.valid
        or reader.lodestone_unlocks is None
    ):
        raise RuntimeError("No stable lodestone state. Log in using Compatibility Mode.")
    return Account(*owner, world, reader.lodestone_unlocks, reader.lodestone_known)


def execute(pid, selected, duration, stop, report, *, check=False, expected=None):
    """Use a fresh world and activation observation even after a picker preview."""
    with native.Reader(pid, worker_hz=0) as reader:
        account = inspect(reader)
        if expected and (account.pid, account.created) != (expected.pid, expected.created):
            raise RuntimeError("Client changed. Refresh the picker.")
        pending = eligible(selected, account.world.members, account.active)
        world_label = account.world.label.replace("·", "/")
        print(f"{world_label}  {as_tile(reader.position)}  {len(pending)} pending", flush=True)
        failed = {}
        for stone in STONES:
            if stone not in selected:
                continue
            if stone.members and not account.world.members:
                if selected != DEFAULTS:
                    report(stone, "Skipped (F2P only)")
            elif account.active & stone.flag:
                report(stone, "Unlocked")
            elif check:
                report(
                    stone, " / ".join(filter(None, (account.state(stone), stone.quest, stone.note)))
                )
            elif stone.inactive_id is None or not account.known & stone.flag:
                reason = stone.note if stone.inactive_id is None else "Activation state unknown"
                failed[stone] = reason
                report(stone, reason)
        targets = frozenset(pending) - failed.keys()
        if check or not targets:
            return failed
        deadline = time.monotonic() + duration if duration else float("inf")
        with UnlockGame(reader, account.world, deadline, stop, report) as game:
            failed.update(game.unlock(targets))
        return failed


def main(argv=None):
    """Launch the GUI only when no command-line mode or selection was supplied."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cli",
        "--run",
        "--no-gui",
        action="store_true",
        help="start without a GUI or prompts. Focus RuneScape, F12 stops",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", "--dry-run", action="store_true", help="inspect without input")
    mode.add_argument("--list", action="store_true", help="list destinations offline")
    choices = parser.add_mutually_exclusive_group()
    choices.add_argument(
        "--only",
        "--lodestones",
        nargs="+",
        metavar="NAME",
        help="select names from --list, separated by spaces or commas",
    )
    choices.add_argument("--all", action="store_true", help="include quest locations")
    parser.add_argument("--pid", type=int, help="specific RuneScape process")
    parser.add_argument("--duration", type=int, default=0, help="maximum seconds, 0 for no limit")
    args = parser.parse_args(argv)
    if args.duration < 0:
        parser.error("--duration must be nonnegative")
    try:
        selected = frozenset(STONES) if args.all else select(args.only)
    except ValueError as error:
        parser.error(str(error))
    if args.list:
        for stone in STONES:
            print(
                f"{'*' if stone in selected else ' '} {stone.slug:20} "
                f"{'P2P' if stone.members else 'F2P'}  {stone.quest or '-'}  {stone.note}".rstrip()
            )
        return 0
    if not (args.cli or args.check or args.only or args.all):
        from .lodestone_picker import show

        show(args.pid, args.duration)
        return 0

    def report(stone, message):
        print(f"{stone.name}: {message}", flush=True)

    try:
        failed = execute(
            args.pid, selected, args.duration, threading.Event(), report, check=args.check
        )
    except (KeyboardInterrupt, StopRequestedError):
        print("Stopped.", flush=True)
        return 130
    except ERRORS as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 1
    if failed:
        print(f"{len(failed)} incomplete.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
