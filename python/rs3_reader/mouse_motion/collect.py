"""Run a local target-pointing study. No desktop hooks or generated input."""

from __future__ import annotations

import argparse
import ctypes
import math
import os
import random
import sqlite3
import time
import tkinter as tk
from pathlib import Path
from statistics import median
from tkinter import messagebox

from .study import (
    PRACTICE_COUNT,
    RING_RADIUS,
    ROUND_SIZE,
    STUDY_ROOT,
    Field,
    StudyFile,
    Trial,
    make_round,
)
from .train import read_session

BACKGROUND, PANEL, LINE = "#0c131d", "#141f2d", "#2a394a"
TEXT, MUTED, MINT, AMBER = "#f3f6fb", "#a9bad0", "#6debca", "#ffc583"
FONT = "Segoe UI"
TIMEOUT_MS = 30_000
NS_PER_MS = 1_000_000
DEFAULT_ROUNDS = 3
DPI_PER_MONITOR_V2 = -4


def _disk(canvas, x, y, radius, fill, outline="", width=0):
    canvas.create_oval(
        x - radius, y - radius, x + radius, y + radius, fill=fill, outline=outline, width=width
    )


class StudyApp:
    """Keep practice, manual target acquisition and between-round breaks separate."""

    def __init__(self, root, directory):
        self.root = root
        self.directory = directory
        self.rounds = DEFAULT_ROUNDS
        self.file = None
        self.trial = None
        self.timeout = None
        self.mode = "home"
        self.primary = None
        self.scale = min(2, max(1, root.winfo_fpixels("1i") / 96))
        root.title("Mouse motion  •  Pointing study")
        root.configure(bg=BACKGROUND)
        root.minsize(self.px(680), self.px(530))
        root.geometry(f"{self.px(820)}x{self.px(600)}")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda _: self.pause())
        root.bind("<Return>", self._enter)
        root.bind("<FocusOut>", lambda _: root.after_idle(self._check_focus))
        self.page = tk.Frame(root, bg=BACKGROUND)
        self.session = tk.Frame(root, bg=BACKGROUND)
        header = tk.Frame(self.session, bg=PANEL, padx=self.px(24), pady=self.px(14))
        header.pack(fill="x")
        self.counter = self.label(header, "", 15, MINT, bold=True)
        self.counter.pack(side="left")
        self.button(header, "Pause   Esc", self.pause).pack(side="right")
        self.prompt = self.label(header, "", 18, TEXT, bold=True)
        self.prompt.pack(expand=True)
        self.progress = tk.Frame(self.session, height=self.px(3), bg=LINE)
        self.progress.pack(fill="x")
        self.bar = tk.Frame(self.progress, bg=MINT)
        self.canvas = tk.Canvas(self.session, bg=BACKGROUND, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<Motion>", self.motion)
        self.canvas.bind("<Leave>", self._leave)
        self.canvas.bind("<Configure>", self._resize)
        for event in ("<ButtonPress-2>", "<ButtonPress-3>", "<MouseWheel>"):
            self.canvas.bind(event, lambda _: self.pause())
        self.home()

    def px(self, value):
        """Scale only the interface chrome. Study distances stay in physical pixels."""
        return round(value * self.scale)

    def label(self, parent, text, size, color=TEXT, *, bold=False):
        """Create a label in the current surface color."""
        return tk.Label(
            parent,
            text=text,
            bg=parent["bg"],
            fg=color,
            bd=0,
            padx=0,
            pady=0,
            font=(FONT, -self.px(size), "bold" if bold else "normal"),
        )

    def button(self, parent, text, command, *, primary=False):
        """Use consistent keyboard-focusable native Tk actions."""
        return tk.Button(
            parent,
            text=text,
            command=command,
            cursor="hand2",
            relief="flat",
            bd=0,
            bg=MINT if primary else LINE,
            fg=BACKGROUND if primary else TEXT,
            activebackground="#9ef7df" if primary else "#40546a",
            activeforeground=BACKGROUND if primary else TEXT,
            font=(FONT, -self.px(15), "bold"),
            padx=self.px(18),
            pady=self.px(9),
        )

    def _page(self, mode, eyebrow, title, detail):
        self._discard()
        self.mode = mode
        self.primary = None
        self.session.pack_forget()
        for widget in self.page.winfo_children():
            widget.destroy()
        self.page.place(relx=0.5, rely=0.5, anchor="center")
        self.label(self.page, eyebrow, 13, MINT, bold=True).pack()
        self.label(self.page, title, 36, bold=True).pack(pady=self.px(8))
        self.label(self.page, detail, 16, MUTED).pack()

    def _actions(self, text, command, secondary=None):
        row = tk.Frame(self.page, bg=BACKGROUND)
        row.pack(pady=(self.px(22), self.px(10)))
        self.primary = command
        self.button(row, text, command, primary=True).pack(side="left")
        if secondary:
            self.button(row, *secondary).pack(side="left", padx=(self.px(10), 0))

    def _enter(self, event):
        if isinstance(event.widget, tk.Button):
            event.widget.invoke()
        elif self.primary:
            self.primary()
        return "break"

    def home(self):
        """Show instructions and session length before collecting anything."""
        self._page(
            "home",
            "MOUSE MOTION",
            "Pointing study",
            "Move at your normal pace. There is no speed goal.",
        )
        draw = tk.Canvas(
            self.page, width=self.px(590), height=self.px(144), bg=PANEL, bd=0, highlightthickness=0
        )
        draw.pack(pady=self.px(22))
        for index in range(1, 25):
            fraction = index / 25
            x = self.px(115 + 360 * fraction)
            y = self.px(60 - 25 * math.sin(math.pi * fraction))
            _disk(draw, x, y, self.px(1.6), "#4b687d")
        _disk(draw, self.px(115), self.px(60), self.px(24), PANEL, AMBER, self.px(3))
        _disk(draw, self.px(475), self.px(60), self.px(22), MINT)
        for center, title in ((115, "1   Click the ring"), (475, "2   Click the filled target")):
            draw.create_text(
                self.px(center),
                self.px(110),
                text=title,
                fill=TEXT,
                font=(FONT, -self.px(15), "bold"),
            )
        row = tk.Frame(self.page, bg=BACKGROUND)
        row.pack()
        choices = {}

        def choose(rounds):
            self.rounds = rounds
            for count, button in choices.items():
                button.configure(
                    fg=MINT if count == rounds else MUTED,
                    bg="#163a3b" if count == rounds else PANEL,
                )
            description.configure(
                text=(
                    f"{PRACTICE_COUNT} practice targets  ·  {rounds} "
                    f"{'round' if rounds == 1 else 'rounds'} of {ROUND_SIZE}"
                )
            )

        for count in (1, 3, 5):
            button = self.button(row, f"{count * ROUND_SIZE} targets", lambda n=count: choose(n))
            button.pack(side="left", padx=self.px(4))
            choices[count] = button
        description = self.label(self.page, "", 14, MUTED)
        description.pack(pady=(self.px(10), 0))
        choose(self.rounds)
        self._actions("Start practice", self.practice)
        self.label(
            self.page, "Only measured reaches inside this window are saved locally.", 13, MUTED
        ).pack()

    def practice(self):
        """Maximize on the selected monitor and rehearse without writing any files."""
        self.seed = random.SystemRandom().getrandbits(63)
        self.rng = random.Random(self.seed)
        self.schedule = make_round(self.rng)[:PRACTICE_COUNT]
        self.outcomes = []
        self.warmup = True
        self.index = 0
        if os.name == "nt":
            self.root.state("zoomed")
        self.resume()

    def begin(self):
        """Create a fresh SQLite file only after explicit confirmation to record."""
        try:
            self.file = StudyFile(self.directory, self.rounds, self.seed)
        except (OSError, sqlite3.Error) as error:
            self._error(error)
            return
        self.schedule = [trial for _ in range(self.rounds) for trial in make_round(self.rng)]
        self.warmup = False
        self.index = 0
        self.resume()

    def resume(self):
        """Restart the unscored condition at a new ring after any interruption."""
        self.mode = "preparing"
        self.primary = None
        self.page.place_forget()
        self.session.pack(fill="both", expand=True)
        self.canvas.focus_set()
        self.root.update_idletasks()
        self._ring()

    def _bounds(self):
        canvas = self.canvas
        return Field(
            canvas.winfo_rootx(), canvas.winfo_rooty(), canvas.winfo_width(), canvas.winfo_height()
        )

    def _ring(self):
        self.field = self._bounds()
        self.mode = "ring"
        self.armed = False
        try:
            self.center, self.delta = self.field.place(self.schedule[self.index], self.rng)
        except ValueError as error:
            self.pause(str(error))
            return
        if self.warmup:
            count = f"Practice    {self.index + 1} / {PRACTICE_COUNT}"
        else:
            block, offset = divmod(self.index, ROUND_SIZE)
            count = f"Round {block + 1} of {self.rounds}     ·     {offset + 1} / {ROUND_SIZE}"
        feedback = ""
        if self.index:
            feedback = "Hit     ·     " if self.last_hit else "Miss     ·     "
        self.counter.configure(text=count)
        self.bar.place(x=0, y=0, relwidth=self.index / len(self.schedule), relheight=1)
        self.prompt.configure(text=feedback + "Click the ring", fg=AMBER)
        self.canvas.delete("all")
        x, y = self.center
        _disk(
            self.canvas, x - self.field.left, y - self.field.top, RING_RADIUS, BACKGROUND, AMBER, 4
        )

    def _now(self):
        return self.file.now() if self.file else time.perf_counter_ns()

    def _inside(self, event):
        return 0 <= event.x < self.field.width and 0 <= event.y < self.field.height

    def press(self, event):
        """Arm a ring or finish the current trial on the first target press, hit or miss."""
        moment = self._now()
        click = (event.x_root, event.y_root)
        if self.mode == "ring":
            self.armed = math.dist(click, self.center) <= RING_RADIUS
        elif self.mode == "target":
            if not self._inside(event) or self._bounds() != self.field:
                self.pause()
                return
            trial = self.trial
            self._discard()
            self.last_hit = trial.hit(click)
            if not self.warmup:
                try:
                    self.file.record(trial, click, moment)
                except sqlite3.Error as error:
                    self._error(error)
                    return
                self.outcomes.append((self.last_hit, (moment - trial.cue_ns) / NS_PER_MS))
            self.index += 1
            if self.index == len(self.schedule):
                if self.warmup:
                    self._page(
                        "ready",
                        "PRACTICE COMPLETE",
                        "Ready to record?",
                        "Practice is discarded. Each first click counts, including misses.",
                    )
                    self._actions("Start recording", self.begin, ("Back", self.home))
                else:
                    self.finish()
            elif not self.warmup and self.index % ROUND_SIZE == 0:
                self._page("break", "ROUND SAVED", "Take a break", self._summary())
                self._actions("Next round", self.resume, ("Stop and save", self.finish))
            else:
                self._ring()

    def release(self, event):
        """Reveal a target relative to the actual release point, then start the clock."""
        if self.mode != "ring" or not self.armed:
            return
        self.armed = False
        start = (event.x_root, event.y_root)
        if math.dist(start, self.center) > RING_RADIUS:
            return
        if self._bounds() != self.field:
            self._ring()
            return
        condition = self.schedule[self.index]
        x, y = start[0] + self.delta[0], start[1] + self.delta[1]
        self.prompt.configure(text="Click the filled target", fg=MINT)
        self.canvas.delete("all")
        _disk(self.canvas, x - self.field.left, y - self.field.top, condition.diameter // 2, MINT)
        self.canvas.update_idletasks()
        self.trial = Trial(condition, start, (x, y), self._now())
        self.mode = "target"
        self.timeout = self.root.after(TIMEOUT_MS, self.pause)

    def motion(self, event):
        """Buffer in-window samples only during the current reach."""
        if self.mode == "target" and self._inside(event):
            self.trial.move(self._now(), event.x_root, event.y_root, event.time)

    def _summary(self):
        if not self.outcomes:
            return "No measured trials yet."
        hits = sum(hit for hit, _ in self.outcomes)
        duration = median(ms for _, ms in self.outcomes)
        return (
            f"{hits} hits in {len(self.outcomes)} trials   ·   "
            f"Median cue to click {duration:.0f} ms"
        )

    def _discard(self):
        if self.timeout is not None:
            self.root.after_cancel(self.timeout)
            self.timeout = None
        self.trial = None
        self.armed = False

    def _check_focus(self):
        if self.root.focus_displayof() is None:
            self.pause()

    def _leave(self, _event):
        if self.mode == "target":
            self.pause()

    def _resize(self, _event):
        if self.mode in ("ring", "target") and self._bounds() != self.field:
            self.pause("Window changed. Resume to repeat this target.")

    def pause(self, detail=None):
        """Drop the unfinished attempt. Never combine samples across interruptions."""
        if self.mode not in ("ring", "target"):
            return
        self._page(
            "paused",
            "PRACTICE" if self.warmup else "RECORDING PAUSED",
            "Paused",
            detail or "Resume to restart the current trial at the ring.",
        )
        stop = ("Back", self.home) if self.warmup else ("Stop and save", self.finish)
        self._actions("Resume", self.resume, stop)

    def finish(self):
        """Leave completed trials on disk and show the actual session location."""
        study, self.file = self.file, None
        try:
            path = study.close()
        except (OSError, sqlite3.Error) as error:
            self._error(error)
            return
        title = "Session complete" if self.index == len(self.schedule) else "Partial session saved"
        self._page("summary", "MOUSE MOTION", title, self._summary())
        if self.index == len(self.schedule):
            try:
                status = f"{len(read_session(path))} movements passed the training filters"
            except (OSError, sqlite3.Error, ValueError):
                status = "Session saved. Could not check training eligibility."
            self.label(self.page, status, 15, MINT).pack(pady=(self.px(12), 0))
        self.label(self.page, path.parent.name + " / " + path.name, 14, MUTED).pack(pady=12)
        self._actions("Open folder", lambda: os.startfile(path.parent), ("New session", self.home))
        self.button(self.page, "Close", self.close).pack()

    def _error(self, error):
        self._discard()
        if self.file:
            self.file.connection.close()
            self.file = None
        self._page("error", "STORAGE ERROR", "Recording stopped", "Check the output folder.")
        self._actions("Back", self.home)
        messagebox.showerror("Could not save the session", str(error), parent=self.root)

    def close(self):
        """Save prior completed attempts on window close."""
        self._discard()
        if self.file:
            try:
                self.file.close()
            except (OSError, sqlite3.Error) as error:
                messagebox.showerror("Could not close the session", str(error), parent=self.root)
        self.root.destroy()


def main():
    """Launch the Windows study on the same physical coordinate system as playback."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=STUDY_ROOT)
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("The pointing study requires Windows.")
    set_dpi = ctypes.WinDLL("user32", use_last_error=True).SetThreadDpiAwarenessContext
    set_dpi.restype = ctypes.c_void_p
    set_dpi.argtypes = [ctypes.c_void_p]
    if not set_dpi(DPI_PER_MONITOR_V2):
        raise ctypes.WinError(ctypes.get_last_error())
    root = tk.Tk()
    StudyApp(root, args.output_dir)
    root.mainloop()


if __name__ == "__main__":
    main()
