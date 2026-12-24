"""Papierkorb und Vorschaubilder über Windows selbst, ohne Zusatzpakete."""

from __future__ import annotations

import ctypes
import os
import subprocess
import uuid
import winreg
from ctypes import wintypes

from .core import FileEntry, UnsafeAction, verify_copy

shell32 = ctypes.WinDLL("shell32")
kernel32 = ctypes.WinDLL("kernel32")
gdi32 = ctypes.WinDLL("gdi32")
user32 = ctypes.WinDLL("user32")
ole32 = ctypes.WinDLL("ole32")

DRIVE_FIXED = 3
FO_DELETE = 3
FOF_NOCONFIRMATION = 0x10
FOF_ALLOWUNDO = 0x40
FOF_NO_CONNECTED_ELEMENTS = 0x2000  # sonst nimmt Windows zu "x.html" auch "x-Dateien" mit
FOF_WANTNUKEWARNING = 0x4000
BITBUCKET = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket"


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
        ("pFrom", ctypes.c_void_p), ("pTo", ctypes.c_void_p),
        ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


class SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_int64), ("i64NumItems", ctypes.c_int64)]


shell32.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
shell32.SHQueryRecycleBinW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(SHQUERYRBINFO)]


def _volume_of(path: str) -> str:
    buf = ctypes.create_unicode_buffer(32768)
    if not kernel32.GetVolumePathNameW(path, buf, len(buf)):
        raise UnsafeAction("Laufwerk nicht erkannt")
    return buf.value


def _reg_value(root, key: str, name: str, default=None):
    try:
        with winreg.OpenKey(root, key) as handle:
            return winreg.QueryValueEx(handle, name)[0]
    except OSError:
        return default


def _bin_count(volume: str) -> int:
    info = SHQUERYRBINFO(cbSize=ctypes.sizeof(SHQUERYRBINFO))
    if shell32.SHQueryRecycleBinW(volume, ctypes.byref(info)) != 0:
        raise UnsafeAction(f"Kein Papierkorb auf {volume}")
    return info.i64NumItems


def check_recyclable(path: str, size: int) -> str:
    """Bricht ab, wenn Windows die Datei endgültig löschen statt in den Papierkorb legen würde."""
    if len(path) >= 260:
        raise UnsafeAction("Pfad ist zu lang für den Papierkorb, Verschieben geht")
    volume = _volume_of(path)
    if kernel32.GetDriveTypeW(volume) != DRIVE_FIXED:
        raise UnsafeAction(f"{volume} hat keinen Papierkorb (USB-Stick oder Netzlaufwerk), Verschieben geht")
    policy = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"
    if any(_reg_value(r, policy, "NoRecycleFiles") for r in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)):
        raise UnsafeAction("Der Papierkorb ist in Windows ausgeschaltet")
    guid_buf = ctypes.create_unicode_buffer(64)
    if kernel32.GetVolumeNameForVolumeMountPointW(volume, guid_buf, len(guid_buf)):
        guid = guid_buf.value[guid_buf.value.find("{"):].rstrip("\\")
        key = rf"{BITBUCKET}\Volume\{guid}"
        if _reg_value(winreg.HKEY_CURRENT_USER, key, "NukeOnDelete"):
            raise UnsafeAction(f"Der Papierkorb ist für {volume} ausgeschaltet")
        capacity = _reg_value(winreg.HKEY_CURRENT_USER, key, "MaxCapacity")
        if capacity is not None and size >= capacity * 1024 * 1024:
            raise UnsafeAction("Datei ist zu groß für den Papierkorb, Verschieben geht")
    return volume


class Recycler:
    """Legt Kopien in den Papierkorb und prüft pro Laufwerk, dass sie dort ankommen."""

    def __init__(self, hwnd: int = 0) -> None:
        self.hwnd = hwnd
        self._proven: set[str] = set()
        self._blocked: set[str] = set()

    def recycle(self, copy: FileEntry, keep: FileEntry, tick=None) -> None:
        verify_copy(copy, keep, tick)
        volume = check_recyclable(copy.path, copy.size)
        if volume in self._blocked:
            raise UnsafeAction("Gestoppt, weil der Papierkorb nicht wie erwartet reagiert")
        before = None if volume in self._proven else _bin_count(volume)
        source = ctypes.create_unicode_buffer(copy.path + "\0")  # Liste endet mit zwei Nullen
        op = SHFILEOPSTRUCTW(
            hwnd=self.hwnd, wFunc=FO_DELETE, pFrom=ctypes.addressof(source),
            fFlags=(FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_WANTNUKEWARNING
                    | FOF_NO_CONNECTED_ELEMENTS),
        )
        code = shell32.SHFileOperationW(ctypes.byref(op))
        if os.path.lexists(copy.path):
            raise UnsafeAction("Windows hat die Datei nicht gelöscht"
                               + (f" (Code {code})" if code else ""))
        if before is not None:
            if _bin_count(volume) <= before:
                self._blocked.add(volume)
            else:
                self._proven.add(volume)

    @property
    def warning(self) -> str | None:
        if self._blocked:
            return ("Eine Datei ist nicht nachweisbar im Papierkorb angekommen. "
                    "Ich habe danach sofort gestoppt. Bitte sieh im Papierkorb nach.")
        return None


# --- Vorschau -------------------------------------------------------------------------

class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG), ("bmWidth", wintypes.LONG), ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG), ("bmPlanes", wintypes.WORD), ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


_IID_IMAGE_FACTORY = (ctypes.c_byte * 16).from_buffer_copy(
    uuid.UUID("bcc18b79-ba16-442f-80c4-8a59c30c463b").bytes_le)
shell32.SHCreateItemFromParsingName.argtypes = [
    wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]


def thumbnail_ppm(path: str, size: int) -> bytes | None:
    """Vorschaubild wie im Explorer als PPM-Daten für Tk, oder None. Für Hintergrund-Threads."""
    ole32.CoInitializeEx(None, 2)
    try:
        item = ctypes.c_void_p()
        if shell32.SHCreateItemFromParsingName(path, None, _IID_IMAGE_FACTORY, ctypes.byref(item)) != 0:
            return None
        vtable = ctypes.cast(ctypes.cast(item, ctypes.POINTER(ctypes.c_void_p))[0],
                             ctypes.POINTER(ctypes.c_void_p))
        get_image = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.SIZE, ctypes.c_int,
                                       ctypes.POINTER(wintypes.HBITMAP))(vtable[3])
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
        bitmap = wintypes.HBITMAP()
        try:
            if get_image(item, wintypes.SIZE(size, size), 0, ctypes.byref(bitmap)) != 0:
                return None
        finally:
            release(item)
        try:
            return _bitmap_to_ppm(bitmap)
        finally:
            gdi32.DeleteObject(bitmap)
    finally:
        ole32.CoUninitialize()


def _bitmap_to_ppm(bitmap) -> bytes | None:
    info = _BITMAP()
    if not gdi32.GetObjectW(bitmap, ctypes.sizeof(info), ctypes.byref(info)):
        return None
    width, height = info.bmWidth, abs(info.bmHeight)
    header = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), width, -height, 1, 32)
    pixels = ctypes.create_string_buffer(width * height * 4)
    dc = user32.GetDC(None)
    try:
        if not gdi32.GetDIBits(dc, bitmap, 0, height, pixels, ctypes.byref(header), 0):
            return None
    finally:
        user32.ReleaseDC(None, dc)
    raw = pixels.raw
    alpha = raw[3::4]
    rgb = bytearray(width * height * 3)
    for target, source in ((0, 2), (1, 1), (2, 0)):
        channel = raw[source::4]
        if any(alpha) and min(alpha) < 255:  # durchsichtige Teile auf Weiß legen
            channel = bytes(min(255, c + 255 - a) for c, a in zip(channel, alpha))
        rgb[target::3] = channel
    return b"P6 %d %d 255\n" % (width, height) + bytes(rgb)


class _SHFILEINFOW(ctypes.Structure):
    _fields_ = [("hIcon", wintypes.HANDLE), ("iIcon", ctypes.c_int), ("dwAttributes", wintypes.DWORD),
                ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]


def type_name(path: str) -> str:
    """Dateityp wie im Explorer, zum Beispiel „MP4-Datei“. Liest nur die Endung."""
    info = _SHFILEINFOW()
    shell32.SHGetFileInfoW(os.path.basename(path), 0x80, ctypes.byref(info), ctypes.sizeof(info), 0x400 | 0x10)
    return info.szTypeName or "Datei"


def set_title_bar(hwnd: int, dark: bool) -> None:
    on = ctypes.c_int(dark)
    try:
        ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(
            wintypes.HWND(hwnd), 20, ctypes.byref(on), ctypes.sizeof(on))
    except OSError:
        pass


def show_in_explorer(path: str) -> None:
    subprocess.Popen(f'explorer /select,"{path}"')


def enable_high_dpi() -> None:
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(1)
    except OSError:
        pass
