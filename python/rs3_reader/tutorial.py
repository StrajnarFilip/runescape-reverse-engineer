"""Skip Tutorial Island on a fresh RS3 character and run the lodestone unlocker."""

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
)
from .gathering_travel import BUTTON, LANDING_RADIUS
from .lodestone_travel import WILDERNESS, WILDERNESS_X, WILDERNESS_Y, UnlockGame
from .lodestone_unlocker import ERRORS
from .lodestone_world import detect_world
from .lodestones import BY_FLAG, DEFAULTS, Flag, eligible
from .native import TutorialDialog
from .rotation_keys import USER_MODIFIERS, Input, InputData, MouseInput

GUIDE = "Reginald the Gielinor Guide"
LUMBRIDGE = BY_FLAG[Flag.LUMBRIDGE]
EXIT_TIMEOUT = 45
CONTINUE_ACTION = 30
MOUSE_WHEEL = 0x0800
WHEEL_DELTA = 120
ZOOM_OUT_STEPS = 54
ZOOM_CHECK_INTERVAL = 6
ZOOM_STEP_SECONDS = 0.06
TILT_SECONDS = 1.5
TRAVEL_PITCH = 65
TIP_BUTTON = (955, 17, -1)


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
MAP_TIPS = (
    Control("Minimap tip", TIP_BUTTON, (-229, 434), anchor=(1, 0)),
    Control("World map tip", TIP_BUTTON, (-236, 394), anchor=(1, 0)),
)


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


class TutorialGame(UnlockGame):
    """Share one pinned game window and F12 stop across the tutorial and the unlocker."""

    travelling = False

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

    def teleport(self, key, landing):
        """The map tips can allow walking while blocking the Home button."""
        self.clear_map_tips()
        super().teleport(key, landing)

    def run(self):
        """Complete onboarding once and resume any missing world-eligible defaults."""
        self.refresh()
        if at_start(self.reader):
            self.skip()
        if self.reader.tutorial_dialog == TutorialDialog.REWARD:
            self.click_control(REWARD)
            self._wait_ui(
                lambda: self.reader.tutorial_dialog == TutorialDialog.NONE,
                "Learning the Ropes closure",
            )
            print("Tutorial complete in Lumbridge.", flush=True)
        self.travelling = True
        self.refresh()
        if self.reader.tutorial_dialog != TutorialDialog.NONE:
            raise BlockedError("Unexpected dialog before lodestone travel")
        pending = eligible(DEFAULTS, self.world.members, self.reader.lodestone_unlocks)
        print(f"{len(pending)} lodestones pending.", flush=True)
        if not pending:
            return True
        if self.reader.lodestone_unlocks == LUMBRIDGE.flag:
            self.prepare_camera()
        else:
            self.clear_map_tips()
        failed = self.unlock(DEFAULTS)
        x, y = self.refresh()
        if (
            BY_FLAG[WILDERNESS] in pending
            and x in WILDERNESS_X
            and y in WILDERNESS_Y
            and self.reader.lodestone_unlocks & LUMBRIDGE.flag
        ):
            print("Returning to Lumbridge from the Wilderness.", flush=True)
            self.teleport(LUMBRIDGE.key, LUMBRIDGE.landing)
        self.refresh()
        remaining = eligible(DEFAULTS, self.world.members, self.reader.lodestone_unlocks)
        for stone in remaining:
            if stone not in failed:
                self.report(stone, "Not confirmed")
        print(f"{len(remaining)} lodestones remaining.", flush=True)
        return not remaining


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
                if at_start(reader):
                    print("Tutorial Island")
                elif reader.lodestone_unlocks is None:
                    raise RuntimeError("No tutorial guide or lodestone state")
                else:
                    if reader.tutorial_dialog == TutorialDialog.REWARD:
                        print("Learning the Ropes reward open")
                    pending = eligible(DEFAULTS, world.members, reader.lodestone_unlocks)
                    print(f"{len(pending)} lodestones pending.")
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
