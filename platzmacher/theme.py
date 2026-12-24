"""Aussehen: Farben, Symbole und der Matrix-Hintergrund."""

from __future__ import annotations

import random
import tkinter as tk
from tkinter import ttk

MONO = "Consolas"
FOLDER = "#ffca28"  # Ordner bleiben in jedem Design gelb
DEFAULT = "Matrix"

_FIELDS = ("BG", "PANEL", "RAISED", "LINE", "TEXT", "STRONG", "DIM", "ACCENT",
           "KEEP", "KEEP_BG", "COPY", "COPY_BG", "SELECTED", "MOVE_BG", "TRASH_BG", "RAIN")
_GREEN, _RED = "#0b7a3c", "#a32a20"


def _design(colors: str, rain: str = "", move: str = _GREEN, trash: str = _RED) -> dict:
    return dict(zip(_FIELDS, (*colors.split(), move, trash, tuple(rain.split())), strict=True))


# Reihenfolge der Farben wie in _FIELDS. Kopie und „bleibt“ müssen überall klar zu trennen sein,
# tests/test_theme.py prüft das für jedes Design.
DESIGNS = {
    "Matrix": _design(
        "#050a07 #0b140e #14231a #1f3a29 #d7f5e1 #ffffff #7fa08b #00ff66 "
        "#3dff8b #08341c #ff7a6b #42120f #2457a6", "#0a3d1f #0c5229 #0f6b35"),
    "Cyberpunk": _design(
        "#0d0618 #160b27 #26133f #43206b #f0e4ff #ffffff #a78cc7 #ff2bd6 "
        "#1ff5e4 #06383a #ff8a3d #4a1a08 #6a2fc4", "#3b1160 #5a1580 #0f4d63"),
    "Mitternacht": _design(
        "#0a0f1e #111a30 #1b2947 #2b3f68 #dbe6ff #ffffff #8a9cc4 #5aa9ff "
        "#54e39a #0a3527 #ff8087 #451521 #2f62c9", "#122650 #18336b #1f4288"),
    "Ozean": _design(
        "#04161c #08222b #103541 #1b5161 #d5f3f7 #ffffff #7faab4 #2ee6d6 "
        "#7cf29a #0c3d28 #ff8d6e #47201a #1b6d9c", "#0a3a47 #0d4f5e #116877"),
    "Bernstein": _design(
        "#0f0a02 #1a1206 #2b1f0c #4a3614 #ffe2ab #fff6e0 #b3945c #ffb000 "
        "#a5e65a #26370c #ff7f62 #4a160c #7a5410", "#3d2a05 #573c07 #73500a"),
    "Vulkan": _design(
        "#120606 #1d0c0b #321614 #552520 #ffe3dc #ffffff #bd8f86 #ff5a36 "
        "#6fe3a5 #0d3a26 #ffa04d #54250a #8a3a2a", "#45130c #611a10 #7d2315"),
    "Polarnacht": _design(
        "#232935 #2b3240 #394254 #4d586e #e5ebf5 #ffffff #a3b0c6 #88d0e8 "
        "#a9e08f #2b4a35 #ffa3a8 #5a2c37 #4a72ab", "#33405a #3d4e6e #485c82"),
    "Graphit": _design(
        "#141414 #1e1e1e #2c2c2c #444444 #e6e6e6 #ffffff #a0a0a0 #f2f2f2 "
        "#6be38f #123a20 #ff8578 #4a1713 #3f6496", "#2b2b2b #383838 #474747"),
    "Tageslicht": _design(
        "#f4f6f8 #ffffff #e4e9ee #c3ccd5 #1d2730 #000000 #56636f #0b57a4 "
        "#0c6b34 #d3f3df #b3261e #fde0dc #2b6cc4"),
    "Kontrast": _design(  # Blau und Orange statt Grün und Rot, auch bei Rot-Grün-Schwäche klar
        "#000000 #000000 #1a1a1a #8a8a8a #ffffff #ffffff #cfcfcf #ffff00 "
        "#7cc4ff #002f5c #ffb14a #5a2e00 #5a3fc0", "", "#0a5cad", "#9c4a00"),
}


def use(name: str) -> str:
    """Macht die Farben eines Designs als theme.BG, theme.KEEP … verfügbar."""
    name = name if name in DESIGNS else DEFAULT
    globals().update(DESIGNS[name], NAME=name)
    return name


use(DEFAULT)


def brightness(color: str) -> float:
    """Helligkeit nach WCAG, 0 (schwarz) bis 1 (weiß)."""
    parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4 for c in parts]
    return .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2]


def is_dark() -> bool:
    return brightness(BG) < .3


def _mix(color: str, other: str, share: float) -> str:
    return "#" + "".join(f"{round(int(color[i:i + 2], 16) * (1 - share) + int(other[i:i + 2], 16) * share):02x}"
                         for i in (1, 3, 5))


def apply(root: tk.Tk, px: float) -> None:
    root.configure(bg=BG)
    root.option_add("*TCombobox*Listbox.background", PANEL)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", SELECTED)
    root.option_add("*TCombobox*Listbox.selectForeground", "white")
    root.option_add("*TCombobox*Listbox.font", (MONO, 11))
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=BG, foreground=TEXT, font=(MONO, 11), bordercolor=LINE,
                lightcolor=LINE, darkcolor=LINE, troughcolor=PANEL, focuscolor=ACCENT)
    s.configure("Dim.TLabel", foreground=DIM)
    s.configure("Title.TLabel", foreground=ACCENT, font=(MONO, 13, "bold"))
    s.configure("Head.TLabel", foreground=ACCENT, font=(MONO, 21, "bold"))
    s.configure("Preview.TLabel", background=PANEL, foreground=DIM)

    def button(name, background, foreground, hover, weight="normal"):
        s.configure(name, background=background, foreground=foreground, font=(MONO, 11, weight),
                    padding=(int(12 * px), int(6 * px)), relief="flat", bordercolor=hover)
        s.map(name, background=[("disabled", PANEL), ("active", hover)],
              foreground=[("disabled", _mix(DIM, PANEL, .45))], bordercolor=[("disabled", LINE), ("focus", STRONG)])

    button("TButton", RAISED, TEXT, LINE)
    button("Tab.TButton", SELECTED, "#ffffff", SELECTED, "bold")
    button("Move.TButton", MOVE_BG, "#ffffff", _mix(MOVE_BG, "#ffffff", .15), "bold")
    button("Trash.TButton", TRASH_BG, "#ffffff", _mix(TRASH_BG, "#ffffff", .15), "bold")

    s.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT, borderwidth=0,
                rowheight=int(27 * px))
    s.map("Treeview", background=[("selected", SELECTED)], foreground=[("selected", "white")])
    s.configure("Treeview.Heading", background=RAISED, foreground=ACCENT, font=(MONO, 11, "bold"), relief="flat")
    s.map("Treeview.Heading", background=[("active", RAISED)])
    s.configure("TCombobox", fieldbackground=RAISED, background=RAISED, foreground=TEXT, arrowcolor=ACCENT,
                selectbackground=RAISED, selectforeground=TEXT, padding=int(4 * px))
    s.map("TCombobox", fieldbackground=[("readonly", RAISED)], foreground=[("readonly", TEXT)])
    for kind in ("Vertical", "Horizontal"):
        s.configure(f"{kind}.TScrollbar", background=_mix(LINE, DIM, .25), troughcolor=PANEL, arrowcolor=ACCENT, gripcount=0)
        s.map(f"{kind}.TScrollbar", background=[("disabled", PANEL), ("active", DIM)])
    s.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=RAISED, thickness=int(26 * px),
                lightcolor=ACCENT, darkcolor=ACCENT, bordercolor=LINE)
    s.configure("Sash", sashthickness=int(8 * px))


def folder_icon(root: tk.Misc, px: float, dot: str | None = None) -> tk.PhotoImage:
    """Gelber Ordner wie im Explorer, auf Wunsch mit farbigem Punkt."""
    size = max(16, round(20 * px))
    image = tk.PhotoImage(master=root, width=size, height=size)

    def rect(color, x0, y0, x1, y1):
        image.put(color, to=(round(x0 * size), round(y0 * size), round(x1 * size), round(y1 * size)))

    rect("#d99a00", .04, .14, .46, .34)
    rect("#e6a700", .04, .24, .96, .86)
    rect(FOLDER, .04, .36, .96, .86)
    rect("#ffe082", .04, .36, .96, .42)
    if dot:
        center, radius = .74 * size, .25 * size
        for x in range(size):
            for y in range(size):
                distance = ((x - center) ** 2 + (y - center) ** 2) ** .5
                if distance <= radius:
                    image.put(dot if distance < radius * .78 else BG, to=(x, y))
    return image


class Rain(tk.Canvas):
    """Fallende Zeichen in den Farben des Designs. Läuft nur, solange sie zu sehen sind."""

    CHARS = "01234567890ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉ"
    LENGTH = 14

    def __init__(self, parent, px: float) -> None:
        super().__init__(parent, bg=BG, highlightthickness=0)
        self.step = int(18 * px)
        self.columns: list[list] = []
        self.bind("<Configure>", self._layout)
        self._job = self.after(70, self._tick)

    def destroy(self) -> None:
        self.after_cancel(self._job)
        super().destroy()

    def _layout(self, event) -> None:
        self.delete("all")
        self.columns = []
        if not RAIN:
            return
        for x in range(self.step // 2, event.width, int(self.step * 1.3)):
            y = random.randrange(-event.height, event.height)
            tail = self.create_text(x, y, anchor="s", justify="center", font=(MONO, 12),
                                    fill=random.choice(RAIN), text=self._text())
            head = self.create_text(x, y, anchor="n", font=(MONO, 12, "bold"), fill=ACCENT, text="0")
            self.columns.append([tail, head, random.choice((.5, .75, 1, 1.25))])

    def _text(self) -> str:
        return "\n".join(random.choices(self.CHARS, k=self.LENGTH))

    def _tick(self) -> None:
        if self.winfo_viewable():
            height = self.winfo_height()
            for tail, head, speed in self.columns:
                self.move(tail, 0, self.step * speed)
                self.move(head, 0, self.step * speed)
                self.itemconfigure(head, text=random.choice(self.CHARS))
                if self.coords(head)[1] > height + self.LENGTH * self.step * 1.4:
                    x = self.coords(head)[0]
                    y = -random.randrange(self.step * 12)
                    self.coords(tail, x, y)
                    self.coords(head, x, y)
                    self.itemconfigure(tail, text=self._text())
        self._job = self.after(70, self._tick)
