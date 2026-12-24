"""Oberfläche: Ordner links, Gruppen mit ihren Dateien in der Mitte, Vorschau und Fundorte rechts."""

from __future__ import annotations

import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, font, ttk

from . import core, theme, windows
from .core import DUPLICATES_DIR, FileEntry, Group, ScanResult

ALL_TYPES = "Alle Dateien"
MAX_DETAILS = 50
OVERVIEW, COPIES = "overview", "copies"
EVERYTHING = "*"  # Zeile „Alle Kopien“; kann kein Pfad sein
MOVE, TRASH = "move", "trash"


def human_size(size: float) -> str:
    for unit in ("Bytes", "KB", "MB", "GB"):
        if size < 1024:
            break
        size /= 1024
    else:
        unit = "TB"
    return f"{size:.0f} {unit}" if unit == "Bytes" or size >= 10 else f"{size:.1f} {unit}".replace(".", ",")


def count(n: int, one: str, many: str) -> str:
    return f"{n:,} {one if n == 1 else many}".replace(",", ".")


def eta_text(seconds: float | None) -> str:
    if seconds is None:
        return "Restzeit wird berechnet …"
    if seconds < 2:
        return "gleich fertig"
    if seconds < 60:
        step = 1 if seconds < 10 else 5
        return f"noch etwa {round(seconds / step) * step} Sekunden"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"noch etwa {count(minutes, 'Minute', 'Minuten')}"
    return f"noch etwa {minutes // 60} Std. {minutes % 60} Min."


def shorten_path(text: str, chars: int) -> str:
    """Kürzt vorne, denn der letzte Ordner sagt am meisten."""
    if len(text) <= chars:
        return text
    tail = text[-max(1, chars - 2):]
    cut = tail.find("\\")
    return "…" + (tail[cut:] if 0 <= cut < len(tail) - 12 else tail)


def number(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def share_bar(share: float, width: int = 12) -> str:
    filled = min(width, max(1 if share > 0 else 0, round(share * width)))
    percent = "<1" if 0 < share < .01 else f"{share * 100:.0f}"
    return "█" * filled + "░" * (width - filled) + f" {percent:>3} %"


def level_text(level: int) -> str:
    return "ganz oben" if level == 0 else f"{level}. Ebene"


def level_difference(copy: int, keep: int) -> str:
    n = abs(copy - keep)
    if not n:
        return "auf gleicher Ebene wie die Datei, die bleibt"
    return f"{count(n, 'Ebene', 'Ebenen')} {'tiefer' if copy > keep else 'höher'} als die Datei, die bleibt"


def copies_text(n: int) -> str:
    return count(n, "Kopie", "Kopien")


class App(tk.Tk):
    def __init__(self, protected=None) -> None:
        super().__init__()
        self.title("Platzmacher")
        self.protected = protected
        self.result: ScanResult | None = None
        self.shown: dict[str, Group] = {}
        self.locations: dict[str, FileEntry] = {}
        self.folder_filter: str | None = None
        self.kind: tuple[str, str | None] | None = None  # (Dateiart, Endung oder None für alle)
        self.page = OVERVIEW
        self.busy = False
        self.can_undo = core.last_undoable() is not None
        self.cancel = threading.Event()
        self.inbox: queue.Queue = queue.Queue()
        self.preview_token = 0
        self.preview_jobs: queue.Queue = queue.Queue()
        self.preview_image = None
        self._reported_at = 0.0
        self._resize_job = None

        self.px = self.winfo_fpixels("1i") / 96
        self.settings = core.load_settings()
        theme.use(str(self.settings.get("design", theme.DEFAULT)))
        self.char = font.Font(font=(theme.MONO, 11)).measure("0")
        self._dress()
        width = min(int(1500 * self.px), self.winfo_screenwidth() - 60)
        height = min(int(880 * self.px), self.winfo_screenheight() - 120)
        self.geometry(f"{width}x{height}+30+30")
        self.minsize(int(1000 * self.px), int(640 * self.px))
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.update_idletasks()
        windows.set_title_bar(int(self.wm_frame(), 16), theme.is_dark())
        threading.Thread(target=self._preview_worker, daemon=True).start()
        self.after(50, self._poll)
        self.refresh()

    # --- Aufbau ---------------------------------------------------------------------

    def _dress(self) -> None:
        """Baut alle Bedienelemente in den Farben des aktuellen Designs."""
        theme.apply(self, self.px)
        self.icons = {name: theme.folder_icon(self, self.px, dot) for name, dot in
                      (("copy", theme.COPY), ("keep", theme.KEEP), ("none", None))}
        self._build()

    def set_design(self, name: str) -> None:
        """Wechselt das Design sofort. Ergebnis, Filter und Auswahl bleiben erhalten."""
        if self.busy:
            return
        self.settings["design"] = theme.use(name)
        try:
            core.save_settings(self.settings)
        except OSError:
            pass  # gilt dann nur bis zum Beenden
        group, entry = self.current_group(), self.current_file()
        if self._resize_job:
            self.after_cancel(self._resize_job)
            self._resize_job = None
        self.main.destroy()
        self.cover.destroy()
        self._dress()
        windows.set_title_bar(int(self.wm_frame(), 16), theme.is_dark())
        if self.result:
            self.path_label.configure(text=self.result.root)
        self._show_view()
        self.refresh()
        wanted = next((i for i, f in self.locations.items() if f is entry), None) or next(
            (i for i, g in self.shown.items() if g is group), None)
        if wanted:
            self.group_tree.selection_set(wanted)
            self.group_tree.see(wanted)

    def _build(self) -> None:
        pad = int(12 * self.px)
        self._build_cover(pad)
        self.main = ttk.Frame(self)

        top = ttk.Frame(self.main, padding=pad)
        top.pack(fill="x")
        self.choose_button = ttk.Button(top, text="Ordner wählen …", command=self.choose_folder)
        self.choose_button.pack(side="left")
        self.rescan_button = ttk.Button(top, text="Neu suchen", command=self.rescan)
        self.rescan_button.pack(side="left", padx=pad // 2)
        self.path_label = ttk.Label(top, style="Dim.TLabel")
        self.path_label.pack(side="left", padx=pad // 2)
        self.undo_button = ttk.Button(top, text="Verschieben rückgängig", command=self.undo)
        self.undo_button.pack(side="right")
        ttk.Button(top, text="Einstellungen", command=self.show_settings).pack(side="right", padx=(pad // 2, 0))
        self.notes_button = ttk.Button(top, text="Hinweise", command=self.show_notes)
        self.notes_button.pack(side="right", padx=pad // 2)

        head = ttk.Frame(self.main, padding=(pad, 0, pad, pad))
        head.pack(fill="x")
        self.headline = ttk.Label(head, style="Head.TLabel")
        self.headline.pack(anchor="w")
        self.subline = ttk.Label(head, style="Dim.TLabel")
        self.subline.pack(anchor="w")
        tabs = ttk.Frame(self.main, padding=(pad, 0, pad, pad))
        tabs.pack(fill="x")
        self.tabs = {}
        for page in (OVERVIEW, COPIES):
            self.tabs[page] = ttk.Button(tabs, command=lambda p=page: self.show_page(p))
            self.tabs[page].pack(side="left", padx=(0, pad // 2))
        self.status = ttk.Label(tabs, style="Dim.TLabel")
        self.status.pack(side="left", padx=pad)

        self.pages = {OVERVIEW: ttk.Frame(self.main), COPIES: ttk.Frame(self.main)}
        self._build_overview(self.pages[OVERVIEW], pad)
        self._build_copies(self.pages[COPIES], pad)
        self.show_page(self.page)

    def _build_overview(self, page, pad: int) -> None:
        cards = ttk.Frame(page, padding=(pad, 0))
        cards.pack(fill="x")
        self.cards = {}
        for i, (name, title, color, background) in enumerate((
                ("all", "DAS IST DRIN", theme.ACCENT, theme.RAISED),
                ("copy", "✖ KANN WEG", theme.COPY, theme.COPY_BG),
                ("keep", "✔ BLEIBT", theme.KEEP, theme.KEEP_BG))):
            cards.columnconfigure(i, weight=1, uniform="card")
            card = tk.Frame(cards, bg=background, padx=pad, pady=pad)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else pad // 2, 0))
            tk.Label(card, text=title, bg=background, fg=color, font=(theme.MONO, 13, "bold")).pack(anchor="w")
            big = tk.Label(card, bg=background, fg=theme.STRONG, font=(theme.MONO, 17, "bold"))
            big.pack(anchor="w")
            small = tk.Label(card, bg=background, fg=theme.TEXT, font=(theme.MONO, 11), justify="left",
                             anchor="nw", height=3)
            small.pack(anchor="w", fill="x")
            small.bind("<Configure>", lambda e: e.widget.configure(wraplength=e.width - 4))
            self.cards[name] = (big, small)

        self.view_button = ttk.Button(page, style="Move.TButton", command=self.view_kind)
        self.view_button.pack(side="bottom", anchor="e", padx=pad, pady=pad)
        table = ttk.Frame(page, padding=(pad, pad, pad, 0))
        table.pack(fill="both", expand=True)
        ttk.Label(table, text="Pfeil zeigt die genauen Endungen, „ansehen“ öffnet die Kopien dieser Art.",
                  style="Dim.TLabel").pack(anchor="w")
        self.type_tree = self._tree(
            table, ("files", "size", "share", "copies", "view"),
            {"#0": ("Dateiart", 260), "files": ("Dateien", 110), "size": ("Größe", 110),
             "share": ("Anteil am Speicher", 210), "copies": ("Davon Kopien", 230), "view": ("", 130)},
            fixed=("files", "size", "share", "copies", "view"))
        self.type_tree.tag_configure("total", background=theme.RAISED, foreground=theme.STRONG,
                                     font=(theme.MONO, 12, "bold"))
        self.type_tree.tag_configure("kind", foreground=theme.STRONG, font=(theme.MONO, 11, "bold"))
        self.type_tree.tag_configure("ext", foreground=theme.DIM)
        self.type_tree.bind("<<TreeviewSelect>>", lambda e: self.update_buttons())
        self.type_tree.bind("<ButtonRelease-1>", self._on_type_click)

    def show_page(self, page: str) -> None:
        self.page = page
        for name, frame in self.pages.items():
            frame.pack_forget()
            self.tabs[name].configure(style="Tab.TButton" if name == page else "TButton")
        self.pages[page].pack(fill="both", expand=True)

    def _build_copies(self, page, pad: int) -> None:
        bottom = ttk.Frame(page, padding=pad)
        bottom.pack(side="bottom", fill="x")
        self.bulk_trash = ttk.Button(bottom, style="Trash.TButton",
                                     command=lambda: self.act(TRASH, self.visible_copies()))
        self.bulk_trash.pack(side="right")
        self.bulk_move = ttk.Button(bottom, style="Move.TButton",
                                    command=lambda: self.act(MOVE, self.visible_copies()))
        self.bulk_move.pack(side="right", padx=pad // 2)

        panes = ttk.PanedWindow(page, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=pad)

        left = ttk.Frame(panes)
        ttk.Label(left, text="ORDNER", style="Title.TLabel").pack(anchor="w")
        legend = ttk.Frame(left)
        legend.pack(anchor="w")
        ttk.Label(legend, text="● hier liegen Kopien", foreground=theme.COPY).pack(side="left")
        ttk.Label(legend, text="  ● hier bleibt alles", foreground=theme.KEEP).pack(side="left")
        self.sum_label = ttk.Label(left, font=(theme.MONO, 11, "bold"), foreground=theme.COPY)
        self.sum_label.pack(side="bottom", anchor="w")
        self.folder_tree = self._tree(
            left, ("copies",), {"#0": ("Ordner", 250), "copies": ("Kopien", 120)}, fixed=("copies",))
        self.folder_tree.bind("<<TreeviewSelect>>", self.on_folder)
        panes.add(left, weight=3)

        middle = ttk.Frame(panes)
        bar = ttk.Frame(middle)
        bar.pack(fill="x")
        ttk.Label(bar, text="GLEICHE DATEIEN", style="Title.TLabel").pack(side="left")
        self.type_filter = ttk.Combobox(bar, values=(ALL_TYPES,), state="readonly", width=24, font=(theme.MONO, 11))
        self.type_filter.current(0)
        self.type_filter.pack(side="right")
        self.type_filter.bind("<<ComboboxSelected>>", self.on_type)
        self.scope_label = ttk.Label(middle, style="Dim.TLabel")
        self.scope_label.pack(anchor="w")
        self.group_tree = self._tree(
            middle, ("where", "level", "size"),
            {"#0": ("Datei", 235), "where": ("Liegt in", 170), "level": ("Ebene", 95), "size": ("Größe", 80)},
            fixed=("level", "size"))
        self.group_tree.bind("<<TreeviewSelect>>", lambda e: self.show_group())
        self.group_tree.bind("<Configure>", self._on_resize)
        self.group_tree.bind("<ButtonRelease-1>", self._on_resize, add="+")
        panes.add(middle, weight=6)

        right = ttk.Frame(panes, width=int(400 * self.px))
        right.pack_propagate(False)
        self.group_title = ttk.Label(right, style="Title.TLabel")
        self.group_title.pack(anchor="w")
        self.group_where = ttk.Label(right, style="Dim.TLabel")
        self.group_where.pack(anchor="w")
        box = ttk.Frame(right, height=int(170 * self.px))
        box.pack(fill="x", pady=pad // 2)
        box.pack_propagate(False)
        self.preview = ttk.Label(box, anchor="center", style="Preview.TLabel")
        self.preview.pack(fill="both", expand=True)
        # Knöpfe zuerst von unten packen, damit sie bei kleinem Fenster sichtbar bleiben.
        self.group_trash = ttk.Button(right, style="Trash.TButton",
                                      command=lambda: self.act(TRASH, self.group_copies()))
        self.group_trash.pack(side="bottom", fill="x")
        self.group_move = ttk.Button(right, style="Move.TButton",
                                     command=lambda: self.act(MOVE, self.group_copies()))
        self.group_move.pack(side="bottom", fill="x", pady=pad // 2)
        self.explorer_button = ttk.Button(right, text="Im Explorer zeigen", command=self.show_in_explorer)
        self.explorer_button.pack(side="bottom", fill="x")
        choices = ttk.Frame(right)
        choices.pack(side="bottom", fill="x", pady=pad // 2)
        self.keep_button = ttk.Button(choices, text="Diese soll bleiben", command=self.set_keep)
        self.keep_button.pack(side="left", fill="x", expand=True)
        self.also_button = ttk.Button(choices, text="Auch behalten", command=self.toggle_also)
        self.also_button.pack(side="left", fill="x", expand=True, padx=(pad // 2, 0))
        self.choice_hint = ttk.Label(right, style="Dim.TLabel")
        self.choice_hint.pack(side="bottom", anchor="w")
        frame = ttk.Frame(right)
        frame.pack(fill="both", expand=True)
        self.details = tk.Text(frame, wrap="char", bg=theme.PANEL, fg=theme.TEXT, relief="flat", height=4, width=10,
                               font=(theme.MONO, 11), highlightthickness=0, cursor="arrow", state="disabled")
        scroll = ttk.Scrollbar(frame, command=self.details.yview)
        self.details.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.details.pack(side="left", fill="both", expand=True)
        for tag, color, background in (("keep", theme.KEEP, theme.KEEP_BG), ("copy", theme.COPY, theme.COPY_BG)):
            shared = dict(background=background, lmargin1=pad, lmargin2=pad, rmargin=pad,
                          lmargincolor=background, rmargincolor=background)
            self.details.tag_configure(tag, foreground=color, font=(theme.MONO, 13, "bold"), spacing1=pad // 2, **shared)
            self.details.tag_configure(tag + "_path", foreground=theme.STRONG, spacing3=pad // 6, **shared)
        self.details.tag_configure("gap", font=(theme.MONO, 4))
        panes.add(right, weight=3)

        for tree in (self.folder_tree, self.group_tree):
            tree.tag_configure("none", foreground=theme.DIM)
        self.folder_tree.tag_configure("total", background=theme.COPY_BG, foreground=theme.STRONG,
                                       font=(theme.MONO, 12, "bold"))
        self.folder_tree.tag_configure("copy", foreground=theme.COPY, font=(theme.MONO, 11, "bold"))
        self.folder_tree.tag_configure("keep", foreground=theme.KEEP)
        self.group_tree.tag_configure("group", background=theme.RAISED, foreground=theme.STRONG,
                                      font=(theme.MONO, 11, "bold"))
        self.group_tree.tag_configure("copy", background=theme.COPY_BG, foreground=theme.COPY,
                                      font=(theme.MONO, 11, "bold"))
        self.group_tree.tag_configure("keep", background=theme.KEEP_BG, foreground=theme.KEEP,
                                      font=(theme.MONO, 11, "bold"))

    def _build_cover(self, pad: int) -> None:
        """Start- und Fortschrittsansicht vor dem Matrix-Hintergrund."""
        self.cover = ttk.Frame(self)
        theme.Rain(self.cover, self.px).place(relwidth=1, relheight=1)
        card = tk.Frame(self.cover, bg=theme.BG, highlightthickness=2, highlightbackground=theme.ACCENT)
        card.place(relx=.5, rely=.5, anchor="center", width=int(680 * self.px), height=int(330 * self.px))
        inner = ttk.Frame(card, padding=pad * 2)
        inner.pack(fill="both", expand=True)
        self.cover_title = ttk.Label(inner, style="Head.TLabel")
        self.cover_title.pack(pady=(pad, pad // 2))
        self.cover_text = ttk.Label(inner, style="Dim.TLabel", justify="center", wraplength=int(600 * self.px))
        self.cover_text.pack()

        self.start_box = ttk.Frame(inner)
        ttk.Button(self.start_box, text="Ordner wählen …", style="Move.TButton",
                   command=self.choose_folder).pack(pady=pad)
        ttk.Button(self.start_box, text="Einstellungen", command=self.show_settings).pack(pady=(0, pad // 2))
        self.start_undo = ttk.Button(self.start_box, text="Letztes Verschieben rückgängig", command=self.undo)

        self.progress_box = ttk.Frame(inner)
        self.percent = ttk.Label(self.progress_box, font=(theme.MONO, 34, "bold"), foreground=theme.ACCENT)
        self.percent.pack()
        self.progress = ttk.Progressbar(self.progress_box, maximum=1)
        self.progress.pack(fill="x", pady=pad // 2)
        self.eta = ttk.Label(self.progress_box, font=(theme.MONO, 13, "bold"))
        self.eta.pack()
        self.cancel_button = ttk.Button(self.progress_box, text="Abbrechen", command=self.cancel.set)
        self.cancel_button.pack(pady=(pad, 0))

    def _show_view(self) -> None:
        """Fortschritt während der Arbeit, sonst Ergebnis oder Startansicht."""
        if self.busy or not self.result:
            self.main.pack_forget()
            self.cover.pack(fill="both", expand=True)
            self.start_box.pack_forget()
            self.progress_box.pack_forget()
            (self.progress_box if self.busy else self.start_box).pack(fill="x")
            if not self.busy:
                self.cover_title.configure(text="PLATZMACHER")
                self.cover_text.configure(text="Findet gleiche Dateien aller Art. Die Suche verändert nichts, "
                                               "aufgeräumt wird erst, wenn du es bestätigst.")
                if self.can_undo:
                    self.start_undo.pack()
                else:
                    self.start_undo.pack_forget()
        else:
            self.cover.pack_forget()
            self.main.pack(fill="both", expand=True)

    def _tree(self, parent, columns, headings, fixed=()):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True, pady=int(4 * self.px))
        tree = ttk.Treeview(frame, columns=columns, selectmode="browse", height=4)
        for column, (text, width) in headings.items():
            tree.heading(column, text=text, anchor="w")
            tree.column(column, width=int(width * self.px), minwidth=int(60 * self.px), stretch=column not in fixed)
        scroll = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return tree

    # --- Hintergrundarbeit ----------------------------------------------------------

    def run(self, title: str, work, done) -> None:
        """Führt work() im Hintergrund aus und danach done(ergebnis) in der Oberfläche."""
        self.busy = True
        self.cancel.clear()
        self.cover_title.configure(text=title)
        self._show_progress("Einen Moment …", None, None)
        self._show_view()
        self.update_buttons()

        def target():
            try:
                message = (done, work())
            except core.Cancelled:
                message = (lambda _: self.set_status("Abgebrochen, nichts wurde verändert"), None)
            except ValueError as exc:
                message = (self._show_error, str(exc))
            except Exception as exc:  # nie still scheitern
                message = (self._show_error, f"Unerwarteter Fehler: {exc!r}")
            self.inbox.put(("done", message))

        threading.Thread(target=target).start()

    def report(self, text: str, fraction: float | None, eta: float | None) -> None:
        """Fortschritt aus einem Hintergrund-Thread, höchstens zehnmal pro Sekunde."""
        now = time.monotonic()
        if now - self._reported_at > 0.1:
            self._reported_at = now
            self.inbox.put(("progress", (text, fraction, eta)))

    def _show_progress(self, text: str, fraction: float | None, eta: float | None) -> None:
        self.cover_text.configure(text=text)
        if fraction is None:  # Gesamtmenge noch unbekannt: Balken läuft hin und her
            self.percent.configure(text="…")
            self.eta.configure(text="Dateien werden gezählt")
            if str(self.progress.cget("mode")) != "indeterminate":
                self.progress.configure(mode="indeterminate")
                self.progress.start(15)
        else:
            if str(self.progress.cget("mode")) != "determinate":
                self.progress.stop()
                self.progress.configure(mode="determinate")
            self.progress.configure(value=fraction)
            self.percent.configure(text=f"{int(fraction * 100)} %")
            self.eta.configure(text=eta_text(eta))

    def _poll(self) -> None:
        try:
            while True:
                kind, value = self.inbox.get_nowait()
                if kind == "progress":
                    self._show_progress(*value)
                elif kind == "preview":
                    self._set_preview(*value)
                else:
                    self.busy = False
                    self.can_undo = core.last_undoable() is not None
                    self.progress.stop()
                    self.set_status("")
                    self._show_view()
                    self.update_buttons()
                    done, result = value
                    done(result)
        except queue.Empty:
            pass
        finally:
            self.after(50, self._poll)

    def set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _show_error(self, text: str) -> None:
        self.text_dialog("Das hat nicht geklappt", text)

    def on_close(self) -> None:
        if self.busy:
            self.cancel.set()
            self.cover_text.configure(text="Wird beendet …")
            self.after(100, self.on_close)
        else:
            self.destroy()

    # --- Suche ----------------------------------------------------------------------

    def choose_folder(self) -> None:
        folder = filedialog.askdirectory(parent=self, title="Welchen Ordner soll ich durchsuchen?", mustexist=True)
        if folder:
            self.start_scan(os.path.normpath(folder))

    def rescan(self) -> None:
        if self.result:
            self.start_scan(self.result.root)

    def start_scan(self, folder: str) -> None:
        self.run("ANALYSE LÄUFT", lambda: core.scan(folder, self.report, self.cancel.is_set, self.protected), self._scanned)

    def _scanned(self, result: ScanResult) -> None:
        self.result = result
        self.folder_filter = self.kind = None
        self.show_page(OVERVIEW)
        self._show_view()
        self.refresh()

    # --- Anzeige --------------------------------------------------------------------

    def where(self, folder: str) -> str:
        rel = os.path.relpath(folder, self.result.root)
        return "Hauptordner" if rel == "." else rel

    def groups(self) -> list[Group]:
        if not self.result:
            return []
        return [g for g in self.result.groups if any(self._is_kind(f, self.kind) for f in g.files)]

    @staticmethod
    def _is_kind(entry: FileEntry, kind) -> bool:
        return kind is None or (entry.category == kind[0] and kind[1] in (None, entry.ext))

    def on_type(self, _event=None) -> None:
        self.kind = self.type_choices[self.type_filter.current()]
        self.type_filter.selection_clear()
        self.refresh()

    def folder_name(self) -> str:
        return "Hauptordner" if self.folder_filter == self.result.root else os.path.basename(self.folder_filter)

    def in_filter(self, entry: FileEntry) -> bool:
        """Ein Ordner meint nur Dateien direkt darin, genau wie die Zahl in seiner Zeile."""
        return self._is_kind(entry, self.kind) and self.folder_filter in (None, entry.folder)

    def visible_copies(self) -> list[tuple[Group, FileEntry]]:
        return [(g, f) for g in self.shown.values() for f in g.copies if self.in_filter(f)]

    def _copies_by_kind(self) -> dict:
        """(Anzahl, Bytes) der Kopien je Dateiart, je Endung und unter None insgesamt."""
        totals: dict = {None: (0, 0)}
        for g in self.result.groups:
            for f in g.copies:
                for key in (None, (f.category, None), (f.category, f.ext)):
                    n, size = totals.get(key, (0, 0))
                    totals[key] = n + 1, size + f.size
        return totals

    def _fill_types(self) -> None:
        """Auswahlfeld über der Liste, mit denselben Zahlen wie im Überblick."""
        copies = self._copies_by_kind()
        present = {kind for g in self.result.groups for f in g.files for kind in ((f.category, None), (f.category, f.ext))}
        if self.kind not in present:
            self.kind = None
        self.type_choices = [None, *((n, None) for n in (*core.CATEGORIES, core.OTHER) if (n, None) in present)]
        if self.kind not in self.type_choices:
            self.type_choices.append(self.kind)
        self.type_filter.configure(values=[f"{self.kind_name(k)} ({number(copies.get(k, (0, 0))[0])})" for k in self.type_choices])
        self.type_filter.current(self.type_choices.index(self.kind))

    @staticmethod
    def kind_name(kind) -> str:
        if kind is None:
            return ALL_TYPES
        return kind[0] if kind[1] is None else kind[1] or "ohne Endung"

    def _fill_overview(self) -> None:
        result, copies = self.result, self._copies_by_kind()
        total_size = sum(size for _, size in result.types.values())
        n, size = copies[None]
        kept = {f for g in result.groups for f in g.files} - {f for g in result.groups for f in g.copies}
        for name, big, small in (
                ("all", f"{count(result.file_count, 'Datei', 'Dateien')} · {human_size(total_size)}",
                 f"in {count(len(result.folders), 'Unterordner', 'Unterordnern')}"),
                ("copy", f"{copies_text(n)} · {human_size(size)}",
                 "Inhalt ist genau gleich wie bei einer Datei, die bleibt." if n else "Keine überflüssigen Kopien."),
                ("keep", f"{count(result.file_count - n, 'Datei', 'Dateien')} · {human_size(total_size - size)}",
                 f"{number(len(kept))} davon sind das Exemplar, das von einer Gruppe bleibt. "
                 "Zu den anderen kenne ich keine Kopie, ob du sie brauchst, weißt nur du.")):
            self.cards[name][0].configure(text=big)
            self.cards[name][1].configure(text=small)

        tree = self.type_tree
        opened = {i for i in tree.get_children() if tree.item(i, "open")}
        selected = tree.selection()
        tree.delete(*tree.get_children())
        self.type_rows = {}
        kinds: dict[str, list] = {}
        for ext, (files, used) in result.types.items():
            if files:
                kinds.setdefault(core.category_of(ext), []).append((ext, files, used))

        def add(parent: str, iid: str, kind, label: str, files: int, used: int, tag: str) -> None:
            c, c_size = copies.get(kind, (0, 0))
            tree.insert(parent, "end", iid=iid, text=label, tags=(tag,), open=iid in opened, values=(
                number(files), human_size(used), share_bar(used / total_size if total_size else 0),
                f"{number(c)} · {human_size(c_size)}" if c else "–", "ansehen →" if c else ""))
            self.type_rows[iid] = kind, c

        add("", "*", None, "ALLES", result.file_count, total_size, "total")
        for name, rows in sorted(kinds.items(), key=lambda k: -sum(row[2] for row in k[1])):
            add("", name, (name, None), name, sum(row[1] for row in rows), sum(row[2] for row in rows), "kind")
            for ext, files, used in sorted(rows, key=lambda row: (-row[2], row[0])):
                add(name, f"{name}/{ext}", (name, ext), ext or "ohne Endung", files, used, "ext")
        tree.selection_set(selected if selected and tree.exists(selected[0]) else "*")

    def _on_type_click(self, event) -> None:
        tree = self.type_tree
        if tree.identify_region(event.x, event.y) == "cell" and tree.identify_column(event.x) == "#5":
            self.view_kind()

    def view_kind(self) -> None:
        """Öffnet die Kopien der gewählten Dateiart."""
        selected = self.type_tree.selection()
        kind, copies = self.type_rows[selected[0]] if selected else (None, 0)
        if copies and not self.busy:
            self.kind, self.folder_filter = kind, None
            self.show_page(COPIES)
            self.refresh()

    def refresh(self) -> None:
        if not self.result:
            self._show_view()
            self.update_buttons()
            return
        self._fill_types()
        self._fill_header()
        self._fill_overview()
        self._fill_folders()
        self._fill_groups()

    def _fill_header(self) -> None:
        """Gilt immer für den ganzen Ordner, egal welcher Filter gerade aktiv ist."""
        result = self.result
        self.path_label.configure(text=result.root)
        copies = [f for g in result.groups for f in g.copies]
        self.tabs[OVERVIEW].configure(text="ÜBERBLICK")
        self.tabs[COPIES].configure(text=f"KOPIEN ({number(len(copies))})")
        if copies:
            text = "überflüssige Kopie" if len(copies) == 1 else "überflüssige Kopien"
            folders = len({f.folder for f in copies})
            self.headline.configure(text=f"{number(len(copies))} {text} in {count(folders, 'Ordner', 'Ordnern')}")
        elif result.groups:
            self.headline.configure(text="Alle gefundenen Kopien sollen bleiben")
        else:
            self.headline.configure(text="Keine Duplikate gefunden")
        self.subline.configure(text=f"{human_size(sum(f.size for f in copies))} können frei werden")

    def _fill_folders(self) -> None:
        """Jede Zeile zählt nur Kopien direkt im Ordner, so ergeben alle Zeilen zusammen die Gesamtzahl."""
        tree = self.folder_tree
        root = self.result.root
        first_time = not tree.exists(root)
        opened = {i for i in self._all_items(tree) if tree.item(i, "open")}
        tree.delete(*tree.get_children())
        copies: dict[str, int] = {}
        below: dict[str, int] = {}
        keeps = set()
        for g in self.groups():
            removable = set(g.copies)
            keeps |= {f.folder for f in g.files if f not in removable}
            for f in removable:
                if not self._is_kind(f, self.kind):
                    continue
                folder = f.folder
                copies[folder] = copies.get(folder, 0) + 1
                while folder != root:
                    folder = os.path.dirname(folder)
                    below[folder] = below.get(folder, 0) + 1

        children: dict[str, list[str]] = {}
        for folder in self.result.folders:
            children.setdefault(os.path.dirname(folder), []).append(folder)

        def add(parent: str, folder: str, label: str) -> None:
            tag = "copy" if copies.get(folder) else "keep" if folder in keeps and not below.get(folder) else "none"
            tree.insert(parent, "end", iid=folder, text=" " + label, image=self.icons[tag], tags=(tag,),
                        values=(copies.get(folder) or ("↓ darunter" if below.get(folder) else "–"),),
                        open=bool(below.get(folder)) or folder == root if first_time else folder in opened)

        total = sum(copies.values())
        tree.insert("", "end", iid=EVERYTHING, text=" " + ("ALLE KOPIEN" if self.kind is None else self.kind_name(self.kind).upper()), values=(total,), tags=("total",))
        add("", root, f"Hauptordner ({os.path.basename(root) or root})")
        pending = [root]
        while pending:
            parent = pending.pop()
            for child in sorted(children.get(parent, ()), key=lambda c: -copies.get(c, 0) - below.get(c, 0)):
                add(parent, child, os.path.basename(child))
                pending.append(child)
        numbers = [copies[i] for i in self._all_items(tree) if i in copies]
        if 1 < len(numbers) <= 6:
            self.sum_label.configure(text=f"{' + '.join(map(str, numbers))} = {total}")
        else:
            self.sum_label.configure(text=f"Alle Zeilen zusammen = {total}")
        chosen = self.folder_filter or EVERYTHING
        tree.selection_set(chosen)
        tree.see(chosen)

    @staticmethod
    def _all_items(tree):
        """Alle Zeilen von oben nach unten."""
        pending = list(reversed(tree.get_children()))
        while pending:
            item = pending.pop()
            yield item
            pending.extend(reversed(tree.get_children(item)))

    def on_folder(self, _event) -> None:
        selected = self.folder_tree.selection()
        if not selected:
            return
        chosen = None if selected[0] == EVERYTHING else selected[0]
        if chosen != self.folder_filter:
            self.folder_filter = chosen
            self._fill_groups()

    def _fill_groups(self) -> None:
        tree = self.group_tree
        group_before, file_before = self.current_group(), self.current_file()
        tree.delete(*tree.get_children())
        self.shown, self.locations = {}, {}
        chosen = None
        copies = keeps = 0
        for g in self.groups():
            if not any(self.in_filter(f) for f in g.files):
                continue
            parent = tree.insert("", "end", text=g.keep.name, open=True, tags=("group",),
                                 values=(f"{len(g.files)}-mal vorhanden", "", human_size(g.size)))
            self.shown[parent] = g
            if g is group_before or chosen is None:
                chosen = parent
            removable = set(g.copies)
            for f in sorted(g.files, key=lambda f: (f is not g.keep, f in removable)):
                copy = f in removable
                here = self.in_filter(f)
                copies += copy and here
                keeps += here and not copy
                item = tree.insert(parent, "end", tags=("copy" if copy else "keep",),
                                   values=("", level_text(self.result.level(f.folder))),
                                   text=f"{'✖ KOPIE ' if copy else '✔ BLEIBT'} {f.name}")
                self.locations[item] = f
                if f is file_before:
                    chosen = item
        self._fill_paths()
        if not self.folder_filter:
            text = "✖ KOPIE kann weg, ✔ BLEIBT wird nie angefasst."
        else:
            text = f"Direkt in „{self.folder_name()}“: {copies_text(copies)}, {keeps} bleiben."
            if keeps and not copies:
                text += " Die Kopien dazu liegen in anderen Ordnern."
            if not keeps and not copies:
                text = f"Direkt in „{self.folder_name()}“ liegt nichts Doppeltes."
        self.scope_label.configure(text=text)
        if chosen:
            tree.selection_set(chosen)
            tree.see(chosen)
        self.show_group()

    def _on_resize(self, _event) -> None:
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(150, self._fill_paths)

    def _fill_paths(self) -> None:
        """Kürzt die Fundorte passend zur Spaltenbreite."""
        chars = self.group_tree.column("where", "width") // self.char - 2
        for item, f in self.locations.items():
            self.group_tree.set(item, "where", shorten_path(self.where(f.folder), chars))

    def _selected(self) -> str:
        selected = self.group_tree.selection()
        return selected[0] if selected else ""

    def current_group(self) -> Group | None:
        item = self._selected()
        return self.shown.get(item) or (self.shown.get(self.group_tree.parent(item)) if item else None)

    def current_file(self) -> FileEntry | None:
        return self.locations.get(self._selected())

    def group_copies(self) -> list[tuple[Group, FileEntry]]:
        g = self.current_group()
        return [(g, f) for f in g.copies] if g else []

    def show_group(self) -> None:
        g = self.current_group()
        shown = self.current_file() or (g.keep if g else None)
        self._load_preview(shown)
        self.group_title.configure(text=shown.name if shown else "")
        self.group_where.configure(text=f"{windows.type_name(shown.path)} · {human_size(shown.size)}" if shown else "")
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        if g:
            removable = set(g.copies)
            files = sorted(g.files, key=lambda f: (f is not g.keep, f in removable))
            for f in files[:MAX_DETAILS]:
                tag = "copy" if f in removable else "keep"
                self.details.insert("end", "✖ KOPIE, kann weg\n" if tag == "copy" else "✔ BLEIBT\n", tag)
                self.details.insert("end", self._explain(g, f) + "\n", tag + "_path")
                self.details.insert("end", "\n", "gap")
            if len(files) > MAX_DETAILS:
                self.details.insert("end", f"und {len(files) - MAX_DETAILS} weitere, siehe Liste")
        self.details.configure(state="disabled")
        self.update_buttons()

    def _explain(self, g: Group, f: FileEntry) -> str:
        """Fundort, Ebene und Grund für eine Datei der Gruppe."""
        level = self.result.level(f.folder)
        place = " › ".join(["Hauptordner"] + ([] if level == 0 else self.where(f.folder).split(os.sep)))
        if f is g.keep:
            why = f"Warum: {core.keep_reason(g)}"
            where = "Liegt ganz oben" if level == 0 else f"Liegt auf der {level}. Ebene"
        else:
            why = "Warum: von dir behalten" if f in g.also_keep else "Warum: Inhalt genau gleich"
            where = "Liegt im selben Ordner wie die Datei, die bleibt" if f.folder == g.keep.folder else (
                "Liegt " + level_difference(level, self.result.level(g.keep.folder)))
        return f"{f.name}\n{place}\n{where}\n{why}"

    def update_buttons(self) -> None:
        def enable(button, on):
            button.state(["!disabled" if on and not self.busy else "disabled"])

        group, chosen = self.current_group(), self.current_file()
        visible = self.visible_copies() if self.result else []
        what = f"{copies_text(len(visible))} aus „{self.folder_name()}“" if self.folder_filter else (
            f"Alle {copies_text(len(visible))}" if self.kind is None else
            f"{self.kind_name(self.kind)}: {copies_text(len(visible))}")
        size = human_size(sum(f.size for _, f in visible))
        self.bulk_move.configure(text=f"{what} verschieben")
        self.bulk_trash.configure(text=f"{what} in den Papierkorb ({size})")
        enable(self.bulk_move, visible)
        row = self.type_tree.selection()
        kind, n = self.type_rows[row[0]] if row and self.result else (None, 0)
        self.view_button.configure(text=f"{copies_text(n)} ansehen →" if kind is None else
                                   f"{self.kind_name(kind)}: {copies_text(n)} ansehen →")
        enable(self.view_button, n)
        enable(self.bulk_trash, visible)
        n = len(group.copies) if group else 0
        self.group_move.configure(text=f"{copies_text(n)} nach „{DUPLICATES_DIR}“")
        self.group_trash.configure(text=f"{copies_text(n)} in den Papierkorb")
        self.choice_hint.configure(text="Ändern, was bleibt:" if chosen else "Zum Ändern eine Zeile anklicken")
        enable(self.group_move, group and group.copies)
        enable(self.group_trash, group and group.copies)
        enable(self.keep_button, group and chosen and chosen is not group.keep)
        enable(self.also_button, group and chosen and chosen is not group.keep)
        self.also_button.configure(text="Doch Kopie" if group and chosen and chosen in group.also_keep
                                   else "Auch behalten")
        enable(self.explorer_button, chosen)
        enable(self.choose_button, True)
        enable(self.rescan_button, self.result)
        enable(self.notes_button, self.result and self.result.notes)
        self.notes_button.configure(text=f"Hinweise ({len(self.result.notes)})" if self.result and self.result.notes
                                    else "Hinweise")
        enable(self.undo_button, self.can_undo)

    # --- Vorschau -------------------------------------------------------------------

    def _load_preview(self, entry: FileEntry | None) -> None:
        self.preview_token += 1
        self.preview_image = None
        self.preview.configure(image="", text="Vorschau lädt …" if entry else "")
        if entry:
            self.preview_jobs.put((self.preview_token, entry.path))

    def _preview_worker(self) -> None:
        while True:
            token, path = self.preview_jobs.get()
            if token != self.preview_token:
                continue  # inzwischen ist etwas anderes ausgewählt
            try:
                data = windows.thumbnail_ppm(path, int(165 * self.px))
            except Exception:
                data = None
            self.inbox.put(("preview", (token, data)))

    def _set_preview(self, token: int, data: bytes | None) -> None:
        if token != self.preview_token:
            return
        if data:
            self.preview_image = tk.PhotoImage(data=data, format="PPM")
            self.preview.configure(image=self.preview_image, text="")
        else:
            self.preview.configure(image="", text="Keine Vorschau verfügbar")

    # --- Auswahl ändern -------------------------------------------------------------

    def set_keep(self) -> None:
        self.current_group().set_keep(self.current_file())
        self.refresh()

    def toggle_also(self) -> None:
        self.current_group().toggle_also_keep(self.current_file())
        self.refresh()

    def show_in_explorer(self) -> None:
        windows.show_in_explorer(self.current_file().path)

    def show_notes(self) -> None:
        self.text_dialog("Hinweise zur Suche", "Das habe ich ausgelassen oder konnte ich nicht lesen:",
                         "\n".join(self.result.notes))

    def show_settings(self) -> None:
        """Designs als Kacheln. Ein Klick wechselt sofort, das Fenster bleibt zum Ausprobieren offen."""
        dialog = tk.Toplevel(self)
        dialog.title("Einstellungen")
        dialog.transient(self)
        dialog.resizable(False, False)
        dialog.bind("<Escape>", lambda e: dialog.destroy())
        pad = int(12 * self.px)

        def fill():
            for child in dialog.winfo_children():
                child.destroy()
            dialog.configure(bg=theme.BG)
            ttk.Label(dialog, text="DESIGN", style="Title.TLabel").pack(anchor="w", padx=pad, pady=(pad, 0))
            ttk.Label(dialog, text="Klick wechselt sofort und wird gespeichert.", style="Dim.TLabel").pack(
                anchor="w", padx=pad)
            grid = ttk.Frame(dialog)
            grid.pack(padx=pad // 2, pady=pad // 2)
            for i, (name, d) in enumerate(theme.DESIGNS.items()):
                active = name == theme.NAME
                tile = tk.Frame(grid, bg=d["BG"], cursor="hand2", highlightthickness=int(3 * self.px),
                                highlightbackground=theme.ACCENT if active else theme.LINE)
                tile.grid(row=i // 5, column=i % 5, padx=pad // 2, pady=pad // 2)
                mono = (theme.MONO, 11, "bold")
                tk.Label(tile, text=("● " if active else "") + name, bg=d["BG"], fg=d["ACCENT"], font=mono,
                         width=16, anchor="w").pack(fill="x", padx=pad // 2, pady=pad // 2)
                tk.Label(tile, text="✔ BLEIBT", bg=d["KEEP_BG"], fg=d["KEEP"], font=mono, anchor="w").pack(fill="x")
                tk.Label(tile, text="✖ KOPIE", bg=d["COPY_BG"], fg=d["COPY"], font=mono, anchor="w").pack(fill="x")
                for widget in (tile, *tile.winfo_children()):
                    widget.bind("<Button-1>", lambda e, n=name: choose(n))
            ttk.Button(dialog, text="Schließen", command=dialog.destroy).pack(anchor="e", padx=pad, pady=(0, pad))
            dialog.update_idletasks()
            windows.set_title_bar(int(dialog.wm_frame(), 16), theme.is_dark())

        def choose(name):
            self.set_design(name)
            dialog.after_idle(fill)

        fill()
        dialog.geometry(f"+{self.winfo_rootx() + 60}+{self.winfo_rooty() + 60}")
        dialog.grab_set()

    # --- Aktionen -------------------------------------------------------------------

    def text_dialog(self, title: str, intro: str, text: str = "", action: str | None = None,
                    style: str = "Move.TButton") -> bool:
        """Fenster mit Liste. Mit action: Ja/Nein-Frage, bei der Abbrechen voreingestellt ist."""
        dialog = tk.Toplevel(self)
        dialog.title(title)
        dialog.configure(bg=theme.BG)
        dialog.transient(self)
        pad = int(12 * self.px)
        answer = []
        ttk.Label(dialog, text=title, style="Title.TLabel").pack(anchor="w", padx=pad, pady=(pad, 0))
        ttk.Label(dialog, text=intro, wraplength=int(660 * self.px), justify="left").pack(
            anchor="w", padx=pad, pady=pad)
        buttons = ttk.Frame(dialog)
        buttons.pack(side="bottom", fill="x", padx=pad, pady=pad)
        close = ttk.Button(buttons, text="Abbrechen" if action else "Schließen", command=dialog.destroy)
        close.pack(side="right")
        if action:
            ttk.Button(buttons, text=action, style=style, command=lambda: (answer.append(True), dialog.destroy())).pack(
                side="right", padx=pad // 2)
        if text:
            frame = ttk.Frame(dialog)
            frame.pack(fill="both", expand=True, padx=pad)
            box = tk.Text(frame, wrap="none", height=16, width=90, font=(theme.MONO, 11), relief="flat",
                          bg=theme.PANEL, fg=theme.TEXT, highlightthickness=0, padx=pad // 2, pady=pad // 2)
            box.tag_configure("copy", foreground=theme.COPY)
            box.tag_configure("keep", foreground=theme.KEEP)
            bar = ttk.Scrollbar(frame, command=box.yview)
            side = ttk.Scrollbar(frame, orient="horizontal", command=box.xview)
            box.configure(yscrollcommand=bar.set, xscrollcommand=side.set)
            bar.pack(side="right", fill="y")
            side.pack(side="bottom", fill="x")
            box.pack(fill="both", expand=True)
            for line in text.split("\n"):
                box.insert("end", line + "\n", "copy" if line.startswith("✖") else "keep" if "✔" in line else "")
            box.configure(state="disabled")
        dialog.bind("<Escape>", lambda e: dialog.destroy())
        close.focus_set()
        dialog.geometry(f"+{self.winfo_rootx() + 60}+{self.winfo_rooty() + 60}")
        dialog.update_idletasks()
        windows.set_title_bar(int(dialog.wm_frame(), 16), theme.is_dark())
        dialog.grab_set()
        self.wait_window(dialog)
        return bool(answer)

    def act(self, kind: str, items: list[tuple[Group, FileEntry]]) -> None:
        if not items or self.busy:
            return
        # Die Zuordnung Kopie/Original wird hier festgehalten, genau so wie sie bestätigt wird.
        plan = [(g, f, g.keep) for g, f in items]
        lines = []
        for _, f, keep in plan:
            place = f"✖ {self.where(f.folder)} \\ {f.name}"
            if kind == MOVE:
                place += f"  →  {self.where(f.folder)} \\ {DUPLICATES_DIR}"
            lines.append(f"{place}\n        ✔ es bleibt: {self.where(keep.folder)} \\ {keep.name}")
        n, size = copies_text(len(plan)), human_size(sum(f.size for _, f, _ in plan))
        if kind == MOVE:
            title, action = "Kopien verschieben?", f"{n} verschieben"
            intro = (f"{n} ({size}) in den Ordner „{DUPLICATES_DIR}“ verschieben, jeweils dort, wo die Kopie liegt. "
                     "Das kannst du danach rückgängig machen.")
        else:
            title, action = "Kopien in den Papierkorb?", f"{n} in den Papierkorb"
            intro = (f"{n} ({size}) in den Papierkorb legen. Platz wird erst frei, wenn du ihn leerst. "
                     "Bis dahin kannst du die Dateien dort wiederherstellen.")
        if not self.text_dialog(title, intro, "\n".join(lines), action,
                                "Move.TButton" if kind == MOVE else "Trash.TButton"):
            return
        hwnd = int(self.wm_frame(), 16)
        self.run("KOPIEN WERDEN " + ("VERSCHOBEN" if kind == MOVE else "GELÖSCHT"),
                 lambda: self._execute(kind, plan, hwnd), lambda outcome: self._acted(kind, *outcome))

    def _execute(self, kind: str, plan, hwnd: int):
        finished, problems, warning = [], [], None
        worker = core.MoveBatch().move if kind == MOVE else None
        recycler = windows.Recycler(hwnd) if kind == TRASH else None
        meter = core.Meter(self.report, sum(core.Meter.cost(f.size) for _, f, _ in plan))
        reached = 0
        for i, (group, entry, keep) in enumerate(plan, 1):
            text = f"Kopie {i} von {len(plan)}"
            meter.advance_to(reached, text)
            read = 0

            def tick(n):
                nonlocal read
                if self.cancel.is_set():
                    raise core.Cancelled
                read += n
                meter.advance_to(reached + read, text)

            try:
                if self.cancel.is_set():
                    raise core.Cancelled
                (worker or recycler.recycle)(entry, keep, tick)
                finished.append((group, entry))
            except core.Cancelled:
                problems.append("Abgebrochen. Die übrigen Kopien sind unverändert.")
                break
            except (core.UnsafeAction, OSError) as exc:
                problems.append(f"{entry.path}\n        nicht angefasst: {getattr(exc, 'strerror', None) or exc}")
            reached += core.Meter.cost(entry.size)
        if recycler:
            warning = recycler.warning
        return finished, problems, warning

    def _acted(self, kind: str, finished, problems, warning) -> None:
        for group, entry in finished:
            group.remove(entry)
            self.result.count_file(entry.path, entry.size, -1)
        self.result.groups = [g for g in self.result.groups if len(g.files) > 1]
        self.refresh()
        verb = "verschoben" if kind == MOVE else "in den Papierkorb gelegt"
        self.set_status(f"{copies_text(len(finished))} {verb}")
        if warning:
            self.text_dialog("Achtung", warning)
        if problems:
            self.text_dialog("Nicht alles erledigt", f"{copies_text(len(finished))} {verb}. Der Rest:",
                             "\n".join(problems))

    def undo(self) -> None:
        found = core.last_undoable()
        if not found or self.busy:
            return
        journal, n = found
        if not self.text_dialog("Rückgängig machen?",
                                f"{count(n, 'Datei', 'Dateien')} vom letzten Verschieben an den alten Platz zurücklegen?",
                                action="Zurücklegen"):
            return

        def done(outcome):
            restored, notes = outcome
            if notes:
                self.text_dialog("Hinweise", f"{count(restored, 'Datei', 'Dateien')} zurückgelegt.", "\n".join(notes))
            self.rescan()

        self.run("DATEIEN WERDEN ZURÜCKGELEGT", lambda: core.undo(journal, self.report), done)


def main() -> None:
    windows.enable_high_dpi()
    App().mainloop()
