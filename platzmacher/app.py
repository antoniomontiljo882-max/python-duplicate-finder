"""Oberfläche: Ordner links, Gruppen in der Mitte, Fundorte und Vorschau rechts."""

from __future__ import annotations

import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, font, messagebox, ttk

from . import core, windows
from .core import DUPLICATES_DIR, FileEntry, Group, ScanResult

GREEN, AMBER, GREY = "#1a7f37", "#b35900", "#6b6b6b"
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
        self.busy = False
        self.can_undo = core.last_undoable() is not None
        self.cancel = threading.Event()
        self.inbox: queue.Queue = queue.Queue()
        self.preview_token = 0
        self.preview_jobs: queue.Queue = queue.Queue()
        self.preview_image = None
        self._status_at = 0.0

        base = font.nametofont("TkDefaultFont")
        self.big = base.copy()
        self.big.configure(size=base.cget("size") + 6, weight="bold")
        self.bold = base.copy()
        self.bold.configure(weight="bold")
        self.px = self.winfo_fpixels("1i") / 96
        style = ttk.Style(self)
        style.configure("Treeview", rowheight=int(base.metrics("linespace") * 1.6))
        self._build()
        width = min(int(1240 * self.px), self.winfo_screenwidth() - 60)
        height = min(int(760 * self.px), self.winfo_screenheight() - 120)
        self.geometry(f"{width}x{height}+30+30")
        self.minsize(int(900 * self.px), int(560 * self.px))
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        threading.Thread(target=self._preview_worker, daemon=True).start()
        self.after(50, self._poll)
        self.refresh()

    # --- Aufbau ---------------------------------------------------------------------

    def _build(self) -> None:
        pad = int(10 * self.px)
        top = ttk.Frame(self, padding=pad)
        top.pack(fill="x")
        self.choose_button = ttk.Button(top, text="Ordner wählen …", command=self.choose_folder)
        self.choose_button.pack(side="left")
        self.rescan_button = ttk.Button(top, text="Neu suchen", command=self.rescan)
        self.rescan_button.pack(side="left", padx=pad // 2)
        self.path_label = ttk.Label(top, foreground=GREY)
        self.path_label.pack(side="left", padx=pad // 2)
        self.undo_button = ttk.Button(top, text="Verschieben rückgängig", command=self.undo)
        self.undo_button.pack(side="right")
        self.notes_button = ttk.Button(top, text="Hinweise", command=self.show_notes)
        self.notes_button.pack(side="right", padx=pad // 2)

        head = ttk.Frame(self, padding=(pad, 0, pad, pad))
        head.pack(fill="x")
        self.headline = ttk.Label(head, font=self.big)
        self.headline.pack(anchor="w")
        self.subline = ttk.Label(head, foreground=GREY)
        self.subline.pack(anchor="w")

        bottom = ttk.Frame(self, padding=pad)
        bottom.pack(side="bottom", fill="x")
        self.status = ttk.Label(bottom, foreground=GREY)
        self.status.pack(side="left")
        self.bulk_trash = ttk.Button(bottom, command=lambda: self.act(TRASH, self.visible_copies()))
        self.bulk_trash.pack(side="right")
        self.bulk_move = ttk.Button(bottom, command=lambda: self.act(MOVE, self.visible_copies()))
        self.bulk_move.pack(side="right", padx=pad // 2)
        self.cancel_button = ttk.Button(bottom, text="Abbrechen", command=self.cancel.set)

        panes = ttk.PanedWindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=pad)

        left = ttk.Frame(panes)
        ttk.Label(left, text="Wo liegen sie?", font=self.bold).pack(anchor="w")
        ttk.Label(left, text="Klick auf einen Ordner filtert die Liste", foreground=GREY).pack(anchor="w")
        self.folder_tree = self._tree(left, ("copies",), {"#0": ("Ordner", 190), "copies": ("Kopien", 80)},
                                      show="tree headings")
        self.folder_tree.bind("<<TreeviewSelect>>", self.on_folder)
        panes.add(left, weight=2)

        middle = ttk.Frame(panes)
        bar = ttk.Frame(middle)
        bar.pack(fill="x")
        ttk.Label(bar, text="Was ist doppelt?", font=self.bold).pack(side="left")
        self.type_filter = ttk.Combobox(bar, values=("Alle Dateien", "Nur Bilder"), state="readonly", width=13)
        self.type_filter.current(0)
        self.type_filter.pack(side="right")
        self.type_filter.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.group_tree = self._tree(
            middle, ("name", "where", "size"),
            {"name": ("Datei", 150), "where": ("Liegt in", 230), "size": ("Größe", 70)})
        self.group_tree.bind("<<TreeviewSelect>>", lambda e: self.show_group())
        panes.add(middle, weight=4)

        right = ttk.Frame(panes)
        self.group_title = ttk.Label(right, font=self.bold)
        self.group_title.pack(anchor="w")
        self.group_where = ttk.Label(right, foreground=GREY, wraplength=int(400 * self.px))
        self.group_where.pack(anchor="w")
        box = ttk.Frame(right, height=int(230 * self.px))
        box.pack(fill="x", pady=pad // 2)
        box.pack_propagate(False)
        self.preview = ttk.Label(box, anchor="center", foreground=GREY)
        self.preview.pack(fill="both", expand=True)
        # Knöpfe zuerst von unten packen, damit sie bei kleinem Fenster sichtbar bleiben.
        actions = ttk.Frame(right)
        actions.pack(side="bottom", fill="x")
        self.group_move = ttk.Button(actions, text=f"In „{DUPLICATES_DIR}“ verschieben",
                                     command=lambda: self.act(MOVE, self.group_copies()))
        self.group_move.pack(side="left")
        self.group_trash = ttk.Button(actions, text="In den Papierkorb",
                                      command=lambda: self.act(TRASH, self.group_copies()))
        self.group_trash.pack(side="left", padx=pad // 2)
        self.target_label = ttk.Label(right, foreground=GREY, wraplength=int(400 * self.px))
        self.target_label.pack(side="bottom", anchor="w", pady=pad // 2)
        choices = ttk.Frame(right)
        choices.pack(side="bottom", fill="x", pady=(pad // 2, 0))
        self.keep_button = ttk.Button(choices, text="Diese soll bleiben", command=self.set_keep)
        self.keep_button.pack(side="left")
        self.also_button = ttk.Button(choices, text="Auch behalten", command=self.toggle_also)
        self.also_button.pack(side="left", padx=pad // 2)
        self.explorer_button = ttk.Button(choices, text="Im Explorer zeigen", command=self.show_in_explorer)
        self.explorer_button.pack(side="left")
        self.file_tree = self._tree(right, ("state", "where"),
                                    {"state": ("Status", 90), "where": ("Fundort", 310)})
        self.file_tree.bind("<<TreeviewSelect>>", lambda e: self.update_buttons())
        panes.add(right, weight=4)
        for tree in (self.folder_tree, self.file_tree):
            tree.tag_configure("copy", foreground=AMBER)
            tree.tag_configure("keep", foreground=GREEN)
            tree.tag_configure("none", foreground=GREY)

    def _tree(self, parent, columns, headings, show="headings"):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True, pady=int(4 * self.px))
        tree = ttk.Treeview(frame, columns=columns, show=show, selectmode="browse", height=4)
        for column, (text, width) in headings.items():
            tree.heading(column, text=text, anchor="w")
            tree.column(column, width=int(width * self.px), minwidth=int(60 * self.px))
        scroll = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return tree

    # --- Hintergrundarbeit ----------------------------------------------------------

    def run(self, work, done) -> None:
        """Führt work() im Hintergrund aus und danach done(ergebnis) in der Oberfläche."""
        self.busy = True
        self.cancel.clear()
        self.cancel_button.pack(side="left", padx=int(10 * self.px))
        self.update_buttons()

        def target():
            try:
                message = (done, work())
            except core.Cancelled:
                message = (lambda _: self.set_status("Abgebrochen"), None)
            except ValueError as exc:
                message = (self._show_error, str(exc))
            except Exception as exc:  # nie still scheitern
                message = (self._show_error, f"Unerwarteter Fehler: {exc!r}")
            self.inbox.put(("done", message))

        threading.Thread(target=target).start()

    def report(self, text: str) -> None:
        """Statuszeile aus einem Hintergrund-Thread, höchstens zehnmal pro Sekunde."""
        now = time.monotonic()
        if now - self._status_at > 0.1:
            self._status_at = now
            self.inbox.put(("status", text))

    def _poll(self) -> None:
        try:
            while True:
                kind, value = self.inbox.get_nowait()
                if kind == "status":
                    self.set_status(value)
                elif kind == "preview":
                    self._set_preview(*value)
                else:
                    self.busy = False
                    self.can_undo = core.last_undoable() is not None
                    self.cancel_button.pack_forget()
                    self.set_status("")
                    done, result = value
                    done(result)
                    self.update_buttons()
        except queue.Empty:
            pass
        finally:
            self.after(50, self._poll)

    def set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _show_error(self, text: str) -> None:
        messagebox.showerror("Platzmacher", text, parent=self)

    def on_close(self) -> None:
        if self.busy:
            self.cancel.set()
            self.set_status("Wird beendet …")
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
        self.run(lambda: core.scan(folder, self.report, self.cancel.is_set, self.protected), self._scanned)

    def _scanned(self, result: ScanResult) -> None:
        self.result = result
        self.folder_filter = None
        self.refresh()

    # --- Anzeige --------------------------------------------------------------------

    def where(self, folder: str) -> str:
        rel = os.path.relpath(folder, self.result.root)
        return "Hauptordner" if rel == "." else rel

    def groups(self) -> list[Group]:
        if not self.result:
            return []
        images_only = self.type_filter.current() == 1
        return [g for g in self.result.groups if not images_only or g.keep.is_image]

    def in_filter(self, entry: FileEntry) -> bool:
        return self.folder_filter is None or core.is_inside(entry.folder, self.folder_filter)

    def visible_copies(self) -> list[tuple[Group, FileEntry]]:
        return [(g, f) for g in self.shown.values() for f in g.copies if self.in_filter(f)]

    def refresh(self) -> None:
        self._fill_header()
        self._fill_folders()
        self._fill_groups()

    def _fill_header(self) -> None:
        result = self.result
        if not result:
            self.headline.configure(text="Wähle einen Ordner")
            self.subline.configure(text="Die Suche verändert nichts. Gelöscht oder verschoben wird erst, "
                                        "wenn du es bestätigst.")
            return
        self.path_label.configure(text=result.root)
        groups = self.groups()
        copies = [f for g in groups for f in g.copies]
        folders = {f.folder for f in copies}
        in_root = result.root in folders
        if copies:
            text = "überflüssige Kopie" if len(copies) == 1 else "überflüssige Kopien"
            places = []
            if folders - {result.root}:
                places.append(f"in {len(folders - {result.root})} von "
                              f"{count(len(result.folders), 'Unterordner', 'Unterordnern')}")
            if in_root:
                places.append("im Hauptordner")
            self.headline.configure(text=f"{len(copies)} {text} {' und '.join(places)}")
        elif groups:
            self.headline.configure(text="Alle gefundenen Kopien sollen bleiben")
        else:
            self.headline.configure(text="Keine Duplikate gefunden")
        self.subline.configure(
            text=f"{count(len(groups), 'Gruppe', 'Gruppen')} · "
                 f"{human_size(sum(f.size for f in copies))} können frei werden · "
                 f"{count(result.file_count, 'Datei', 'Dateien')} durchsucht")

    def _fill_folders(self) -> None:
        tree = self.folder_tree
        opened = {i for i in self._all_items(tree) if tree.item(i, "open")}
        first_time = not tree.exists(self.result.root) if self.result else True
        tree.delete(*tree.get_children())
        if not self.result:
            return
        root = self.result.root
        totals: dict[str, int] = {}
        for g in self.groups():
            for f in g.copies:
                folder = f.folder
                while True:  # Ordner zählen ihre Unterordner mit
                    totals[folder] = totals.get(folder, 0) + 1
                    if folder == root:
                        break
                    folder = os.path.dirname(folder)

        children: dict[str, list[str]] = {}
        for folder in self.result.folders:
            children.setdefault(os.path.dirname(folder), []).append(folder)

        def add(parent: str, folder: str, label: str) -> None:
            n = totals.get(folder, 0)
            tree.insert(parent, "end", iid=folder, text=label, tags=("copy" if n else "none",),
                        values=(copies_text(n) if n else "keine",),
                        open=folder == root if first_time else folder in opened)

        add("", root, "Alle Ordner")
        pending = [root]
        while pending:
            parent = pending.pop()
            for child in sorted(children.get(parent, ()), key=lambda c: -totals.get(c, 0)):
                add(parent, child, os.path.basename(child))
                pending.append(child)
        chosen = self.folder_filter or root
        tree.selection_set(chosen)
        tree.see(chosen)

    @staticmethod
    def _all_items(tree):
        pending = list(tree.get_children())
        while pending:
            item = pending.pop()
            yield item
            pending.extend(tree.get_children(item))

    def on_folder(self, _event) -> None:
        selected = self.folder_tree.selection()
        if not selected:
            return
        chosen = None if selected[0] == self.result.root else selected[0]
        if chosen != self.folder_filter:
            self.folder_filter = chosen
            self._fill_groups()

    def _fill_groups(self) -> None:
        tree = self.group_tree
        previous = self.current_group()
        tree.delete(*tree.get_children())
        self.shown = {}
        for g in self.groups():
            if not any(self.in_filter(f) for f in g.files):
                continue
            where = ", ".join(dict.fromkeys(self.where(f.folder) for f in g.files))
            item = tree.insert("", "end", values=(g.keep.name, f"{len(g.files)}×: {where}", human_size(g.size)))
            self.shown[item] = g
        items = list(self.shown)
        chosen = next((i for i in items if self.shown[i] is previous), items[0] if items else None)
        if chosen:
            tree.selection_set(chosen)
            tree.see(chosen)
        self.show_group()

    def current_group(self) -> Group | None:
        selected = self.group_tree.selection()
        return self.shown.get(selected[0]) if selected else None

    def current_file(self) -> FileEntry | None:
        selected = self.file_tree.selection()
        return self.locations.get(selected[0]) if selected else None

    def group_copies(self) -> list[tuple[Group, FileEntry]]:
        g = self.current_group()
        return [(g, f) for f in g.copies] if g else []

    def show_group(self) -> None:
        g = self.current_group()
        previous = self.current_file()
        self.file_tree.delete(*self.file_tree.get_children())
        self.locations = {}
        self._load_preview(g)
        if not g:
            self.group_title.configure(text="")
            self.group_where.configure(text="")
            self.target_label.configure(text="")
            self.update_buttons()
            return
        folders = list(dict.fromkeys(self.where(f.folder) for f in g.files))
        shown = folders if len(folders) <= 4 else folders[:3] + [f"{len(folders) - 3} weiteren"]
        joined = shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " und " + shown[-1]
        self.group_title.configure(text=g.keep.name)
        self.group_where.configure(text=f"liegt {len(g.files)}-mal, in {joined}")
        for f in g.files:
            state, tag = (("bleibt", "keep") if f is g.keep else
                          ("bleibt auch", "keep") if f in g.also_keep else ("Kopie", "copy"))
            item = self.file_tree.insert("", "end", values=(state, f"{self.where(f.folder)} \\ {f.name}"), tags=(tag,))
            self.locations[item] = f
            if f is previous:
                self.file_tree.selection_set(item)
        copies = g.copies
        if copies:
            more = f" (und {len(copies) - 1} weitere)" if len(copies) > 1 else ""
            self.target_label.configure(
                text=f"Ziel beim Verschieben: {self.where(copies[0].folder)} \\ {DUPLICATES_DIR} \\ {copies[0].name}{more}")
        else:
            self.target_label.configure(text="Alle Dateien dieser Gruppe bleiben.")
        self.update_buttons()

    def update_buttons(self) -> None:
        def enable(button, on):
            button.state(["!disabled" if on and not self.busy else "disabled"])

        group, chosen = self.current_group(), self.current_file()
        visible = self.visible_copies() if self.result else []
        scope = "in diesem Ordner" if self.folder_filter else "insgesamt"
        size = human_size(sum(f.size for _, f in visible))
        self.bulk_move.configure(text=f"{copies_text(len(visible))} {scope} verschieben")
        self.bulk_trash.configure(text=f"{copies_text(len(visible))} {scope} in den Papierkorb ({size})")
        enable(self.bulk_move, visible)
        enable(self.bulk_trash, visible)
        enable(self.group_move, group and group.copies)
        enable(self.group_trash, group and group.copies)
        enable(self.keep_button, group and chosen and chosen is not group.keep)
        enable(self.also_button, group and chosen and chosen is not group.keep)
        self.also_button.configure(text="Doch als Kopie behandeln" if group and chosen in group.also_keep
                                   else "Auch behalten")
        enable(self.explorer_button, chosen)
        enable(self.choose_button, True)
        enable(self.rescan_button, self.result)
        enable(self.notes_button, self.result and self.result.notes)
        self.notes_button.configure(text=f"Hinweise ({len(self.result.notes)})" if self.result and self.result.notes
                                    else "Hinweise")
        enable(self.undo_button, self.can_undo)

    # --- Vorschau -------------------------------------------------------------------

    def _load_preview(self, group: Group | None) -> None:
        self.preview_token += 1
        self.preview_image = None
        self.preview.configure(image="", text="Vorschau lädt …" if group else "")
        if group:
            self.preview_jobs.put((self.preview_token, group.keep.path))

    def _preview_worker(self) -> None:
        while True:
            token, path = self.preview_jobs.get()
            if token != self.preview_token:
                continue  # inzwischen ist etwas anderes ausgewählt
            try:
                data = windows.thumbnail_ppm(path, int(220 * self.px))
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

    # --- Aktionen -------------------------------------------------------------------

    def text_dialog(self, title: str, intro: str, text: str, action: str | None = None) -> bool:
        """Fenster mit Liste. Mit action: Ja/Nein-Frage, bei der Abbrechen voreingestellt ist."""
        dialog = tk.Toplevel(self)
        dialog.title(title)
        dialog.transient(self)
        pad = int(12 * self.px)
        answer = []
        ttk.Label(dialog, text=intro, wraplength=int(660 * self.px), justify="left").pack(
            anchor="w", padx=pad, pady=pad)
        buttons = ttk.Frame(dialog)
        buttons.pack(side="bottom", fill="x", padx=pad, pady=pad)
        close = ttk.Button(buttons, text="Abbrechen" if action else "Schließen", command=dialog.destroy)
        close.pack(side="right")
        if action:
            ttk.Button(buttons, text=action, command=lambda: (answer.append(True), dialog.destroy())).pack(
                side="right", padx=pad // 2)
        frame = ttk.Frame(dialog)
        frame.pack(fill="both", expand=True, padx=pad)
        box = tk.Text(frame, wrap="none", height=16, width=90, font="TkDefaultFont", relief="flat")
        bar = ttk.Scrollbar(frame, command=box.yview)
        side = ttk.Scrollbar(frame, orient="horizontal", command=box.xview)
        box.configure(yscrollcommand=bar.set, xscrollcommand=side.set)
        bar.pack(side="right", fill="y")
        side.pack(side="bottom", fill="x")
        box.pack(fill="both", expand=True)
        box.insert("1.0", text)
        box.configure(state="disabled")
        dialog.bind("<Escape>", lambda e: dialog.destroy())
        close.focus_set()
        dialog.geometry(f"+{self.winfo_rootx() + 60}+{self.winfo_rooty() + 60}")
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
            place = f"{self.where(f.folder)} \\ {f.name}"
            if kind == MOVE:
                place += f"  →  {self.where(f.folder)} \\ {DUPLICATES_DIR}"
            lines.append(f"{place}\n        es bleibt: {self.where(keep.folder)} \\ {keep.name}")
        n, size = copies_text(len(plan)), human_size(sum(f.size for _, f, _ in plan))
        if kind == MOVE:
            title, action = "Kopien verschieben?", f"{n} verschieben"
            intro = (f"{n} ({size}) in den Ordner „{DUPLICATES_DIR}“ verschieben, jeweils dort, wo die Kopie liegt. "
                     "Das kannst du danach rückgängig machen.")
        else:
            title, action = "Kopien in den Papierkorb?", f"{n} in den Papierkorb"
            intro = (f"{n} ({size}) in den Papierkorb legen. Platz wird erst frei, wenn du ihn leerst. "
                     "Bis dahin kannst du die Dateien dort wiederherstellen.")
        if not self.text_dialog(title, intro, "\n".join(lines), action):
            return
        hwnd = int(self.wm_frame(), 16)
        self.run(lambda: self._execute(kind, plan, hwnd), lambda outcome: self._acted(kind, *outcome))

    def _execute(self, kind: str, plan, hwnd: int):
        finished, problems, warning = [], [], None
        worker = core.MoveBatch().move if kind == MOVE else None
        recycler = windows.Recycler(hwnd) if kind == TRASH else None
        for i, (group, entry, keep) in enumerate(plan, 1):
            if self.cancel.is_set():
                problems.append("Abgebrochen. Die übrigen Kopien sind unverändert.")
                break
            self.report(f"{'Verschiebe' if kind == MOVE else 'Lege in den Papierkorb'} … {i} von {len(plan)}")
            try:
                worker(entry, keep) if worker else recycler.recycle(entry, keep)
                finished.append((group, entry))
            except (core.UnsafeAction, OSError) as exc:
                problems.append(f"{entry.path}\n        nicht angefasst: {getattr(exc, 'strerror', None) or exc}")
        if recycler:
            warning = recycler.warning
        return finished, problems, warning

    def _acted(self, kind: str, finished, problems, warning) -> None:
        for group, entry in finished:
            group.remove(entry)
        self.result.groups = [g for g in self.result.groups if len(g.files) > 1]
        self.refresh()
        verb = "verschoben" if kind == MOVE else "in den Papierkorb gelegt"
        self.set_status(f"{copies_text(len(finished))} {verb}")
        if warning:
            messagebox.showwarning("Platzmacher", warning, parent=self)
        if problems:
            self.text_dialog("Nicht alles erledigt", f"{copies_text(len(finished))} {verb}. Der Rest:",
                             "\n".join(problems))

    def undo(self) -> None:
        found = core.last_undoable()
        if not found or self.busy:
            return
        journal, n = found
        if not messagebox.askyesno("Rückgängig machen?",
                                   f"{count(n, 'Datei', 'Dateien')} vom letzten Verschieben an den alten Platz zurücklegen?",
                                   parent=self):
            return

        def done(outcome):
            restored, notes = outcome
            if notes:
                self.text_dialog("Hinweise", f"{count(restored, 'Datei', 'Dateien')} zurückgelegt.", "\n".join(notes))
            self.rescan()

        self.run(lambda: core.undo(journal, self.report), done)


def main() -> None:
    windows.enable_high_dpi()
    App().mainloop()
