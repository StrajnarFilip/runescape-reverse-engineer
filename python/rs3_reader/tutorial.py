"""Skip Tutorial Island, set Revolution, unlock lodestones and visit the Grand Exchange."""

from __future__ import annotations

import argparse
import ctypes
import sys
import threading
import time
from dataclasses import dataclass

from . import native
from .gathering import (
    INPUT_MOUSE,
    MOUSE_BUTTONS,
    WALK,
    BlockedError,
    ForegroundGame,
    StopRequestedError,
    as_tile,
    distance,
    local_npcs,
)
from .gathering_home import capture_client
from .gathering_travel import BUTTON, LANDING_RADIUS
from .lodestone_travel import WILDERNESS, WILDERNESS_X, WILDERNESS_Y, UnlockGame
from .lodestone_unlocker import ERRORS
from .lodestone_world import detect_world
from .lodestones import BY_FLAG, DEFAULTS, Flag, eligible
from .native import TutorialDialog
from .rotation_keys import USER_MODIFIERS, Input, InputData, MouseInput

GUIDE = "Reginald the Gielinor Guide"
LUMBRIDGE = BY_FLAG[Flag.LUMBRIDGE]
VARROCK = BY_FLAG[Flag.VARROCK]
EXIT_TIMEOUT = 45
GUIDE_RADIUS = 6
GUIDE_TIMEOUT = 10
GUIDE_SETTLE_SECONDS = 1.8
MAX_GUIDE_DISMISSALS = 2
CONTINUE_ACTION = 30
MOUSE_WHEEL = 0x0800
WHEEL_DELTA = 120
ZOOM_OUT_STEPS = 54
ZOOM_CHECK_INTERVAL = 6
ZOOM_STEP_SECONDS = 0.06
TILT_SECONDS = 1.5
TRAVEL_PITCH = 65
TIP_BUTTON = (955, 17, -1)
OPEN_MENU = 2
MENU_HEIGHT = 196
MENU_ROW_CENTER = 139
MENU_HALF_SPAN = 85
MENU_EDGE_TOLERANCE = 3
GEAR_RADIUS = 12
EXCHANGE_ENTRANCE = (3165, 3484)
EXCHANGE_RADIUS = 6
CLERK_NAMES = {"grand exchange clerk"}
# Live clerk tile -> first walkable tile across the counter, in the same row or column.
EXCHANGE_COUNTERS = {
    (3166, 3486): (3166, 3484),
    (3170, 3490): (3172, 3490),
    (3159, 3493): (3157, 3493),
    (3163, 3497): (3163, 3499),
}


@dataclass(frozen=True)
class Control:
    """An observed default menu action and its logical offset from a UI anchor."""

    label: str
    component: tuple[int, int, int]
    offset: tuple[int, int]
    action: int = BUTTON
    dialog: TutorialDialog = TutorialDialog.NONE
    anchor: tuple[float, float] = (0.5, 0.5)

    def point(self, camera):
        """Scale a logical client coordinate to the physical desktop at the current DPI."""
        width, height = camera.viewport_width, camera.viewport_height
        x = int(width * self.anchor[0]) + self.offset[0]
        y = int(height * self.anchor[1]) + self.offset[1]
        if not (0 <= x < width and 0 <= y < height):
            raise BlockedError(f"{self.label} outside the game window")
        physical_width, physical_height = camera.physical_viewport_size
        return (
            camera.client_screen_x + round(x * physical_width / width),
            camera.client_screen_y + round(y * physical_height / height),
        )


SETTINGS = Control("Settings", (1431, 0, 5), (-66, -21), anchor=(1, 1))
SKIP = Control("Skip Tutorial", (1433, 10, -1), (-117, -65))
YES = Control("Yes", (847, 22, -1), (67, 64), CONTINUE_ACTION, TutorialDialog.CONFIRM)
REWARD = Control("Continue", (1244, 23, -1), (0, 152), BUTTON, TutorialDialog.REWARD)
ACTION_BAR = Control("Action Bar Settings", (1430, 256, -1), (535, -240), anchor=(0, 1))
MAP_TIPS = (
    Control("Minimap tip", TIP_BUTTON, (-229, 434), anchor=(1, 0)),
    Control("World map tip", TIP_BUTTON, (-236, 394), anchor=(1, 0)),
)


def revolution_point(capture, camera, gear):
    """Find both pale menu borders near the gear before targeting the eighth option."""
    pixels, width, height, (left, top) = capture
    if (width, height) != camera.physical_viewport_size or len(pixels) != width * height * 4:
        raise BlockedError("Game resized while locating the Revolution menu")
    x, y = gear[0] - left, gear[1] - top
    scale = height / camera.viewport_height
    span = round(MENU_HALF_SPAN * width / camera.viewport_width)
    if not span <= x < width - span:
        raise BlockedError("Action bar menu is outside the viewport")

    def border(row):
        if not 0 <= row < height:
            return False
        for column in range(x - span, x + span + 1, max(1, span // 10)):
            index = (row * width + column) * 4
            color = pixels[index : index + 3]
            if min(color) < 165 or max(color) - min(color) > 10:
                return False
        return True

    radius = round(GEAR_RADIUS * scale)
    borders = []
    for row in range(y - radius, y + radius + 1):
        if border(row) and any(
            border(row + round(MENU_HEIGHT * scale) + delta)
            for delta in range(-MENU_EDGE_TOLERANCE, MENU_EDGE_TOLERANCE + 1)
        ):
            borders.append(row)
    if not borders or borders[-1] - borders[0] > MENU_EDGE_TOLERANCE:
        raise BlockedError("Could not verify the action bar menu bounds")
    return gear[0], top + borders[len(borders) // 2] + round(MENU_ROW_CENTER * scale)


def at_start(reader):
    """Recognize the guide in the starting room even on a different instance tile."""
    # Reginald is also beside the Lumbridge lodestone after the tutorial.
    if reader.lodestone_unlocks is not None and reader.lodestone_unlocks & LUMBRIDGE.flag:
        return False
    return reader.position.valid and any(
        native.decode_text(reader.npcs[i].name) == GUIDE for i in range(reader.info.npc_count)
    )


def at_lumbridge(reader):
    """Require the actual mainland landing and its activation flag after leaving the instance."""
    return (
        reader.position.valid
        and not reader.position.plane
        and distance(as_tile(reader.position), LUMBRIDGE.center) <= LANDING_RADIUS
        and reader.lodestone_unlocks is not None
        and bool(reader.lodestone_unlocks & LUMBRIDGE.flag)
    )


def clerk_counter(reader):
    """Return the closest verified Varrock clerk's public counter tile on the current plane."""
    if not reader.position.valid or reader.position.plane:
        return None
    here = as_tile(reader.position)
    positions = (as_tile(reader.npc_spatial[i].tile) for i, _, _ in local_npcs(reader, CLERK_NAMES))
    targets = (EXCHANGE_COUNTERS[pos] for pos in positions if pos in EXCHANGE_COUNTERS)
    return min(targets, key=lambda tile: distance(here, tile), default=None)


class TutorialGame(UnlockGame):
    """Share one pinned game window and F12 stop across the tutorial and the unlocker."""

    travelling = False
    map_tips_done = False

    def refresh(self):
        """Require network observations only once the player has left the island."""
        if self.travelling:
            return super().refresh()
        return ForegroundGame.refresh(self)

    def click_control(self, control):
        """Click only a fresh, exact primary action on the requested widget."""

        def permitted():
            ForegroundGame._free(self)
            return self.reader.tutorial_dialog == control.dialog and (
                at_lumbridge(self.reader) if control == REWARD else at_start(self.reader)
            )

        self.refresh()
        camera = self._camera()
        if camera is None or not permitted():
            raise BlockedError(f"Unexpected screen before {control.label}")
        point = control.point(camera)
        action = self._hover(point, interface=True)
        actual = self.reader.pointer_component
        if action != control.action or actual != control.component or not permitted():
            raise BlockedError(f"{control.label} not confirmed (action {action}, control {actual})")
        self._click(point)
        print(f"Clicked {control.label}", flush=True)
        self.pause(0.7)

    def skip(self):
        """Select the option, confirm the exact prompt, then wait through the scene load."""
        if self.reader.tutorial_dialog == TutorialDialog.NONE:
            self.click_control(SETTINGS)
            self.click_control(SKIP)
            self._wait_ui(
                lambda: self.reader.tutorial_dialog == TutorialDialog.CONFIRM,
                "Skip Tutorial prompt",
            )
        self.click_control(YES)
        end = time.monotonic() + EXIT_TIMEOUT
        while time.monotonic() < end:
            self.pause(0.25)
            self.reader.sample()
            info = self.reader.info
            if (info.pid, info.process_creation_time) != self.identity:
                raise RuntimeError("Client identity changed during tutorial exit")
            if at_lumbridge(self.reader) and self.reader.tutorial_dialog == TutorialDialog.REWARD:
                return
        raise BlockedError("Timed out waiting for Learning the Ropes in Lumbridge")

    def clear_greeting(self):
        """Dismiss only Reginald's mainland dialogue and wait out the walk to the guide."""
        deadline = time.monotonic() + GUIDE_TIMEOUT
        last, since = None, time.monotonic()
        dismissed = 0
        while time.monotonic() < deadline:
            here = self.refresh()
            ForegroundGame._free(self)
            if self.reader.tutorial_dialog == TutorialDialog.GUIDE:
                if (
                    distance(here, LUMBRIDGE.center) > GUIDE_RADIUS
                    or not self.reader.lodestone_unlocks & LUMBRIDGE.flag
                ):
                    raise BlockedError("Unexpected location for Reginald's greeting")
                if dismissed >= MAX_GUIDE_DISMISSALS:
                    break
                self._press("Esc", 0.07, self.pause)
                dismissed += 1
                print("Closing Reginald's greeting.", flush=True)
                self.pause(1)
                last = None
            elif self.reader.tutorial_dialog != TutorialDialog.NONE:
                raise BlockedError("Unexpected dialogue after the tutorial")
            elif last != here:
                last, since = here, time.monotonic()
            elif time.monotonic() - since >= GUIDE_SETTLE_SECONDS:
                return
            self.pause(0.1)
        raise BlockedError("Reginald's greeting did not clear")

    def set_revolution(self):
        """Check the account setting before and after the verified action-bar menu selection."""
        self.refresh()
        if self.reader.revolution is True:
            print("Combat Mode: Revolution already active.", flush=True)
            return
        ForegroundGame._free(self)
        camera = self._camera()
        if not camera or self.reader.tutorial_dialog != TutorialDialog.NONE:
            raise BlockedError("Expected the unobstructed action bar")
        point = ACTION_BAR.point(camera)
        if self.reader.revolution_menu is False:
            action = self._hover(point, interface=True)
            actual = self.reader.pointer_component
            if action != ACTION_BAR.action or actual != ACTION_BAR.component:
                raise BlockedError(f"Action bar not confirmed (action {action}, control {actual})")
            self.world.check(self.identity[0])
            self._check()
            self.reader.check_result(self.click(self.reader.snapshot, 0, OPEN_MENU, *point))
            self._wait_ui(lambda: self.reader.revolution_menu is True, "action bar menu")
        self.refresh()
        camera = self._camera()
        if (
            self.reader.revolution_menu is not True
            or not camera
            or ACTION_BAR.point(camera) != point
        ):
            raise BlockedError("Cannot verify Combat Mode: Revolution")
        row = revolution_point(capture_client(self.window), camera, point)
        self._hover(row, interface=True)
        ForegroundGame._free(self)
        camera = self._camera()
        if (
            self.reader.revolution_menu is not True
            or not camera
            or ACTION_BAR.point(camera) != point
            or self.reader.tutorial_dialog != TutorialDialog.NONE
        ):
            raise BlockedError("Action bar menu changed")
        self._click(row)
        print("Selected Combat Mode: Revolution", flush=True)
        self._wait_ui(
            lambda: self.reader.revolution is True and self.reader.revolution_menu is False,
            "standard Revolution to become active",
        )

    def prepare_camera(self):
        """Raise and zoom out the fresh account's close-up camera over verified game ground."""
        self.refresh()
        ForegroundGame._free(self)
        if self.reader.tutorial_dialog != TutorialDialog.NONE:
            raise BlockedError("Expected a clear game scene")
        view = self._view()
        if view is None:
            raise BlockedError("Camera unavailable")
        if view.pitch < TRAVEL_PITCH:
            self._press("UP", TILT_SECONDS, self.pause)
            self.pause(0.6)
            self.refresh()
        camera = self._camera()
        if not camera:
            raise BlockedError("Camera unavailable")
        width, height = camera.physical_viewport_size
        for fraction in (0.65, 0.35, 0.57, 0.43):
            point = (
                camera.client_screen_x + round(width * fraction),
                camera.client_screen_y + height // 2,
            )
            if self._hover(point, interface=True) == WALK and self.reader.pointer_walk.tile.valid:
                break
        else:
            raise BlockedError("Could not verify clear ground for camera zoom")
        event = Input(
            INPUT_MOUSE, InputData(mouse=MouseInput(data=-WHEEL_DELTA, flags=MOUSE_WHEEL))
        )
        for step in range(ZOOM_OUT_STEPS):
            self._check()
            self._require_cursor(point)
            if step % ZOOM_CHECK_INTERVAL == 0:
                self.world.check(self.identity[0])
                self.refresh()
                ForegroundGame._free(self)
                if self.reader.tutorial_dialog != TutorialDialog.NONE:
                    raise BlockedError("Dialog appeared during zoom")
            if any(self.pressed(key) < 0 for key in (*MOUSE_BUTTONS, *USER_MODIFIERS)):
                raise BlockedError("Release held keys and mouse buttons")
            if self.send_input(1, ctypes.byref(event), ctypes.sizeof(event)) != 1:
                raise OSError("Zoom input rejected")
            self.pause(ZOOM_STEP_SECONDS)
        self.pause(1)

    def clear_map_tips(self):
        """Only follow Continue on the first-run hints beside the minimap."""
        if self.map_tips_done:
            return
        for tip in MAP_TIPS:
            self.refresh()
            camera = self._camera()
            if (
                not camera
                or self.reader.lodestone_open
                or self.reader.tutorial_dialog != TutorialDialog.NONE
            ):
                break
            point = tip.point(camera)
            action = self._hover(point, interface=True)
            if (
                action == tip.action
                and self.reader.pointer_component == tip.component
                and self.reader.tutorial_dialog == TutorialDialog.NONE
            ):
                ForegroundGame._free(self)
                self._click(point)
                print(f"Dismissed {tip.label}", flush=True)
                self.pause(1)
                if tip == MAP_TIPS[-1]:
                    self.map_tips_done = True

    def _interact(self, target, completed, label):
        """A tip can appear during the walk and block activation at the destination."""
        self.clear_map_tips()
        super()._interact(target, completed, label)

    def teleport(self, key, landing):
        """Check before Home and after landing, when a new tip can cover the walking route."""
        self.clear_map_tips()
        super().teleport(key, landing)
        self.clear_map_tips()

    def exchange(self):
        """Stop on the counter tile across from a live clerk without opening a trade."""
        self.progress()
        here = self.refresh()
        if here[0] in WILDERNESS_X and here[1] in WILDERNESS_Y:
            print("Leaving the Wilderness via Varrock.", flush=True)
            self.teleport(VARROCK.key, VARROCK.landing)
            here = self.refresh()
        target = clerk_counter(self.reader)
        if target is None:
            print("Travelling to the Grand Exchange.", flush=True)
            self._approach(EXCHANGE_ENTRANCE, EXCHANGE_RADIUS, via_flags={Flag.VARROCK})
            self._wait_ui(lambda: clerk_counter(self.reader) is not None, "Grand Exchange clerk")
            here = self.refresh()
            target = clerk_counter(self.reader)
        if target is None:
            raise BlockedError("Grand Exchange clerk no longer visible")
        if here != target:
            self.surface = self._map(0)
            self.walk(target, 0)
        here = self.refresh()
        if here != target or clerk_counter(self.reader) != here:
            raise BlockedError("Arrival at the Grand Exchange counter not confirmed")
        if self.reader.revolution is not True:
            raise BlockedError("Revolution no longer confirmed")
        print(f"At Grand Exchange clerk {here}. Combat Mode: Revolution.", flush=True)
        return True

    def run(self):
        """Complete onboarding once and resume any missing world-eligible defaults."""
        self.refresh()
        if at_start(self.reader):
            self.skip()
        if self.reader.tutorial_dialog == TutorialDialog.REWARD:
            self.click_control(REWARD)
            self._wait_ui(
                lambda: self.reader.tutorial_dialog in (TutorialDialog.NONE, TutorialDialog.GUIDE),
                "Learning the Ropes closure",
            )
            print("Tutorial complete in Lumbridge.", flush=True)
        self.travelling = True
        self.refresh()
        if self.reader.tutorial_dialog == TutorialDialog.GUIDE or (
            at_lumbridge(self.reader) and self.reader.lodestone_unlocks == LUMBRIDGE.flag
        ):
            self.clear_greeting()
        if self.reader.tutorial_dialog != TutorialDialog.NONE:
            raise BlockedError("Unexpected dialog before lodestone travel")
        self.set_revolution()
        pending = eligible(DEFAULTS, self.world.members, self.reader.lodestone_unlocks)
        print(f"{len(pending)} lodestones pending.", flush=True)
        failed = {}
        if pending:
            if self.reader.lodestone_unlocks == LUMBRIDGE.flag:
                self.prepare_camera()
            else:
                self.clear_map_tips()
            failed = self.unlock(DEFAULTS)
        x, y = self.refresh()
        remaining = eligible(DEFAULTS, self.world.members, self.reader.lodestone_unlocks)
        if not remaining:
            return self.exchange()
        if (
            BY_FLAG[WILDERNESS] in pending
            and x in WILDERNESS_X
            and y in WILDERNESS_Y
            and self.reader.lodestone_unlocks & LUMBRIDGE.flag
        ):
            print("Returning to Lumbridge from the Wilderness.", flush=True)
            self.teleport(LUMBRIDGE.key, LUMBRIDGE.landing)
        for stone in remaining:
            if stone not in failed:
                self.report(stone, "Not confirmed")
        print(f"{len(remaining)} lodestones remaining.", flush=True)
        return False


def main(argv=None):
    """Run the fresh character sequence with F12 and a no-input check mode."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, help="specific RuneScape process")
    parser.add_argument("--check", action="store_true", help="inspect only, without input")
    parser.add_argument("--duration", type=int, default=0, help="maximum seconds, 0 for no limit")
    args = parser.parse_args(argv)
    if args.duration < 0:
        parser.error("--duration must be nonnegative")

    def report(stone, message):
        print(f"{stone.name}: {message}", flush=True)

    try:
        deadline = time.monotonic() + args.duration if args.duration else float("inf")
        with native.Reader(args.pid, worker_hz=0) as reader:
            reader.sample()
            if not reader.position.valid:
                raise RuntimeError("No player tile. Log in using Compatibility Mode.")
            world = detect_world(reader.info.pid)
            print(world.label.replace("·", "/"), as_tile(reader.position), flush=True)
            if args.check:
                print(
                    "Revolution:",
                    {True: "active", False: "inactive", None: "unknown"}[reader.revolution],
                )
                if at_start(reader):
                    print("Tutorial Island")
                elif reader.lodestone_unlocks is None:
                    raise RuntimeError("No tutorial guide or lodestone state")
                else:
                    if reader.tutorial_dialog == TutorialDialog.REWARD:
                        print("Learning the Ropes reward open")
                    elif reader.tutorial_dialog == TutorialDialog.GUIDE:
                        print("Reginald's greeting open")
                    pending = eligible(DEFAULTS, world.members, reader.lodestone_unlocks)
                    print(f"{len(pending)} lodestones pending.")
                    if not pending:
                        print(
                            "At Grand Exchange clerk."
                            if clerk_counter(reader) == as_tile(reader.position)
                            else "Grand Exchange visit pending."
                        )
                    for stone in pending:
                        report(stone, "Pending")
                return 0
            with TutorialGame(reader, world, deadline, threading.Event(), report) as game:
                return 0 if game.run() else 1
    except (KeyboardInterrupt, StopRequestedError):
        print("Stopped.", flush=True)
        return 130
    except ERRORS as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
