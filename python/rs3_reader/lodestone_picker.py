"""Small Tk picker. Only the worker thread reads the client or sends foreground input."""

from __future__ import annotations

import queue
import struct
import threading
import tkinter as tk
from http.client import HTTPException
from urllib.parse import quote
from urllib.request import Request, urlopen

from . import native
from .gathering import StopRequestedError
from .lodestone_unlocker import ERRORS, execute, inspect
from .lodestones import DEFAULTS, STONES, Flag, eligible

INK, PANEL, EDGE = "#0e1925", "#182837", "#2c4151"
TEXT, DIM, GOLD, MINT = "#f3f5ef", "#95aabd", "#f7c874", "#6de3cd"
SELECTED, ACCENT, ERROR = "#153d42", "#388f85", "#ff947c"
COLUMNS = 5
NAMES = {Flag.FREMENNIK: "Fremennik", Flag.WILDERNESS_CRATER: "Wilderness"}
FONT = "Segoe UI"
SYMBOL = "Segoe UI Symbol"
ICON_DIRECTORY = native.REPOSITORY_ROOT / "build" / "lodestone-icons"
ICON_LIMIT = 64 * 1024
ICON_WIDTH = 32
ICON_HEIGHT_LIMIT = 48
ICON_AGENT = "RS3LodestonePicker/1.0 (https://github.com/StrajnarFilip/runescape-reverse-engineer)"


def icon_bytes(stone, directory=ICON_DIRECTORY):
    """Cache only small PNG thumbnails from the RuneScape Wiki Lodestone Network table."""
    path = directory / (stone.slug + ".png")
    if path.is_file():
        with path.open("rb") as stream:
            data = stream.read(ICON_LIMIT + 1)
        if valid_icon(data):
            return data
    name = quote(stone.name.replace(" ", "_") + "_lodestone_icon.png")
    url = f"https://runescape.wiki/images/thumb/{name}/{ICON_WIDTH}px-{name}"
    with urlopen(Request(url, headers={"User-Agent": ICON_AGENT}), timeout=5) as response:
        data = response.read(ICON_LIMIT + 1)
    if not valid_icon(data):
        raise ValueError(f"Invalid thumbnail for {stone.name}")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError:
        pass  # A read-only checkout can still display the icon this session.
    return data


def valid_icon(data):
    """Bound the file and canvas dimensions before handing a thumbnail to Tk."""
    if not 24 <= len(data) <= ICON_LIMIT or not data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"):
        return False
    width, height = struct.unpack_from(">II", data, 16)
    return width == ICON_WIDTH and 0 < height <= ICON_HEIGHT_LIMIT and data[-8:-4] == b"IEND"


def load_icons(events, closed):
    """Keep downloads off the UI thread and fall back to symbols when offline."""
    for stone in STONES:
        if closed.is_set():
            return
        try:
            events.put(("icon", stone, icon_bytes(stone)))
        except (OSError, ValueError, HTTPException):
            continue


class Picker:
    """Track user choices separately from temporary world and account restrictions."""

    def __init__(self, root, pid, duration):
        self.root, self.pid, self.duration = root, pid, duration
        self.account = None
        self.selected = set(DEFAULTS)
        self.busy = False
        self.closing = False
        self.stop = threading.Event()
        self.closed = threading.Event()
        self.icons = {}
        self.events = queue.SimpleQueue()
        self.results = {}
        self.status = ""
        root.title("Lodestones")
        root.configure(bg=INK, padx=16, pady=14)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda _: self.close())
        header = tk.Frame(root, bg=INK)
        header.pack(fill="x", pady=(0, 10))
        self.world = tk.Label(header, bg=INK, fg=TEXT, font=(FONT, -16, "bold"))
        self.world.pack(side="left")
        self.tools = []
        for glyph, hint, command in (
            ("↻", "Refresh account and world", self.refresh),
            ("□", "Clear selection", lambda: self.choose(())),
            ("☑", "Select all", lambda: self.choose(STONES)),
            ("✦", "No quest required", lambda: self.choose(DEFAULTS)),
        ):
            button = self.button(header, glyph, command, PANEL, TEXT)
            button.configure(width=3)
            button.pack(side="right", padx=(6, 0))
            self.hint(button, lambda hint=hint: hint)
            self.tools.append(button)
        self.grid = tk.Frame(root, bg=INK)
        self.grid.pack()
        self.cards = {}
        for stone in STONES:
            card = tk.Canvas(
                self.grid,
                width=108,
                height=76,
                bd=0,
                highlightthickness=1,
                highlightcolor=GOLD,
                takefocus=1,
            )
            for event in ("<Button-1>", "<space>", "<Return>"):
                card.bind(event, lambda _, s=stone: self.toggle(s))
            self.hint(card, lambda s=stone: self.describe(s))
            self.cards[stone] = card
        footer = tk.Frame(root, bg=INK)
        footer.pack(fill="x", pady=(12, 0))
        self.go = self.button(footer, "▶", self.start, GOLD, INK)
        self.go.configure(width=7, font=(SYMBOL, -18, "bold"))
        self.go.pack(side="right")
        self.hint(self.go, lambda: "Stop · F12" if self.busy else "Unlock selected lodestones")
        self.message = tk.Label(
            footer,
            bg=INK,
            fg=DIM,
            font=(FONT, -13),
            justify="left",
            anchor="w",
            wraplength=432,
            height=2,
        )
        self.message.pack(side="left", fill="x", expand=True)
        self.refresh()
        threading.Thread(target=load_icons, args=(self.events, self.closed), daemon=True).start()
        self.root.after(80, self.drain)

    @staticmethod
    def button(parent, text, command, bg, fg):
        """Create a compact keyboard-accessible icon button."""
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=MINT,
            activeforeground=INK,
            bd=0,
            cursor="hand2",
            relief="flat",
            font=(SYMBOL, -19),
            pady=3,
        )

    def hint(self, widget, text):
        """Expose a longer description on hover or keyboard focus."""
        for event in ("<Enter>", "<FocusIn>"):
            widget.bind(event, lambda _: self.message.configure(text=text()))
        for event in ("<Leave>", "<FocusOut>"):
            widget.bind(event, lambda _: self.message.configure(text=self.status))

    def describe(self, stone):
        """Keep quest details and individual errors off the main grid."""
        result = self.results.get(stone)
        if not result and self.account:
            result = self.account.state(stone)
        return " · ".join(
            dict.fromkeys(filter(None, (stone.name, result, stone.quest, stone.note)))
        )

    def choose(self, choices):
        if not self.busy:
            self.selected = set(choices)
            self.draw()

    def toggle(self, stone):
        if self.busy or (self.account and self.account.active & stone.flag):
            return
        self.selected.symmetric_difference_update({stone})
        self.draw()

    def pending(self):
        if not self.account:
            return ()
        return eligible(self.selected, self.account.world.members, self.account.active)

    def draw(self):
        """Show only available world types. A check denotes a confirmed unlock."""
        members = not self.account or self.account.world.members
        self.world.configure(text=self.account.world.label if self.account else "Lodestones")
        index = 0
        for stone, card in self.cards.items():
            if stone.members and not members:
                card.grid_remove()
                continue
            card.grid(row=index // COLUMNS, column=index % COLUMNS, padx=3, pady=3)
            index += 1
            unlocked = bool(self.account and self.account.active & stone.flag)
            chosen = stone in self.selected and not unlocked
            card.delete("all")
            card.configure(
                bg=SELECTED if chosen else PANEL,
                cursor="arrow" if unlocked or self.busy else "hand2",
                highlightbackground=ACCENT if chosen else EDGE,
            )
            tone = DIM if unlocked else MINT if chosen else GOLD
            if stone.flag == Flag.WILDERNESS_CRATER and not unlocked:
                tone = ERROR
            if stone in self.icons:
                card.create_image(54, 27, image=self.icons[stone])
            else:
                card.create_text(54, 29, text=stone.icon, fill=tone, font=("Segoe UI Emoji", -32))
            card.create_text(
                54,
                61,
                text=NAMES.get(stone.flag, stone.name),
                fill=DIM if unlocked else ERROR if stone.flag == Flag.WILDERNESS_CRATER else TEXT,
                font=(FONT, -12, "bold" if chosen else "normal"),
            )
            if stone.quest:
                card.create_text(12, 11, text="◆", fill=GOLD, font=(SYMBOL, -10))
            if unlocked:
                card.create_text(96, 11, text="✓", fill=MINT, font=(SYMBOL, -15, "bold"))
            elif chosen:
                card.create_oval(91, 7, 99, 15, fill=MINT, outline="")
            if stone in self.results and self.results[stone] not in ("Travelling", "Unlocked"):
                card.create_text(12, 29, text="!", fill=ERROR, font=(FONT, -14, "bold"))
        for button in self.tools:
            button.configure(state="disabled" if self.busy else "normal")
        count = len(self.pending())
        self.go.configure(
            text="■" if self.busy else f"▶  {count}",
            bg=ERROR if self.busy else GOLD,
            state="normal" if self.busy or count else "disabled",
        )
        self.message.configure(text=self.status)

    def refresh(self):
        if self.busy:
            return
        self.results.clear()
        self.status = "Reading world…"
        self.launch(False)

    def start(self):
        if self.busy:
            self.stop.set()
            return
        if self.pending():
            self.results.clear()
            self.status = "Focus RuneScape · F12 stops"
            self.launch(True)
            self.root.iconify()

    def launch(self, run):
        """Never call Tk from the worker or leave it sending input after closing."""
        self.busy = True
        self.stop.clear()
        self.draw()
        selected = frozenset(self.pending())
        account = self.account

        def report(stone, message):
            self.events.put(("progress", stone, message))

        def worker():
            result = None
            message = "Could not read the client"
            try:
                if run:
                    failed = execute(
                        account.pid, selected, self.duration, self.stop, report, expected=account
                    )
                    message = f"{len(failed)} incomplete · hover for details" if failed else "Done"
                else:
                    message = "●  Selected     ✓  Unlocked     ◆  Quest"
                with native.Reader(account.pid if run else self.pid, worker_hz=0) as reader:
                    result = inspect(reader)
            except StopRequestedError:
                message = "Stopped · refresh to check progress"
            except ERRORS as error:
                message = str(error)
            finally:
                self.events.put(("done", result, message))

        threading.Thread(target=worker, daemon=False).start()

    def drain(self):
        """Update widgets on the Tk thread and bring the picker back when the run ends."""
        repaint = False
        while not self.events.empty():
            kind, value, payload = self.events.get()
            if kind == "icon":
                try:
                    self.icons[value] = tk.PhotoImage(master=self.root, data=payload, format="png")
                    repaint = True
                except tk.TclError:
                    pass
                continue
            self.status = payload
            if kind == "progress":
                self.results[value] = self.status
                self.status = f"{value.name} · {self.status}"
                self.message.configure(text=self.status)
            else:
                self.busy = False
                if self.closing:
                    self.root.destroy()
                    return
                self.account = value
                repaint = True
                self.root.deiconify()
        if repaint:
            self.draw()
        self.root.after(80, self.drain)

    def close(self):
        self.closed.set()
        if self.busy:
            self.closing = True
            self.stop.set()
        else:
            self.root.destroy()


def show(pid=None, duration=0):
    """Run the standalone picker with no external GUI dependencies."""
    root = tk.Tk()
    Picker(root, pid, duration)
    root.mainloop()
