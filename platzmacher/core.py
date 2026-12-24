"""Suchen, Verschieben und Rückgängig. Kennt keine Oberfläche.

Grundregeln:
* Als Duplikat gilt nur gleicher Inhalt, nie Name oder Datum.
* Direkt vor jeder Aktion wird die Kopie noch einmal Byte für Byte mit der
  Datei verglichen, die bleibt. Stimmt etwas nicht, passiert nichts.
* Verschieben überschreibt nie und wird vorher protokolliert.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import stat
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field

DUPLICATES_DIR = "duplicates"
CHUNK = 1024 * 1024
SAMPLE = 64 * 1024

OTHER = "Andere"
# Nur für Anzeige und Filter. Gesucht wird immer in allen Dateien, egal welche Endung.
CATEGORIES = {
    "Bilder": ".jpg .jpeg .jpe .jfif .png .gif .bmp .tif .tiff .webp .heic .heif .avif .ico .svg .psd "
              ".dng .cr2 .cr3 .nef .arw .orf .rw2 .raf",
    "Videos": ".mp4 .m4v .mov .avi .mkv .wmv .webm .mpg .mpeg .3gp .flv .mts .m2ts .vob .h264",
    "Audio": ".mp3 .wav .flac .m4a .aac .ogg .opus .wma .aiff .amr .mid",
    "Dokumente": ".pdf .doc .docx .odt .rtf .txt .md .xls .xlsx .ods .csv .ppt .pptx .odp .epub",
    "Daten & Code": ".json .xml .yaml .yml .ini .log .db .sqlite .sql .html .htm .css .js .ts .py .java .c .cpp "
                    ".cs .php .sh .ipynb",
    "Programme": ".exe .msi .dll .apk .bat .cmd .ps1 .jar",
    "Archive": ".zip .rar .7z .tar .gz .bz2 .xz .iso",
}
_CATEGORY_OF = {ext: name for name, exts in CATEGORIES.items() for ext in exts.split()}

# In diesen Ordnern gehören gleiche Dateien zur Funktion von Programmen.
SKIP_NAMES = {
    DUPLICATES_DIR, "$recycle.bin", "system volume information",
    ".git", "node_modules", "__pycache__", ".venv", "venv", "site-packages",
}

ATTR_SYSTEM = 0x4
ATTR_ONLINE_ONLY = 0x1000 | 0x40000 | 0x400000  # OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS


def extension(path: str) -> str:
    """Endung in Kleinbuchstaben, leer bei Dateien ohne Endung."""
    return os.path.splitext(path)[1].lower()


def category_of(ext: str) -> str:
    return _CATEGORY_OF.get(ext, OTHER)


class Cancelled(Exception):
    pass


class UnsafeAction(Exception):
    """Die Aktion wurde aus Sicherheitsgründen nicht ausgeführt."""


def long_path(path: str) -> str:
    """Erlaubt unter Windows Pfade mit mehr als 260 Zeichen."""
    if os.name != "nt" or path.startswith("\\\\?\\"):
        return path
    path = os.path.abspath(path)
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


def protected_folders() -> tuple[str, ...]:
    """Windows- und Programmordner, die nie durchsucht werden."""
    names = ("WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData")
    found = [os.environ[n] for n in names if os.environ.get(n)]
    if os.name == "nt":
        found.append(os.path.join(os.path.expanduser("~"), "AppData"))
    return tuple(sorted({os.path.normcase(os.path.abspath(p)) for p in found}))


def is_inside(path: str, folder: str) -> bool:
    path, folder = (os.path.normcase(os.path.abspath(p)) for p in (path, folder))
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


@dataclass(eq=False)
class FileEntry:
    path: str
    size: int
    mtime_ns: int

    @property
    def folder(self) -> str:
        return os.path.dirname(self.path)

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def ext(self) -> str:
        return extension(self.path)

    @property
    def category(self) -> str:
        return category_of(self.ext)


@dataclass(eq=False)
class Group:
    """Dateien mit gleichem Inhalt. Genau eine davon ist `keep`."""

    files: list[FileEntry]
    keep: FileEntry
    also_keep: set[FileEntry] = field(default_factory=set)
    chosen: bool = False  # True, sobald der Mensch entschieden hat, was bleibt

    @property
    def size(self) -> int:
        return self.keep.size

    @property
    def copies(self) -> list[FileEntry]:
        return [f for f in self.files if f is not self.keep and f not in self.also_keep]

    def set_keep(self, entry: FileEntry) -> None:
        if entry not in self.files:
            raise ValueError("Datei gehört nicht zu dieser Gruppe")
        self.keep = entry
        self.chosen = True
        self.also_keep.discard(entry)

    def toggle_also_keep(self, entry: FileEntry) -> None:
        if entry is not self.keep:
            self.also_keep ^= {entry}

    def remove(self, entry: FileEntry) -> None:
        if entry is self.keep:
            raise UnsafeAction("Die Datei, die bleibt, darf nicht entfernt werden")
        self.files.remove(entry)
        self.also_keep.discard(entry)


@dataclass
class ScanResult:
    root: str
    folders: list[str] = field(default_factory=list)  # Unterordner ohne root
    groups: list[Group] = field(default_factory=list)
    file_count: int = 0
    notes: list[str] = field(default_factory=list)
    types: dict[str, list[int]] = field(default_factory=dict)  # Endung -> [Anzahl, Bytes], alle Dateien

    def count_file(self, path: str, size: int, sign: int = 1) -> None:
        self.file_count += sign
        entry = self.types.setdefault(extension(path), [0, 0])
        entry[0] += sign
        entry[1] += sign * size

    def level(self, folder: str) -> int:
        """0 = der gewählte Ordner selbst, 1 = direkt darunter und so weiter."""
        rel = os.path.relpath(folder, self.root)
        return 0 if rel == "." else rel.count(os.sep) + 1


_COPY_NAME = re.compile(
    r"(\(\d+\)|[-_ ]+(kopie|copy)(\s*\(?\d+\)?)?)$|^(kopie von|copy of) ", re.IGNORECASE
)


def _keep_rank(f: FileEntry):
    stem = os.path.splitext(f.name)[0]
    return bool(_COPY_NAME.search(stem)), f.mtime_ns, len(f.path), f.path.lower()


def suggest_keep(files: list[FileEntry]) -> FileEntry:
    """Bevorzugt Namen ohne „Kopie“/„(1)“, dann die älteste Datei, dann den kürzesten Pfad."""
    return min(files, key=_keep_rank)


def keep_reason(group: Group) -> str:
    """Warum gerade diese Datei bleibt. Nennt die Regel, die den Ausschlag gegeben hat."""
    if group.chosen:
        return "von dir ausgewählt"
    others = [_keep_rank(f) for f in group.files if f is not group.keep]
    if not others:
        return "einziges Exemplar"
    mine, best = _keep_rank(group.keep), min(others)
    if mine[0] != best[0]:
        return "Name ohne „Kopie“ oder „(1)“"
    if mine[1] != best[1]:
        return "älteste Datei"
    return "gleich alt, kürzerer Pfad" if mine[2] != best[2] else "gleich alt, erste nach Namen"


class Meter:
    """Misst Fortschritt und schätzt die Restzeit aus dem bisherigen Tempo.

    report(text, anteil, restsekunden); anteil und restsekunden sind None, solange unbekannt.
    """

    FILE_COST = 512 * 1024  # Öffnen und Prüfen einer Datei kostet auch ohne Inhalt Zeit

    def __init__(self, report, total: int, clock=time.monotonic) -> None:
        self.report = report or (lambda *args: None)
        self.total = max(1, total)
        self.done = 0
        self.clock = clock
        self.start = clock()

    @classmethod
    def cost(cls, size: int) -> int:
        return cls.FILE_COST + size

    def advance_to(self, done: int, text: str) -> None:
        self.done = min(self.total, max(self.done, done))
        fraction = self.done / self.total
        elapsed = self.clock() - self.start
        known = elapsed >= 1 and fraction >= 0.01
        self.report(text, fraction, elapsed * (1 - fraction) / fraction if known else None)


def _quick_key(path: str, size: int) -> bytes:
    with open(long_path(path), "rb") as fh:
        head = fh.read(SAMPLE)
        fh.seek(max(0, size - SAMPLE))
        return hashlib.sha256(head + fh.read(SAMPLE)).digest()


def _full_hash(path: str, tick) -> bytes:
    sha = hashlib.sha256()
    with open(long_path(path), "rb") as fh:
        while chunk := fh.read(CHUNK):
            sha.update(chunk)
            tick(len(chunk))
    return sha.digest()


def scan(root: str, progress=None, cancelled=None, protected=None) -> ScanResult:
    """Durchsucht root samt Unterordnern. Verändert nichts."""
    progress = progress or (lambda *args: None)
    protected = protected_folders() if protected is None else protected
    root = os.path.abspath(root)
    if not os.path.isdir(long_path(root)):
        raise ValueError(f"Ordner nicht gefunden: {root}")
    if any(is_inside(root, p) for p in protected):
        raise ValueError(
            "Dieser Ordner gehört zu Windows oder zu installierten Programmen. "
            "Gleiche Dateien sind dort Absicht, deshalb durchsuche ich ihn nicht."
        )

    def tick():
        if cancelled and cancelled():
            raise Cancelled

    result = ScanResult(root)
    by_size: dict[int, list[FileEntry]] = defaultdict(list)
    online = system = empty = links = 0

    stack = [root]
    while stack:
        tick()
        folder = stack.pop()
        try:
            with os.scandir(long_path(folder)) as it:
                entries = list(it)
        except OSError as exc:
            result.notes.append(f"Ordner nicht lesbar: {folder} ({exc.strerror})")
            continue
        if folder != root:
            result.folders.append(folder)
        for entry in entries:
            path = os.path.join(folder, entry.name)
            try:
                # Verknüpfungen könnten aus dem gewählten Ordner hinausführen.
                if entry.is_symlink() or entry.is_junction():
                    links += 1
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.lower() in SKIP_NAMES or any(is_inside(path, p) for p in protected):
                        result.notes.append(f"Ordner ausgelassen: {path}")
                    else:
                        stack.append(path)
                    continue
                info = entry.stat(follow_symlinks=False)
            except OSError as exc:
                result.notes.append(f"Nicht lesbar: {path} ({exc.strerror})")
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            attributes = getattr(info, "st_file_attributes", 0)
            # Nur in der Cloud liegende Dateien belegen hier keinen Platz.
            result.count_file(path, 0 if attributes & ATTR_ONLINE_ONLY else info.st_size)
            if attributes & ATTR_ONLINE_ONLY:
                online += 1
            elif attributes & ATTR_SYSTEM:
                system += 1
            elif info.st_size == 0:
                empty += 1
            else:
                by_size[info.st_size].append(FileEntry(path, info.st_size, info.st_mtime_ns))
        progress(f"{result.file_count} Dateien gefunden", None, None)

    candidates = {s: files for s, files in by_size.items() if len(files) > 1}
    total = sum(len(files) for files in candidates.values())
    meter = Meter(progress, sum(Meter.cost(size) * len(files) for size, files in candidates.items()))
    done = finished = 0
    # Gemischte Reihenfolge: sonst kämen etwa alle großen Videos am Schluss und die Restzeit wäre falsch.
    order = list(candidates.items())
    random.Random(0).shuffle(order)
    for size, files in order:
        seen_ids = set()
        by_quick = defaultdict(list)
        for i, f in enumerate(files):
            tick()
            done += 1
            meter.advance_to(finished + Meter.FILE_COST * i, f"Datei {done} von {total}")
            try:
                info = os.stat(long_path(f.path))
                file_id = (info.st_dev, info.st_ino)
                if info.st_ino and file_id in seen_ids:
                    links += 1  # Hardlink: dieselbe Datei, kein doppelter Platz
                    continue
                seen_ids.add(file_id)
                by_quick[_quick_key(f.path, size)].append(f)
            except OSError as exc:
                result.notes.append(f"Nicht lesbar: {f.path} ({exc.strerror})")
        # Was sich schon in der Stichprobe unterscheidet, muss nicht ganz gelesen werden.
        to_read = sum(len(same) for same in by_quick.values() if len(same) > 1)
        position = finished + Meter.cost(size) * len(files) - size * to_read

        def read(n):
            nonlocal position
            tick()
            position += n
            meter.advance_to(position, f"Datei {done} von {total}")

        for same_sample in by_quick.values():
            if len(same_sample) < 2:
                continue
            by_hash = defaultdict(list)
            for f in same_sample:
                try:
                    digest = _full_hash(f.path, read)
                    info = os.stat(long_path(f.path))
                except OSError as exc:
                    result.notes.append(f"Nicht lesbar: {f.path} ({exc.strerror})")
                    continue
                if (info.st_size, info.st_mtime_ns) != (f.size, f.mtime_ns):
                    result.notes.append(f"Während der Suche verändert: {f.path}")
                    continue
                by_hash[digest].append(f)
            for same in by_hash.values():
                if len(same) > 1:
                    same.sort(key=lambda f: natural_key(f.path))
                    result.groups.append(Group(same, suggest_keep(same)))
        finished += Meter.cost(size) * len(files)
        meter.advance_to(finished, f"Datei {done} von {total}")

    for count, text in (
        (online, "Dateien liegen nur in der Cloud und wurden nicht verglichen"),
        (system, "Systemdateien ausgelassen"),
        (empty, "leere Dateien ausgelassen"),
        (links, "Verknüpfungen ausgelassen"),
    ):
        if count:
            result.notes.insert(0, f"{count} {text}")
    result.folders.sort(key=natural_key)
    result.groups.sort(key=lambda g: (-g.size * (len(g.files) - 1), natural_key(g.keep.path)))
    return result


def natural_key(text: str):
    """„Ordner 2“ vor „Ordner 11“."""
    return [(0, int(p), "") if p.isdecimal() else (1, 0, p) for p in re.split(r"(\d+)", text.lower())]


# --- Prüfung direkt vor jeder Aktion -------------------------------------------------

def verify_copy(copy: FileEntry, keep: FileEntry, tick=None) -> None:
    """Stellt sicher, dass `keep` existiert und `copy` wirklich dasselbe enthält."""
    a, b = long_path(copy.path), long_path(keep.path)
    try:
        for p in (a, b):
            if not stat.S_ISREG(os.lstat(p).st_mode):
                raise UnsafeAction("Das ist keine normale Datei mehr")
        if os.path.samefile(a, b):
            raise UnsafeAction("Beide Pfade zeigen auf dieselbe Datei")
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                ca, cb = fa.read(CHUNK), fb.read(CHUNK)
                if ca != cb:
                    raise UnsafeAction("Inhalt hat sich seit der Suche geändert")
                if not ca:
                    return
                if tick:
                    tick(len(ca))  # darf mit Cancelled abbrechen, noch ist nichts passiert
    except FileNotFoundError as exc:
        raise UnsafeAction("Eine der beiden Dateien ist nicht mehr da") from exc
    except OSError as exc:
        raise UnsafeAction(f"Vergleich nicht möglich: {exc.strerror}") from exc


# --- Verschieben und Rückgängig ------------------------------------------------------

def data_dir() -> str:
    base = os.environ.get("PLATZMACHER_DATA") or os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Platzmacher")
    os.makedirs(base, exist_ok=True)
    return base


def load_settings() -> dict:
    try:
        with open(os.path.join(data_dir(), "settings.json"), encoding="utf-8") as fh:
            settings = json.load(fh)
        return settings if isinstance(settings, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(settings: dict) -> None:
    path = os.path.join(data_dir(), "settings.json")
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(settings, fh, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def _free_names(folder: str, name: str):
    yield os.path.join(folder, name)
    stem, ext = os.path.splitext(name)
    n = 2
    while True:
        yield os.path.join(folder, f"{stem} ({n}){ext}")
        n += 1


def _rename_no_overwrite(src: str, dst: str) -> None:
    if os.path.lexists(long_path(dst)):
        raise FileExistsError(dst)
    # Unter Windows schlägt os.rename zusätzlich selbst fehl, wenn das Ziel existiert.
    os.rename(long_path(src), long_path(dst))


class MoveBatch:
    """Ein Verschiebe-Vorgang mit eigenem Protokoll, damit er rückgängig zu machen ist."""

    def __init__(self) -> None:
        name = f"{time.time_ns():020d}-{uuid.uuid4().hex[:8]}.jsonl"
        self.path = os.path.join(data_dir(), name)

    def _log(self, record: dict) -> None:
        _append(self.path, record)

    def move(self, copy: FileEntry, keep: FileEntry, tick=None) -> str:
        verify_copy(copy, keep, tick)
        folder = os.path.join(copy.folder, DUPLICATES_DIR)
        real = long_path(folder)
        created = False
        try:
            os.mkdir(real)
            created = True
        except FileExistsError:
            if not os.path.isdir(real) or os.path.islink(real) or os.path.isjunction(real):
                raise UnsafeAction(f"„{DUPLICATES_DIR}“ ist hier kein normaler Ordner") from None
        try:
            for target in _free_names(folder, copy.name):
                if os.path.lexists(long_path(target)):
                    continue
                move_id = uuid.uuid4().hex
                # Erst protokollieren, dann verschieben: so geht auch bei Absturz nichts verloren.
                self._log({"id": move_id, "src": copy.path, "dst": target, "created": created,
                           "size": copy.size, "mtime_ns": os.stat(long_path(copy.path)).st_mtime_ns})
                try:
                    _rename_no_overwrite(copy.path, target)
                except FileExistsError:
                    continue
                self._log({"done": move_id})
                return target
        except BaseException:
            if created:
                _remove_if_empty(folder)
            raise
        raise AssertionError("unerreichbar")


def _append(path: str, record: dict) -> None:
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _remove_if_empty(folder: str) -> None:
    try:
        os.rmdir(long_path(folder))  # löscht nur leere Ordner
    except OSError:
        pass


def _open_moves(path: str) -> list[dict]:
    moves: dict[str, dict] = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue  # letzte Zeile nach einem Absturz unvollständig
            if "src" in rec:
                moves[rec["id"]] = rec
            elif "done" in rec and rec["done"] in moves:
                moves[rec["done"]]["confirmed"] = True
            elif "closed" in rec:
                moves.pop(rec["closed"], None)
    return [m for m in moves.values() if m.get("confirmed") or _looks_moved(m)]


def _looks_moved(move: dict) -> bool:
    """Absturz zwischen Verschieben und Bestätigung: nur bei passender Datei annehmen."""
    try:
        info = os.stat(long_path(move["dst"]))
    except OSError:
        return False
    return (not os.path.lexists(long_path(move["src"]))
            and (info.st_size, info.st_mtime_ns) == (move["size"], move["mtime_ns"]))


def last_undoable() -> tuple[str, int] | None:
    """(Protokoll, Anzahl Dateien) des letzten Vorgangs, der rückgängig gemacht werden kann."""
    folder = data_dir()
    for name in sorted((n for n in os.listdir(folder) if n.endswith(".jsonl")), reverse=True):
        path = os.path.join(folder, name)
        try:
            count = sum(os.path.lexists(long_path(m["dst"])) for m in _open_moves(path))
        except OSError:
            continue
        if count:
            return path, count
    return None


def undo(journal: str, progress=None) -> tuple[int, list[str]]:
    """Legt verschobene Dateien zurück. Gibt (Anzahl, Hinweise) zurück."""
    moves = _open_moves(journal)
    restored, notes = 0, []
    meter = Meter(progress, len(moves))
    for i, move in enumerate(reversed(moves), 1):
        meter.advance_to(i - 1, f"Datei {i} von {len(moves)}")
        src, dst = move["src"], move["dst"]
        if not os.path.lexists(long_path(dst)):
            notes.append(f"Nicht mehr da: {dst}")
            continue
        try:
            for target in _free_names(os.path.dirname(src), os.path.basename(src)):
                try:
                    _rename_no_overwrite(dst, target)
                    break
                except FileExistsError:
                    continue
        except OSError as exc:
            notes.append(f"Nicht zurückgelegt: {dst} ({exc.strerror})")
            continue
        _append(journal, {"closed": move["id"]})
        restored += 1
        if target != src:
            notes.append(f"Am alten Platz lag schon eine Datei, deshalb heißt sie jetzt: {target}")
    for folder in {os.path.dirname(m["dst"]) for m in moves if m["created"]}:
        _remove_if_empty(folder)
    return restored, notes
