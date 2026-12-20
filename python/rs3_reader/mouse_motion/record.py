"""Visible controls for collecting real clicks inside a single Windows application."""

import os
import queue
import sqlite3
import time
import tkinter as tk
from tkinter import messagebox

from .capture import CLIENT_EXE, PAUSE, STOP, Capture, Desktop
from .clicks import CLICK_ROOT, ClickFile
from .train import read_session

BG, PANEL, BUTTON = "#0c131d", "#141f2d", "#27384b"
TEXT, MUTED, MINT, AMBER, RED = "#f3f6fb", "#acbfd4", "#6debca", "#ffc583", "#ff947c"
FONT = "Segoe UI"
ACTIVITIES = ("Mixed", "Combat", "Gathering", "Banking", "Travel", "Other")
PICK_SECONDS = 4
UPDATE_MS = 100
BATCH_SIZE = 4096


class Recorder:
    """Keep window selection, recording, and finalization explicit and separate."""

    def __init__(self, root, desktop, directory=CLICK_ROOT):
        self.root, self.desktop, self.directory = root, desktop, directory
        self.target = self.worker = self.file = self.saved = None
        self.closing = False
        self.failure = None
        self.scale = min(2, max(1, root.winfo_fpixels("1i") / 96))
        root.title("Click recorder")
        root.configure(bg=BG, padx=self.px(24), pady=self.px(22))
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        heading = tk.Frame(root, bg=BG)
        heading.pack(fill="x")
        self.label(heading, "Click recorder", 25, TEXT, True).pack(side="left")
        self.status = self.label(heading, "Ready", 15, MINT, True)
        self.status.pack(side="right")
        self.note = self.label(root, "", 14, MUTED)
        self.note.configure(anchor="w", justify="left", wraplength=self.px(432), height=3)
        self.note.pack(fill="x", pady=self.px(6))

        settings = tk.Frame(root, bg=PANEL, padx=self.px(16), pady=self.px(12))
        settings.pack(fill="x")
        target_row = tk.Frame(settings, bg=PANEL)
        target_row.pack(fill="x")
        self.target_name = self.label(target_row, "", 15, TEXT, True)
        self.target_name.configure(anchor="w", wraplength=self.px(250))
        self.target_name.pack(side="left")
        self.pick = self.button(target_row, "Pick window", self.select)
        self.pick.pack(side="right")
        activity_row = tk.Frame(settings, bg=PANEL)
        activity_row.pack(fill="x", pady=(self.px(10), 0))
        self.label(activity_row, "Activity", 14, MUTED).pack(side="left")
        self.activity = tk.StringVar(value=ACTIVITIES[0])
        self.menu = tk.OptionMenu(activity_row, self.activity, *ACTIVITIES)
        self.menu.configure(
            font=(FONT, -self.px(14)), width=13, bg=BUTTON, fg=TEXT, bd=0, highlightthickness=0
        )
        self.menu.pack(side="right")

        totals = tk.Frame(root, bg=BG)
        totals.pack(fill="x", pady=self.px(20))
        self.totals = {}
        for index, title in enumerate(("Clicks", "Approaches", "Drags", "Elapsed")):
            totals.columnconfigure(index, weight=1, uniform="stats", minsize=self.px(110))
            self.label(totals, title, 13, MUTED).grid(row=0, column=index)
            initial = "00:00" if title == "Elapsed" else "0"
            value = self.label(totals, initial, 21, TEXT, True)
            value.grid(row=1, column=index)
            self.totals[title] = value
        self.actions = tk.Frame(root, bg=BG)
        self.actions.pack(fill="x")
        self.shortcuts = self.label(root, "", 13, MUTED)
        self.shortcuts.pack(pady=(self.px(14), 0))
        self._idle_actions()
        self._show_target()

    def px(self, value):
        """Scale UI dimensions independently of physical mouse coordinates."""
        return round(value * self.scale)

    def label(self, parent, text, size, color, bold=False):
        """Create a label in the parent's color."""
        return tk.Label(
            parent,
            text=text,
            bg=parent["bg"],
            fg=color,
            font=(FONT, -self.px(size), "bold" if bold else "normal"),
            bd=0,
            padx=0,
            pady=0,
        )

    def button(self, parent, text, command, primary=False):
        """Create a recorder action."""
        return tk.Button(
            parent,
            text=text,
            command=command,
            font=(FONT, -self.px(14), "bold"),
            bg=MINT if primary else BUTTON,
            fg=BG if primary else TEXT,
            activebackground="#9ef7df" if primary else "#40546a",
            activeforeground=BG if primary else TEXT,
            bd=0,
            relief="flat",
            padx=self.px(14),
            pady=self.px(8),
            cursor="hand2",
        )

    def _idle_actions(self):
        for widget in self.actions.winfo_children():
            widget.destroy()
        self.start_button = self.button(self.actions, "Start recording", self.start, True)
        self.start_button.pack(side="left", expand=True, fill="x")
        if self.saved:
            self.button(self.actions, "Open folder", lambda: os.startfile(self.saved.parent)).pack(
                side="left", padx=(self.px(10), 0)
            )
        self.pick.configure(state="normal")
        self.menu.configure(state="normal")
        self.shortcuts.configure(text="Local SQLite   ·   Mouse events only   ·   No screenshots")

    def _show_target(self):
        if self.target:
            self.target_name.configure(text=f"{self.target.application}   ·   {self.target.pid}")
            self.pick.configure(text="Use RuneScape")
        else:
            self.target_name.configure(text="RuneScape   ·   auto")
            self.pick.configure(text="Pick window")
        self.note.configure(
            text=(
                "Start recording, then switch to the chosen window. Only movements and "
                "clicks inside that window are saved while it has focus."
            )
        )

    def select(self):
        """Select another window by focusing it during a countdown. This never starts capture."""
        if self.target:
            self.target = None
            self._show_target()
            return
        self.pick.configure(state="disabled")
        self.start_button.configure(state="disabled")
        self._countdown(PICK_SECONDS)

    def _countdown(self, seconds):
        if seconds:
            self.note.configure(
                text=(
                    f"Switch to the window you want to record within {seconds} s. "
                    "Then return here to confirm and start."
                )
            )
            self.root.after(1000, self._countdown, seconds - 1)
            return
        self.target = self.desktop.current()
        self._show_target()
        if not self.target:
            self.note.configure(text="No other window selected. Try Pick window again.")
        self.pick.configure(state="normal")
        self.start_button.configure(state="normal")

    def start(self):
        """Start a new private session without modifying earlier datasets or the model."""
        application = self.target.application if self.target else CLIENT_EXE
        if self.target and self.desktop.pid(self.target.window) != self.target.pid:
            self.target = None
            self._show_target()
            self.note.configure(text="The selected window closed. Pick a window again.")
            return
        try:
            self.file = ClickFile(self.directory, application, self.activity.get())
        except (OSError, sqlite3.Error) as error:
            messagebox.showerror("Could not start recording", str(error), parent=self.root)
            return
        self.failure = None
        self.worker = Capture(self.target, self.file.zero)
        self.pick.configure(state="disabled")
        self.menu.configure(state="disabled")
        for widget in self.actions.winfo_children():
            widget.destroy()
        self.pause = self.button(self.actions, "Pause", self.worker.toggle_requested.set)
        self.pause.pack(side="left", fill="x", expand=True, padx=(0, self.px(10)))
        self.button(self.actions, "Stop and save", self.worker.stop_requested.set, True).pack(
            side="left", fill="x", expand=True
        )
        self.worker.start()
        self._tick()

    def _tick(self):
        worker = self.worker
        stopped = not worker.is_alive()
        batch = []
        for _ in range(BATCH_SIZE):
            try:
                batch.append(worker.pending.get_nowait())
            except queue.Empty:
                break
        if batch and not self.failure:
            try:
                self.file.write(batch)
            except sqlite3.Error as error:
                self.failure = str(error)
                worker.stop_requested.set()
        counts = self.file.counts
        elapsed = (time.perf_counter_ns() - self.file.zero) // 1_000_000_000
        self.totals["Elapsed"].configure(text=f"{elapsed // 60:02d}:{elapsed % 60:02d}")
        for name, key in (("Clicks", "click"), ("Approaches", "approaches"), ("Drags", "drag")):
            self.totals[name].configure(text=f"{counts[key]:,}")
        if stopped and worker.pending.empty():
            self._finish()
            return
        status = "Saving" if worker.stop_requested.is_set() else worker.status
        self.status.configure(text=status, fg=RED if status == "Recording" else AMBER)
        self.root.title(f"{status}  •  Click recorder")
        self.pause.configure(text="Resume" if worker.paused else "Pause")
        if worker.target:
            self.target_name.configure(
                text=f"{worker.target.application}   ·   {worker.target.pid}"
            )
        self.note.configure(
            text={
                "Recording": "Recording inside the selected window. Switch away to suspend.",
                "Paused": "Capture is off. Resume when you are ready.",
                "Outside window": "Move the pointer back into the selected window to continue.",
                "Saving": "Finishing the current SQLite file.",
            }.get(status, "Focus the selected application to record. Other windows are excluded.")
        )
        hints = [
            f"Ctrl+Shift+{key}  {label}"
            if action in worker.shortcuts
            else f"{key} shortcut unavailable"
            for action, key, label in ((PAUSE, "F8", "pause / resume"), (STOP, "F9", "stop"))
        ]
        self.shortcuts.configure(text="     ·     ".join(hints))
        self.root.after(UPDATE_MS if len(batch) < BATCH_SIZE else 1, self._tick)

    def _finish(self):
        failure = self.failure or self.worker.error
        self.worker = None
        self.saved = self.file.path
        try:
            if self.failure:
                self.file.db.close()
            else:
                self.saved = self.file.close(failure)
        except (OSError, sqlite3.Error) as error:
            failure = str(error)
        self.file = None
        self.root.title("Click recorder")
        if failure:
            messagebox.showerror(
                "Capture interrupted", f"{failure}\nCheck {self.saved}", parent=self.root
            )
        if self.closing:
            self.root.destroy()
            return
        self._idle_actions()
        self._show_target()
        self.status.configure(
            text="Interrupted" if failure else "Saved", fg=RED if failure else MINT
        )
        if failure:
            self.note.configure(
                text="The session is incomplete. Earlier committed events remain local."
            )
            return
        try:
            count = len(read_session(self.saved))
            summary = f"{count:,} {'movement' if count == 1 else 'movements'} passed the filters."
        except (OSError, ValueError, sqlite3.Error):
            summary = "Could not check training eligibility."
        self.note.configure(text=f"{summary}\n{self.saved.parent.name} / {self.saved.name}")

    def close(self):
        """Drain any queued events before closing the database and window."""
        if self.worker:
            self.closing = True
            self.worker.stop_requested.set()
        else:
            self.root.destroy()


def main():
    """Open the recorder in the idle state."""
    desktop = Desktop()
    root = tk.Tk()
    Recorder(root, desktop)
    root.mainloop()


if __name__ == "__main__":
    main()
